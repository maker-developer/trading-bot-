"""Laboratorio: varias estrategias en paralelo, en papel y con precios reales.

Cada estrategia tiene su propio capital simulado (BOT_PAPER_CAPITAL) y una o
varias "carteras" (sleeves). Una vez al día, tras el cierre de la vela diaria de
Kraken (00:00 UTC), calcula los pesos objetivo con el MISMO código que la
investigación (tradingbot.portfolio) y rebalancea. Entre revisiones valora todo a
precio de mercado cada minuto, cobra el funding de los perpetuos y vigila la
liquidación de las estrategias apalancadas.

Nunca envía órdenes reales: no existe ningún camino a dinero real aquí. Sirve para
comprobar en vivo, durante semanas, qué estrategia de research/INFORME_V2.md
funciona mejor antes de plantear usarla.

  tradingbot-lab            # bucle continuo
  tradingbot-lab --once     # un ciclo y salir
  tradingbot-lab --status   # clasificación actual
  tradingbot-lab --reset    # borrar el laboratorio y empezar de cero
"""

from __future__ import annotations

import argparse
import logging
import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import pandas as pd

from .portfolio import PortfolioParams, target_weights
from .store import Store

log = logging.getLogger(__name__)

KRAKEN_UNIVERSE = ("BTC/USD", "ETH/USD", "SOL/USD", "XRP/USD", "ADA/USD", "DOGE/USD",
                   "LTC/USD", "LINK/USD", "AVAX/USD", "DOT/USD", "BCH/USD")

# (comisión por lado, deslizamiento). Spot: órdenes límite "post-only" de Kraken Pro
# (0,40 % maker). Perpetuos regulados en EE. UU.: 0,10 % por lado, caso prudente.
COSTS = {"spot_maker": (0.004, 0.0005), "perp": (0.001, 0.0005)}
MAINTENANCE = 0.05   # margen de mantenimiento supuesto para perpetuos


@dataclass(frozen=True)
class Sleeve:
    name: str
    weight: float                 # fracción del capital de la estrategia
    symbols: tuple[str, ...]
    params: PortfolioParams
    venue: str = "spot"           # "spot" (sin préstamo ni cortos) o "perp"

    @property
    def cost_key(self) -> str:
        return "perp" if self.venue == "perp" else "spot_maker"


@dataclass(frozen=True)
class StrategySpec:
    id: str
    name: str
    summary: str
    risk: str                     # bajo / medio / alto / muy alto
    sleeves: tuple[Sleeve, ...]
    halt_drawdown: float = 0.5    # se cierra todo si cae esto desde su máximo


_BASE = PortfolioParams(target_vol=0.5, rebalance_every=1)
_SMA = replace(_BASE, signal="sma", sma_days=50, sma_band=0.02)
_LS = replace(_BASE, long_only=False, short_threshold=0.3)
_BTC = ("BTC/USD",)

STRATEGIES: dict[str, StrategySpec] = {s.id: s for s in (
    StrategySpec(
        "combinada", "Combinada (recomendada)",
        "50 % tendencia BTC + 50 % largo/corto en 11 monedas. En la investigación "
        "ningún año bajó más de un 8 %, a cambio de ganar menos en años muy alcistas.",
        "medio",
        (Sleeve("BTC tendencia", 0.5, _BTC, _SMA),
         Sleeve("Largo/corto", 0.5, KRAKEN_UNIVERSE, _LS, "perp"))),
    StrategySpec(
        "tendencia_btc", "Tendencia BTC (votación)",
        "Solo BTC. 21 indicadores de tendencia votan; invierte según la mayoría. "
        "No depende de acertar un único parámetro.",
        "medio",
        (Sleeve("BTC", 1.0, _BTC, _BASE),)),
    StrategySpec(
        "multimoneda", "Multimoneda",
        "La misma votación en las 11 monedas principales de Kraken, solo compras. "
        "Reparte el riesgo; brilla cuando las altcoins suben.",
        "medio",
        (Sleeve("11 monedas", 1.0, KRAKEN_UNIVERSE, _BASE),)),
    StrategySpec(
        "largo_corto", "Largo/corto",
        "Compra lo que sube y vende en corto lo que cae claramente (perpetuos). "
        "Ganó en 2018 y 2022, pero casi nada en 2023-2026.",
        "alto",
        (Sleeve("Largo/corto", 1.0, KRAKEN_UNIVERSE, _LS, "perp"),)),
    StrategySpec(
        "combinada_x15", "Combinada ×1,5",
        "La combinada con 1,5 veces de apalancamiento: más rendimiento esperado y "
        "caídas proporcionalmente mayores.",
        "alto",
        (Sleeve("BTC tendencia ×1,5", 0.5, _BTC,
                replace(_SMA, target_vol=0.75, max_gross=1.5), "perp"),
         Sleeve("Largo/corto ×1,5", 0.5, KRAKEN_UNIVERSE,
                replace(_LS, target_vol=0.75, max_gross=1.5), "perp")),
        halt_drawdown=0.6),
    StrategySpec(
        "btc_x2", "BTC ×2 (alto riesgo)",
        "La estrategia del bot principal con el doble de exposición. En 2018-2022 "
        "llegó a caer un 75 %: está aquí para ver el riesgo, no para usarla.",
        "muy alto",
        (Sleeve("BTC ×2", 1.0, _BTC, replace(_SMA, target_vol=1.0, max_gross=2.0), "perp"),),
        halt_drawdown=0.7),
)}


# ----------------------------------------------------------------- almacenamiento
LAB_SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_equity (
    ts TEXT NOT NULL, strategy TEXT NOT NULL, equity REAL, gross REAL, net REAL, btc REAL);
CREATE TABLE IF NOT EXISTS lab_fills (
    ts TEXT NOT NULL, strategy TEXT, sleeve TEXT, symbol TEXT, side TEXT, qty REAL,
    price REAL, fee REAL, reason TEXT);
CREATE INDEX IF NOT EXISTS lab_equity_st ON lab_equity(strategy, ts);
"""


class LabStore(Store):
    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.db.executescript(LAB_SCHEMA)
        self.db.commit()

    def add_lab_equity(self, ts: str, strategy: str, equity: float, gross: float,
                       net: float, btc: float | None = None) -> None:
        self.db.execute("INSERT INTO lab_equity VALUES (?,?,?,?,?,?)",
                        (ts, strategy, equity, gross, net, btc))
        self.db.commit()

    def add_lab_fill(self, ts, strategy, sleeve, symbol, side, qty, price, fee, reason) -> None:
        self.db.execute("INSERT INTO lab_fills VALUES (?,?,?,?,?,?,?,?,?)",
                        (ts, strategy, sleeve, symbol, side, qty, price, fee, reason))
        self.db.commit()

    def lab_equity(self, strategy: str, since: str | None = None) -> pd.DataFrame:
        q, args = "SELECT ts, equity, gross, net, btc FROM lab_equity WHERE strategy=?", [strategy]
        if since:
            q += " AND ts >= ?"
            args.append(since)
        df = pd.read_sql_query(q + " ORDER BY ts", self.db, params=args)
        if len(df):
            df["ts"] = pd.to_datetime(df["ts"], utc=True, format="ISO8601")
        return df

    def lab_fills(self, strategy: str | None = None, limit: int = 100) -> pd.DataFrame:
        q, args = "SELECT * FROM lab_fills", []
        if strategy:
            q += " WHERE strategy=?"
            args.append(strategy)
        df = pd.read_sql_query(q + f" ORDER BY ts DESC LIMIT {int(limit)}", self.db, params=args)
        if len(df):
            df["ts"] = pd.to_datetime(df["ts"], utc=True, format="ISO8601")
        return df


# -------------------------------------------------------------------- precios
@dataclass
class Quote:
    bid: float
    ask: float
    last: float

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2


def validate_ticker(t: dict, ref: float | None, max_spread: float = 0.02,
                    max_jump: float = 0.5) -> Quote | None:
    """Descarta precios imposibles (horquilla invertida, saltos absurdos, ceros):
    un dato corrupto del exchange no debe provocar operaciones."""
    try:
        last = float(t.get("last") or t.get("close") or 0)
        bid = float(t.get("bid") or last)
        ask = float(t.get("ask") or last)
    except (TypeError, ValueError):
        return None
    if min(last, bid, ask) <= 0 or ask < bid or not np.isfinite([last, bid, ask]).all():
        return None
    if (ask - bid) / last > max_spread:
        return None
    if ref and abs(last / ref - 1) > max_jump:
        return None
    return Quote(bid, ask, last)


# ----------------------------------------------------------------- laboratorio
def sleeve_value(sl: dict, prices: dict[str, float]) -> tuple[float, float, float]:
    """(capital, exposición bruta, exposición neta) de una cartera."""
    gross = net = 0.0
    for sym, qty in sl["pos"].items():
        v = qty * prices.get(sym, 0.0)
        gross += abs(v)
        net += v
    return sl["cash"] + net, gross, net


def strategy_value(st: dict, prices: dict[str, float]) -> tuple[float, float, float]:
    eq = gross = net = 0.0
    for sl in st["sleeves"].values():
        e, g, n = sleeve_value(sl, prices)
        eq, gross, net = eq + e, gross + g, net + n
    return eq, gross, net


def utcnow() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


@dataclass
class Lab:
    market: object                     # cliente ccxt (solo datos públicos)
    store: LabStore
    capital: float = 10_000.0
    specs: dict[str, StrategySpec] = field(default_factory=lambda: dict(STRATEGIES))
    notify: Callable[[str], None] = lambda msg: None
    clock: Callable[[], pd.Timestamp] = utcnow
    funding_8h: float = 0.0001         # largos pagan, cortos cobran (media histórica)
    equity_every: pd.Timedelta = pd.Timedelta(minutes=15)
    candle_limit: int = 720

    def __post_init__(self) -> None:
        self._last_equity: pd.Timestamp | None = None
        for sid, spec in self.specs.items():
            if self.store.get(f"lab:{sid}") is None:
                self.store.set(f"lab:{sid}", self._new_state(spec))

    # ----- estado
    def _new_state(self, spec: StrategySpec) -> dict:
        return {"sleeves": {s.name: {"cash": self.capital * s.weight, "pos": {}}
                            for s in spec.sleeves},
                "start": self.capital, "peak": self.capital, "halted": False,
                "started": self.clock().isoformat(), "last_rebalance": None,
                "targets": {}, "signals": {}, "last_funding": self.clock().isoformat()}

    def state(self, sid: str) -> dict:
        return self.store.get(f"lab:{sid}")

    def _save(self, sid: str, st: dict) -> None:
        self.store.set(f"lab:{sid}", st)

    @property
    def symbols(self) -> list[str]:
        return sorted({s for spec in self.specs.values() for sl in spec.sleeves for s in sl.symbols})

    sleeve_value = staticmethod(lambda sl, prices: sleeve_value(sl, prices))
    value = staticmethod(lambda st, prices: strategy_value(st, prices))

    # ----- datos de mercado
    def fetch_prices(self) -> dict[str, Quote]:
        raw = self.market.fetch_tickers(self.symbols)
        ref = self.store.get("lab_prices") or {}
        quotes = {}
        for sym in self.symbols:
            q = validate_ticker(raw.get(sym) or {}, ref.get(sym))
            if q is None:
                if sym in raw:
                    self.store.add_event("riesgo", f"Laboratorio: precio de {sym} descartado "
                                         "por parecer erróneo", ts=self.clock().isoformat())
                continue
            quotes[sym] = q
        self.store.set("lab_prices", {**ref, **{s: q.last for s, q in quotes.items()}})
        self.store.set("lab_quotes", {s: [q.bid, q.ask, q.last] for s, q in quotes.items()})
        return quotes

    def daily_closes(self) -> pd.DataFrame:
        """Cierres diarios de todas las monedas, solo velas ya cerradas."""
        now = self.clock()
        cols = {}
        for sym in self.symbols:
            try:
                raw = self.market.fetch_ohlcv(sym, "1d", limit=self.candle_limit)
            except Exception as exc:  # una moneda caída no bloquea a las demás
                log.warning("Velas de %s no disponibles: %s", sym, exc)
                continue
            df = pd.DataFrame(raw, columns=["ts", "o", "h", "l", "c", "v"])
            df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
            df = df.drop_duplicates("ts").set_index("ts").sort_index()
            df = df[df.index + pd.Timedelta(days=1) <= now]
            if len(df):
                cols[sym] = df["c"].astype(float)
        return pd.DataFrame(cols).sort_index()

    # ----- ciclo
    def step(self) -> None:
        now = self.clock()
        quotes = self.fetch_prices()
        prices = self.store.get("lab_prices") or {}
        if self.store.get("lab_bench") is None and "BTC/USD" in prices:
            self.store.set("lab_bench", {"ts": now.isoformat(), "btc": prices["BTC/USD"]})
        self._accrue_and_guard(now, quotes, prices)
        day = now.normalize()
        if self.store.get("lab_last_day") != str(day.date()):
            closes = self.daily_closes()
            if len(closes) and closes.index[-1] >= day - pd.Timedelta(days=1):
                self.rebalance(closes, quotes, prices)
                self.store.set("lab_last_day", str(day.date()))
            else:
                self.store.add_event("riesgo", "Laboratorio: vela diaria aún no disponible; "
                                     "se reintentará", ts=now.isoformat())
        if self._last_equity is None or now - self._last_equity >= self.equity_every:
            for sid in self.specs:
                eq, gross, net = self.value(self.state(sid), prices)
                self.store.add_lab_equity(now.isoformat(), sid, eq, gross, net,
                                          prices.get("BTC/USD"))
            self._last_equity = now
        self.store.set("lab_last_step", now.isoformat())

    def _accrue_and_guard(self, now: pd.Timestamp, quotes: dict[str, Quote],
                          prices: dict[str, float]) -> None:
        for sid, spec in self.specs.items():
            st = self.state(sid)
            if st["halted"]:
                continue
            last = pd.Timestamp(st.get("last_funding") or now)
            hours = max(0.0, (now - last).total_seconds() / 3600)
            venues = {s.name: s.venue for s in spec.sleeves}
            for name, sl in st["sleeves"].items():
                if venues.get(name) != "perp" or not sl["pos"]:
                    continue
                notional = sum(q * prices.get(s, 0.0) for s, q in sl["pos"].items())
                sl["cash"] -= notional * self.funding_8h * hours / 8
                e, g, _ = self.sleeve_value(sl, prices)
                if g > 0 and e <= g * MAINTENANCE:
                    self._close_all(sid, st, name, quotes, "liquidación")
                    st["halted"] = True
                    self._event("riesgo", f"💥 {spec.name}: liquidación de «{name}». "
                                "La estrategia queda parada.", notify=True)
            st["last_funding"] = now.isoformat()
            eq, _, _ = self.value(st, prices)
            st["peak"] = max(st["peak"], eq)
            if not st["halted"] and eq <= st["peak"] * (1 - spec.halt_drawdown):
                for name in list(st["sleeves"]):
                    self._close_all(sid, st, name, quotes, "parada")
                st["halted"] = True
                self._event("riesgo", f"⛔ {spec.name}: cayó {spec.halt_drawdown:.0%} desde "
                            "su máximo. Cierra todo y se detiene.", notify=True)
            self._save(sid, st)

    def rebalance(self, closes: pd.DataFrame, quotes: dict[str, Quote],
                  prices: dict[str, float]) -> None:
        now = self.clock().isoformat()
        cache: dict[tuple, pd.Series] = {}
        for sid, spec in self.specs.items():
            st = self.state(sid)
            if st["halted"]:
                continue
            # Cada mes se reparte el capital entre carteras según sus pesos
            month = self.clock().strftime("%Y-%m")
            if len(spec.sleeves) > 1 and st.get("sleeve_month") != month:
                total, _, _ = self.value(st, prices)
                for s in spec.sleeves:
                    e, _, _ = self.sleeve_value(st["sleeves"][s.name], prices)
                    st["sleeves"][s.name]["cash"] += total * s.weight - e
                st["sleeve_month"] = month
            for s in spec.sleeves:
                syms = [x for x in s.symbols if x in closes.columns]
                key = (tuple(syms), s.params)
                if key not in cache:
                    w = target_weights(closes[syms], s.params) if syms else pd.DataFrame()
                    cache[key] = w.iloc[-1] if len(w) else pd.Series(dtype=float)
                target = cache[key]
                st["targets"][s.name] = {k: round(float(v), 4) for k, v in target.items()}
                self._trade_to(sid, st, s, target, quotes, prices)
            st["last_rebalance"] = now
            self._save(sid, st)
        # Señal de cada moneda (para la app): media de votos de tendencia
        from .portfolio import bars_per_day, trend_signal

        bpd = bars_per_day(closes.index)
        self.store.set("lab_signals", {
            c: round(float(trend_signal(closes[c].dropna(), bpd).iloc[-1]), 3)
            for c in closes.columns if closes[c].notna().sum() > 30})
        self.store.set("lab_last_rebalance", now)

    def _trade_to(self, sid: str, st: dict, s: Sleeve, target: pd.Series,
                  quotes: dict[str, Quote], prices: dict[str, float]) -> None:
        sl = st["sleeves"][s.name]
        fee, slip = COSTS[s.cost_key]
        equity, _, _ = self.sleeve_value(sl, prices)
        if equity <= 0:
            return
        band = s.params.rebalance_band
        # Primero ventas (liberan efectivo en spot), luego compras
        orders = []
        for sym in s.symbols:
            q = quotes.get(sym)
            if q is None:
                continue  # sin precio fiable hoy: no se toca esa moneda
            w_now = sl["pos"].get(sym, 0.0) * q.last / equity
            w_tgt = float(target.get(sym, 0.0)) if sym in target.index else w_now
            if not np.isfinite(w_tgt):
                continue
            if s.venue == "spot":
                w_tgt = max(0.0, w_tgt)
            flip = np.sign(w_tgt) != np.sign(w_now) and abs(w_tgt - w_now) > 1e-9
            if abs(w_tgt - w_now) > band or flip or (w_tgt == 0 and w_now != 0):
                orders.append((sym, (w_tgt - w_now) * equity, q))
        for sym, usd, q in sorted(orders, key=lambda o: o[1]):
            if usd > 0:
                price = q.ask * (1 + slip)
                if s.venue == "spot":
                    usd = min(usd, sl["cash"] / (1 + fee))
                    if usd < 10:
                        continue
            else:
                price = q.bid * (1 - slip)
            qty = usd / price
            cost = abs(usd) * fee
            sl["cash"] -= usd + cost
            new = sl["pos"].get(sym, 0.0) + qty
            if abs(new * price) < 1:
                sl["pos"].pop(sym, None)
            else:
                sl["pos"][sym] = new
            self.store.add_lab_fill(self.clock().isoformat(), sid, s.name, sym,
                                    "buy" if qty > 0 else "sell", abs(qty), price, cost,
                                    "rebalanceo")

    def _close_all(self, sid: str, st: dict, sleeve: str, quotes: dict[str, Quote],
                   reason: str) -> None:
        spec = self.specs[sid]
        venue = {s.name: s for s in spec.sleeves}[sleeve]
        fee, slip = COSTS[venue.cost_key]
        sl = st["sleeves"][sleeve]
        prices = self.store.get("lab_prices") or {}
        for sym, qty in list(sl["pos"].items()):
            q = quotes.get(sym)
            ref = prices.get(sym, 0.0)
            price = ((q.bid * (1 - slip)) if qty > 0 else (q.ask * (1 + slip))) if q else ref
            sl["cash"] += qty * price - abs(qty * price) * fee
            self.store.add_lab_fill(self.clock().isoformat(), sid, sleeve, sym,
                                    "sell" if qty > 0 else "buy", abs(qty), price,
                                    abs(qty * price) * fee, reason)
        sl["pos"] = {}

    def _event(self, level: str, msg: str, notify: bool = False) -> None:
        getattr(log, "warning" if level == "riesgo" else "info")(msg)
        self.store.add_event(level, msg, ts=self.clock().isoformat())
        if notify:
            self.notify(msg)

    def reset_strategy(self, sid: str) -> None:
        self._save(sid, self._new_state(self.specs[sid]))
        self._event("info", f"Laboratorio: «{self.specs[sid].name}» reiniciada desde cero.")

    # ----- resumen
    def leaderboard(self) -> list[dict]:
        prices = self.store.get("lab_prices") or {}
        rows = []
        for sid, spec in self.specs.items():
            st = self.state(sid)
            eq, gross, net = self.value(st, prices)
            rows.append({"id": sid, "name": spec.name, "equity": eq,
                         "pnl_pct": (eq / st["start"] - 1) * 100,
                         "drawdown_pct": (eq / max(st["peak"], eq) - 1) * 100,
                         "gross": gross / eq if eq > 0 else 0.0,
                         "net": net / eq if eq > 0 else 0.0, "halted": st["halted"]})
        return sorted(rows, key=lambda r: r["pnl_pct"], reverse=True)

    def run_forever(self, poll_seconds: int = 60, sleep=time.sleep) -> None:
        self._event("info", f"🧪 Laboratorio iniciado: {len(self.specs)} estrategias en papel.")
        backoff = poll_seconds
        while True:
            try:
                self.step()
                backoff = poll_seconds
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # red, exchange en mantenimiento...
                log.exception("Error en el laboratorio")
                self.store.add_event("error", f"Laboratorio: {type(exc).__name__}: {exc}",
                                     ts=self.clock().isoformat())
                backoff = min(backoff * 2, 900)
            sleep(backoff)


def main(argv: list[str] | None = None) -> None:
    from .config import Config
    from .data import ccxt_client
    from .live import load_dotenv
    from .run import build_notifier, setup_logging

    p = argparse.ArgumentParser(description="Laboratorio de estrategias en papel")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true")
    g.add_argument("--status", action="store_true")
    g.add_argument("--reset", action="store_true", help="Borrar el laboratorio")
    p.add_argument("--env", default=".env")
    args = p.parse_args(argv)
    load_dotenv(args.env)
    cfg = Config.from_env()
    cfg.validate()
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(cfg.lab_db_path + suffix).unlink(missing_ok=True)
        print("Laboratorio borrado.")
        return
    setup_logging(cfg.lab_db_path, "lab.log")
    store = LabStore(cfg.lab_db_path)
    notifier = build_notifier(cfg, prefix="[LAB] ")
    lab = Lab(ccxt_client(cfg.exchange), store, cfg.paper_capital,
              notify=notifier.send, funding_8h=cfg.lab_funding_8h)
    if args.status:
        for r in lab.leaderboard():
            print(f"{r['name']:<28} {r['equity']:>12,.2f}  {r['pnl_pct']:+7.2f} %  "
                  f"caída {r['drawdown_pct']:6.2f} %{'  PARADA' if r['halted'] else ''}")
        return
    if args.once:
        lab.step()
        for r in lab.leaderboard():
            print(f"{r['name']:<28} {r['equity']:>12,.2f}  {r['pnl_pct']:+7.2f} %")
        return
    try:
        lab.run_forever(cfg.poll_seconds)
    except KeyboardInterrupt:
        print("Detenido.")
    except sqlite3.Error as exc:
        sys.exit(f"Base de datos del laboratorio no disponible: {exc}")


if __name__ == "__main__":
    main()
