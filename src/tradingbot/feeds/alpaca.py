"""Acciones y ETFs de EE. UU. en tiempo real con Alpaca (WebSocket de datos).

- Cuenta gratuita en alpaca.markets (incluye paper trading).
- Claves en .env: ALPACA_API_KEY y ALPACA_API_SECRET. Para datos basta una
  clave de solo lectura; nunca habilites transferencias de fondos.
- feed="iex" es gratuito (solo la bolsa IEX, ~2-3 % del volumen).
  feed="sip" agrega todas las bolsas y requiere suscripción.
- Solo hay datos en horario de mercado (y extendido en algunos símbolos).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator

import pandas as pd

from .events import Quote, Trade

log = logging.getLogger(__name__)

URL = "wss://stream.data.alpaca.markets/v2/{feed}"
FATAL_CODES = {402, 409}  # credenciales inválidas, suscripción insuficiente


class AlpacaFatalError(RuntimeError):
    """Error que no se arregla reconectando."""


class AlpacaFeed:
    def __init__(self, symbol: str = "SPY", feed: str = "iex",
                 key: str | None = None, secret: str | None = None,
                 max_backoff: float = 60.0) -> None:
        self.symbol = symbol.upper()
        self.url = URL.format(feed=feed)
        self.key = key or os.environ.get("ALPACA_API_KEY")
        self.secret = secret or os.environ.get("ALPACA_API_SECRET")
        if not self.key or not self.secret:
            raise RuntimeError("Faltan ALPACA_API_KEY / ALPACA_API_SECRET en el entorno (.env)")
        self.max_backoff = max_backoff
        self._ws = None

    @staticmethod
    def parse(msg: dict) -> Trade | Quote | None:
        kind = msg.get("T")
        if kind == "t":
            return Trade(pd.Timestamp(msg["t"]), msg["S"], float(msg["p"]), float(msg["s"]))
        if kind == "q":
            return Quote(pd.Timestamp(msg["t"]), msg["S"], float(msg["bp"]), float(msg["bs"]),
                         float(msg["ap"]), float(msg["as"]))
        if kind == "error":
            err = AlpacaFatalError if msg.get("code") in FATAL_CODES else RuntimeError
            raise err(f"Alpaca: {msg.get('code')} {msg.get('msg')}")
        return None

    async def stream(self) -> AsyncIterator[Trade | Quote]:
        import websockets

        backoff = 1.0
        while True:
            try:
                async with websockets.connect(self.url, ping_interval=20) as ws:
                    self._ws = ws
                    await ws.send(json.dumps({"action": "auth", "key": self.key,
                                              "secret": self.secret}))
                    await ws.send(json.dumps({"action": "subscribe",
                                              "trades": [self.symbol],
                                              "quotes": [self.symbol]}))
                    async for raw in ws:
                        for msg in json.loads(raw):
                            event = self.parse(msg)
                            if event is not None:
                                backoff = 1.0
                                yield event
            except (asyncio.CancelledError, AlpacaFatalError):
                raise
            except Exception as exc:
                log.warning("alpaca: %s; reintento en %.0fs", exc, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self.max_backoff)

    async def close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
