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
