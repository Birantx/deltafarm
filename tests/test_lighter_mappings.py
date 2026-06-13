"""Offline tests for the pure Lighter SDK -> facade mappings (no lighter-sdk needed).
These lock the bug traps the live-API research flagged: already-decimal book strings,
the exchange=='lighter' funding filter, and sign*magnitude position szi."""
from types import SimpleNamespace

import pytest

from deltafarm.core.exchanges.lighter_mappings import (
    best_bid_ask, lighter_funding, position_dict,
)


def _ob(bids, asks):
    return SimpleNamespace(
        bids=[SimpleNamespace(price=p) for p in bids],
        asks=[SimpleNamespace(price=p) for p in asks])


def test_best_bid_ask_parses_decimal_strings_best_first():
    # prices are already-decimal STRINGS; bids[0]=highest, asks[0]=lowest
    bid, ask = best_bid_ask(_ob(["59.2527", "59.2400"], ["59.2653", "59.2700"]))
    assert (bid, ask) == (59.2527, 59.2653)


def test_best_bid_ask_none_on_empty_side():
    assert best_bid_ask(_ob([], ["59.2653"])) == (None, 59.2653)
    assert best_bid_ask(_ob(["59.2527"], [])) == (59.2527, None)


def _fr(market_id, exchange, rate):
    return SimpleNamespace(market_id=market_id, exchange=exchange, rate=rate)


def test_lighter_funding_picks_lighters_own_row_not_other_venues():
    rows = [_fr(24, "binance", 0.00006), _fr(24, "hyperliquid", 0.0001),
            _fr(24, "lighter", 0.000096), _fr(7, "lighter", 0.0002)]
    assert lighter_funding(rows, 24) == 0.000096   # NOT binance/HL, NOT market 7


def test_lighter_funding_raises_when_no_lighter_row():
    with pytest.raises(KeyError):
        lighter_funding([_fr(24, "binance", 0.00006)], 24)


def _pos(symbol, sign, position, entry):
    return SimpleNamespace(symbol=symbol, sign=sign, position=position,
                           avg_entry_price=entry)


def test_position_dict_applies_sign_to_unsigned_magnitude():
    # a SHORT (sign=-1) must yield NEGATIVE szi from an unsigned magnitude string
    assert position_dict(_pos("HYPE", -1, "50.00", "58.6379")) == {
        "coin": "HYPE", "szi": -50.0, "entry_px": 58.6379}
    assert position_dict(_pos("HYPE", 1, "213.86", "59.6039")) == {
        "coin": "HYPE", "szi": 213.86, "entry_px": 59.6039}


def test_position_dict_none_when_flat():
    assert position_dict(_pos("HYPE", 1, "0.0000", "0")) is None
