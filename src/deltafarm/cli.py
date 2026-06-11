from __future__ import annotations


def _ceiling_str(builder_fee_tenths_bp: int) -> str:
    # tenths-bp -> fraction. 20 tenths-bp = 2 bp = 0.0002
    frac = builder_fee_tenths_bp / 1e5
    return f"{frac:.4f}"


def approve_builder(exchange, builder_address: str,
                    builder_fee_tenths_bp: int) -> dict:
    """Approve the builder fee ceiling. `exchange` MUST be built from the
    MAIN wallet key, never the agent key."""
    return exchange.approve_builder_fee(
        builder_address.lower(), _ceiling_str(builder_fee_tenths_bp))
