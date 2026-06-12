from deltafarm.accounting.summary import AccountingSummary, summarize


def test_empty_log_is_all_zero():
    s = summarize([], builder_fee_tenths_bp=20, default_size_usd=60.0)
    assert s == AccountingSummary(
        enters=0, exits=0, refusals=0,
        builder_fee_routed_est_usd=0.0,
        realized_funding_usd=None, last_event_ts=None)


def test_counts_enters_exits_refusals_single_and_cross():
    events = [
        {"ts": 1.0, "kind": "enter", "coin": "HYPE", "size_usd": 60.0},
        {"ts": 2.0, "kind": "enter_refused", "coin": "HYPE", "reason": "thin"},
        {"ts": 3.0, "kind": "flatten", "coin": "HYPE", "orders": 2, "unfilled": 0},
        {"ts": 4.0, "kind": "cross_enter", "coin": "HYPE", "size_usd": 50.0},
        {"ts": 5.0, "kind": "cross_enter_refused", "reason": "spread"},
        {"ts": 6.0, "kind": "cross_flatten", "coin": "HYPE", "orders": 2},
    ]
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=99.0)
    assert s.enters == 2
    assert s.exits == 2
    assert s.refusals == 2
    assert s.last_event_ts == 6.0


def test_builder_fee_estimate_uses_logged_size_for_open_and_close():
    # one enter @ $60 (open) + one flatten (close, reuses last enter size $60).
    # fee = 20 tenths-bp = 0.0002 fraction. routed notional = 60 + 60 = 120.
    events = [
        {"ts": 1.0, "kind": "enter", "size_usd": 60.0},
        {"ts": 2.0, "kind": "flatten", "orders": 1, "unfilled": 0},
    ]
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=10.0)
    assert s.builder_fee_routed_est_usd == (60.0 + 60.0) * 0.0002


def test_monitor_exit_counts_as_exit():
    # run_monitor / run_cross_monitor auto-close on a funding flip and emit
    # {"kind": "exit"} — a real perp-routed close, must count like a flatten.
    events = [
        {"ts": 1.0, "kind": "enter", "size_usd": 60.0},
        {"ts": 2.0, "kind": "exit", "orders": 2, "unfilled": 0},
    ]
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=10.0)
    assert s.enters == 1
    assert s.exits == 1
    # close reuses the last enter size: routed notional = 60 (open) + 60 (close)
    assert s.builder_fee_routed_est_usd == (60.0 + 60.0) * 0.0002


def test_flatten_without_orders_field_still_counts_as_exit():
    # legacy events (early testnet) logged flatten with no orders count.
    events = [{"ts": 1.0, "kind": "flatten", "coin": "HYPE"}]
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=60.0)
    assert s.exits == 1


def test_flatten_error_is_not_an_exit():
    # a CANNOT-FLATTEN event means we did NOT close — must not be counted as exit.
    events = [{"ts": 1.0, "kind": "flatten_error", "error": "no asks"}]
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=60.0)
    assert s.exits == 0
    assert s.refusals == 0  # it's an error, not a refusal


def test_enter_without_size_falls_back_to_default():
    events = [{"ts": 1.0, "kind": "enter"}]
    s = summarize(events, builder_fee_tenths_bp=30, default_size_usd=42.0)
    # one open side only, notional = 42, fee frac = 30/1e5 = 0.0003
    assert s.builder_fee_routed_est_usd == 42.0 * 0.0003


def test_realized_funding_passed_through_when_provided():
    s = summarize([{"ts": 1.0, "kind": "enter", "size_usd": 60.0}],
                  builder_fee_tenths_bp=20, default_size_usd=60.0,
                  realized_funding_usd=1.2345)
    assert s.realized_funding_usd == 1.2345
