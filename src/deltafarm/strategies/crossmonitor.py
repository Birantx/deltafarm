from __future__ import annotations

import time
from typing import Callable

from .monitor import Action   # reuse the HOLD/EXIT/ALERT vocabulary


def cross_net_delta_usd(hl_szi: float, hedge_szi: float, mid: float) -> float:
    """Signed net delta in USD across both venues. For matched opposite legs
    (e.g. short HL + long hedge) this is ~0."""
    return (hl_szi + hedge_szi) * mid


def cross_monitor_step(funding_spread: float, delta_usd: float,
                       delta_tolerance_usd: float) -> Action:
    """One decision. The cross-venue edge is the funding SPREAD (short receives,
    long pays). Exit when the spread turns NEGATIVE — you'd start paying net
    funding. Exactly-zero spread is flat carry, not a loss, so we hold (mirrors
    the single-venue `< 0` rule; testnet fundings are frequently 0.0). Alert on
    a delta breach, else hold. (Rebalance on ALERT is a later refinement.)"""
    if funding_spread < 0:
        return Action.EXIT
    if abs(delta_usd) > delta_tolerance_usd:
        return Action.ALERT
    return Action.HOLD


def _szi(positions, coin: str) -> float:
    for p in positions:
        if p.coin == coin:
            return p.szi
    return 0.0


def run_cross_monitor(strategy, hl, hedge, coin: str,
                      delta_tolerance_usd: float, poll_interval_secs: float,
                      on_event: Callable[[dict], None],
                      sleep: Callable[[float], None] = time.sleep,
                      max_iters: int | None = None) -> Action:
    """Poll the funding SPREAD + cross-venue net delta; act on the decision.
    Survives transient API errors (logs `monitor_error`, keeps looping).
    Returns the terminal Action (EXIT) or HOLD if `max_iters` is exhausted."""
    i = 0
    while max_iters is None or i < max_iters:
        try:
            f_hl = hl.funding(coin)
            f_hedge = hedge.funding(coin)
            hl_szi = _szi(hl.perp_positions(), coin)
            hedge_szi = _szi(hedge.perp_positions(), coin)
            # The edge is the SHORT leg's funding minus the LONG leg's. Derive
            # the short side from the actual position so the signed spread goes
            # negative exactly when the venue we're short on stops funding higher
            # (the edge inverted). Flat (no short leg) ⇒ spread 0 ⇒ hold.
            if hl_szi < 0:
                spread = f_hl - f_hedge
            elif hedge_szi < 0:
                spread = f_hedge - f_hl
            else:
                spread = 0.0
            mid = hl.mid(coin)
            delta = cross_net_delta_usd(hl_szi, hedge_szi, mid)
            action = cross_monitor_step(spread, delta, delta_tolerance_usd)
            on_event({"kind": "cross_monitor", "spread": spread,
                      "delta_usd": delta, "action": action.value})
            if action is Action.EXIT:
                try:
                    results = strategy.exit()
                except Exception as e:   # noqa: BLE001 - keep the daemon alive
                    on_event({"kind": "exit_error", "error": str(e)})
                    sleep(poll_interval_secs)
                    i += 1
                    continue
                unfilled = [r for r in results if not r.filled]
                on_event({"kind": "exit", "orders": len(results),
                          "unfilled": len(unfilled)})
                if not unfilled:
                    return Action.EXIT
                on_event({"kind": "exit_warn", "unfilled": len(unfilled),
                          "msg": "cross close incomplete — STILL EXPOSED, retrying"})
        except (ConnectionError, TimeoutError) as e:
            on_event({"kind": "monitor_error", "error": str(e)})
        sleep(poll_interval_secs)
        i += 1
    return Action.HOLD
