from __future__ import annotations

# Strategy = long spot + short perp. Short perp EARNS funding when funding>0.
# Costs paid twice (enter + exit) on both perp and spot legs.


def round_trip_cost_usd(notional: float, taker_fee_bps: float,
                        builder_fee_tenths_bp: int) -> float:
    builder_bps = builder_fee_tenths_bp / 10.0          # tenths-bp -> bps
    perp_rt_bps = 2 * (taker_fee_bps + builder_bps)     # enter + exit, perp
    spot_rt_bps = 2 * taker_fee_bps                     # enter + exit, spot
    return notional * (perp_rt_bps + spot_rt_bps) / 1e4


def expected_funding_usd(funding_hourly: float, hold_hours: float,
                         notional: float) -> float:
    # short perp receives funding when funding_hourly > 0
    return funding_hourly * hold_hours * notional


def funding_edge_ok(funding_hourly: float, hold_hours: float, notional: float,
                    taker_fee_bps: float, builder_fee_tenths_bp: int) -> bool:
    if funding_hourly <= 0:
        return False
    revenue = expected_funding_usd(funding_hourly, hold_hours, notional)
    cost = round_trip_cost_usd(notional, taker_fee_bps, builder_fee_tenths_bp)
    return revenue > cost


# --- Cross-venue (Wk3): short the higher-funding venue, long the other. -------
# You RECEIVE funding on the short leg and PAY it on the long leg; net edge is
# the funding SPREAD. The builder code sits on the HL leg only, so its fee is
# counted once regardless of which venue is the short side.


def net_cross_funding_usd(funding_short: float, funding_long: float,
                          hold_hours: float, notional: float) -> float:
    """Funding the pair nets over the hold: (short receives) − (long pays)."""
    return (funding_short - funding_long) * hold_hours * notional


def cross_round_trip_cost_usd(notional: float, hl_taker_bps: float,
                              hedge_taker_bps: float,
                              builder_fee_tenths_bp: int) -> float:
    """Round-trip taker cost across BOTH venues (enter + exit each), plus the
    builder fee on the HL leg only (the hedge leg carries no builder code)."""
    builder_bps = builder_fee_tenths_bp / 10.0
    hl_rt_bps = 2 * (hl_taker_bps + builder_bps)   # HL leg: taker + builder
    hedge_rt_bps = 2 * hedge_taker_bps             # hedge leg: taker only
    return notional * (hl_rt_bps + hedge_rt_bps) / 1e4


def cross_funding_edge_ok(funding_short: float, funding_long: float,
                          hold_hours: float, notional: float,
                          hl_taker_bps: float, hedge_taker_bps: float,
                          builder_fee_tenths_bp: int) -> bool:
    """Enter the cross-venue pair only if the funding spread over the hold
    clears the two-venue round-trip cost. Non-positive spread ⇒ no edge."""
    spread = funding_short - funding_long
    if spread <= 0:
        return False
    revenue = net_cross_funding_usd(funding_short, funding_long,
                                    hold_hours, notional)
    cost = cross_round_trip_cost_usd(notional, hl_taker_bps, hedge_taker_bps,
                                     builder_fee_tenths_bp)
    return revenue > cost
