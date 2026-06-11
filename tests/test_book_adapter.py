import pytest
from unittest.mock import MagicMock
from deltafarm.core.exchanges.base import BookQuote, BookUnavailable
from deltafarm.core.exchanges.hyperliquid import HyperliquidAdapter


def _adapter():
    info = MagicMock()
    exch = MagicMock()
    return HyperliquidAdapter(info=info, exchange=exch, account_address="0xacct",
                              builder_address="0xbuilder", builder_fee_tenths_bp=20), info


def _snap(bid, ask):
    return {"levels": [[{"px": str(bid), "sz": "1.0", "n": 1}],
                       [{"px": str(ask), "sz": "1.0", "n": 1}]]}


def test_perp_book_returns_best_bid_ask():
    a, info = _adapter()
    info.l2_snapshot.return_value = _snap(1999.0, 2001.0)
    q = a.book("HYPE")
    assert isinstance(q, BookQuote)
    assert q.bid == 1999.0 and q.ask == 2001.0
    info.l2_snapshot.assert_called_once_with("HYPE")


def test_spot_book_uses_canonical_name():
    a, info = _adapter()
    info.name_to_coin = {"HYPE/USDC": "@1035"}
    info.l2_snapshot.return_value = _snap(20.0, 20.1)
    q = a.spot_book("HYPE/USDC")
    assert q.bid == 20.0 and q.ask == 20.1
    info.l2_snapshot.assert_called_once_with("@1035")


def test_book_raises_on_empty_side():
    a, info = _adapter()
    info.l2_snapshot.return_value = {"levels": [[], []]}   # halted/drained book
    with pytest.raises(BookUnavailable):
        a.book("HYPE")
