import pytest
from tests.fakes import FakeAdapter
from deltafarm.strategies.basis import BasisStrategy, EdgeTooThin, LegFailure


def make_strategy(adapter, **over):
    params = dict(coin="ETH", size_usd=60, expected_hold_hours=48,
                  taker_fee_bps=2.5, builder_fee_tenths_bp=20,
                  max_order_usd=120, max_notional_usd=120)
    params.update(over)
    return BasisStrategy(adapter, **params)


def test_enter_places_spot_long_and_perp_short_with_builder():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    s = make_strategy(a)
    s.enter()
    assert a.spot_orders[-1]["is_buy"] is True          # long spot
    assert a.perp_orders[-1]["is_buy"] is False         # short perp
    assert a.last_perp_builder == {"b": "0xbuilder", "f": 20}


def test_enter_skipped_when_edge_too_thin():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.0000001)
    s = make_strategy(a, expected_hold_hours=1)
    with pytest.raises(EdgeTooThin):
        s.enter()
    assert a.perp_orders == []                           # nothing placed


def test_force_bypasses_edge_gate_but_keeps_caps():
    # flat funding would normally raise EdgeTooThin; force=True places anyway
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.0)
    s = make_strategy(a, expected_hold_hours=1)
    s.enter(force=True)
    assert a.spot_orders[-1]["is_buy"] is True          # long spot placed
    assert a.perp_orders[-1]["is_buy"] is False          # short perp placed
    assert a.last_perp_builder == {"b": "0xbuilder", "f": 20}


def test_force_still_enforces_caps():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.0)
    s = make_strategy(a, size_usd=999, expected_hold_hours=1)  # over cap
    with pytest.raises(Exception):  # CapExceeded — force does not bypass caps
        s.enter(force=True)
    assert a.perp_orders == []


def test_perp_leg_failure_unwinds_spot():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005, fail_perp=True)
    s = make_strategy(a)
    with pytest.raises(LegFailure):
        s.enter()
    # spot was bought then sold back (no naked delta)
    assert a.spot_orders[0]["is_buy"] is True
    assert a.spot_orders[-1]["is_buy"] is False
