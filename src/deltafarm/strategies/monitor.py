from __future__ import annotations

import time
from enum import Enum
from typing import Callable


class Action(Enum):
    HOLD = "hold"
    EXIT = "exit"
    ALERT = "alert"


def net_delta_usd(perp_szi: float, spot_bal: float, mid: float) -> float:
    """Signed net delta in USD. For long spot (+) + short perp (-) this is ~0."""
    return (perp_szi + spot_bal) * mid


def monitor_step(funding_hourly: float, delta_usd: float,
                 delta_tolerance_usd: float) -> Action:
    """One decision: exit if the funding edge is gone, alert on a delta breach,
    else hold. (Cross-venue rebalance on ALERT is Wk3.)"""
    if funding_hourly <= 0:
        return Action.EXIT
    if abs(delta_usd) > delta_tolerance_usd:
        return Action.ALERT
    return Action.HOLD


def run_monitor(strategy, adapter, coin: str, delta_tolerance_usd: float,
                poll_interval_secs: float,
                on_event: Callable[[dict], None],
                sleep: Callable[[float], None] = time.sleep,
                max_iters: int | None = None) -> Action:
    """Poll funding + delta; act on the decision. Survives transient API errors
    (logs `monitor_error`, keeps looping — halt-and-alert without crashing).
    Returns the terminal Action (EXIT) or HOLD if `max_iters` is exhausted."""
    i = 0
    while max_iters is None or i < max_iters:
        try:
            funding = adapter.funding(coin)
            perp = [p for p in adapter.perp_positions() if p.coin == coin]
            szi = perp[0].szi if perp else 0.0
            bal = adapter.spot_balance(coin)
            mid = adapter.mid(coin)
            delta = net_delta_usd(szi, bal, mid)
            action = monitor_step(funding, delta, delta_tolerance_usd)
            on_event({"kind": "monitor", "funding": funding,
                      "delta_usd": delta, "action": action.value})
            if action is Action.EXIT:
                results = strategy.exit()
                unfilled = [r for r in results if not r.filled]
                on_event({"kind": "exit", "orders": len(results),
                          "unfilled": len(unfilled)})
                return Action.EXIT
        except (ConnectionError, TimeoutError) as e:
            on_event({"kind": "monitor_error", "error": str(e)})
        sleep(poll_interval_secs)
        i += 1
    return Action.HOLD
