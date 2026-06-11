from deltafarm.accounting.funding import realized_funding_usd


def _evt(usdc, coin="HYPE"):
    return {"time": 1, "delta": {"type": "funding", "coin": coin, "usdc": str(usdc)}}


def test_sums_signed_usdc_deltas():
    events = [_evt(0.10), _evt(0.05), _evt(-0.02)]
    assert abs(realized_funding_usd(events) - 0.13) < 1e-9


def test_ignores_non_funding_deltas():
    events = [_evt(0.10), {"time": 2, "delta": {"type": "liquidation", "usdc": "5"}}]
    assert abs(realized_funding_usd(events) - 0.10) < 1e-9


def test_filters_by_coin_when_given():
    events = [_evt(0.10, "HYPE"), _evt(0.50, "BTC")]
    assert abs(realized_funding_usd(events, coin="HYPE") - 0.10) < 1e-9


def test_empty_is_zero():
    assert realized_funding_usd([]) == 0.0
