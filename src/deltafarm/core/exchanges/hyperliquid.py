from __future__ import annotations

from ..execution.builder import build_builder_param
from ..execution.resilient import submit_with_retry, new_cloid
from .base import ExchangeAdapter, OrderResult, Position, BookQuote, BookUnavailable
from .pricing import round_price, round_size

GTC = {"limit": {"tif": "Gtc"}}
IOC = {"limit": {"tif": "Ioc"}}
DEFAULT_SZ_DECIMALS = 2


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
        self._perp_szdec: dict | None = None
        self._spot_szdec: dict | None = None  # keyed by canonical pair name (@idx)

    # --- asset metadata (lazy + cached) ---
    def _perp_sz_decimals(self, coin: str) -> int:
        if self._perp_szdec is None:
            meta = self._info.meta()
            self._perp_szdec = {a["name"]: int(a["szDecimals"])
                                for a in meta["universe"]}
        return self._perp_szdec.get(coin, DEFAULT_SZ_DECIMALS)

    def _spot_canonical(self, pair: str) -> str:
        # "HYPE/USDC" -> "@1035" (canonical name used by all_mids / universe)
        canon = self._info.name_to_coin.get(pair)
        if canon is not None:
            return canon
        if "/" in pair:
            # A human pair name HL doesn't list — almost always a SPOT_COIN
            # misconfig (HL lists BTC/ETH spot as the Unit-bridged UBTC/UETH, so
            # "ETH/USDC" resolves to nothing). Fail with a clear message instead
            # of letting a bare KeyError escape deep in all_mids()/l2_snapshot()
            # and slip past the CLI's except clause (which would crash entry and
            # silently leave a naked leg on exit).
            raise BookUnavailable(
                f"spot pair '{pair}' not found on Hyperliquid; set SPOT_COIN "
                f"correctly (e.g. UETH for ETH, UBTC for BTC)")
        return pair

    def _spot_sz_decimals(self, pair: str) -> int:
        if self._spot_szdec is None:
            sm = self._info.spot_meta()
            tok = {t["index"]: t for t in sm["tokens"]}
            self._spot_szdec = {
                p["name"]: int(tok[p["tokens"][0]]["szDecimals"])
                for p in sm["universe"]
            }
        return self._spot_szdec.get(self._spot_canonical(pair), DEFAULT_SZ_DECIMALS)

    def mid(self, coin: str) -> float:
        return float(self._info.all_mids()[coin])

    def spot_mid(self, pair: str) -> float:
        return float(self._info.all_mids()[self._spot_canonical(pair)])

    def _l2_best(self, name: str) -> BookQuote:
        snap = self._info.l2_snapshot(name)
        bids, asks = snap["levels"][0], snap["levels"][1]
        if not bids or not asks:
            # one-sided/empty book (halt, drain, illiquid open). Surface it so
            # the close path can report "STILL EXPOSED" instead of crashing.
            raise BookUnavailable(f"one-sided or empty book for {name}")
        return BookQuote(bid=float(bids[0]["px"]), ask=float(asks[0]["px"]))

    def book(self, coin: str) -> BookQuote:
        return self._l2_best(coin)

    def spot_book(self, pair: str) -> BookQuote:
        return self._l2_best(self._spot_canonical(pair))

    def funding(self, coin: str) -> float:
        meta, ctxs = self._info.meta_and_asset_ctxs()
        for asset, ctx in zip(meta["universe"], ctxs):
            if asset["name"] == coin:
                return float(ctx["funding"])
        raise KeyError(f"no funding for {coin}")

    def funding_history(self, start_ms: int) -> list[dict]:
        """Realized funding records for the account since `start_ms` (epoch ms)."""
        return self._info.user_funding_history(self._acct, start_ms)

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
        # `total` is the coin balance we own; `hold` is only the slice locked in
        # resting orders (always 0 after an IOC fill). Using `hold` here would
        # make every exit/flatten sell nothing and leave naked spot delta.
        state = self._info.spot_user_state(self._acct)
        for b in state.get("balances", []):
            if b["coin"] == coin:
                return float(b["total"])
        return 0.0

    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        szdec = self._perp_sz_decimals(coin)
        sz = round_size(sz, szdec)
        limit_px = round_price(limit_px, szdec, is_spot=False)
        cloid = new_cloid()
        raw = submit_with_retry(lambda: self._exch.order(
            coin, is_buy, sz, limit_px, IOC,
            reduce_only=reduce_only, cloid=cloid,
            builder=self._builder))  # INVARIANT: builder on every perp order
        return _parse_order_result(raw)

    def place_spot_order(self, coin, is_buy, sz, limit_px):
        szdec = self._spot_sz_decimals(coin)
        sz = round_size(sz, szdec)
        limit_px = round_price(limit_px, szdec, is_spot=True)
        cloid = new_cloid()
        raw = submit_with_retry(lambda: self._exch.order(
            coin, is_buy, sz, limit_px, IOC, cloid=cloid, builder=None))
        return _parse_order_result(raw)

    def cancel(self, coin, oid):
        return self._exch.cancel(coin, oid)

    def set_perp_leverage(self, coin, leverage, is_cross=False):
        # is_cross=False => ISOLATED margin: a pump can only liquidate this
        # leg's posted margin, never reach across to the rest of the account.
        # Pass is_cross by KEYWORD — the SDK default is is_cross=True (cross), so
        # a positional slip here would silently put real money on cross margin.
        return self._exch.update_leverage(leverage, coin, is_cross=is_cross)

    def perp_leverage(self, coin):
        # HL only reports leverage for assets with an OPEN position; returns
        # None pre-position. leverage.type is "cross" | "isolated".
        state = self._info.user_state(self._acct)
        for ap in state.get("assetPositions", []):
            pos = ap["position"]
            if pos["coin"] == coin:
                lev = pos.get("leverage") or {}
                return int(lev.get("value", 0)), (lev.get("type") == "cross")
        return None
