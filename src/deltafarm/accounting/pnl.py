from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PnL:
    funding_usd: float
    fees_usd: float
    builder_fee_usd: float
    net_usd: float


def builder_fee_usd(notional_usd: float, builder_fee_tenths_bp: int,
                    sides: int = 2) -> float:
    """Builder fee routed on the perp leg. tenths-bp -> fraction is /1e5
    (20 tenths-bp = 2 bp = 0.0002). `sides` = 2 for an enter+exit round trip."""
    return notional_usd * (builder_fee_tenths_bp / 1e5) * sides


def compute_pnl(funding_usd: float, taker_fees_usd: float,
                builder_fee_usd: float) -> PnL:
    """v0 PnL: funding minus taker fees minus routed builder fee (no rebates)."""
    net = funding_usd - taker_fees_usd - builder_fee_usd
    return PnL(funding_usd, taker_fees_usd, builder_fee_usd, net)
