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


def test_new_fields_have_defaults():
    cfg = Config.from_env(BASE)
    assert cfg.max_spread_bps == 50.0
    assert cfg.slippage_bps == 5.0
    assert cfg.poll_interval_secs == 60.0


def test_new_fields_override_from_env():
    cfg = Config.from_env({**BASE, "MAX_SPREAD_BPS": "30",
                           "SLIPPAGE_BPS": "8", "POLL_INTERVAL_SECS": "15"})
    assert cfg.max_spread_bps == 30.0
    assert cfg.slippage_bps == 8.0
    assert cfg.poll_interval_secs == 15.0


def test_hl_perp_leverage_defaults_to_one():
    # safest default: 1x = widest liquidation distance for a given margin.
    assert Config.from_env(BASE).hl_perp_leverage == 1


def test_hl_perp_leverage_parsed_when_set():
    assert Config.from_env({**BASE, "HL_PERP_LEVERAGE": "2"}).hl_perp_leverage == 2


def test_hl_perp_leverage_out_of_range_raises():
    for bad in ("0", "11", "-1"):
        with pytest.raises(ConfigError, match="HL_PERP_LEVERAGE"):
            Config.from_env({**BASE, "HL_PERP_LEVERAGE": bad})


def test_spot_coin_defaults_to_pair_coin():
    # Unset SPOT_COIN ⇒ spot leg uses the perp coin (the HYPE path, unchanged).
    cfg = Config.from_env(BASE)
    assert cfg.spot_coin == cfg.pair_coin == "ETH"


def test_spot_coin_overrides_when_set():
    # ETH perp ↔ UETH (Unit-bridged) spot: perp coin and spot token differ.
    cfg = Config.from_env({**BASE, "SPOT_COIN": "UETH"})
    assert cfg.spot_coin == "UETH"
    assert cfg.pair_coin == "ETH"   # perp coin untouched


def test_spot_coin_preserves_case():
    # The token name is passed through verbatim (not lowercased like addresses).
    cfg = Config.from_env({**BASE, "SPOT_COIN": "UBTC"})
    assert cfg.spot_coin == "UBTC"


def test_lighter_api_key_index_defaults_to_zero():
    # Default slot 0; the actual slot is account-specific and must be set per env.
    assert Config.from_env(BASE).lighter_api_key_index == 0


def test_lighter_api_key_index_parsed_when_set():
    # Live-caught: this account's signing key is registered at slot 4, not 0.
    assert Config.from_env({**BASE, "LIGHTER_API_KEY_INDEX": "4"}).lighter_api_key_index == 4
