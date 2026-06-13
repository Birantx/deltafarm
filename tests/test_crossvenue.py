"""CrossVenueStrategy: builder on HL leg only, side picked by funding, never
holds naked delta, exit returns checkable results."""
import random
import pytest

from deltafarm.strategies.crossvenue import CrossVenueStrategy
from deltafarm.strategies.basis import EdgeTooThin, LegFailure
from deltafarm.core.execution.marketable import SpreadTooWide
from deltafarm.core.exchanges.base import Position
from tests.fakes import FakeAdapter, FakeHedgeAdapter


def _strat(hl, hedge, **kw):
    defaults = dict(
        coin="ETH", size_usd=1000.0, expected_hold_hours=200.0,
        hl_taker_bps=2.5, hedge_taker_bps=2.0, builder_fee_tenths_bp=20,
        max_order_usd=2000.0, max_notional_usd=2000.0, slippage_bps=5.0,
        max_spread_bps=50.0, rng=random.Random(0))
    defaults.update(kw)
    return CrossVenueStrategy(hl, hedge, **defaults)


def test_shorts_higher_funding_venue_hl_short():
    # HL funding higher -> short HL (sell), long hedge (buy)
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    _strat(hl, hedge).enter()
    assert hl.perp_orders[0]["is_buy"] is False     # HL short
    assert hedge.perp_orders[0]["is_buy"] is True    # hedge long


def test_shorts_higher_funding_venue_hedge_short():
    # hedge funding higher -> short hedge (sell), long HL (buy)
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    _strat(hl, hedge).enter()
    assert hl.perp_orders[0]["is_buy"] is True       # HL long
    assert hedge.perp_orders[0]["is_buy"] is False   # hedge short


def test_sets_isolated_leverage_on_hl_leg_before_entry():
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    _strat(hl, hedge, hl_leverage=2).enter()
    assert hl.leverage_calls == [dict(coin="ETH", leverage=2, is_cross=False)]


def test_aborts_when_hl_leverage_set_rejected():
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002,
                     leverage_ack={"status": "err"})
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    with pytest.raises(LegFailure, match="leverage"):
        _strat(hl, hedge, hl_leverage=2).enter()
    assert hl.perp_orders == [] and hedge.perp_orders == []   # nothing placed


def test_builder_code_only_on_hl_leg():
    hl = FakeAdapter(funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001)
    _strat(hl, hedge).enter()
    # HL leg recorded a builder; the hedge order dict has no 'builder' key at all
    assert hl.perp_orders[0]["builder"] is not None
    assert "builder" not in hedge.perp_orders[0]


def test_both_legs_same_size_for_delta_neutrality():
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    _strat(hl, hedge).enter()
    assert hl.perp_orders[0]["sz"] == hedge.perp_orders[0]["sz"]
    assert hl.perp_orders[0]["sz"] == pytest.approx(1000.0 / 2000.0)


def test_thin_edge_refuses_entry():
    # equal funding -> zero spread -> EdgeTooThin, nothing placed
    hl = FakeAdapter(funding_hourly=0.00005)
    hedge = FakeHedgeAdapter(funding_hourly=0.00005)
    with pytest.raises(EdgeTooThin):
        _strat(hl, hedge).enter()
    assert hl.perp_orders == [] and hedge.perp_orders == []


def test_force_bypasses_only_the_edge_gate():
    hl = FakeAdapter(funding_hourly=0.00005)
    hedge = FakeHedgeAdapter(funding_hourly=0.00005)
    _strat(hl, hedge).enter(force=True)   # no raise
    assert len(hl.perp_orders) == 1 and len(hedge.perp_orders) == 1


def test_wide_book_refuses_before_placing():
    hl = FakeAdapter(funding_hourly=0.0002, spread_bps=600.0)  # 6% wide
    hedge = FakeHedgeAdapter(funding_hourly=0.00001)
    with pytest.raises(SpreadTooWide):
        _strat(hl, hedge).enter()
    assert hl.perp_orders == [] and hedge.perp_orders == []


def test_hedge_leg_failure_unwinds_hl():
    hl = FakeAdapter(funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001, fail=True)
    with pytest.raises(LegFailure) as e:
        _strat(hl, hedge).enter()
    assert "HL unwound" in str(e.value)
    # HL placed the entry then a reduce_only unwind
    assert hl.perp_orders[0]["reduce_only"] is False
    assert hl.perp_orders[-1]["reduce_only"] is True


def test_hedge_fails_and_hl_unwind_fails_is_still_exposed():
    hl = FakeAdapter(funding_hourly=0.0002, fail_reduce_only=True)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001, fail=True)
    with pytest.raises(LegFailure) as e:
        _strat(hl, hedge).enter()
    assert "STILL EXPOSED" in str(e.value)


def test_hedge_exposure_unknown_does_NOT_unwind_hl():
    # A lagging hedge endpoint reports filled=False but exposure_unknown=True.
    # The strategy must HALT (STILL EXPOSED) and NOT place a naked HL unwind.
    hl = FakeAdapter(funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001, fail=True,
                             exposure_unknown=True)
    with pytest.raises(LegFailure) as e:
        _strat(hl, hedge).enter()
    assert "STILL EXPOSED" in str(e.value) and "NOT auto-unwinding" in str(e.value)
    # only the entry order — NO reduce_only unwind was placed on HL
    assert len(hl.perp_orders) == 1 and hl.perp_orders[0]["reduce_only"] is False


def test_hedge_false_negative_position_blocks_unwind():
    # The hedge leg ACTUALLY filled (position present) but under-reported it as
    # filled=False. Position truth must block the naked unwind.
    hl = FakeAdapter(funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001, fail=True,
                             leave_position_on_fail=True)
    with pytest.raises(LegFailure) as e:
        _strat(hl, hedge).enter()
    assert "STILL EXPOSED" in str(e.value)
    assert len(hl.perp_orders) == 1 and hl.perp_orders[0]["reduce_only"] is False


def test_exit_closes_both_legs_reduce_only():
    hl = FakeAdapter(funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(funding_hourly=0.00001)
    s = _strat(hl, hedge)
    s.enter()
    hl.perp_orders.clear()
    hedge.perp_orders.clear()
    results = s.exit()
    assert len(results) == 2
    assert all(r.filled for r in results)
    assert hl.perp_orders[0]["reduce_only"] is True
    assert hedge.perp_orders[0]["reduce_only"] is True


def test_size_jitter_keeps_legs_matched():
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    _strat(hl, hedge, size_jitter_frac=0.1, rng=random.Random(5)).enter()
    base = 1000.0 / 2000.0
    sz = hl.perp_orders[0]["sz"]
    assert 0.9 * base <= sz <= 1.1 * base
    # both legs still equal-sized (delta neutral) despite the jitter
    assert hl.perp_orders[0]["sz"] == hedge.perp_orders[0]["sz"]
