import pytest
from deltafarm.config import Config, ConfigError

BASE = {
    "HL_AGENT_KEY": "0xagent",
    "HL_ACCOUNT_ADDRESS": "0xACCOUNT",
    "BUILDER_ADDRESS": "0xBUILDER",
    "BUILDER_FEE_TENTHS_BP": "20",
    "MAX_NOTIONAL_USD": "120",
    "MAX_ORDER_USD": "120",
    "PAIR_COIN": "ETH",
    "SIZE_USD": "60",
    "EXPECTED_HOLD_HOURS": "24",
    "TAKER_FEE_BPS": "2.5",
    "NETWORK": "testnet",
}


def test_loads_and_lowercases_addresses():
    cfg = Config.from_env(BASE)
    assert cfg.builder_address == "0xbuilder"
    assert cfg.account_address == "0xaccount"
    assert cfg.builder_fee_tenths_bp == 20
    assert cfg.size_usd == 60.0


def test_missing_agent_key_raises():
    bad = {k: v for k, v in BASE.items() if k != "HL_AGENT_KEY"}
    with pytest.raises(ConfigError, match="HL_AGENT_KEY"):
        Config.from_env(bad)


def test_builder_fee_over_cap_raises():
    bad = {**BASE, "BUILDER_FEE_TENTHS_BP": "101"}
    with pytest.raises(ConfigError, match="builder fee"):
        Config.from_env(bad)


def test_unknown_network_raises():
    bad = {**BASE, "NETWORK": "devnet"}
    with pytest.raises(ConfigError, match="NETWORK"):
        Config.from_env(bad)
