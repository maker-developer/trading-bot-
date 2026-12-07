"""Demo: pasa velas históricas reales por el MISMO motor del bot.

Sirve para ver el dashboard con datos y comprobar que todo encaja, sin esperar
meses. Crea una base aparte (data/demo.sqlite) que no toca la del bot.

  tradingbot-demo                       # últimos 2 años de BTC (descarga Kraken/Binance)
  tradingbot-demo --csv data/BTCUSDT_1h.csv --days 730
  BOT_DB_PATH=data/demo.sqlite streamlit run dashboard/app.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from . import data
from .brokers import PaperBroker
from .config import Config
from .engine import Engine
from .notifier import Notifier
from .store import Store


class HistoricalMarket:
    """Imita ccxt avanzando una vela cada vez."""

    def __init__(self, candles: pd.DataFrame, start: int):
        self.df, self.i = candles, start

    @property
    def now(self) -> pd.Timestamp:
        tf = self.df.index[1] - self.df.index[0]
        return self.df.index[self.i] + tf  # justo al cerrar la vela i

    def fetch_ohlcv(self, symbol, timeframe, limit=720):
        part = self.df.iloc[max(0, self.i + 1 - limit): self.i + 1]
        return [[int(ts.timestamp() * 1000), *row] for ts, row in
                zip(part.index, part[data.COLUMNS].itertuples(index=False))]

    def fetch_ticker(self, symbol):
        c = float(self.df["close"].iloc[self.i])
        return {"last": c, "bid": c * 0.9999, "ask": c * 1.0001}


class QuietBroker(PaperBroker):
    mode = "demo"


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="Demo del bot sobre datos históricos")
    p.add_argument("--csv", help="CSV horario (si no, descarga BTCUSDT del archivo público)")
    p.add_argument("--days", type=int, default=730)
    p.add_argument("--db", default="data/demo.sqlite")
    args = p.parse_args(argv)

    if args.csv:
        hourly = data.load_csv(args.csv)
    else:
        start = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=args.days + 200)).strftime("%Y-%m")
        hourly = data.fetch_binance_archive("BTCUSDT", "1h", start=start)
    cfg = Config(db_path=args.db)
    candles = data.resample(hourly, cfg.timeframe)
    first = max(cfg.sma_window + 10, len(candles) - args.days * 6)

    for suffix in ("", "-wal", "-shm"):
        Path(args.db + suffix).unlink(missing_ok=True)
    Path(args.db).parent.mkdir(parents=True, exist_ok=True)
    store = Store(args.db)
    market = HistoricalMarket(candles, first)
    broker = QuietBroker(store, cfg.paper_capital, cfg.paper_fee_pct, cfg.paper_slippage_pct)
    engine = Engine(cfg, market, broker, store, Notifier(), clock=lambda: market.now)
    engine.EQUITY_EVERY = pd.Timedelta(0)

    import logging
    logging.disable(logging.INFO)
    for i in range(first, len(candles)):
        market.i = i
        engine.step()
    logging.disable(logging.NOTSET)

    print(engine.status_text())
    eq = store.frame("equity")
    print(f"\nPeriodo: {eq['ts'].iloc[0]:%Y-%m-%d} a {eq['ts'].iloc[-1]:%Y-%m-%d}")
    print(f"Bot: {(eq['equity'].iloc[-1] / eq['equity'].iloc[0] - 1) * 100:+.1f} %  | "
          f"mantener BTC: {(eq['price'].iloc[-1] / eq['price'].iloc[0] - 1) * 100:+.1f} %")
    print(f"Operaciones: {len(store.frame('fills'))}")
    print(f"\nAbre el dashboard con:\n  BOT_DB_PATH={args.db} streamlit run dashboard/app.py")


if __name__ == "__main__":
    main()
