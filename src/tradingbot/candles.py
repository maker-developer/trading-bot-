"""Construye velas OHLCV a partir de trades en tiempo real."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .data import timeframe_to_timedelta
from .feeds.events import Trade


@dataclass
class Bar:
    start: pd.Timestamp
    open: float
    high: float
    low: float
    close: float
    volume: float

    def as_row(self) -> dict:
        return {"open": self.open, "high": self.high, "low": self.low,
                "close": self.close, "volume": self.volume}


class CandleBuilder:
    """Agrupa trades en velas de duración fija (p. ej. '1m', '5m', '1h').

    add() devuelve las velas que se cerraron con ese trade. Una vela solo se
    cierra cuando llega un trade de un periodo posterior; los periodos sin
    trades se rellenan con velas planas al último precio.
    """

    def __init__(self, timeframe: str | pd.Timedelta = "1m", max_bars: int = 5_000) -> None:
        self.freq = timeframe_to_timedelta(timeframe)
        self.max_bars = max_bars
        self.current: Bar | None = None
        self._bars: list[Bar] = []

    def add(self, trade: Trade) -> list[Bar]:
        start = trade.ts.floor(self.freq)
        closed: list[Bar] = []
        cur = self.current
        if cur is not None and start < cur.start:
            return closed  # trade atrasado de una vela ya cerrada: se ignora
        if cur is not None and start > cur.start:
            closed.append(cur)
            gap = cur.start + self.freq
            while gap < start:
                closed.append(Bar(gap, cur.close, cur.close, cur.close, cur.close, 0.0))
                gap += self.freq
            cur = None
        if cur is None:
            cur = Bar(start, trade.price, trade.price, trade.price, trade.price, 0.0)
        cur.high = max(cur.high, trade.price)
        cur.low = min(cur.low, trade.price)
        cur.close = trade.price
        cur.volume += trade.size
        self.current = cur
        self._bars.extend(closed)
        del self._bars[: -self.max_bars]
        return closed

    def seed(self, df: pd.DataFrame) -> None:
        """Carga velas históricas para no empezar en frío (indicadores listos)."""
        self._bars = [Bar(ts, r.open, r.high, r.low, r.close, r.volume)
                      for ts, r in df.iterrows()][-self.max_bars:]

    def frame(self) -> pd.DataFrame:
        """Velas cerradas como DataFrame, mismo formato que data.load_csv."""
        if not self._bars:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
        idx = pd.DatetimeIndex([b.start for b in self._bars], name="timestamp")
        return pd.DataFrame([b.as_row() for b in self._bars], index=idx)
