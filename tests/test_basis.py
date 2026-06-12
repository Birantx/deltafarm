import pytest
from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.base import BookQuote
from deltafarm.core.execution.marketable import SpreadTooWide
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


def test_enter_buys_above_ask_and_sells_below_bid():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005, spread_bps=10)
    s = make_strategy(a, slippage_bps=5)
    s.enter()
    # spot buy limit must be >= best ask (it crosses to fill)
    spot_ask = a.spot_book("ETH/USDC").ask
    assert a.spot_orders[-1]["limit_px"] >= spot_ask
    # perp sell limit must be <= best bid
    perp_bid = a.book("ETH").bid
    assert a.perp_orders[-1]["limit_px"] <= perp_bid


def test_enter_refuses_when_spot_book_too_wide():
    # 8% spot spread, tight perp — entry must refuse rather than cross 8%
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005, spread_bps=10)
    a.spot_book = lambda pair: BookQuote(bid=1840.0, ask=2000.0)
    s = make_strategy(a, max_spread_bps=50)
    with pytest.raises(SpreadTooWide):
        s.enter()
    assert a.perp_orders == []   # nothing placed when a leg's book is unusable


def test_enter_sets_isolated_leverage_before_placing_legs():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    s = make_strategy(a, leverage=2)
    s.enter()
    assert a.leverage_calls == [dict(coin="ETH", leverage=2, is_cross=False)]


def test_enter_aborts_and_places_nothing_when_leverage_set_rejected():
    # venue rejects the leverage set -> refuse to open at the account default.
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005,
                    leverage_ack={"status": "err", "response": "nope"})
    s = make_strategy(a, leverage=2)
    with pytest.raises(LegFailure, match="leverage"):
        s.enter()
    assert a.perp_orders == [] and a.spot_orders == []   # nothing placed


def test_enter_defaults_to_1x_leverage():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=0.00005)
    make_strategy(a).enter()
    assert a.leverage_calls[-1]["leverage"] == 1
