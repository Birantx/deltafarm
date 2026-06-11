"""Cross-venue funding edge: short the higher-funding venue, builder fee on HL
leg only."""
from deltafarm.strategies.economics import (
    net_cross_funding_usd, cross_round_trip_cost_usd, cross_funding_edge_ok)


def test_net_funding_is_the_spread_times_hold_times_notional():
    # short receives 0.0001/h, long pays 0.00002/h -> spread 0.00008/h
    got = net_cross_funding_usd(0.0001, 0.00002, 100.0, 1000.0)
    assert abs(got - (0.00008 * 100.0 * 1000.0)) < 1e-9


def test_builder_fee_counted_once_on_hl_leg_only():
    # With zero taker on both venues, the only cost is the HL builder round trip.
    notional, builder = 1000.0, 30  # 30 tenths-bp = 0.03%
    cost = cross_round_trip_cost_usd(notional, hl_taker_bps=0.0,
                                     hedge_taker_bps=0.0,
                                     builder_fee_tenths_bp=builder)
    # 2 sides * 0.03% * 1000 = 0.6 ; hedge leg adds nothing
    assert abs(cost - 0.6) < 1e-9


def test_hedge_taker_adds_cost_but_no_hedge_builder():
    notional = 1000.0
    cost = cross_round_trip_cost_usd(notional, hl_taker_bps=2.5,
                                     hedge_taker_bps=2.0,
                                     builder_fee_tenths_bp=20)
    # HL: 2*(2.5 + 2.0)bps ; hedge: 2*2.0bps ; builder_bps = 20/10 = 2.0
    expected = notional * (2 * (2.5 + 2.0) + 2 * 2.0) / 1e4
    assert abs(cost - expected) < 1e-9


def test_positive_spread_over_long_hold_clears_cost():
    assert cross_funding_edge_ok(
        funding_short=0.0002, funding_long=0.00001, hold_hours=200.0,
        notional=1000.0, hl_taker_bps=2.5, hedge_taker_bps=2.0,
        builder_fee_tenths_bp=20) is True


def test_nonpositive_spread_has_no_edge():
    # equal funding -> zero spread -> refuse regardless of hold
    assert cross_funding_edge_ok(
        0.0001, 0.0001, 10_000.0, 1000.0, 0.0, 0.0, 1) is False
    # inverted (short funds LOWER than long) -> negative spread -> refuse
    assert cross_funding_edge_ok(
        0.00001, 0.0002, 10_000.0, 1000.0, 0.0, 0.0, 1) is False


def test_thin_spread_short_hold_does_not_clear_cost():
    assert cross_funding_edge_ok(
        funding_short=0.00003, funding_long=0.00002, hold_hours=1.0,
        notional=1000.0, hl_taker_bps=2.5, hedge_taker_bps=2.0,
        builder_fee_tenths_bp=20) is False
