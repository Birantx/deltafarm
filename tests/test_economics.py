from deltafarm.strategies.economics import round_trip_cost_usd, funding_edge_ok


def test_round_trip_cost_includes_both_legs_and_builder_both_sides():
    # notional 60, taker 2.5bps/side, builder 2 tenths-bp = 0.2bp/side
    # perp round trip taker = 2 * 2.5bp ; builder = 2 * 0.2bp ; spot ~ 2*2.5bp
    cost = round_trip_cost_usd(notional=60, taker_fee_bps=2.5,
                               builder_fee_tenths_bp=20)
    assert 0.05 < cost < 0.12


def test_short_hold_is_negative_ev():
    # tiny funding, 1h hold cannot cover round-trip cost
    ok = funding_edge_ok(funding_hourly=0.00001, hold_hours=1, notional=60,
                         taker_fee_bps=2.5, builder_fee_tenths_bp=20)
    assert ok is False


def test_long_hold_positive_funding_is_positive_ev():
    ok = funding_edge_ok(funding_hourly=0.00005, hold_hours=48, notional=60,
                         taker_fee_bps=2.5, builder_fee_tenths_bp=20)
    assert ok is True


def test_negative_funding_never_ok_for_short_perp():
    ok = funding_edge_ok(funding_hourly=-0.00002, hold_hours=48, notional=60,
                         taker_fee_bps=2.5, builder_fee_tenths_bp=20)
    assert ok is False
