from deltafarm.core.exchanges.base import ExchangeAdapter, OrderResult, Position, BookQuote
from deltafarm.core.exchanges.hedge import HedgeAdapter


class FakeAdapter(ExchangeAdapter):
    def __init__(self, mid_px=2000.0, funding_hourly=0.00005,
                 builder=None, fail_perp=False, spot_mid_px=None, spread_bps=4.0,
                 fail_reduce_only=False, leverage_ack=None):
        self._mid = mid_px
        self._spot_mid = spot_mid_px if spot_mid_px is not None else mid_px
        self._spread = spread_bps / 1e4
        self._funding = funding_hourly
        self._builder = builder or {"b": "0xbuilder", "f": 20}
        self._fail_perp = fail_perp
        self._fail_reduce_only = fail_reduce_only
        self.perp_orders: list[dict] = []
        self.spot_orders: list[dict] = []
        self.last_perp_builder = None
        self._positions: list[Position] = []
        self._spot: dict[str, float] = {}
        # leverage: record every set; report back what stuck so the post-enter
        # verify can read it. `leverage_ack` lets a test simulate a venue that
        # rejects the set (non-ok ack).
        self._leverage_ack = leverage_ack or {"status": "ok"}
        self.leverage_calls: list[dict] = []
        self._leverage: tuple[int, bool] | None = None

    def mid(self, coin): return self._mid
    def spot_mid(self, pair): return self._spot_mid
    def funding(self, coin): return self._funding

    def book(self, coin):
        h = self._mid * self._spread / 2
        return BookQuote(bid=self._mid - h, ask=self._mid + h)

    def spot_book(self, pair):
        h = self._spot_mid * self._spread / 2
        return BookQuote(bid=self._spot_mid - h, ask=self._spot_mid + h)
    def perp_positions(self): return list(self._positions)
    def spot_balance(self, coin): return self._spot.get(coin, 0.0)

    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        self.last_perp_builder = self._builder
        self.perp_orders.append(
            dict(coin=coin, is_buy=is_buy, sz=sz, limit_px=limit_px,
                 reduce_only=reduce_only, builder=self._builder))
        if self._fail_perp or (reduce_only and self._fail_reduce_only):
            return OrderResult(ok=False, filled=False, avg_px=None, sz=0,
                               oid=None, raw={"error": "rejected"})
        szi = sz if is_buy else -sz
        self._positions = [Position(coin=coin, szi=szi, entry_px=limit_px)]
        return OrderResult(ok=True, filled=True, avg_px=limit_px, sz=sz,
                           oid=1, raw={})

    def place_spot_order(self, coin, is_buy, sz, limit_px):
        self.spot_orders.append(dict(coin=coin, is_buy=is_buy, sz=sz,
                                     limit_px=limit_px))
        # Balance is keyed by the BASE token, not the full pair — exactly like
        # PaperAdapter (paper.py) and the live spot_user_state. Keying by the
        # full "UETH/USDC" here would never match a spot_balance("UETH") read, so
        # a round-trip exit test would sell nothing regardless of the fix.
        base = coin.split("/")[0]
        self._spot[base] = self._spot.get(base, 0.0) + (sz if is_buy else -sz)
        return OrderResult(ok=True, filled=True, avg_px=limit_px, sz=sz,
                           oid=2, raw={})

    def cancel(self, coin, oid): return {"status": "ok"}

    def set_perp_leverage(self, coin, leverage, is_cross=False):
        self.leverage_calls.append(
            dict(coin=coin, leverage=leverage, is_cross=is_cross))
        if self._leverage_ack.get("status") == "ok":
            self._leverage = (leverage, is_cross)
        return self._leverage_ack

    def perp_leverage(self, coin):
        return self._leverage


class FakeHedgeAdapter(HedgeAdapter):
    """Perp-only hedge venue fake. Records orders WITHOUT a builder (the
    interface has no builder param — a test can assert that)."""

    def __init__(self, mid_px=2000.0, funding_hourly=0.00002, fail=False,
                 spread_bps=4.0, fail_reduce_only=False, exposure_unknown=False,
                 leave_position_on_fail=False):
        self._mid = mid_px
        self._spread = spread_bps / 1e4
        self._funding = funding_hourly
        self._fail = fail
        self._fail_reduce_only = fail_reduce_only
        # exposure_unknown: the fill could not be confirmed (lagging endpoint).
        # leave_position_on_fail: simulate a REAL fill the venue under-reported as
        # filled=False (the false-negative that must never trigger a naked unwind).
        self._exposure_unknown = exposure_unknown
        self._leave_position_on_fail = leave_position_on_fail
        self.perp_orders: list[dict] = []
        self._positions: list[Position] = []

    def mid(self, coin): return self._mid
    def funding(self, coin): return self._funding

    def book(self, coin):
        h = self._mid * self._spread / 2
        return BookQuote(bid=self._mid - h, ask=self._mid + h)

    def perp_positions(self): return list(self._positions)

    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        self.perp_orders.append(dict(coin=coin, is_buy=is_buy, sz=sz,
                                     limit_px=limit_px, reduce_only=reduce_only))
        if self._fail or (reduce_only and self._fail_reduce_only):
            if self._leave_position_on_fail and not reduce_only:
                # the order actually filled; the venue just under-reported it
                self._positions = [Position(coin=coin, szi=(sz if is_buy else -sz),
                                            entry_px=limit_px)]
            return OrderResult(ok=False, filled=False, avg_px=None, sz=0,
                               oid=None, raw={"error": "rejected"},
                               exposure_unknown=self._exposure_unknown)
        szi = sz if is_buy else -sz
        self._positions = [Position(coin=coin, szi=szi, entry_px=limit_px)]
        return OrderResult(ok=True, filled=True, avg_px=limit_px, sz=sz,
                           oid=2, raw={})

    def cancel(self, coin, oid): return {"status": "ok"}
