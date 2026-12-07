"""Reproduce velas históricas como un flujo de eventos."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pandas as pd

from .events import Quote, Trade


class ReplayFeed:
    """Convierte cada vela en trades (open, high/low, close) y un quote.

    speed=0 reproduce sin esperas; speed>0 duerme esos segundos por vela.
    """

    def __init__(self, df: pd.DataFrame, symbol: str = "REPLAY", speed: float = 0.0,
                 spread_bps: float = 2.0) -> None:
        self.df = df
        self.symbol = symbol
        self.speed = speed
        self.spread_bps = spread_bps

    async def stream(self) -> AsyncIterator[Trade | Quote]:
        step = pd.Series(self.df.index).diff().median()
        if pd.isna(step):
            step = pd.Timedelta(minutes=1)
        for ts, bar in self.df.iterrows():
            vol = bar["volume"] / 4
            path = [bar["open"], bar["high"], bar["low"], bar["close"]]
            if bar["close"] < bar["open"]:
                path = [bar["open"], bar["low"], bar["high"], bar["close"]]
            for k, price in enumerate(path):
                yield Trade(ts + step * k / 4, self.symbol, float(price), float(vol))
            half = bar["close"] * self.spread_bps / 20_000
            yield Quote(ts + step * 0.99, self.symbol, bar["close"] - half, 1.0,
                        bar["close"] + half, 1.0)
            if self.speed:
                await asyncio.sleep(self.speed)

    async def close(self) -> None:
        return None
