from __future__ import annotations

from ..exchanges.base import ExchangeAdapter, OrderResult
from ..execution.marketable import marketable_limit_px

KILL_SLIPPAGE_BPS = 50.0  # aggressive cross — a kill prioritizes getting flat


def flatten(adapter: ExchangeAdapter, spot_coin: str) -> list[OrderResult]:
    """Close all perp positions (reduce-only) and sell the spot hedge,
    crossing each book aggressively.

    Returns the OrderResult of every close order placed. A kill switch MUST NOT
    claim success blindly: callers MUST check `.filled` on each result — on a
    one-sided or illiquid book a marketable close can still fail to match,
    leaving the position open.

    Perp orders carry the builder code via the adapter invariant.
    """
    results: list[OrderResult] = []
    for pos in adapter.perp_positions():
        if pos.szi == 0:
            continue
        is_buy = pos.szi < 0  # short -> buy to close
        px = marketable_limit_px(is_buy, adapter.book(pos.coin), KILL_SLIPPAGE_BPS)
        results.append(adapter.place_perp_order(
            pos.coin, is_buy=is_buy, sz=abs(pos.szi),
            limit_px=px, reduce_only=True))
    bal = adapter.spot_balance(spot_coin)
    if bal > 0:
        spot_pair = f"{spot_coin}/USDC"
        px = marketable_limit_px(False, adapter.spot_book(spot_pair), KILL_SLIPPAGE_BPS)
        results.append(adapter.place_spot_order(
            spot_pair, is_buy=False, sz=bal, limit_px=px))
    return results
