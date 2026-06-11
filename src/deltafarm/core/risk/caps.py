from __future__ import annotations


class CapExceeded(Exception):
    pass


def check_order(notional_usd: float, current_total_usd: float,
                max_order_usd: float, max_notional_usd: float) -> None:
    if notional_usd > max_order_usd:
        raise CapExceeded(
            f"per-order cap: {notional_usd:.2f} > {max_order_usd:.2f}")
    if current_total_usd + notional_usd > max_notional_usd:
        raise CapExceeded(
            f"total notional cap: {current_total_usd + notional_usd:.2f} "
            f"> {max_notional_usd:.2f}")
