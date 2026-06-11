from __future__ import annotations

from ..exchanges.base import BookQuote


class SpreadTooWide(Exception):
    pass


def spread_bps(quote: BookQuote) -> float:
    """Bid/ask spread in basis points, measured off the book mid."""
    mid = (quote.bid + quote.ask) / 2.0
    if mid <= 0:
        return float("inf")
    return (quote.ask - quote.bid) / mid * 1e4


def marketable_limit_px(is_buy: bool, quote: BookQuote, slippage_bps: float) -> float:
    """Marketable IOC limit price that CROSSES the book.

    Buy -> lift the best ask plus a small buffer; sell -> hit the best bid
    minus a small buffer. The buffer absorbs sub-tick movement between the
    snapshot and the send so the IOC actually matches.
    """
    buf = slippage_bps / 1e4
    if is_buy:
        return quote.ask * (1 + buf)
    return quote.bid * (1 - buf)


def check_spread(quote: BookQuote, max_spread_bps: float) -> None:
    """Raise if the book is too wide to cross at an acceptable cost."""
    s = spread_bps(quote)
    if s > max_spread_bps:
        raise SpreadTooWide(
            f"book spread {s:.1f}bps exceeds cap {max_spread_bps:.1f}bps")
