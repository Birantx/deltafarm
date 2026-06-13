from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class OrderResult:
    ok: bool
    filled: bool
    avg_px: float | None
    sz: float
    oid: int | None
    raw: dict
    # True => the fill state could NOT be confirmed (e.g. an eventually-consistent
    # order endpoint lagged past budget and the position read was ambiguous). A
    # position MAY exist. Callers MUST treat this as STILL EXPOSED — halt, never
    # auto-unwind a "surviving" leg on this alone (a flaky endpoint must not be able
    # to solo-trigger a naked close on real money). Default False = fully confirmed.
    exposure_unknown: bool = False


@dataclass(frozen=True)
class Position:
    coin: str
    szi: float          # signed size; +long perp, -short perp
    entry_px: float | None


@dataclass(frozen=True)
class BookQuote:
    bid: float          # best bid price
    ask: float          # best ask price


class BookUnavailable(Exception):
    """Raised when a book has no bid or no ask (halt/drain/illiquid open).
    A close path must catch this and report exposure, not crash."""


class ExchangeAdapter(ABC):
    """Uniform venue interface. Single-venue default is Hyperliquid."""

    @abstractmethod
    def mid(self, coin: str) -> float:
        """Perp mid for `coin` (used for sizing + the perp leg)."""

    @abstractmethod
    def spot_mid(self, pair: str) -> float:
        """Spot mid for a pair like 'HYPE/USDC' (the spot book differs from perp)."""

    @abstractmethod
    def book(self, coin: str) -> "BookQuote":
        """Best bid/ask for the perp book of `coin`."""

    @abstractmethod
    def spot_book(self, pair: str) -> "BookQuote":
        """Best bid/ask for the spot book of a pair like 'HYPE/USDC'."""

    @abstractmethod
    def funding(self, coin: str) -> float:
        """Current hourly funding rate (positive = longs pay shorts)."""

    @abstractmethod
    def perp_positions(self) -> list[Position]: ...

    @abstractmethod
    def spot_balance(self, coin: str) -> float: ...

    @abstractmethod
    def place_perp_order(
        self, coin: str, is_buy: bool, sz: float, limit_px: float,
        reduce_only: bool = False,
    ) -> OrderResult:
        """MUST attach the builder code on every perp order (see Task 4)."""

    @abstractmethod
    def place_spot_order(
        self, coin: str, is_buy: bool, sz: float, limit_px: float,
    ) -> OrderResult: ...

    @abstractmethod
    def cancel(self, coin: str, oid: int) -> dict: ...

    def funding_history(self, start_ms: int) -> list[dict]:
        """Realized funding records since `start_ms` (epoch ms). Adapters that
        can't report it (e.g. paper/dry-run) return an empty list."""
        return []

    def set_perp_leverage(self, coin: str, leverage: int,
                          is_cross: bool = False) -> dict:
        """Set perp leverage + margin mode for `coin`. `is_cross=False` =
        ISOLATED, so a price spike can only consume THIS leg's margin (on HL,
        spot balances do NOT collateralize the perp). Default is a benign no-op
        for adapters that place nothing real (paper/dry-run): it changes no
        on-chain state and returns an ok ack so the enter path proceeds."""
        return {"status": "ok", "skipped": True}

    def perp_leverage(self, coin: str) -> tuple[int, bool] | None:
        """Actual (leverage, is_cross) for an OPEN position in `coin`, or None
        when unknown (no position, or an adapter that can't report it). Used to
        verify the live setting matches config after entry."""
        return None
