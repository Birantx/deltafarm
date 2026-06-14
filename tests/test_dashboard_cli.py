"""Integration coverage for the CLI dashboard wiring (_build_snapshot): the
adapter reads, spot-pair string, funding history, and event-log summary that the
pure renderer/summary unit tests can't reach."""
from argparse import Namespace

import deltafarm.cli as cli
from deltafarm.core.exchanges.base import Position
from deltafarm.accounting.log import append_event
from tests.fakes import FakeAdapter


def _cfg():
    return cli.Config.from_env({
        "HL_AGENT_KEY": "0x" + "1" * 64,
        "HL_ACCOUNT_ADDRESS": "0xabc",
        "BUILDER_ADDRESS": "0xdef",
        "BUILDER_FEE_TENTHS_BP": "20",
        "MAX_NOTIONAL_USD": "1000",
        "MAX_ORDER_USD": "500",
        "PAIR_COIN": "HYPE",
        "SIZE_USD": "60",
        "EXPECTED_HOLD_HOURS": "150",
        "TAKER_FEE_BPS": "4.5",
        "NETWORK": "testnet",
    })


def test_build_snapshot_single_venue(tmp_path, monkeypatch):
    log = tmp_path / "events.jsonl"
    append_event(log, {"kind": "enter", "coin": "HYPE", "size_usd": 60.0})
    monkeypatch.setattr(cli, "LOG_PATH", str(log))

    fake = FakeAdapter(mid_px=40.0, spot_mid_px=40.0, funding_hourly=0.00005)
    fake._positions = [Position("HYPE", -1.5, 40.0)]   # short 1.5 perp
    fake._spot["HYPE"] = 1.5                            # long 1.5 spot
    monkeypatch.setattr(cli, "_adapter", lambda cfg, paper=False: fake)

    args = Namespace(paper=True, cross=False)
    snap = cli._build_snapshot(_cfg(), args)

    assert snap.venue_mode == "single"
    assert snap.mode == "paper"
    assert snap.coin == "HYPE"
    assert {l.label for l in snap.legs} == {"HL perp", "HL spot"}
    assert snap.net_delta_usd == 0.0          # -1.5*40 + 1.5*40
    assert snap.summary.enters == 1
    # paper mode reports no realized funding
    assert snap.summary.realized_funding_usd is None
    # renders without error
    from deltafarm.accounting.dashboard import render_dashboard
    assert "HYPE" in render_dashboard(snap)


def test_build_snapshot_keys_spot_leg_on_spot_coin(tmp_path, monkeypatch):
    # ETH perp / UETH spot: the dashboard must read the UETH balance for the spot
    # leg. With the bug (spot_balance("ETH")=0) net delta would show ≈ -$30 (a
    # phantom STILL EXPOSED); keyed on UETH it nets to ~0.
    monkeypatch.setattr(cli, "LOG_PATH", str(tmp_path / "events.jsonl"))
    cfg = cli.Config.from_env({
        "HL_AGENT_KEY": "0x" + "1" * 64, "HL_ACCOUNT_ADDRESS": "0xabc",
        "BUILDER_ADDRESS": "0xdef", "BUILDER_FEE_TENTHS_BP": "20",
        "MAX_NOTIONAL_USD": "1000", "MAX_ORDER_USD": "500",
        "PAIR_COIN": "ETH", "SPOT_COIN": "UETH", "SIZE_USD": "30",
        "EXPECTED_HOLD_HOURS": "150", "TAKER_FEE_BPS": "4.5", "NETWORK": "testnet",
    })
    fake = FakeAdapter(mid_px=1674.0, spot_mid_px=1673.0, funding_hourly=0.00005)
    fake._positions = [Position("ETH", -0.0179, 1674.0)]
    fake._spot["UETH"] = 0.0179        # balance under the bridged token, ETH=0
    monkeypatch.setattr(cli, "_adapter", lambda cfg, paper=False: fake)

    snap = cli._build_snapshot(cfg, Namespace(paper=True, cross=False))
    assert snap.coin == "ETH"          # perp coin is still the display label
    assert abs(snap.net_delta_usd) < 1.0   # spot read by UETH ⇒ ~flat, not -$30


def test_dashboard_reports_unresolved_spot_pair_cleanly(monkeypatch, capsys):
    # A SPOT_COIN fat-finger surfaces BookUnavailable; the read-only dashboard
    # must print the reason, not a traceback (§3f honesty, read-only path).
    from deltafarm.core.exchanges.base import BookUnavailable

    def boom(cfg, args):
        raise BookUnavailable("spot pair 'ETH/USDC' not found on Hyperliquid")
    monkeypatch.setattr(cli, "_build_snapshot", boom)

    cli._dashboard(_cfg(), Namespace(paper=True, cross=False, watch=False))
    assert "CANNOT RENDER DASHBOARD" in capsys.readouterr().out


def test_build_snapshot_live_pulls_realized_funding(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "LOG_PATH", str(tmp_path / "events.jsonl"))

    class FundingFake(FakeAdapter):
        def funding_history(self, start_ms):
            return [{"delta": {"type": "funding", "coin": "HYPE", "usdc": "0.42"}}]

    fake = FundingFake(mid_px=40.0)
    monkeypatch.setattr(cli, "_adapter", lambda cfg, paper=False: fake)

    args = Namespace(paper=False, cross=False)   # live ⇒ realized funding read
    snap = cli._build_snapshot(_cfg(), args)
    assert snap.mode == "live"
    assert snap.summary.realized_funding_usd == 0.42
