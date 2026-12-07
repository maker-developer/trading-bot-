"""Cripto en tiempo real vía WebSocket con ccxt (módulo ccxt.pro, incluido en ccxt).

Exchanges disponibles para residentes de EE. UU. (Florida incluida):
coinbase, kraken, binanceus. Binance.com no acepta clientes de EE. UU.

Solo usa canales públicos de mercado: no necesita claves.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator

import pandas as pd

from .events import Quote, Trade

log = logging.getLogger(__name__)

US_EXCHANGES = ("coinbase", "kraken", "binanceus")


class CcxtFeed:
    def __init__(self, symbol: str = "BTC/USD", exchange: str = "coinbase",
                 book_depth: int = 10, max_backoff: float = 60.0) -> None:
        try:
            import ccxt.pro as ccxtpro
        except ImportError as exc:  # pragma: no cover
            raise ImportError("Instala ccxt: pip install ccxt") from exc
        if exchange not in US_EXCHANGES:
            log.warning("%s puede no estar disponible para residentes de EE. UU.", exchange)
        self.symbol = symbol
        self.book_depth = book_depth
        self.max_backoff = max_backoff
        params = {"enableRateLimit": True}
        proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
        if proxy:  # ccxt ignora el proxy del sistema si no se le indica
            params.update(aiohttp_trust_env=True, wssProxy=proxy)
        self.exchange = getattr(ccxtpro, exchange)(params)
        self._queue: asyncio.Queue[Trade | Quote] = asyncio.Queue(maxsize=10_000)
        self._tasks: list[asyncio.Task] = []

    async def _loop(self, name: str, fetch) -> None:
        """Repite una suscripción; reconecta con espera exponencial si falla."""
        backoff = 1.0
        while True:
            try:
                for event in await fetch():
                    await self._queue.put(event)
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # red caída, mantenimiento del exchange...
                log.warning("%s: %s; reintento en %.0fs", name, exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self.max_backoff)

    async def _trades(self) -> list[Trade]:
        raw = await self.exchange.watch_trades(self.symbol)
        return [
            Trade(pd.Timestamp(t["timestamp"], unit="ms", tz="UTC"), self.symbol,
                  float(t["price"]), float(t["amount"]), t.get("side"))
            for t in raw
        ]

    async def _book(self) -> list[Quote]:
        ob = await self.exchange.watch_order_book(self.symbol)
        if not ob["bids"] or not ob["asks"]:
            return []
        bids, asks = ob["bids"][: self.book_depth], ob["asks"][: self.book_depth]
        ts = ob.get("timestamp") or self.exchange.milliseconds()
        return [Quote(
            pd.Timestamp(ts, unit="ms", tz="UTC"), self.symbol,
            float(bids[0][0]), float(bids[0][1]), float(asks[0][0]), float(asks[0][1]),
            bid_depth=sum(float(b[1]) for b in bids),
            ask_depth=sum(float(a[1]) for a in asks),
        )]

    async def stream(self) -> AsyncIterator[Trade | Quote]:
        self._tasks = [
            asyncio.create_task(self._loop("trades", self._trades)),
            asyncio.create_task(self._loop("book", self._book)),
        ]
        while True:
            yield await self._queue.get()

    async def close(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self.exchange.close()
