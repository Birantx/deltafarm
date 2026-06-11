from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.base import Position
from deltafarm.core.risk.killswitch import flatten


def test_flatten_closes_short_perp_with_reduce_only_buy():
    a = FakeAdapter(mid_px=2000.0)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    flatten(a, spot_coin="ETH")
    # closing a short perp = a reduce_only BUY
    assert a.perp_orders[-1]["is_buy"] is True
    assert a.perp_orders[-1]["reduce_only"] is True
    # spot long is sold
    assert a.spot_orders[-1]["is_buy"] is False
