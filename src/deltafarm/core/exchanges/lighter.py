from __future__ import annotations

from .hedge import HedgeAdapter
from .base import OrderResult, Position, BookQuote, BookUnavailable

# NOTE: no `import lighter` at module top — like the HL adapter, this takes an
# injected client so the test suite runs offline (no SDK, no network, no funds).
# The real `lighter-sdk` (elliottech/lighter-python) is constructed only in the
# CLI wiring; see `build_lighter_client` there.


def _parse_ack(ack: dict) -> OrderResult:
    """Map a normalized Lighter order ack into an OrderResult.

    The injected client is responsible for normalizing the SDK's raw response
    (which is version/shape-fragile, and validated live during the cross-venue
    walk) into this documented shape:
        {ok: bool, filled: bool, avg_px: float|None, sz: float, oid: int|None}
    This keeps the SDK-specific parsing behind the live-validated seam while the
    rails behavior here stays unit-tested.
    """
    if not ack or not ack.get("ok"):
        return OrderResult(False, False, None, 0.0, None, dict(ack or {}))
    return OrderResult(
        ok=True,
        filled=bool(ack.get("filled")),
        avg_px=ack.get("avg_px"),
        sz=float(ack.get("sz", 0.0)),
        oid=ack.get("oid"),
        raw=dict(ack),
        # fill state could not be confirmed (endpoint lag + ambiguous position) ->
        # the strategy must treat this as STILL EXPOSED, never auto-unwind on it.
        exposure_unknown=bool(ack.get("exposure_unknown")),
    )


class LighterAdapter(HedgeAdapter):
    """Hedge-leg adapter for Lighter (the chosen hedge venue).

    Perp-only and **carries no builder code** — Lighter is the neutralizer, only
    the Hyperliquid leg is monetized. Adds the rails behavior on top of an
    injected `client`: one-sided-book guard, size/price rounding, OrderResult
    parsing, and Position/BookQuote typing.

    Required `client` contract (the CLI builds this from the real SDK):
      - mid(coin) -> float
      - top_of_book(coin) -> tuple[bid|None, ask|None]
      - funding(coin) -> float                 # hourly
      - raw_positions() -> list[dict]           # {coin, szi, entry_px}
      - submit_order(coin, is_buy, sz, limit_px, reduce_only) -> dict  # normalized ack
      - cancel(coin, oid) -> dict
      - (optional) funding_history(start_ms) -> list[dict]
    """

    def __init__(self, client, size_decimals: int = 6, price_decimals: int = 6):
        self._c = client
        self._szdec = size_decimals
        self._pxdec = price_decimals

    def mid(self, coin: str) -> float:
        return float(self._c.mid(coin))

    def book(self, coin: str) -> BookQuote:
        bid, ask = self._c.top_of_book(coin)
        if bid is None or ask is None:
            # one-sided/empty book (halt, drain, illiquid). Surface it so the
            # close path reports "STILL EXPOSED" instead of crashing.
            raise BookUnavailable(f"one-sided or empty book for {coin}")
        return BookQuote(bid=float(bid), ask=float(ask))

    def funding(self, coin: str) -> float:
        return float(self._c.funding(coin))

    def perp_positions(self) -> list[Position]:
        out: list[Position] = []
        for p in self._c.raw_positions():
            entry = p.get("entry_px")
            out.append(Position(p["coin"], float(p["szi"]),
                                float(entry) if entry is not None else None))
        return out

    def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
        # INVARIANT: no builder param is ever passed — the hedge leg is unmonetized.
        sz = round(sz, self._szdec)
        limit_px = round(limit_px, self._pxdec)
        ack = self._c.submit_order(coin=coin, is_buy=is_buy, sz=sz,
                                   limit_px=limit_px, reduce_only=reduce_only)
        return _parse_ack(ack)

    def cancel(self, coin, oid):
        return self._c.cancel(coin, oid)

    def funding_history(self, start_ms: int) -> list[dict]:
        fn = getattr(self._c, "funding_history", None)
        return fn(start_ms) if fn else []
