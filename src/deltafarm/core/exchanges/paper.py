from __future__ import annotations

from .base import ExchangeAdapter, OrderResult, Position


class PaperAdapter(ExchangeAdapter):
    """Dry-run wrapper: live reads, simulated writes. Places NOTHING on-chain.

    Wraps any real ExchangeAdapter. Reads (mid/book/funding/...) delegate to the
    inner adapter so the strategy runs on live data; orders are recorded and
    applied to simulated position/balance state only.
    """

    def __init__(self, inner: ExchangeAdapter):
        self._inner = inner
        self.placed: list[dict] = []
        self._sim_perp: dict[str, float] = {}     # coin -> signed size
        self._sim_spot: dict[str, float] = {}      # base coin -> balance

    # --- reads delegate ---
    def mid(self, coin): return self._inner.mid(coin)
    def spot_mid(self, pair): return self._inner.spot_mid(pair)
    def book(self, coin): return self._inner.book(coin)
    def spot_book(self, pair): return self._inner.spot_book(pair)
    def funding(self, coin): return self._inner.funding(coin)

    def perp_positions(self):
        return [Position(c, szi, None) for c, szi in self._sim_perp.items()
                if szi != 0]

    def spot_balance(self, coin):
        return self._sim_spot.get(coin, 0.0)

    # --- writes simulated ---
    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        self.placed.append(dict(kind="perp", coin=coin, is_buy=is_buy, sz=sz,
                                limit_px=limit_px, reduce_only=reduce_only))
        self._sim_perp[coin] = self._sim_perp.get(coin, 0.0) + (sz if is_buy else -sz)
        return OrderResult(True, True, limit_px, sz, None, {"paper": True})

    def place_spot_order(self, coin, is_buy, sz, limit_px):
        self.placed.append(dict(kind="spot", coin=coin, is_buy=is_buy, sz=sz,
                                limit_px=limit_px))
        base = coin.split("/")[0]
        self._sim_spot[base] = self._sim_spot.get(base, 0.0) + (sz if is_buy else -sz)
        return OrderResult(True, True, limit_px, sz, None, {"paper": True})

    def cancel(self, coin, oid):
        return {"paper": True}
