"""Eventos de mercado normalizados."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass(frozen=True)
class Trade:
    """Una operación ejecutada en el mercado (no nuestra)."""

    ts: pd.Timestamp
    symbol: str
    price: float
    size: float
    side: str | None = None  # "buy"/"sell" si el proveedor lo informa


@dataclass(frozen=True)
class Quote:
    """Mejor compra/venta y, si existe, la profundidad de varios niveles."""

    ts: pd.Timestamp
    symbol: str
    bid: float
    bid_size: float
    ask: float
    ask_size: float
    bid_depth: float | None = None  # suma de cantidades en los primeros N niveles
    ask_depth: float | None = None

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread_bps(self) -> float:
        """Spread en puntos básicos (1 bp = 0,01 %)."""
        return (self.ask - self.bid) / self.mid * 10_000

    @property
    def imbalance(self) -> float:
        """Desbalance del libro entre -1 (presión vendedora) y 1 (compradora)."""
        b = self.bid_depth if self.bid_depth is not None else self.bid_size
        a = self.ask_depth if self.ask_depth is not None else self.ask_size
        total = b + a
        return 0.0 if total <= 0 else (b - a) / total
