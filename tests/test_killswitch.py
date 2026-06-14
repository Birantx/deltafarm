from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.base import Position
from deltafarm.core.risk.killswitch import flatten


def test_flatten_closes_short_perp_with_reduce_only_buy():
    a = FakeAdapter(mid_px=2000.0)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    results = flatten(a, spot_coin="ETH")
    # closing a short perp = a reduce_only BUY
    assert a.perp_orders[-1]["is_buy"] is True
    assert a.perp_orders[-1]["reduce_only"] is True
    # spot long is sold
    assert a.spot_orders[-1]["is_buy"] is False
    # returns a result per close order, all filled here
    assert len(results) == 2
    assert all(r.filled for r in results)


def test_flatten_sells_bridged_spot_token_not_perp_coin():
    # ETH perp / UETH spot: flatten must read+sell the UETH balance. With the bug
    # (spot_balance("ETH")=0) it would sell nothing and leave a naked long UETH.
    a = FakeAdapter(mid_px=1674.0, spot_mid_px=1673.0)
    a._positions = [Position("ETH", szi=-0.0179, entry_px=1674.0)]
    a._spot = {"UETH": 0.0179}
    results = flatten(a, spot_coin="UETH")
    assert a.spot_orders[-1]["coin"] == "UETH/USDC"
    assert a.spot_orders[-1]["is_buy"] is False
    assert a.spot_orders[-1]["sz"] == 0.0179
    assert len(results) == 2 and all(r.filled for r in results)


def test_flatten_reports_unfilled_close():
    # one-sided/illiquid book -> reduce-only close cannot fill; must NOT lie
    a = FakeAdapter(mid_px=2000.0, fail_perp=True)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    results = flatten(a, spot_coin="ETH")
    assert len(results) == 1
    assert results[0].filled is False        # caller can detect "still exposed"


def test_flatten_crosses_the_book():
    a = FakeAdapter(mid_px=2000.0, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    flatten(a, spot_coin="ETH")
    # closing a short perp = a reduce_only BUY that lifts the ask
    perp_ask = a.book("ETH").ask
    assert a.perp_orders[-1]["is_buy"] is True
    assert a.perp_orders[-1]["limit_px"] >= perp_ask
    # spot long sold below the bid
    spot_bid = a.spot_book("ETH/USDC").bid
    assert a.spot_orders[-1]["limit_px"] <= spot_bid
