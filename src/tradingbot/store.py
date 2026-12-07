"""Persistencia en SQLite: estado, operaciones, curva de capital y eventos.

Si el bot se reinicia, retoma desde aquí. El dashboard lee la misma base.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS equity (
    ts TEXT NOT NULL, price REAL, cash REAL, qty REAL, equity REAL);
CREATE TABLE IF NOT EXISTS fills (
    ts TEXT NOT NULL, side TEXT, qty REAL, price REAL, fee REAL, reason TEXT,
    mode TEXT, order_id TEXT);
CREATE TABLE IF NOT EXISTS events (ts TEXT NOT NULL, level TEXT, message TEXT);
CREATE INDEX IF NOT EXISTS equity_ts ON equity(ts);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str) -> None:
        self.path = path
        self.db = sqlite3.connect(path, timeout=30, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")  # el dashboard lee mientras el bot escribe
        self.db.executescript(SCHEMA)
        self.db.commit()

    # --- estado clave/valor ---
    def get(self, key: str, default: Any = None) -> Any:
        row = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row[0])

    def set(self, key: str, value: Any) -> None:
        self.db.execute("INSERT INTO kv(key, value) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, json.dumps(value, default=str)))
        self.db.commit()

    # --- registros ---
    def add_equity(self, ts: str, price: float, cash: float, qty: float) -> None:
        self.db.execute("INSERT INTO equity VALUES (?,?,?,?,?)",
                        (ts, price, cash, qty, cash + qty * price))
        self.db.commit()

    def add_fill(self, ts: str, side: str, qty: float, price: float, fee: float,
                 reason: str, mode: str, order_id: str | None = None) -> None:
        self.db.execute("INSERT INTO fills VALUES (?,?,?,?,?,?,?,?)",
                        (ts, side, qty, price, fee, reason, mode, order_id))
        self.db.commit()

    def add_event(self, level: str, message: str, ts: str | None = None) -> None:
        self.db.execute("INSERT INTO events VALUES (?,?,?)", (ts or now_iso(), level, message))
        self.db.commit()

    # --- lectura (dashboard) ---
    def frame(self, table: str, limit: int | None = None) -> pd.DataFrame:
        if table not in ("equity", "fills", "events"):
            raise ValueError(table)
        q = f"SELECT * FROM {table} ORDER BY ts"
        if limit:
            q = f"SELECT * FROM (SELECT * FROM {table} ORDER BY ts DESC LIMIT {int(limit)}) ORDER BY ts"
        df = pd.read_sql_query(q, self.db)
        if len(df):
            df["ts"] = pd.to_datetime(df["ts"], utc=True, format="ISO8601")
        return df

    def close(self) -> None:
        self.db.close()
