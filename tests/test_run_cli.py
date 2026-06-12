"""End-to-end coverage of the single-venue `run` command wired through main():
the enter path must (1) set isolated perp leverage, (2) actually append an
`enter` event the accounting log/summary can count, and (3) verify the live
leverage matches config. The pure unit tests can't reach this CLI seam."""
import deltafarm.cli as cli
from deltafarm.accounting.log import read_events
from deltafarm.accounting.summary import summarize
from tests.fakes import FakeAdapter

_ENV = {
    "HL_AGENT_KEY": "0x" + "1" * 64,
    "HL_ACCOUNT_ADDRESS": "0xabc",
    "BUILDER_ADDRESS": "0xdef",
    "BUILDER_FEE_TENTHS_BP": "20",
    "MAX_NOTIONAL_USD": "120",
    "MAX_ORDER_USD": "120",
    "PAIR_COIN": "HYPE",
    "SIZE_USD": "60",
    "EXPECTED_HOLD_HOURS": "150",
    "TAKER_FEE_BPS": "2.5",
    "NETWORK": "testnet",
    "HL_PERP_LEVERAGE": "2",
}


def _run_main(tmp_path, monkeypatch, fake, argv):
    log = tmp_path / "events.jsonl"
    monkeypatch.setattr(cli, "LOG_PATH", str(log))
    monkeypatch.setattr(cli, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setattr(cli, "_adapter", lambda cfg, paper=False: fake)
    for k, v in _ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(cli.sys, "argv", argv)
    cli.main()
    return log


def test_run_enter_event_reaches_accounting_log(tmp_path, monkeypatch):
    fake = FakeAdapter(mid_px=40.0, spot_mid_px=40.0, funding_hourly=0.00005)
    log = _run_main(tmp_path, monkeypatch, fake,
                    ["deltafarm", "run", "--force"])

    events = read_events(log)
    kinds = [e.get("kind") for e in events]
    assert "enter" in kinds                       # the event was actually logged
    # and the summary the dashboard renders counts it (the "enters 0" regression)
    s = summarize(events, builder_fee_tenths_bp=20, default_size_usd=60.0)
    assert s.enters == 1


def test_run_sets_isolated_leverage_and_verifies_it(tmp_path, monkeypatch, capsys):
    fake = FakeAdapter(mid_px=40.0, spot_mid_px=40.0, funding_hourly=0.00005)
    _run_main(tmp_path, monkeypatch, fake, ["deltafarm", "run", "--force"])

    # leverage was set to config (2x) in ISOLATED margin before any order
    assert fake.leverage_calls == [dict(coin="HYPE", leverage=2, is_cross=False)]
    # and the post-enter verify confirmed the live setting matches config
    assert "verified: HYPE perp leverage = 2x isolated" in capsys.readouterr().out
