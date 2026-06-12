from __future__ import annotations

from dataclasses import dataclass

# Event kinds that route an HL perp order (and therefore a builder fee).
_OPEN_KINDS = {"enter", "cross_enter"}
# A real close that routed the HL perp fee. "flatten"/"cross_flatten" are the
# manual CLI closes; "exit" is the monitor's AUTO-close on a funding flip
# (run_monitor / run_cross_monitor both emit it). Excluding "exit" undercounts
# exits and the close-side builder fee on any monitor-driven run.
_CLOSE_KINDS = {"flatten", "cross_flatten", "exit"}
_REFUSAL_KINDS = {"enter_refused", "cross_enter_refused"}
# *_error events mean we did NOT trade — never counted as an exit or a refusal.


@dataclass(frozen=True)
class AccountingSummary:
    enters: int
    exits: int
    refusals: int
    builder_fee_routed_est_usd: float
    realized_funding_usd: float | None
    last_event_ts: float | None


def summarize(events: list[dict], builder_fee_tenths_bp: int,
              default_size_usd: float,
              realized_funding_usd: float | None = None) -> AccountingSummary:
    """Reduce the local event log into headline accounting numbers.

    The builder-fee figure is a LOCAL ESTIMATE of routed notional × fee, labelled
    as such in the dashboard — the authoritative number is on-chain (HL referral
    state). Every open routes the HL perp fee once; every successful close routes
    it again at the last-known size. Closes don't log a size, so we reuse the most
    recent enter's `size_usd` (falling back to the configured default)."""
    fee_frac = builder_fee_tenths_bp / 1e5      # tenths-bp -> fraction
    enters = exits = refusals = 0
    routed_notional = 0.0
    last_size = default_size_usd
    last_ts: float | None = None

    for e in events:
        ts = e.get("ts")
        if ts is not None:
            last_ts = ts
        kind = e.get("kind")
        if kind in _OPEN_KINDS:
            enters += 1
            last_size = float(e.get("size_usd", last_size))
            routed_notional += last_size
        elif kind in _CLOSE_KINDS:
            exits += 1
            routed_notional += last_size
        elif kind in _REFUSAL_KINDS:
            refusals += 1

    return AccountingSummary(
        enters=enters, exits=exits, refusals=refusals,
        builder_fee_routed_est_usd=routed_notional * fee_frac,
        realized_funding_usd=realized_funding_usd,
        last_event_ts=last_ts)
