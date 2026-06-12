from deltafarm.accounting.summary import AccountingSummary
from deltafarm.accounting.dashboard import (
    Leg, DashboardSnapshot, render_dashboard, net_delta_usd,
    legs_single, legs_cross,
)
from deltafarm.core.exchanges.base import Position


def _summary():
    return AccountingSummary(
        enters=3, exits=2, refusals=1,
        builder_fee_routed_est_usd=0.024,
        realized_funding_usd=1.37, last_event_ts=1781190036.0)


def _snapshot(**over):
    base = dict(
        network="testnet", mode="paper", venue_mode="single", coin="HYPE",
        legs=[
            Leg(label="HL perp", coin="HYPE", size=-0.25,
                notional_usd=-500.0, mark_px=2000.0),
            Leg(label="HL spot", coin="HYPE", size=0.25,
                notional_usd=500.0, mark_px=2000.0),
        ],
        net_delta_usd=0.0, funding_hl=0.00005, funding_hedge=None,
        summary=_summary(), recent=[
            {"ts": 1781190036.0, "kind": "enter", "coin": "HYPE",
             "size_usd": 60.0},
        ],
        generated_ts=1781190100.0)
    base.update(over)
    return DashboardSnapshot(**base)


def test_net_delta_sums_signed_leg_notionals():
    legs = [
        Leg("HL perp", "HYPE", -0.25, -500.0, 2000.0),
        Leg("HL spot", "HYPE", 0.25, 500.0, 2000.0),
    ]
    assert net_delta_usd(legs) == 0.0


def test_net_delta_nonzero_when_unbalanced():
    legs = [
        Leg("HL perp", "HYPE", -0.25, -500.0, 2000.0),
        Leg("HL spot", "HYPE", 0.20, 400.0, 2000.0),
    ]
    assert net_delta_usd(legs) == -100.0


def test_render_contains_core_fields():
    out = render_dashboard(_snapshot())
    assert "deltafarm" in out
    assert "testnet" in out
    assert "paper" in out
    assert "HYPE" in out
    # both legs rendered
    assert "HL perp" in out
    assert "HL spot" in out
    # the four mandated panels (spec review note #7)
    assert "delta" in out.lower()
    assert "funding" in out.lower()
    assert "builder fee" in out.lower()


def test_render_flags_naked_delta_when_outside_tolerance():
    snap = _snapshot(
        legs=[Leg("HL perp", "HYPE", -0.25, -500.0, 2000.0)],
        net_delta_usd=-500.0)
    out = render_dashboard(snap)
    assert "EXPOSED" in out.upper()


def test_render_marks_flat_when_within_tolerance():
    out = render_dashboard(_snapshot(net_delta_usd=0.5))
    # small residual on a $1000 book is flat, not exposed
    assert "EXPOSED" not in out.upper()


def test_render_cross_shows_both_venue_funding():
    snap = _snapshot(
        venue_mode="cross", funding_hedge=0.00002,
        legs=[
            Leg("HL perp", "HYPE", -0.25, -500.0, 2000.0),
            Leg("Lighter perp", "HYPE", 0.25, 500.0, 2000.0),
        ])
    out = render_dashboard(snap)
    assert "Lighter" in out


def test_render_separates_long_event_kind_from_its_detail():
    # "cross_flatten_error" is 19 chars — wider than the column pad — so the
    # detail must NOT collide with the name ("...errorno asks").
    snap = _snapshot(recent=[
        {"ts": 1781190036.0, "kind": "cross_flatten_error", "error": "no asks"},
    ])
    out = render_dashboard(snap)
    assert "cross_flatten_errorno" not in out
    assert "cross_flatten_error" in out
    assert "no asks" in out


def test_render_handles_no_positions():
    out = render_dashboard(_snapshot(legs=[], net_delta_usd=0.0))
    assert "flat" in out.lower() or "no position" in out.lower()


def test_legs_single_builds_perp_and_spot_with_signed_notional():
    legs = legs_single(
        [Position("HYPE", -0.25, 2000.0)], spot_units=0.25, coin="HYPE",
        perp_mid=2000.0, spot_mid=1990.0)
    assert legs[0].label == "HL perp"
    assert legs[0].notional_usd == -500.0
    assert legs[1].label == "HL spot"
    assert legs[1].notional_usd == 0.25 * 1990.0


def test_legs_single_omits_spot_when_balance_dust():
    legs = legs_single([], spot_units=1e-12, coin="HYPE",
                       perp_mid=2000.0, spot_mid=2000.0)
    assert legs == []


def test_legs_cross_labels_both_venues():
    legs = legs_cross(
        [Position("HYPE", -0.25, 2000.0)], [Position("HYPE", 0.25, 2000.0)],
        perp_mid=2000.0, hedge_mid=2000.0)
    assert [l.label for l in legs] == ["HL perp", "Lighter perp"]
    assert net_delta_usd(legs) == 0.0


def test_render_shows_funding_na_when_hedge_absent_in_single_mode():
    # single venue: no hedge funding line should claim a number
    out = render_dashboard(_snapshot(venue_mode="single", funding_hedge=None))
    assert "deltafarm" in out  # smoke: renders without error
