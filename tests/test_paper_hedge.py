"""PaperHedgeAdapter: live reads delegate, writes simulated, places nothing."""
from deltafarm.core.exchanges.paper_hedge import PaperHedgeAdapter
from deltafarm.core.exchanges.lighter import LighterAdapter
from tests.test_lighter_adapter import FakeLighterClient


def _live():
    return LighterAdapter(FakeLighterClient(bid=99.0, ask=101.0, funding=0.00004))


def test_reads_delegate_to_inner_live_adapter():
    p = PaperHedgeAdapter(_live())
    assert p.mid("ETH") == 100.0
    assert (p.book("ETH").bid, p.book("ETH").ask) == (99.0, 101.0)
    assert p.funding("ETH") == 0.00004


def test_writes_are_simulated_and_recorded_not_sent():
    inner = _live()
    p = PaperHedgeAdapter(inner)
    r = p.place_perp_order("ETH", is_buy=False, sz=0.5, limit_px=99.0)
    assert r.filled and r.raw == {"paper": True}
    # nothing reached the inner live client
    assert inner._c.submitted == []
    # intent captured + sim state updated (short -> -0.5)
    assert p.placed[0]["coin"] == "ETH" and p.placed[0]["is_buy"] is False
    assert p.perp_positions()[0].szi == -0.5


def test_simulated_position_nets_to_flat():
    p = PaperHedgeAdapter(_live())
    p.place_perp_order("ETH", is_buy=False, sz=0.5, limit_px=99.0)
    p.place_perp_order("ETH", is_buy=True, sz=0.5, limit_px=101.0, reduce_only=True)
    assert p.perp_positions() == []  # netted flat -> filtered out
