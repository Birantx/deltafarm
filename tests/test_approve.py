from unittest.mock import MagicMock
from deltafarm.cli import approve_builder, _max_fee_rate_str


def test_approve_uses_main_wallet_and_declared_ceiling():
    exch = MagicMock()
    exch.approve_builder_fee.return_value = {"status": "ok"}
    # builder fee 20 tenths-bp = 0.02% -> HL wants the percent string "0.02%"
    res = approve_builder(exch, builder_address="0xBUILDER",
                          builder_fee_tenths_bp=20)
    exch.approve_builder_fee.assert_called_once_with("0xbuilder", "0.02%")
    assert res["status"] == "ok"


def test_max_fee_rate_str_formats_as_percent():
    assert _max_fee_rate_str(20) == "0.02%"      # 2 bp
    assert _max_fee_rate_str(30) == "0.03%"      # 3 bp
    assert _max_fee_rate_str(100) == "0.1%"      # cap, 10 bp
    assert _max_fee_rate_str(1) == "0.001%"      # smallest unit
