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


@dataclass(frozen=True)
class Position:
    coin: str
    szi: float          # signed size; +long perp, -short perp
    entry_px: float | None


class ExchangeAdapter(ABC):
    """Uniform venue interface. Week-1: Hyperliquid only."""

    @abstractmethod
    def mid(self, coin: str) -> float:
        """Perp mid for `coin` (used for sizing + the perp leg)."""

    @abstractmethod
    def spot_mid(self, pair: str) -> float:
        """Spot mid for a pair like 'HYPE/USDC' (the spot book differs from perp)."""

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
