from __future__ import annotations

import random

from ..core.exchanges.base import ExchangeAdapter
from ..core.exchanges.hedge import HedgeAdapter
from ..core.execution.marketable import marketable_limit_px, check_spread
from ..core.execution.randomize import jitter_size
from ..core.risk.caps import check_order
from .basis import EdgeTooThin, LegFailure  # reuse the shared strategy errors
from .economics import cross_funding_edge_ok


class CrossVenueStrategy:
    """Cross-venue delta-neutral funding/points farm.

    Holds opposite perp legs on Hyperliquid and a hedge venue so net price
    delta ≈ 0 while the pair harvests the funding SPREAD and farms points on
    both venues. The HL leg ALWAYS carries the builder code (adapter invariant);
    the hedge leg carries none.

    Side selection: SHORT the venue with the higher (more positive) funding,
    LONG the other — the short leg receives funding, the long leg pays it.
    Enters only if the spread over the expected hold clears the two-venue
    round-trip cost AND both books are tight enough to cross.
    """

    def __init__(self, hl: ExchangeAdapter, hedge: HedgeAdapter, coin: str,
                 size_usd: float, expected_hold_hours: float,
                 hl_taker_bps: float, hedge_taker_bps: float,
                 builder_fee_tenths_bp: int, max_order_usd: float,
                 max_notional_usd: float, slippage_bps: float = 5.0,
                 max_spread_bps: float = 50.0, size_jitter_frac: float = 0.0,
                 rng: random.Random | None = None, hl_leverage: int = 1):
        self.hl = hl
        self.hedge = hedge
        self.hl_leverage = hl_leverage
        self.coin = coin
        self.size_usd = size_usd
        self.hold_hours = expected_hold_hours
        self.hl_taker_bps = hl_taker_bps
        self.hedge_taker_bps = hedge_taker_bps
        self.builder_fee_tenths_bp = builder_fee_tenths_bp
        self.max_order_usd = max_order_usd
        self.max_notional_usd = max_notional_usd
        self.slippage_bps = slippage_bps
        self.max_spread_bps = max_spread_bps
        self.size_jitter_frac = size_jitter_frac
        self.rng = rng or random.Random()

    def _short_side_is_hl(self) -> tuple[bool, float, float]:
        """Decide which venue to short. Returns (hl_is_short, f_short, f_long)."""
        f_hl = self.hl.funding(self.coin)
        f_hedge = self.hedge.funding(self.coin)
        hl_is_short = f_hl >= f_hedge          # short the higher-funding venue
        f_short = max(f_hl, f_hedge)
        f_long = min(f_hl, f_hedge)
        return hl_is_short, f_short, f_long

    def enter(self, force: bool = False) -> None:
        """Open the cross-venue pair. `force=True` bypasses ONLY the funding-edge
        gate (rails proofs); caps, spread guards, and leg-failure unwind still
        apply."""
        check_order(self.size_usd, 0.0, self.max_order_usd, self.max_notional_usd)

        hl_is_short, f_short, f_long = self._short_side_is_hl()
        if not force and not cross_funding_edge_ok(
                f_short, f_long, self.hold_hours, self.size_usd,
                self.hl_taker_bps, self.hedge_taker_bps,
                self.builder_fee_tenths_bp):
            raise EdgeTooThin(
                f"{self.coin} cross-venue funding spread {f_short - f_long} over "
                f"{self.hold_hours}h does not clear two-venue round-trip cost")

        hl_q = self.hl.book(self.coin)
        hedge_q = self.hedge.book(self.coin)
        # Refuse to cross a pathologically wide book on EITHER venue.
        check_spread(hl_q, self.max_spread_bps)
        check_spread(hedge_q, self.max_spread_bps)

        # Coin-neutral size off the HL perp mid (the reference / monetized leg),
        # jittered for points-program safety. Both legs use the SAME size.
        sz = self.size_usd / self.hl.mid(self.coin)
        sz = jitter_size(sz, self.size_jitter_frac, self.rng)

        hl_is_buy = not hl_is_short          # HL long ⇒ buy ; HL short ⇒ sell
        hedge_is_buy = hl_is_short           # hedge is the opposite side

        # Pin the HL leg's leverage + ISOLATED margin before opening it. Matters
        # even when HL is the LONG side: an isolated HL leg can't drain the rest
        # of the account on an adverse move. Refuse to open at the account
        # default if the venue won't confirm. (Hedge venue leverage is the
        # hedge adapter's concern; the builder/monetized leg is HL.)
        ack = self.hl.set_perp_leverage(self.coin, self.hl_leverage,
                                        is_cross=False)
        if not (ack and ack.get("status") == "ok"):
            raise LegFailure(
                f"could not set HL {self.coin} perp leverage to "
                f"{self.hl_leverage}x isolated (ack={ack}); refusing to enter")

        # Leg 1: HL (carries the builder code). Establish the monetized leg first.
        hl_px = marketable_limit_px(hl_is_buy, hl_q, self.slippage_bps)
        hl_res = self.hl.place_perp_order(self.coin, is_buy=hl_is_buy, sz=sz,
                                          limit_px=hl_px)
        if not hl_res.filled:
            raise LegFailure(f"HL leg not filled: {hl_res.raw}")

        # Leg 2: hedge (no builder). Neutralize.
        hedge_px = marketable_limit_px(hedge_is_buy, hedge_q, self.slippage_bps)
        hedge_res = self.hedge.place_perp_order(self.coin, is_buy=hedge_is_buy,
                                                sz=sz, limit_px=hedge_px)
        if not hedge_res.filled:
            # Before unwinding the HL leg, CONFIRM the hedge is really flat against
            # POSITION TRUTH. A flaky/lagging hedge fill flag must never solo-trigger a
            # naked close: if the fill is unknown, or the hedge actually holds a
            # position, we may be (partially) hedged — unwinding the HL leg here would
            # CREATE the naked exposure we are trying to avoid. Halt and surface STILL
            # EXPOSED for manual reconciliation instead.
            hedge_pos = self._position_size(self.hedge, self.coin)
            tol = max(0.02 * sz, 1e-9)
            if hedge_res.exposure_unknown or abs(hedge_pos) > tol:
                raise LegFailure(
                    f"hedge leg fill UNCONFIRMED (exposure_unknown="
                    f"{hedge_res.exposure_unknown}, hedge {self.coin} position="
                    f"{hedge_pos}) — STILL EXPOSED, NOT auto-unwinding the HL leg; "
                    f"reconcile both venues manually. hedge={hedge_res.raw}")
            # Confirmed flat on the hedge venue -> safe to unwind the HL leg. Fresh
            # quote (the entry snapshot is stale) + confirm the unwind actually filled.
            fresh = self.hl.book(self.coin)
            unwind_px = marketable_limit_px(not hl_is_buy, fresh, self.slippage_bps)
            unwind = self.hl.place_perp_order(self.coin, is_buy=not hl_is_buy,
                                              sz=sz, limit_px=unwind_px,
                                              reduce_only=True)
            if not unwind.filled:
                raise LegFailure(
                    f"hedge leg failed AND HL unwind did NOT fill — STILL "
                    f"EXPOSED (naked HL {'long' if hl_is_buy else 'short'} {sz}): "
                    f"hedge={hedge_res.raw} unwind={unwind.raw}")
            raise LegFailure(f"hedge leg failed, HL unwound: {hedge_res.raw}")

    def _position_size(self, adapter, coin: str) -> float:
        """Signed perp position size for `coin` on `adapter` (0.0 if flat). Position
        truth — used to confirm a leg's real state before any unwind decision, so a
        lagging fill flag can't trigger a naked close."""
        for pos in adapter.perp_positions():
            if pos.coin == coin:
                return pos.szi
        return 0.0

    def _close_perp(self, adapter, coin: str) -> list:
        results = []
        for pos in adapter.perp_positions():
            if pos.coin != coin or pos.szi == 0:
                continue
            is_buy = pos.szi < 0   # short -> buy to close
            px = marketable_limit_px(is_buy, adapter.book(coin), self.slippage_bps)
            results.append(adapter.place_perp_order(
                coin, is_buy=is_buy, sz=abs(pos.szi), limit_px=px,
                reduce_only=True))
        return results

    def exit(self) -> list:
        """Close both perp legs (reduce-only), each crossing its own book.
        Returns every OrderResult — the caller MUST check `.filled` (kill-switch
        honesty contract)."""
        return (self._close_perp(self.hl, self.coin)
                + self._close_perp(self.hedge, self.coin))
