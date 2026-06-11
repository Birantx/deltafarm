from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.base import ExchangeAdapter, OrderResult


def test_fake_adapter_satisfies_interface():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    assert isinstance(a, ExchangeAdapter)
    assert a.mid("ETH") == 2000.0
    assert a.funding("ETH") == 0.00005
    r = a.place_perp_order("ETH", is_buy=False, sz=0.03, limit_px=1990.0)
    assert isinstance(r, OrderResult)
    assert r.filled
    # FakeAdapter records the builder param it was handed
    assert a.last_perp_builder is not None
