from __future__ import annotations

# Hyperliquid order formatting rules:
#   - prices: <= 5 significant figures AND <= (MAX_DECIMALS - szDecimals)
#     decimal places, where MAX_DECIMALS = 6 for perps, 8 for spot.
#     Integer prices are always allowed.
#   - sizes: rounded to the asset's szDecimals.

PERP_MAX_DECIMALS = 6
SPOT_MAX_DECIMALS = 8


def round_price(px: float, sz_decimals: int, is_spot: bool = False) -> float:
    """Snap a price to HL's tick rules (5 sig figs + szDecimals-bounded places)."""
    if px <= 0:
        return 0.0
    max_dec = max(0, (SPOT_MAX_DECIMALS if is_spot else PERP_MAX_DECIMALS) - sz_decimals)
    sig = float(f"{px:.5g}")          # 5 significant figures
    return round(sig, max_dec)        # then clamp decimal places


def round_size(sz: float, sz_decimals: int) -> float:
    """Round an order size to the asset's szDecimals."""
    return round(sz, sz_decimals)
