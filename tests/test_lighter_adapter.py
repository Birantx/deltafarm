"""LighterAdapter maps an injected client to the HedgeAdapter contract, with
the rails behavior (book guard, rounding, result parsing) unit-tested offline."""
import pytest

from deltafarm.core.exchanges.lighter import LighterAdapter
from deltafarm.core.exchanges.base import BookUnavailable, Position


class FakeLighterClient:
    """Offline stand-in for the real lighter-sdk facade. Records order intent."""

    def __init__(self, bid=99.0, ask=101.0, funding=0.00004,
                 positions=None, ack=None):
        self._bid, self._ask = bid, ask
        self._funding = funding
        self._positions = positions if positions is not None else []
        self._ack = ack if ack is not None else {
            "ok": True, "filled": True, "avg_px": 100.0, "sz": 0.5, "oid": 42}
        self.submitted: list[dict] = []
        self.cancelled: list[tuple] = []

    def mid(self, coin): return 100.0
    def top_of_book(self, coin): return (self._bid, self._ask)
    def funding(self, coin): return self._funding
    def raw_positions(self): return list(self._positions)

    def submit_order(self, **kw):
        self.submitted.append(kw)
        return self._ack

    def cancel(self, coin, oid):
        self.cancelled.append((coin, oid))
        return {"ok": True}


def test_book_maps_top_of_book():
    a = LighterAdapter(FakeLighterClient(bid=99.5, ask=100.5))
    q = a.book("ETH")
    assert (q.bid, q.ask) == (99.5, 100.5)


def test_one_sided_book_raises_book_unavailable():
    a = LighterAdapter(FakeLighterClient(bid=99.0, ask=None))
    with pytest.raises(BookUnavailable):
        a.book("ETH")


def test_place_order_never_attaches_builder():
    c = FakeLighterClient()
    a = LighterAdapter(c)
    a.place_perp_order("ETH", is_buy=False, sz=0.5, limit_px=99.0)
    assert len(c.submitted) == 1
    # the monetized-leg invariant: a hedge order MUST NOT carry any builder code
    assert "builder" not in c.submitted[0]
    assert c.submitted[0]["is_buy"] is False
    assert c.submitted[0]["reduce_only"] is False


def test_place_order_rounds_size_and_price():
    c = FakeLighterClient()
    a = LighterAdapter(c, size_decimals=2, price_decimals=1)
    a.place_perp_order("ETH", is_buy=True, sz=0.123456, limit_px=101.07)
    assert c.submitted[0]["sz"] == 0.12
    assert c.submitted[0]["limit_px"] == 101.1


def test_filled_ack_parses_to_order_result():
    a = LighterAdapter(FakeLighterClient(
        ack={"ok": True, "filled": True, "avg_px": 100.0, "sz": 0.5, "oid": 7}))
    r = a.place_perp_order("ETH", is_buy=False, sz=0.5, limit_px=99.0)
    assert r.ok and r.filled and r.avg_px == 100.0 and r.oid == 7


def test_rejected_ack_parses_to_unfilled():
    a = LighterAdapter(FakeLighterClient(ack={"ok": False}))
    r = a.place_perp_order("ETH", is_buy=False, sz=0.5, limit_px=99.0)
    assert not r.ok and not r.filled and r.sz == 0.0


def test_positions_map_to_typed_positions():
    a = LighterAdapter(FakeLighterClient(
        positions=[{"coin": "ETH", "szi": -0.5, "entry_px": 100.0},
                   {"coin": "BTC", "szi": 0.01, "entry_px": None}]))
    ps = a.perp_positions()
    assert ps == [Position("ETH", -0.5, 100.0), Position("BTC", 0.01, None)]


def test_reduce_only_passthrough_and_cancel():
    c = FakeLighterClient()
    a = LighterAdapter(c)
    a.place_perp_order("ETH", is_buy=True, sz=0.5, limit_px=101.0, reduce_only=True)
    assert c.submitted[0]["reduce_only"] is True
    a.cancel("ETH", 42)
    assert c.cancelled == [("ETH", 42)]


def test_funding_history_optional_default_empty():
    a = LighterAdapter(FakeLighterClient())
    assert a.funding_history(0) == []  # fake has no funding_history method
