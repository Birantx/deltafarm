from unittest.mock import MagicMock
from deltafarm.core.exchanges.hyperliquid import HyperliquidAdapter


def _ok_order():
    return {"status": "ok",
            "response": {"data": {"statuses": [
                {"filled": {"totalSz": "0.03", "avgPx": "2000.0", "oid": 1}}]}}}


def make_adapter():
    info = MagicMock()
    exch = MagicMock()
    exch.order.return_value = _ok_order()
    # metadata used by price/size snapping
    info.meta.return_value = {"universe": [{"name": "ETH", "szDecimals": 4}]}
    info.spot_meta.return_value = {
        "tokens": [{"index": 0, "name": "USDC", "szDecimals": 0},
                   {"index": 1, "name": "ETH", "szDecimals": 4}],
        "universe": [{"name": "ETH/USDC", "tokens": [1, 0]}],
    }
    info.name_to_coin = {"ETH/USDC": "ETH/USDC"}
    a = HyperliquidAdapter(
        info=info, exchange=exch, account_address="0xacct",
        builder_address="0xbuilder", builder_fee_tenths_bp=20)
    return a, info, exch


def test_perp_order_always_attaches_builder():
    a, info, exch = make_adapter()
    a.place_perp_order("ETH", is_buy=False, sz=0.03, limit_px=1990.0)
    _, kwargs = exch.order.call_args
    assert kwargs["builder"] == {"b": "0xbuilder", "f": 20}
    assert kwargs["reduce_only"] is False


def test_funding_parsed_from_asset_ctxs():
    a, info, exch = make_adapter()
    info.meta_and_asset_ctxs.return_value = [
        {"universe": [{"name": "BTC"}, {"name": "ETH"}]},
        [{"funding": "0.0000125"}, {"funding": "0.00005"}],
    ]
    assert a.funding("ETH") == 0.00005


def test_funding_history_calls_user_funding_history_sdk_method():
    # Regression: funding_history once called info.user_funding (no such SDK
    # method), which AttributeError'd only on the LIVE Info — a bare MagicMock
    # auto-fabricates the attribute and hides it. Pin the exact method name the
    # dashboard's realized-funding path depends on, like the leverage test does.
    a, info, exch = make_adapter()
    records = [{"delta": {"type": "funding", "usdc": "0.5"}}]
    info.user_funding_history.return_value = records
    out = a.funding_history(1700000000000)
    info.user_funding_history.assert_called_once_with("0xacct", 1700000000000)
    assert out == records


def test_sdk_info_exposes_user_funding_history():
    # Belt-and-suspenders: catch an SDK rename in CI, not on mainnet. The live
    # dashboard crash was exactly this method name drifting from the SDK.
    from hyperliquid.info import Info
    assert hasattr(Info, "user_funding_history")


def test_spot_order_has_no_builder():
    a, info, exch = make_adapter()
    a.place_spot_order("ETH/USDC", is_buy=True, sz=0.03, limit_px=2010.0)
    _, kwargs = exch.order.call_args
    assert kwargs.get("builder") is None


def test_perp_order_carries_a_cloid():
    a, info, exch = make_adapter()
    a.place_perp_order("ETH", is_buy=False, sz=0.03, limit_px=1990.0)
    _, kwargs = exch.order.call_args
    assert kwargs.get("cloid") is not None


def test_set_perp_leverage_uses_isolated_margin():
    a, info, exch = make_adapter()
    exch.update_leverage.return_value = {"status": "ok"}
    ack = a.set_perp_leverage("ETH", 2, is_cross=False)
    # SDK signature is update_leverage(leverage, name, is_cross); is_cross MUST
    # be passed by keyword (SDK default is True/cross) so it can't silently flip.
    exch.update_leverage.assert_called_once_with(2, "ETH", is_cross=False)
    assert ack == {"status": "ok"}


def test_perp_leverage_reads_open_position_margin_mode():
    a, info, exch = make_adapter()
    info.user_state.return_value = {"assetPositions": [
        {"position": {"coin": "ETH",
                      "leverage": {"type": "isolated", "value": 2}}}]}
    assert a.perp_leverage("ETH") == (2, False)


def test_perp_leverage_none_when_no_position():
    a, info, exch = make_adapter()
    info.user_state.return_value = {"assetPositions": []}
    assert a.perp_leverage("ETH") is None


def test_perp_order_retries_transient_with_same_cloid():
    a, info, exch = make_adapter()
    seen = []
    def flaky(*args, **kwargs):
        seen.append(kwargs.get("cloid"))
        if len(seen) < 2:
            raise ConnectionError("blip")
        return _ok_order()
    exch.order.side_effect = flaky
    r = a.place_perp_order("ETH", is_buy=False, sz=0.03, limit_px=1990.0)
    assert r.filled
    assert len(seen) == 2 and seen[0] == seen[1]   # same cloid across the resend
