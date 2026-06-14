from __future__ import annotations

from ..core.exchanges.base import ExchangeAdapter
from ..core.execution.marketable import marketable_limit_px, check_spread
from ..core.risk.caps import check_order
from .economics import funding_edge_ok


class EdgeTooThin(Exception):
    pass


class LegFailure(Exception):
    pass


class BasisStrategy:
    """Delta-neutral: long HL spot, short HL perp. Perp leg carries the
    builder code (adapter invariant). Enters only if funding clears
    round-trip cost over the expected hold AND both books are tight enough
    to cross. Every marketable order prices off the live book."""

    def __init__(self, adapter: ExchangeAdapter, coin: str, size_usd: float,
                 expected_hold_hours: float, taker_fee_bps: float,
                 builder_fee_tenths_bp: int, max_order_usd: float,
                 max_notional_usd: float, slippage_bps: float = 5.0,
                 max_spread_bps: float = 50.0, leverage: int = 1,
                 spot_coin: str | None = None):
        self.a = adapter
        self.coin = coin
        # The perp leg keys on `coin` (book/funding/leverage); the spot leg keys
        # on `spot_coin`. They're the same for HYPE (perp name == spot name) but
        # differ for the Unit-bridged markets — perp ETH ↔ spot UETH/USDC. None
        # ⇒ default to the perp coin (HYPE path unchanged).
        self.spot_coin = spot_coin or coin
        self.size_usd = size_usd
        self.hold_hours = expected_hold_hours
        self.taker_fee_bps = taker_fee_bps
        self.builder_fee_tenths_bp = builder_fee_tenths_bp
        self.max_order_usd = max_order_usd
        self.max_notional_usd = max_notional_usd
        self.slippage_bps = slippage_bps
        self.max_spread_bps = max_spread_bps
        self.leverage = leverage

    def _spot_symbol(self) -> str:
        return f"{self.spot_coin}/USDC"

    def enter(self, force: bool = False) -> None:
        """Open the basis pair. `force=True` bypasses ONLY the funding-edge
        gate (rails proofs where funding may be flat) — spend caps, the spread
        guard, and the leg-failure unwind still apply."""
        check_order(self.size_usd, 0.0, self.max_order_usd,
                    self.max_notional_usd)

        funding = self.a.funding(self.coin)
        if not force and not funding_edge_ok(
                funding, self.hold_hours, self.size_usd,
                self.taker_fee_bps, self.builder_fee_tenths_bp):
            raise EdgeTooThin(
                f"{self.coin} funding {funding} over {self.hold_hours}h "
                f"does not clear round-trip cost")

        spot_pair = self._spot_symbol()
        perp_q = self.a.book(self.coin)
        spot_q = self.a.spot_book(spot_pair)

        # Refuse to cross a pathologically wide book on EITHER leg (the testnet
        # 8% spot-spread case). Guard before placing anything.
        check_spread(perp_q, self.max_spread_bps)
        check_spread(spot_q, self.max_spread_bps)

        # Pin perp leverage + ISOLATED margin BEFORE opening the short. Isolated
        # so a pump can only consume THIS leg's margin — HL spot does NOT
        # collateralize the perp (separate wallets), so a delta-neutral book can
        # still lose the short to liquidation on a spike. Refuse to open at the
        # account default if the venue won't confirm the setting.
        ack = self.a.set_perp_leverage(self.coin, self.leverage, is_cross=False)
        if not (ack and ack.get("status") == "ok"):
            raise LegFailure(
                f"could not set {self.coin} perp leverage to {self.leverage}x "
                f"isolated (ack={ack}); refusing to enter at the account default")

        # Coin-neutral size off the perp mid (the leg carrying the code is the
        # reference); the adapter rounds sz to the asset's szDecimals.
        perp_mid = self.a.mid(self.coin)
        sz = self.size_usd / perp_mid

        # Leg 1: long spot — lift the spot ask.
        spot_px = marketable_limit_px(True, spot_q, self.slippage_bps)
        spot = self.a.place_spot_order(spot_pair, is_buy=True, sz=sz,
                                       limit_px=spot_px)
        if not spot.filled:
            raise LegFailure(f"spot leg not filled: {spot.raw}")

        # Leg 2: short perp — hit the perp bid (builder code attached).
        perp_px = marketable_limit_px(False, perp_q, self.slippage_bps)
        perp = self.a.place_perp_order(self.coin, is_buy=False, sz=sz,
                                       limit_px=perp_px)
        if not perp.filled:
            # unwind the spot leg — never hold naked delta. Re-fetch a FRESH
            # quote (the entry snapshot is stale by now) and confirm the unwind
            # actually filled; if it didn't, say so loudly — we ARE exposed.
            fresh_spot_q = self.a.spot_book(spot_pair)
            unwind_px = marketable_limit_px(False, fresh_spot_q, self.slippage_bps)
            unwind = self.a.place_spot_order(spot_pair, is_buy=False, sz=sz,
                                             limit_px=unwind_px)
            if not unwind.filled:
                raise LegFailure(
                    f"perp leg failed AND spot unwind did NOT fill — STILL "
                    f"EXPOSED (naked long spot {sz}): perp={perp.raw} "
                    f"unwind={unwind.raw}")
            raise LegFailure(f"perp leg failed, spot unwound: {perp.raw}")

    def exit(self) -> list:
        """Graceful close: buy back the short perp (reduce-only) and sell the
        spot leg, each crossing its own book. Returns every OrderResult — the
        caller MUST check `.filled` (kill-switch honesty contract)."""
        results = []
        for pos in self.a.perp_positions():
            if pos.coin != self.coin or pos.szi == 0:
                continue
            is_buy = pos.szi < 0   # short -> buy to close
            px = marketable_limit_px(is_buy, self.a.book(self.coin),
                                     self.slippage_bps)
            results.append(self.a.place_perp_order(
                self.coin, is_buy=is_buy, sz=abs(pos.szi),
                limit_px=px, reduce_only=True))
        bal = self.a.spot_balance(self.spot_coin)
        if bal > 0:
            px = marketable_limit_px(False, self.a.spot_book(self._spot_symbol()),
                                     self.slippage_bps)
            results.append(self.a.place_spot_order(
                self._spot_symbol(), is_buy=False, sz=bal, limit_px=px))
        return results
