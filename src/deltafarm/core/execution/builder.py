from __future__ import annotations

PERP_FEE_CAP_TENTHS_BP = 100  # 0.10%


class BuilderError(Exception):
    pass


def build_builder_param(builder_address: str, fee_tenths_bp: int) -> dict:
    """Return the Hyperliquid builder param {"b": addr, "f": tenths-of-bp}.

    f is in tenths of a basis point: 10 == 1 bp == 0.01%.
    This is the single source of truth for builder-code attachment.
    """
    fee = int(fee_tenths_bp)
    if fee < 1:
        raise BuilderError(f"builder fee must be >= 1 tenth-bp, got {fee}")
    if fee > PERP_FEE_CAP_TENTHS_BP:
        raise BuilderError(
            f"builder fee {fee} exceeds perp cap {PERP_FEE_CAP_TENTHS_BP}")
    return {"b": builder_address.lower(), "f": fee}
