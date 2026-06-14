from unittest.mock import MagicMock
from deltafarm.cli import approve_builder, approve_agent, _max_fee_rate_str


def test_approve_uses_main_wallet_and_declared_ceiling():
    exch = MagicMock()
    exch.approve_builder_fee.return_value = {"status": "ok"}
    # builder fee 20 tenths-bp = 0.02% -> HL wants the percent string "0.02%"
    res = approve_builder(exch, builder_address="0xBUILDER",
                          builder_fee_tenths_bp=20)
    exch.approve_builder_fee.assert_called_once_with("0xbuilder", "0.02%")
    assert res["status"] == "ok"


def test_approve_agent_uses_main_wallet_and_returns_generated_key():
    # The SDK GENERATES the agent keypair and returns (response, agent_private_key).
    # approve_agent must pass the name through and surface both unchanged so the
    # CLI can print the new HL_AGENT_KEY line.
    exch = MagicMock()
    exch.approve_agent.return_value = ({"status": "ok"}, "0xAGENTKEY")
    resp, key = approve_agent(exch, name="deltafarm")
    exch.approve_agent.assert_called_once_with(name="deltafarm")
    assert resp["status"] == "ok"
    assert key == "0xAGENTKEY"


def test_max_fee_rate_str_formats_as_percent():
    assert _max_fee_rate_str(20) == "0.02%"      # 2 bp
    assert _max_fee_rate_str(30) == "0.03%"      # 3 bp
    assert _max_fee_rate_str(100) == "0.1%"      # cap, 10 bp
    assert _max_fee_rate_str(1) == "0.001%"      # smallest unit
