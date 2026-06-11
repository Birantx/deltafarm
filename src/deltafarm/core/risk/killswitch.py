from __future__ import annotations

from ..exchanges.base import ExchangeAdapter

SLIPPAGE = 0.01  # 1% marketable limit buffer for IOC close


def flatten(adapter: ExchangeAdapter, spot_coin: str) -> None:
    """Close all perp positions (reduce-only) and sell the spot hedge.

    Marketable IOC limit prices; perp orders still carry the builder code
    via the adapter invariant.
    """
    mid = adapter.mid(spot_coin)
    for pos in adapter.perp_positions():
        if pos.szi == 0:
            continue
        is_buy = pos.szi < 0  # short -> buy to close
        px = mid * (1 + SLIPPAGE) if is_buy else mid * (1 - SLIPPAGE)
        adapter.place_perp_order(pos.coin, is_buy=is_buy, sz=abs(pos.szi),
                                 limit_px=px, reduce_only=True)
    bal = adapter.spot_balance(spot_coin)
    if bal > 0:
        spot_pair = f"{spot_coin}/USDC"
        spot_mid = adapter.spot_mid(spot_pair)
        adapter.place_spot_order(spot_pair, is_buy=False, sz=bal,
                                 limit_px=spot_mid * (1 - SLIPPAGE))
