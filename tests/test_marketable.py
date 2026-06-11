import pytest
from deltafarm.core.exchanges.base import BookQuote
from deltafarm.core.execution.marketable import (
    marketable_limit_px, spread_bps, check_spread, SpreadTooWide,
)


def test_buy_lifts_ask_plus_buffer():
    q = BookQuote(bid=1999.0, ask=2001.0)
    px = marketable_limit_px(is_buy=True, quote=q, slippage_bps=5)
    assert px == pytest.approx(2001.0 * 1.0005)   # above the ask -> crosses


def test_sell_hits_bid_minus_buffer():
    q = BookQuote(bid=1999.0, ask=2001.0)
    px = marketable_limit_px(is_buy=False, quote=q, slippage_bps=5)
    assert px == pytest.approx(1999.0 * 0.9995)   # below the bid -> crosses


def test_spread_bps_computed_off_mid():
    q = BookQuote(bid=1999.0, ask=2001.0)
    assert spread_bps(q) == pytest.approx(10.0, abs=0.1)   # ~10 bps


def test_check_spread_rejects_wide_book():
    q = BookQuote(bid=1840.0, ask=2000.0)   # ~8% spread (the testnet case)
    with pytest.raises(SpreadTooWide):
        check_spread(q, max_spread_bps=50)


def test_check_spread_allows_tight_book():
    q = BookQuote(bid=1999.0, ask=2001.0)
    check_spread(q, max_spread_bps=50)       # no raise
