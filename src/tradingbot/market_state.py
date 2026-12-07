"""Estado del mercado: convierte datos crudos en métricas legibles.

Es la entrada que más adelante recibirá la IA para resumir contexto, y la
que puede usar la capa de riesgo (p. ej. no operar si el spread se dispara).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import indicators as ind
from .feeds.events import Quote, Trade


@dataclass(frozen=True)
class Snapshot:
    ts: pd.Timestamp | None
    last_price: float | None
    spread_bps: float | None
    imbalance: float | None         # -1 vendedores ... 1 compradores (libro)
    trade_flow: float | None        # -1 ... 1 según trades agresores recientes
    volatility_pct: float | None    # desviación de retornos por vela, en %
    trend: str                      # "alcista", "bajista", "lateral" o "sin datos"
    bars: int

    def line(self) -> str:
        def f(v, fmt):
            return "—" if v is None else format(v, fmt)
        hora = "--:--:--" if self.ts is None else f"{self.ts:%H:%M:%S}"
        return (f"{hora} precio {f(self.last_price, ',.2f')} | "
                f"spread {f(self.spread_bps, '.1f')} bp | libro {f(self.imbalance, '+.2f')} | "
                f"flujo {f(self.trade_flow, '+.2f')} | vol {f(self.volatility_pct, '.3f')} % | "
                f"tendencia {self.trend} | velas {self.bars}")


class MarketState:
    def __init__(self, fast: int = 20, slow: int = 50, vol_window: int = 30,
                 flow_trades: int = 200) -> None:
        self.fast, self.slow, self.vol_window = fast, slow, vol_window
        self.last_trade: Trade | None = None
        self.last_quote: Quote | None = None
        self._flow: deque[tuple[float, str | None]] = deque(maxlen=flow_trades)

    def on_trade(self, t: Trade) -> None:
        self.last_trade = t
        self._flow.append((t.size, t.side))

    def on_quote(self, q: Quote) -> None:
        if q.bid > 0 and q.ask >= q.bid:
            self.last_quote = q

    def _trade_flow(self) -> float | None:
        buys = sum(s for s, side in self._flow if side == "buy")
        sells = sum(s for s, side in self._flow if side == "sell")
        total = buys + sells
        return None if total == 0 else (buys - sells) / total

    def _trend(self, close: pd.Series) -> str:
        if len(close) < self.slow:
            return "sin datos"
        fast = ind.ema(close, self.fast).iloc[-1]
        slow = ind.ema(close, self.slow).iloc[-1]
        diff = (fast - slow) / slow
        if diff > 0.001:
            return "alcista"
        if diff < -0.001:
            return "bajista"
        return "lateral"

    def snapshot(self, bars: pd.DataFrame) -> Snapshot:
        q, t = self.last_quote, self.last_trade
        close = bars["close"] if len(bars) else pd.Series(dtype=float)
        vol = None
        if len(close) > self.vol_window:
            v = np.log(close).diff().iloc[-self.vol_window:].std()
            vol = float(v * 100) if pd.notna(v) else None
        ts = max((x.ts for x in (q, t) if x is not None), default=None)
        return Snapshot(
            ts=ts,
            last_price=t.price if t else (q.mid if q else None),
            spread_bps=q.spread_bps if q else None,
            imbalance=q.imbalance if q else None,
            trade_flow=self._trade_flow(),
            volatility_pct=vol,
            trend=self._trend(close),
            bars=len(bars),
        )
