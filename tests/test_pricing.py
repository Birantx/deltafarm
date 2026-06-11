from deltafarm.core.exchanges.pricing import round_price, round_size


def test_perp_price_snaps_to_5_sigfigs_and_decimals():
    # HYPE perp szDecimals=2 -> max 6-2=4 decimals, 5 sig figs
    assert round_price(59.40099, 2, is_spot=False) == 59.401
    assert round_price(60.001 * 0.99, 2, is_spot=False) == 59.401


def test_spot_price_snaps():
    # HYPE spot szDecimals=2 -> max 8-2=6 decimals, 5 sig figs
    assert round_price(90.2945 * 1.01, 2, is_spot=True) == 91.197


def test_high_price_keeps_5_sigfigs_only():
    # BTC ~ 64123.7 -> 5 sig figs = 64124
    assert round_price(64123.7, 3, is_spot=False) == 64124.0


def test_zero_or_negative_is_zero():
    assert round_price(0, 2) == 0.0
    assert round_price(-5, 2) == 0.0


def test_size_rounds_to_sz_decimals():
    assert round_size(0.99998, 2) == 1.0
    assert round_size(1.23456, 2) == 1.23
    assert round_size(0.5, 0) == 0.0 or round_size(0.5, 0) == 1.0  # bankers' rounding ok
