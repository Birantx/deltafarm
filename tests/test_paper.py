from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.paper import PaperAdapter
from deltafarm.strategies.basis import BasisStrategy


def test_reads_delegate_to_inner():
    inner = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    p = PaperAdapter(inner)
    assert p.mid("ETH") == 2000.0
    assert p.funding("ETH") == 0.00005
    assert p.book("ETH").ask > p.book("ETH").bid


def test_orders_are_simulated_not_forwarded():
    inner = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    p = PaperAdapter(inner)
    r = p.place_perp_order("ETH", is_buy=False, sz=0.03, limit_px=1990.0)
    assert r.filled and r.raw.get("paper") is True
    assert inner.perp_orders == []          # nothing hit the inner adapter
    assert p.placed[-1]["kind"] == "perp"


def test_paper_basis_enter_places_nothing_live_but_simulates_pair():
    inner = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005, spread_bps=10)
    p = PaperAdapter(inner)
    s = BasisStrategy(p, coin="ETH", size_usd=60, expected_hold_hours=48,
                      taker_fee_bps=2.5, builder_fee_tenths_bp=20,
                      max_order_usd=120, max_notional_usd=120)
    s.enter()
    assert inner.perp_orders == [] and inner.spot_orders == []   # zero live orders
    assert len(p.placed) == 2                                    # spot + perp simulated
    assert p.spot_balance("ETH") > 0                             # sim long spot
    assert p.perp_positions()[0].szi < 0                         # sim short perp
