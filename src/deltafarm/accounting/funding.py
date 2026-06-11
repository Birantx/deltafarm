from __future__ import annotations


def realized_funding_usd(events: list[dict], coin: str | None = None) -> float:
    """Sum signed USDC funding deltas from Info.user_funding(...) records.

    HL reports `usdc` signed from the user's perspective (positive = credited,
    i.e. received by a short when funding is positive). When `coin` is given,
    only that coin's funding is summed.
    """
    total = 0.0
    for e in events:
        d = e.get("delta", {})
        if d.get("type") != "funding":
            continue
        if coin is not None and d.get("coin") != coin:
            continue
        total += float(d.get("usdc", 0.0))
    return total
