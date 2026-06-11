from __future__ import annotations
from abc import ABC, abstractmethod

# Reuse the venue-neutral result/position/book types and the one-sided-book
# signal from the base module — the hedge venue speaks the same vocabulary.
from .base import OrderResult, Position, BookQuote, BookUnavailable  # noqa: F401


class HedgeAdapter(ABC):
    """Perp-only venue interface for the hedge leg of a cross-venue
    delta-neutral pair (Wk3).

    Deliberately SMALLER than `ExchangeAdapter`:
    - **no builder code** — only the Hyperliquid leg is monetized, so a hedge
      order never carries a builder param;
    - **no spot** — the hedge neutralizes price delta with a perp, nothing else.

    Keeping the hedge surface minimal means a second venue (Lighter) implements
    six methods, not the full HL spot+builder surface.
    """

    @abstractmethod
    def mid(self, coin: str) -> float:
        """Perp mid for `coin` (used for sizing + net-delta valuation)."""

    @abstractmethod
    def book(self, coin: str) -> "BookQuote":
        """Best bid/ask for the perp book of `coin`. Raise `BookUnavailable`
        on a one-sided/empty book so the close path can report exposure."""

    @abstractmethod
    def funding(self, coin: str) -> float:
        """Current hourly funding rate (positive = longs pay shorts)."""

    @abstractmethod
    def perp_positions(self) -> list[Position]: ...

    @abstractmethod
    def place_perp_order(
        self, coin: str, is_buy: bool, sz: float, limit_px: float,
        reduce_only: bool = False,
    ) -> OrderResult:
        """Place a perp order. MUST NOT attach any builder code — the hedge
        leg is the neutralizer, never the monetized leg."""

    @abstractmethod
    def cancel(self, coin: str, oid: int) -> dict: ...

    def funding_history(self, start_ms: int) -> list[dict]:
        """Realized funding records since `start_ms` (epoch ms). Adapters that
        can't report it (paper/dry-run) return an empty list."""
        return []
