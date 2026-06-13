"""Regression tests for the Lighter fill-confirmation path (the live-caught racy
seam): _fill_status must POLL an eventually-consistent endpoint until terminal, and
submit_order's position reconciliation must never turn a lagging endpoint into a
false 'no fill'. These import the real lighter_client (which imports the SDK), so the
module is skipped where the SDK isn't installed — preserving the offline suite."""
import asyncio
import pytest

pytest.importorskip("lighter")  # SDK-backed module; skip offline

import lighter  # noqa: E402
from deltafarm.core.exchanges.lighter_client import LighterLiveClient  # noqa: E402


def _client():
    return LighterLiveClient(
        host="https://x", market_index=24, account_index=729457, api_key=None,
        size_decimals=2, price_decimals=4, coin="HYPE", api_key_index=4)


class _Row:
    def __init__(self, coid, fb, fq, oidx):
        self.client_order_index = coid
        self.filled_base_amount = str(fb)
        self.filled_quote_amount = str(fq)
        self.order_index = oidx


class _Resp:
    def __init__(self, rows):
        self.orders = rows


class _FakeSigner:
    def __init__(self):
        self.api_client = object()

    def create_auth_token_with_expiry(self, api_key_index=0):
        return ("auth-token", None)


def _patch_order_api(monkeypatch, sequence):
    """Each account_inactive_orders() call pops the next batch of rows; empty after."""
    seq = [list(b) for b in sequence]

    class _FakeOA:
        def __init__(self, api_client):
            pass

        async def account_inactive_orders(self, **kw):
            return _Resp(seq.pop(0) if seq else [])

    monkeypatch.setattr(lighter, "OrderApi", _FakeOA)


def test_fill_status_polls_until_eventually_consistent(monkeypatch):
    # endpoint lags: empty, empty, THEN the filled row appears -> terminal=True
    row = _Row(coid=123, fb=0.50, fq=29.9387, oidx=98765)
    _patch_order_api(monkeypatch, [[], [], [row]])
    c = _client()
    avg, filled_sz, oid, terminal = asyncio.run(
        c._fill_status(_FakeSigner(), 123, budget_s=5.0, cadence_s=0.0))
    assert terminal is True
    assert filled_sz == 0.50
    assert oid == 98765
    assert abs(avg - 59.8774) < 1e-6           # filled_quote / filled_base


def test_fill_status_reads_partial_fill_on_canceled_row(monkeypatch):
    # a partial-fill IOC cancels the remainder but carries a REAL fill on its row
    row = _Row(coid=7, fb=0.30, fq=18.0, oidx=11)
    _patch_order_api(monkeypatch, [[row]])
    c = _client()
    avg, filled_sz, oid, terminal = asyncio.run(
        c._fill_status(_FakeSigner(), 7, budget_s=2.0, cadence_s=0.0))
    assert terminal is True and filled_sz == 0.30 and avg == 60.0


def test_fill_status_budget_expiry_is_not_terminal(monkeypatch):
    # row never appears within budget -> terminal=False (caller must use position truth)
    _patch_order_api(monkeypatch, [[], [], []])
    c = _client()
    avg, filled_sz, oid, terminal = asyncio.run(
        c._fill_status(_FakeSigner(), 999, budget_s=0.0, cadence_s=0.0))
    assert terminal is False and filled_sz == 0.0 and avg is None


def test_reconcile_no_position_move_is_no_fill():
    c = _client()
    r = c._reconcile_fill(coid=1, is_buy=True, sz=0.5,
                          pre_szi=0.0, post_szi=0.0, post_entry=None)
    assert r["filled"] is False and r.get("exposure_unknown") is not True
    assert r["fill_status"] == "no-fill-by-position"


def test_reconcile_position_moved_is_filled_with_entry_avg():
    c = _client()
    r = c._reconcile_fill(coid=1, is_buy=True, sz=0.5,
                          pre_szi=0.0, post_szi=0.5, post_entry=60.12)
    assert r["filled"] is True and r["sz"] == 0.5 and r["avg_px"] == 60.12
    assert r["fill_status"] == "fill-by-position"


def test_reconcile_ambiguous_delta_is_exposure_unknown():
    c = _client()
    r = c._reconcile_fill(coid=1, is_buy=True, sz=0.5,
                          pre_szi=0.0, post_szi=0.25, post_entry=60.0)
    assert r["filled"] is False and r["exposure_unknown"] is True
    assert r["fill_status"] == "unknown"
