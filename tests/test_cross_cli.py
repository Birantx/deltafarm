"""Config parses with/without hedge fields; the cross-strategy factory builds
the right strategy from adapters + cfg (no SDK, no network)."""
import pytest

from deltafarm.config import Config
from deltafarm.cli import _cross_strategy, build_lighter_client, _hedge_adapter
from deltafarm.strategies.crossvenue import CrossVenueStrategy
from tests.fakes import FakeAdapter, FakeHedgeAdapter


def _base_env(**extra):
    env = dict(
        HL_AGENT_KEY="0xkey", HL_ACCOUNT_ADDRESS="0xAcc",
        BUILDER_ADDRESS="0xBuild", BUILDER_FEE_TENTHS_BP="20",
        MAX_NOTIONAL_USD="120", MAX_ORDER_USD="120", PAIR_COIN="ETH",
        SIZE_USD="60", EXPECTED_HOLD_HOURS="200", TAKER_FEE_BPS="2.5",
        NETWORK="testnet")
    env.update(extra)
    return env


def test_config_parses_without_hedge_fields_single_venue_unchanged():
    cfg = Config.from_env(_base_env())
    assert cfg.hedge_venue is None
    assert cfg.size_jitter_frac == 0.0
    assert cfg.hedge_taker_bps == 2.0  # default


def test_config_parses_hedge_fields_when_present():
    cfg = Config.from_env(_base_env(
        HEDGE_VENUE="lighter", HEDGE_TAKER_BPS="1.5", SIZE_JITTER_FRAC="0.1",
        LIGHTER_URL="https://mainnet.zklighter.elliot.ai",
        LIGHTER_ACCOUNT_INDEX="7", LIGHTER_MARKET_INDEX="1",
        LIGHTER_SIZE_DECIMALS="4", LIGHTER_PRICE_DECIMALS="2"))
    assert cfg.hedge_venue == "lighter"
    assert cfg.hedge_taker_bps == 1.5
    assert cfg.size_jitter_frac == 0.1
    assert cfg.lighter_account_index == 7
    assert cfg.lighter_market_index == 1
    assert cfg.lighter_size_decimals == 4


def test_cross_strategy_factory_wires_params_from_cfg():
    cfg = Config.from_env(_base_env(HEDGE_VENUE="lighter", HEDGE_TAKER_BPS="1.5",
                                    SIZE_JITTER_FRAC="0.1"))
    s = _cross_strategy(FakeAdapter(), FakeHedgeAdapter(), cfg)
    assert isinstance(s, CrossVenueStrategy)
    assert s.coin == "ETH"
    assert s.hedge_taker_bps == 1.5
    assert s.size_jitter_frac == 0.1
    assert s.builder_fee_tenths_bp == 20


def test_build_lighter_client_requires_lighter_connection_config():
    # The cross-venue walk is now wired: build_lighter_client constructs the live
    # client when fully configured. With HEDGE_VENUE set but the LIGHTER_* connection
    # unset, it must fail fast with a clear message, not a half-configured client.
    cfg = Config.from_env(_base_env(HEDGE_VENUE="lighter"))
    with pytest.raises(SystemExit) as e:
        build_lighter_client(cfg)
    assert "not configured" in str(e.value).lower()


def test_hedge_adapter_rejects_unknown_venue():
    cfg = Config.from_env(_base_env(HEDGE_VENUE="pacifica"))
    with pytest.raises(SystemExit) as e:
        _hedge_adapter(cfg)
    assert "only 'lighter'" in str(e.value)


def test_out_of_range_size_jitter_frac_rejected():
    from deltafarm.config import ConfigError
    for bad in ("1.0", "1.5", "-0.1"):
        with pytest.raises(ConfigError):
            Config.from_env(_base_env(SIZE_JITTER_FRAC=bad))


def test_flatten_cross_reports_still_exposed_on_one_sided_book(capsys, monkeypatch):
    """The carried-CRITICAL guard: a one-sided hedge book during a forced close
    must print STILL EXPOSED, never crash with a traceback."""
    from types import SimpleNamespace
    from deltafarm import cli
    from deltafarm.core.exchanges.base import Position, BookUnavailable

    hl = FakeAdapter(funding_hourly=0.0002)
    hl._positions = [Position("ETH", -0.5, 2000.0)]   # HL short open

    class OneSidedHedge(FakeHedgeAdapter):
        def book(self, coin):
            raise BookUnavailable("no asks")

    hedge = OneSidedHedge(funding_hourly=0.00001)
    hedge._positions = [Position("ETH", 0.5, 2000.0)]  # hedge long open

    monkeypatch.setattr(cli, "_adapter", lambda cfg, paper=False: hl)
    monkeypatch.setattr(cli, "_hedge_adapter", lambda cfg, paper=False: hedge)

    cfg = Config.from_env(_base_env(HEDGE_VENUE="lighter"))
    args = SimpleNamespace(cmd="flatten", paper=False, force=False, iters=None)
    cli._run_cross(cfg, args)   # must NOT raise

    out = capsys.readouterr().out
    assert "STILL EXPOSED" in out and "CANNOT FLATTEN" in out
