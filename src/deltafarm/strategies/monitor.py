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
    """One decision: exit if the short perp would START paying (funding turned
    NEGATIVE), alert on a delta breach, else hold. Exactly-zero funding is flat
    carry, not a loss — we hold (testnet funding is frequently 0.0, so a `<= 0`
    rule would falsely exit on the first poll). (Rebalance on ALERT is future.)"""
    if funding_hourly < 0:
        return Action.EXIT
    if abs(delta_usd) > delta_tolerance_usd:
        return Action.ALERT
    return Action.HOLD


def run_monitor(strategy, adapter, coin: str, delta_tolerance_usd: float,
                poll_interval_secs: float,
                on_event: Callable[[dict], None],
                sleep: Callable[[float], None] = time.sleep,
                max_iters: int | None = None,
                spot_coin: str | None = None) -> Action:
    """Poll funding + delta; act on the decision. Survives transient API errors
    (logs `monitor_error`, keeps looping — halt-and-alert without crashing).
    Returns the terminal Action (EXIT) or HOLD if `max_iters` is exhausted.

    `coin` keys the perp leg (funding/position/mid); `spot_coin` keys the spot
    balance — they differ for the Unit-bridged markets (perp ETH ↔ spot UETH).
    None ⇒ default to `coin` (HYPE path unchanged)."""
    spot_coin = spot_coin or coin
    i = 0
    while max_iters is None or i < max_iters:
        try:
            funding = adapter.funding(coin)
            perp = [p for p in adapter.perp_positions() if p.coin == coin]
            szi = perp[0].szi if perp else 0.0
            bal = adapter.spot_balance(spot_coin)
            mid = adapter.mid(coin)
            delta = net_delta_usd(szi, bal, mid)
            action = monitor_step(funding, delta, delta_tolerance_usd)
            on_event({"kind": "monitor", "funding": funding,
                      "delta_usd": delta, "action": action.value})
            if action is Action.EXIT:
                # Close path runs under its own guard: a failed close (network
                # blip, one-sided book, partial fill) must NOT crash the loop —
                # log it, surface exposure, and retry on the next poll.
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
                # partial close — STILL EXPOSED; loop to retry the close.
                on_event({"kind": "exit_warn", "unfilled": len(unfilled),
                          "msg": "close incomplete — STILL EXPOSED, retrying"})
        except (ConnectionError, TimeoutError) as e:
            on_event({"kind": "monitor_error", "error": str(e)})
        sleep(poll_interval_secs)
        i += 1
    return Action.HOLD
