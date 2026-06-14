from tests.fakes import FakeAdapter
from deltafarm.core.exchanges.base import Position
from deltafarm.strategies.basis import BasisStrategy
from deltafarm.strategies.monitor import (
    Action, net_delta_usd, monitor_step, run_monitor,
)


def test_net_delta_usd_is_zero_for_balanced_pair():
    # short perp -0.03 + long spot +0.03 at 2000 -> ~0
    assert abs(net_delta_usd(perp_szi=-0.03, spot_bal=0.03, mid=2000.0)) < 1e-9


def test_monitor_step_exits_when_funding_gone():
    assert monitor_step(funding_hourly=-1e-6, delta_usd=0.0,
                        delta_tolerance_usd=5.0) is Action.EXIT


def test_monitor_step_alerts_on_delta_breach():
    assert monitor_step(funding_hourly=5e-5, delta_usd=20.0,
                        delta_tolerance_usd=5.0) is Action.ALERT


def test_monitor_step_holds_when_healthy():
    assert monitor_step(funding_hourly=5e-5, delta_usd=1.0,
                        delta_tolerance_usd=5.0) is Action.HOLD


def test_monitor_step_holds_at_exactly_zero_funding():
    # zero funding is flat carry, not a loss — must NOT exit (testnet is often 0.0)
    assert monitor_step(funding_hourly=0.0, delta_usd=0.0,
                        delta_tolerance_usd=5.0) is Action.HOLD


def _strategy(a):
    return BasisStrategy(a, coin="ETH", size_usd=60, expected_hold_hours=48,
                         taker_fee_bps=2.5, builder_fee_tenths_bp=20,
                         max_order_usd=120, max_notional_usd=120)


def test_run_monitor_exits_and_flattens_when_funding_flips():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=-1e-6, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    s = _strategy(a)
    events = []
    action = run_monitor(s, a, coin="ETH", delta_tolerance_usd=5.0,
                         poll_interval_secs=0, on_event=events.append,
                         sleep=lambda s: None, max_iters=3)
    assert action is Action.EXIT
    assert a.perp_orders[-1]["reduce_only"] is True     # perp closed
    assert any(e["kind"] == "exit" for e in events)


def test_run_monitor_survives_transient_errors():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=5e-5, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    calls = {"n": 0}
    real_funding = a.funding
    def flaky(coin):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("blip")
        return real_funding(coin)
    a.funding = flaky
    s = _strategy(a)
    events = []
    run_monitor(s, a, coin="ETH", delta_tolerance_usd=5.0,
                poll_interval_secs=0, on_event=events.append,
                sleep=lambda s: None, max_iters=2)
    assert any(e["kind"] == "monitor_error" for e in events)   # logged, didn't crash


def test_run_monitor_warns_and_retries_when_exit_partial():
    # perp close won't fill -> monitor must NOT report clean exit; it surfaces
    # exposure and keeps looping (never returns EXIT within max_iters).
    a = FakeAdapter(mid_px=2000.0, funding_hourly=-1e-6, spread_bps=10,
                    fail_perp=True)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    s = _strategy(a)
    events = []
    action = run_monitor(s, a, coin="ETH", delta_tolerance_usd=5.0,
                         poll_interval_secs=0, on_event=events.append,
                         sleep=lambda s: None, max_iters=2)
    assert action is Action.HOLD            # never reported a clean exit
    assert any(e["kind"] == "exit_warn" for e in events)


def test_run_monitor_survives_exit_raising():
    a = FakeAdapter(mid_px=2000.0, funding_hourly=-1e-6, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    s = _strategy(a)
    def boom():
        raise ConnectionError("drop mid-close")
    s.exit = boom
    events = []
    run_monitor(s, a, coin="ETH", delta_tolerance_usd=5.0,
                poll_interval_secs=0, on_event=events.append,
                sleep=lambda s: None, max_iters=2)
    assert any(e["kind"] == "exit_error" for e in events)   # logged, didn't crash


def test_run_monitor_reads_spot_balance_by_spot_coin():
    # ETH perp / UETH spot: the delta check must read the UETH balance. With the
    # bug it reads spot_balance("ETH")=0 → delta ≈ -$30 → ALERT; with the fix it
    # reads 0.0179 UETH → delta ≈ 0 → HOLD.
    a = FakeAdapter(mid_px=1674.0, funding_hourly=5e-5, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.0179, entry_px=1674.0)]
    a._spot = {"UETH": 0.0179}
    s = BasisStrategy(a, coin="ETH", spot_coin="UETH", size_usd=30,
                      expected_hold_hours=48, taker_fee_bps=2.5,
                      builder_fee_tenths_bp=20, max_order_usd=120,
                      max_notional_usd=120)
    events = []
    run_monitor(s, a, coin="ETH", spot_coin="UETH", delta_tolerance_usd=5.0,
                poll_interval_secs=0, on_event=events.append,
                sleep=lambda s: None, max_iters=1)
    mon = [e for e in events if e["kind"] == "monitor"][0]
    assert mon["action"] == "hold"


def test_exit_closes_both_legs_crossing_book():
    a = FakeAdapter(mid_px=2000.0, spread_bps=10)
    a._positions = [Position("ETH", szi=-0.03, entry_px=2000.0)]
    a._spot = {"ETH": 0.03}
    s = _strategy(a)
    results = s.exit()
    assert a.perp_orders[-1]["is_buy"] is True and a.perp_orders[-1]["reduce_only"] is True
    assert a.spot_orders[-1]["is_buy"] is False
    assert all(r.filled for r in results)
