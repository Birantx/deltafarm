from __future__ import annotations

from ..execution.builder import build_builder_param
from .base import ExchangeAdapter, OrderResult, Position

GTC = {"limit": {"tif": "Gtc"}}
IOC = {"limit": {"tif": "Ioc"}}


def _parse_order_result(raw: dict) -> OrderResult:
    if raw.get("status") != "ok":
        return OrderResult(False, False, None, 0.0, None, raw)
    status = raw["response"]["data"]["statuses"][0]
    if "filled" in status:
        f = status["filled"]
        return OrderResult(True, True, float(f["avgPx"]),
                           float(f["totalSz"]), int(f["oid"]), raw)
    if "resting" in status:
        return OrderResult(True, False, None, 0.0,
                           int(status["resting"]["oid"]), raw)
    return OrderResult(False, False, None, 0.0, None, raw)


class HyperliquidAdapter(ExchangeAdapter):
    def __init__(self, info, exchange, account_address: str,
                 builder_address: str, builder_fee_tenths_bp: int):
        self._info = info
        self._exch = exchange
        self._acct = account_address.lower()
        self._builder = build_builder_param(builder_address, builder_fee_tenths_bp)

    def mid(self, coin: str) -> float:
        return float(self._info.all_mids()[coin])

    def funding(self, coin: str) -> float:
        meta, ctxs = self._info.meta_and_asset_ctxs()
        for asset, ctx in zip(meta["universe"], ctxs):
            if asset["name"] == coin:
                return float(ctx["funding"])
        raise KeyError(f"no funding for {coin}")

    def perp_positions(self) -> list[Position]:
        state = self._info.user_state(self._acct)
        out = []
        for ap in state.get("assetPositions", []):
            pos = ap["position"]
            szi = float(pos["szi"]) if not isinstance(pos["szi"], dict) \
                else float(pos["szi"]["base"])
            out.append(Position(pos["coin"], szi,
                                float(pos["entryPx"]) if pos.get("entryPx") else None))
        return out

    def spot_balance(self, coin: str) -> float:
        state = self._info.spot_user_state(self._acct)
        for b in state.get("balances", []):
            if b["coin"] == coin:
                return float(b["hold"])
        return 0.0

    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        raw = self._exch.order(
            coin, is_buy, sz, limit_px, IOC,
            reduce_only=reduce_only, builder=self._builder)  # INVARIANT
        return _parse_order_result(raw)

    def place_spot_order(self, coin, is_buy, sz, limit_px):
        raw = self._exch.order(coin, is_buy, sz, limit_px, IOC, builder=None)
        return _parse_order_result(raw)

    def cancel(self, coin, oid):
        return self._exch.cancel(coin, oid)
