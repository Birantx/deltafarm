from unittest.mock import MagicMock
from deltafarm.cli import approve_builder


def test_approve_uses_main_wallet_and_declared_ceiling():
    exch = MagicMock()
    exch.approve_builder_fee.return_value = {"status": "ok"}
    # builder fee 20 tenths-bp = 0.02% -> ceiling string "0.0002"
    res = approve_builder(exch, builder_address="0xBUILDER",
                          builder_fee_tenths_bp=20)
    exch.approve_builder_fee.assert_called_once_with("0xbuilder", "0.0002")
    assert res["status"] == "ok"
