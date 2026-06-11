"""Cross-venue monitor: exit when the held edge inverts, alert on delta breach,
survive transient errors."""
import pytest

from deltafarm.strategies.crossmonitor import (
    cross_net_delta_usd, cross_monitor_step, run_cross_monitor)
from deltafarm.strategies.monitor import Action
from deltafarm.core.exchanges.base import Position
from tests.fakes import FakeAdapter, FakeHedgeAdapter


def test_net_delta_zero_for_matched_opposite_legs():
    assert cross_net_delta_usd(-0.5, 0.5, 2000.0) == 0.0
    assert cross_net_delta_usd(-0.5, 0.4, 2000.0) == pytest.approx(-200.0)  # 0.1 residual


def test_step_exits_on_negative_spread():
    assert cross_monitor_step(-0.00001, 0.0, 10.0) is Action.EXIT


def test_step_holds_on_zero_spread():
    # exactly-zero spread is flat carry, not a loss
    assert cross_monitor_step(0.0, 0.0, 10.0) is Action.HOLD


def test_step_alerts_on_delta_breach():
    assert cross_monitor_step(0.0001, 50.0, 10.0) is Action.ALERT


class _Strat:
    def __init__(self):
        self.exits = 0

    def exit(self):
        self.exits += 1
        from deltafarm.core.exchanges.base import OrderResult
        return [OrderResult(True, True, 1.0, 0.5, 1, {}),
                OrderResult(True, True, 1.0, 0.5, 2, {})]


def test_run_exits_when_short_legs_edge_inverts():
    # HL is the short leg (szi<0) but now funds LOWER than hedge -> spread<0 -> exit
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hl._positions = [Position("ETH", -0.5, 2000.0)]
    hedge._positions = [Position("ETH", 0.5, 2000.0)]
    events = []
    action = run_cross_monitor(
        _Strat(), hl, hedge, coin="ETH", delta_tolerance_usd=20.0,
        poll_interval_secs=0, on_event=events.append,
        sleep=lambda s: None, max_iters=5)
    assert action is Action.EXIT
    assert any(e["kind"] == "exit" for e in events)


def test_run_survives_transient_errors_without_crashing():
    class Flaky(FakeAdapter):
        def __init__(self):
            super().__init__(mid_px=2000.0, funding_hourly=0.0002)
            self.calls = 0

        def funding(self, coin):
            self.calls += 1
            if self.calls == 1:
                raise ConnectionError("blip")
            return 0.0002

    hl = Flaky()
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    hl._positions = [Position("ETH", -0.5, 2000.0)]
    hedge._positions = [Position("ETH", 0.5, 2000.0)]
    events = []
    action = run_cross_monitor(
        _Strat(), hl, hedge, coin="ETH", delta_tolerance_usd=20.0,
        poll_interval_secs=0, on_event=events.append,
        sleep=lambda s: None, max_iters=3)
    assert any(e["kind"] == "monitor_error" for e in events)
    assert action is Action.HOLD  # blip logged, loop kept running


def test_run_retries_close_when_exit_partially_unfilled():
    class PartialStrat:
        def exit(self):
            from deltafarm.core.exchanges.base import OrderResult
            return [OrderResult(True, True, 1.0, 0.5, 1, {}),
                    OrderResult(False, False, None, 0.0, None, {})]  # one unfilled

    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.00001)   # spread<0 -> exit
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hl._positions = [Position("ETH", -0.5, 2000.0)]
    hedge._positions = [Position("ETH", 0.5, 2000.0)]
    events = []
    run_cross_monitor(
        PartialStrat(), hl, hedge, coin="ETH", delta_tolerance_usd=20.0,
        poll_interval_secs=0, on_event=events.append,
        sleep=lambda s: None, max_iters=2)
    # never returns EXIT (still exposed); warns each poll
    assert any(e["kind"] == "exit_warn" for e in events)


def test_run_holds_while_edge_persists():
    # HL short and still funds higher -> spread>0 -> hold to max_iters
    hl = FakeAdapter(mid_px=2000.0, funding_hourly=0.0002)
    hedge = FakeHedgeAdapter(mid_px=2000.0, funding_hourly=0.00001)
    hl._positions = [Position("ETH", -0.5, 2000.0)]
    hedge._positions = [Position("ETH", 0.5, 2000.0)]
    events = []
    action = run_cross_monitor(
        _Strat(), hl, hedge, coin="ETH", delta_tolerance_usd=20.0,
        poll_interval_secs=0, on_event=events.append,
        sleep=lambda s: None, max_iters=3)
    assert action is Action.HOLD
    assert all(e["action"] == "hold" for e in events if e["kind"] == "cross_monitor")
