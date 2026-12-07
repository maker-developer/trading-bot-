"""Estrategias. Cada una devuelve una serie 'target' por vela:

1 = quiero estar comprado, 0 = quiero estar fuera (solo spot, sin cortos).

La señal se calcula con el cierre de la vela t. El backtester la ejecuta en la
apertura de la vela t+1 para evitar mirar al futuro (look-ahead bias).
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from . import indicators as ind


class Strategy:
    name = "base"

    def target_position(self, df: pd.DataFrame) -> pd.Series:  # pragma: no cover
        raise NotImplementedError


@dataclass
class BuyAndHold(Strategy):
    """Referencia mínima: cualquier estrategia debería compararse contra esto."""

    name: str = "buy_and_hold"

    def target_position(self, df: pd.DataFrame) -> pd.Series:
        return pd.Series(1, index=df.index, dtype=int)


@dataclass
class SmaCross(Strategy):
    """Comprado cuando la media rápida está por encima de la lenta."""

    fast: int = 20
    slow: int = 50
    name: str = "sma_cross"

    def __post_init__(self) -> None:
        if self.fast >= self.slow:
            raise ValueError("fast debe ser menor que slow")

    def target_position(self, df: pd.DataFrame) -> pd.Series:
        fast = ind.sma(df["close"], self.fast)
        slow = ind.sma(df["close"], self.slow)
        return (fast > slow).astype(int)


@dataclass
class RsiMeanReversion(Strategy):
    """Compra en sobreventa (RSI < low) y sale en sobrecompra (RSI > high)."""

    window: int = 14
    low: float = 30
    high: float = 70
    name: str = "rsi_mean_reversion"

    def target_position(self, df: pd.DataFrame) -> pd.Series:
        r = ind.rsi(df["close"], self.window)
        target = pd.Series(pd.NA, index=df.index, dtype="Int64")
        target[r < self.low] = 1
        target[r > self.high] = 0
        return target.ffill().fillna(0).astype(int)


@dataclass
class SmaTrend(Strategy):
    """Comprado si el precio está sobre su media de N velas.

    La banda (p. ej. 0.02 = 2 %) evita entrar y salir cada vez que el precio
    roza la media: entra sobre media*(1+banda) y sale bajo media*(1-banda).
    """

    window: int = 100
    band: float = 0.02
    name: str = "sma_trend"

    def target_position(self, df: pd.DataFrame) -> pd.Series:
        m = ind.sma(df["close"], self.window)
        target = pd.Series(pd.NA, index=df.index, dtype="Int64")
        target[df["close"] > m * (1 + self.band)] = 1
        target[df["close"] < m * (1 - self.band)] = 0
        return target.ffill().fillna(0).astype(int)


@dataclass
class Donchian(Strategy):
    """Ruptura de canal (estilo "tortugas"): entra al superar el máximo de
    `entry` velas y sale al perder el mínimo de `exit` velas."""

    entry: int = 50
    exit: int = 20
    name: str = "donchian"

    def target_position(self, df: pd.DataFrame) -> pd.Series:
        upper = df["high"].rolling(self.entry).max().shift()
        lower = df["low"].rolling(self.exit).min().shift()
        target = pd.Series(pd.NA, index=df.index, dtype="Int64")
        target[df["close"] > upper] = 1
        target[df["close"] < lower] = 0
        return target.ffill().fillna(0).astype(int)


STRATEGIES = {
    "buy_and_hold": BuyAndHold,
    "sma_cross": SmaCross,
    "rsi": RsiMeanReversion,
    "sma_trend": SmaTrend,
    "donchian": Donchian,
}
