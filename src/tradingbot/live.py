"""Monitor en tiempo real (solo lectura, modo papel).

Recibe trades y el libro de órdenes, arma velas, calcula el estado del mercado
y muestra la señal que daría la estrategia. NO envía órdenes: eso llegará con
el paper trading y siempre pasando por la capa de riesgo.

Ejemplos:
  tradingbot-live --exchange kraken --symbol BTC/USD --timeframe 1m
  tradingbot-live --source alpaca --symbol SPY --timeframe 1m     # necesita claves
  tradingbot-live --replay data/BTC_USD_1h.csv                       # sin internet
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import logging
import os
import time
from pathlib import Path

from . import data
from .candles import Bar, CandleBuilder
from .feeds import Quote, ReplayFeed, Trade, make_feed
from .market_state import MarketState
from .strategy import STRATEGIES

SIGNAL_TEXT = {1: "COMPRADO", 0: "FUERA"}


def load_dotenv(path: str = ".env") -> None:
    """Lector mínimo de .env (KEY=valor) sin dependencias extra."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            value = value.strip()
            if value[:1] in ('"', "'"):
                value = value[1:].split(value[0], 1)[0]  # valor entre comillas
            else:
                value = value.split(" #", 1)[0].strip()  # comentario al final de la línea
            os.environ.setdefault(key.strip(), value)


class BarWriter:
    def __init__(self, path: str | None) -> None:
        self.path = Path(path) if path else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.path.exists()
            self._fh = self.path.open("a", newline="")
            self._w = csv.writer(self._fh)
            if new:
                self._w.writerow(["timestamp", "open", "high", "low", "close", "volume"])

    def write(self, bar: Bar) -> None:
        if self.path:
            self._w.writerow([bar.start.isoformat(), bar.open, bar.high, bar.low,
                              bar.close, bar.volume])
            self._fh.flush()


async def run(feed, timeframe="1m", strategy_name: str = "sma_cross",
              print_every: float = 5.0, bars_out: str | None = None,
              max_seconds: float | None = None, warmup=None, out=print) -> CandleBuilder:
    candles = CandleBuilder(timeframe)
    if warmup is not None and len(warmup) > 1:
        candles.seed(warmup.iloc[:-1])  # la última vela histórica sigue abierta
    state = MarketState()
    strategy = STRATEGIES[strategy_name]()
    writer = BarWriter(bars_out)
    last_print = 0.0
    started = time.monotonic()
    signal: int | None = None

    try:
        async for event in feed.stream():
            if isinstance(event, Trade):
                state.on_trade(event)
                for bar in candles.add(event):
                    writer.write(bar)
                    bars = candles.frame()
                    new_signal = int(strategy.target_position(bars).iloc[-1])
                    if new_signal != signal:
                        out(f">> {bar.start:%Y-%m-%d %H:%M} señal {strategy_name}: "
                            f"{SIGNAL_TEXT[new_signal]} (solo papel, sin órdenes)")
                        signal = new_signal
            elif isinstance(event, Quote):
                state.on_quote(event)

            now = time.monotonic()
            if print_every and now - last_print >= print_every:
                out(state.snapshot(candles.frame()).line())
                last_print = now
            if max_seconds is not None and now - started >= max_seconds:
                break
    finally:
        await feed.close()
    return candles


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Monitor de mercado en tiempo real (sin órdenes)")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--source", choices=["crypto", "alpaca"], default="crypto")
    src.add_argument("--replay", metavar="CSV", help="Reproducir un CSV histórico")
    p.add_argument("--symbol", default=None, help="BTC/USD (cripto) o SPY (Alpaca)")
    p.add_argument("--exchange", default="kraken", help="kraken, coinbase o binanceus")
    p.add_argument("--alpaca-feed", default="iex", choices=["iex", "sip"])
    p.add_argument("--timeframe", default="1m", help="1m, 5m, 15m, 1h...")
    p.add_argument("--strategy", default="sma_cross", choices=list(STRATEGIES))
    p.add_argument("--print-every", type=float, default=5.0, help="Segundos entre resúmenes")
    p.add_argument("--bars-out", help="CSV donde ir guardando las velas cerradas")
    p.add_argument("--warmup", type=int, default=200,
                   help="Velas históricas a precargar (solo cripto; 0 desactiva)")
    p.add_argument("--seconds", type=float, default=None, help="Parar tras N segundos")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    load_dotenv()

    warmup = None
    if args.replay:
        df = data.load_csv(args.replay)
        feed = ReplayFeed(df, symbol=Path(args.replay).stem)
        args.print_every = 0
        timeframe = df.index[1] - df.index[0]
    else:
        timeframe = args.timeframe
        if args.source == "crypto":
            symbol = args.symbol or "BTC/USD"
            feed = make_feed("crypto", symbol, exchange=args.exchange)
            if args.warmup:
                try:
                    warmup = data.fetch_recent(symbol, args.timeframe, args.warmup, args.exchange)
                except Exception as exc:
                    logging.warning("Sin precalentamiento (%s); se empieza en frío", exc)
        else:
            feed = make_feed("alpaca", args.symbol or "SPY", feed=args.alpaca_feed)

    async def main_task():
        task = run(feed, timeframe, args.strategy, args.print_every, args.bars_out,
                   args.seconds, warmup)
        if args.seconds is None:
            return await task
        try:  # corta aunque no lleguen datos
            return await asyncio.wait_for(task, args.seconds + 15)
        except asyncio.TimeoutError:
            print("Sin datos dentro del tiempo indicado: revisa la conexión.")

    try:
        asyncio.run(main_task())
    except KeyboardInterrupt:
        print("\nDetenido.")


if __name__ == "__main__":
    main()
