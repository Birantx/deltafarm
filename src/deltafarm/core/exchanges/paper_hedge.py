from __future__ import annotations

from .hedge import HedgeAdapter
from .base import OrderResult, Position


class PaperHedgeAdapter(HedgeAdapter):
    """Dry-run wrapper for the hedge venue: live reads, simulated writes.
    Places NOTHING on-chain — the cross-venue analogue of `PaperAdapter`.

    Wraps any real `HedgeAdapter` so the cross-venue strategy runs on live
    hedge-venue data while the hedge orders are recorded and applied to
    simulated position state only. This is half of "paper-tests without a cent":
    the HL leg uses `PaperAdapter`, the hedge leg uses this.
    """

    def __init__(self, inner: HedgeAdapter):
        self._inner = inner
        self.placed: list[dict] = []
        self._sim_perp: dict[str, float] = {}   # coin -> signed size

    # --- reads delegate to live data ---
    def mid(self, coin): return self._inner.mid(coin)
    def book(self, coin): return self._inner.book(coin)
    def funding(self, coin): return self._inner.funding(coin)

    def perp_positions(self):
        return [Position(c, szi, None) for c, szi in self._sim_perp.items()
                if szi != 0]

    # --- writes simulated only ---
    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        self.placed.append(dict(coin=coin, is_buy=is_buy, sz=sz,
                                limit_px=limit_px, reduce_only=reduce_only))
        self._sim_perp[coin] = self._sim_perp.get(coin, 0.0) + (sz if is_buy else -sz)
        return OrderResult(True, True, limit_px, sz, None, {"paper": True})

    def cancel(self, coin, oid):
        return {"paper": True}
