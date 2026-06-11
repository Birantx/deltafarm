from __future__ import annotations

from ..core.exchanges.base import ExchangeAdapter
from ..core.risk.caps import check_order
from .economics import funding_edge_ok

SLIPPAGE = 0.01


class EdgeTooThin(Exception):
    pass


class LegFailure(Exception):
    pass


class BasisStrategy:
    """Delta-neutral: long HL spot, short HL perp. Perp leg carries the
    builder code (adapter invariant). Enters only if funding clears
    round-trip cost over the expected hold."""

    def __init__(self, adapter: ExchangeAdapter, coin: str, size_usd: float,
                 expected_hold_hours: float, taker_fee_bps: float,
                 builder_fee_tenths_bp: int, max_order_usd: float,
                 max_notional_usd: float):
        self.a = adapter
        self.coin = coin
        self.size_usd = size_usd
        self.hold_hours = expected_hold_hours
        self.taker_fee_bps = taker_fee_bps
        self.builder_fee_tenths_bp = builder_fee_tenths_bp
        self.max_order_usd = max_order_usd
        self.max_notional_usd = max_notional_usd

    def _spot_symbol(self) -> str:
        return f"{self.coin}/USDC"

    def enter(self, force: bool = False) -> None:
        """Open the basis pair. `force=True` bypasses ONLY the funding-edge
        gate (for testnet/mainnet rails proofs where funding may be flat) —
        spend caps and the leg-failure unwind still apply."""
        check_order(self.size_usd, 0.0, self.max_order_usd,
                    self.max_notional_usd)

        funding = self.a.funding(self.coin)
        if not force and not funding_edge_ok(
                funding, self.hold_hours, self.size_usd,
                self.taker_fee_bps, self.builder_fee_tenths_bp):
            raise EdgeTooThin(
                f"{self.coin} funding {funding} over {self.hold_hours}h "
                f"does not clear round-trip cost")

        mid = self.a.mid(self.coin)
        sz = round(self.size_usd / mid, 4)

        # Leg 1: long spot (marketable buy)
        spot = self.a.place_spot_order(self._spot_symbol(), is_buy=True, sz=sz,
                                       limit_px=mid * (1 + SLIPPAGE))
        if not spot.filled:
            raise LegFailure(f"spot leg not filled: {spot.raw}")

        # Leg 2: short perp (marketable sell, builder code attached)
        perp = self.a.place_perp_order(self.coin, is_buy=False, sz=sz,
                                       limit_px=mid * (1 - SLIPPAGE))
        if not perp.filled:
            # unwind the spot leg — never hold naked delta
            self.a.place_spot_order(self._spot_symbol(), is_buy=False, sz=sz,
                                    limit_px=mid * (1 - SLIPPAGE))
            raise LegFailure(f"perp leg failed, spot unwound: {perp.raw}")
