from deltafarm.accounting.pnl import compute_pnl, builder_fee_usd, PnL


def test_builder_fee_two_sided_perp_leg():
    # notional 60, fee 20 tenths-bp = 2 bp = 0.0002/side; perp enter+exit = 2 sides
    fee = builder_fee_usd(notional_usd=60, builder_fee_tenths_bp=20, sides=2)
    assert abs(fee - 60 * 0.0002 * 2) < 1e-9   # = 0.024


def test_compute_pnl_nets_components():
    p = compute_pnl(funding_usd=0.50, taker_fees_usd=0.10, builder_fee_usd=0.024)
    assert isinstance(p, PnL)
    assert abs(p.net_usd - (0.50 - 0.10 - 0.024)) < 1e-9


def test_negative_net_when_costs_exceed_funding():
    p = compute_pnl(funding_usd=0.01, taker_fees_usd=0.10, builder_fee_usd=0.024)
    assert p.net_usd < 0
