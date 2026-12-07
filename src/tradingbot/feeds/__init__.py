"""Fuentes de datos en tiempo real.

Todas producen los mismos eventos (Trade y Quote) para que el resto del bot
no dependa de un proveedor concreto:

- CcxtFeed: cripto por WebSocket (Coinbase, Kraken, Binance.US...). Datos
  públicos, sin claves.
- AlpacaFeed: acciones y ETFs de EE. UU. Requiere cuenta gratuita de Alpaca
  (claves en .env). El plan gratuito usa el feed IEX; SIP es de pago.
- ReplayFeed: reproduce un DataFrame histórico como si fuera en vivo
  (pruebas y ensayos sin internet).
"""

from .events import Quote, Trade
from .replay import ReplayFeed

__all__ = ["Quote", "Trade", "ReplayFeed", "make_feed"]


def make_feed(source: str, symbol: str, **kwargs):
    """Crea un feed por nombre: 'crypto' o 'alpaca'."""
    if source == "crypto":
        from .crypto import CcxtFeed

        return CcxtFeed(symbol=symbol, **kwargs)
    if source == "alpaca":
        from .alpaca import AlpacaFeed

        return AlpacaFeed(symbol=symbol, **kwargs)
    raise ValueError(f"Fuente desconocida: {source}")
