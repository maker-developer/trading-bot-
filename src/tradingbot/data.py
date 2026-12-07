"""Carga de datos OHLCV (open, high, low, close, volume).

Tres fuentes:
- CSV local (lo normal una vez descargados los datos).
- Exchange vía ccxt (opcional, solo datos públicos, sin claves).
- Datos sintéticos para practicar y para los tests.
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ["open", "high", "low", "close", "volume"]


def load_csv(path: str | Path) -> pd.DataFrame:
    """Lee un CSV con columnas timestamp, open, high, low, close, volume."""
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()
    missing = [c for c in COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Faltan columnas en {path}: {missing}")
    return df[COLUMNS].astype(float)


def save_csv(df: pd.DataFrame, path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    df.reset_index().rename(columns={"index": "timestamp"}).to_csv(path, index=False)


def fetch_ccxt(
    symbol: str = "BTC/USD",
    timeframe: str = "1h",
    since: str = "2023-01-01",
    exchange_id: str = "coinbase",
    limit_per_call: int = 1000,
) -> pd.DataFrame:
    """Descarga velas históricas públicas. No necesita claves de API."""
    try:
        import ccxt  # importación perezosa: ccxt es opcional
    except ImportError as exc:  # pragma: no cover
        raise ImportError("Instala ccxt: pip install ccxt") from exc

    exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
    since_ms = exchange.parse8601(f"{since}T00:00:00Z")
    rows: list[list] = []
    while True:
        batch = exchange.fetch_ohlcv(symbol, timeframe, since=since_ms, limit=limit_per_call)
        if not batch:
            break
        rows.extend(batch)
        since_ms = batch[-1][0] + 1
        if len(batch) < limit_per_call:
            break

    df = pd.DataFrame(rows, columns=["timestamp", *COLUMNS])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.drop_duplicates("timestamp").set_index("timestamp").sort_index()


_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}


def timeframe_to_timedelta(tf: str | pd.Timedelta) -> pd.Timedelta:
    """Convierte '1m', '5m', '1h', '1d' (formato ccxt) en Timedelta."""
    if isinstance(tf, pd.Timedelta):
        return tf
    m = re.fullmatch(r"(\d+)([smhdw])", tf)
    if not m:
        raise ValueError(f"Timeframe no válido: {tf!r} (usa 1m, 5m, 1h, 1d...)")
    return pd.Timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})


def fetch_recent(symbol: str, timeframe: str = "1m", bars: int = 200,
                 exchange_id: str = "coinbase") -> pd.DataFrame:
    """Últimas N velas, para precalentar indicadores antes del modo en vivo."""
    since = pd.Timestamp.now(tz="UTC") - timeframe_to_timedelta(timeframe) * (bars + 1)
    import ccxt

    exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
    raw = exchange.fetch_ohlcv(symbol, timeframe, since=int(since.timestamp() * 1000),
                               limit=min(bars + 1, 300))
    df = pd.DataFrame(raw, columns=["timestamp", *COLUMNS])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.set_index("timestamp").sort_index()


def synthetic(
    n: int = 2000,
    start_price: float = 30_000.0,
    drift: float = 0.0,
    volatility: float = 0.006,
    seed: int | None = 42,
    freq: str = "1h",
) -> pd.DataFrame:
    """Genera precios con un paseo aleatorio geométrico.

    Útil para practicar: con drift=0 no hay ventaja real que explotar, así que
    una estrategia que "gana" aquí probablemente está sobreajustada o tiene un bug.
    """
    rng = np.random.default_rng(seed)
    returns = rng.normal(drift, volatility, n)
    close = start_price * np.exp(np.cumsum(returns))
    open_ = np.concatenate([[start_price], close[:-1]])
    spread = np.abs(rng.normal(0, volatility / 2, n)) * close
    high = np.maximum(open_, close) + spread
    low = np.minimum(open_, close) - spread
    volume = rng.lognormal(3, 0.5, n)
    index = pd.date_range("2024-01-01", periods=n, freq=freq, tz="UTC", name="timestamp")
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": volume},
        index=index,
    )
