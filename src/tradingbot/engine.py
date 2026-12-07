"""Motor 24/7.

Cada `poll_seconds`:
1. Lee el precio actual (ticker) y los saldos.
2. Capa de riesgo continua: parada por caída máxima y stop de emergencia.
3. Si cerró una vela nueva: calcula la señal y, si toca, opera (pasando por
   la capa de riesgo).
4. Guarda capital, estado del mercado y eventos en SQLite; avisa por Telegram.

No hay IA en este camino: es código determinista.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import pandas as pd

from . import indicators as ind
from .backtest import annualized_volatility
from .brokers import Ticker
from .config import Config
from .data import timeframe_to_timedelta
from .lab import validate_ticker
from .notifier import Notifier
from .risk import RiskLimits, RiskManager
from .store import Store
from .strategy import STRATEGIES, SmaTrend, Strategy

log = logging.getLogger(__name__)


def build_strategy(cfg: Config) -> Strategy:
    if cfg.strategy == "sma_trend":
        return SmaTrend(window=cfg.sma_window, band=cfg.sma_band)
    return STRATEGIES[cfg.strategy]()


def utcnow() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


class Engine:
    EQUITY_EVERY = pd.Timedelta(minutes=5)

    def __init__(self, cfg: Config, market, broker, store: Store,
                 notifier: Notifier | None = None, strategy: Strategy | None = None,
                 clock: Callable[[], pd.Timestamp] = utcnow) -> None:
        self.cfg, self.market, self.broker, self.store = cfg, market, broker, store
        self.notifier = notifier or Notifier()
        self.strategy = strategy or build_strategy(cfg)
        self.clock = clock
        self.tf = timeframe_to_timedelta(cfg.timeframe)
        self.risk = RiskManager(RiskLimits(
            max_position_pct=cfg.max_position_pct,
            max_daily_loss_pct=cfg.max_daily_loss_pct,
            max_orders_per_day=cfg.max_orders_per_day,
            stop_loss_pct=cfg.stop_loss_pct or None,
            target_vol_annual=cfg.target_vol_annual or None,
        ))
        # Restaurar el estado diario de riesgo tras un reinicio
        day = store.get("risk_day")
        if day:
            self.risk._day = pd.Timestamp(day).date()
            self.risk._day_start_equity = float(store.get("risk_day_start_equity", 0))
            self.risk._orders_today = int(store.get("risk_orders_today", 0))
        store.set("mode", getattr(broker, "mode", "paper"))
        broker.clock = lambda: self.clock().isoformat(timespec="seconds")
        self._last_equity_ts: pd.Timestamp | None = None
        self._risk_log_seen = 0

    # ------------------------------------------------------------------ util
    def _event(self, level: str, msg: str, notify: bool = False) -> None:
        getattr(log, "warning" if level in ("riesgo", "error") else "info")(msg)
        self.store.add_event(level, msg, ts=self.clock().isoformat(timespec="seconds"))
        if notify:
            self.notifier.send(msg)

    def _save_risk_day(self) -> None:
        self.store.set("risk_day", str(self.risk._day))
        self.store.set("risk_day_start_equity", self.risk._day_start_equity)
        self.store.set("risk_orders_today", self.risk._orders_today)

    def _flush_risk_log(self) -> None:
        for msg in self.risk.log[self._risk_log_seen:]:
            self._event("riesgo", msg, notify=True)
        self._risk_log_seen = len(self.risk.log)

    def has_position(self, qty: float, price: float) -> bool:
        return qty * price >= self.cfg.min_order_usd

    def closed_candles(self) -> pd.DataFrame:
        raw = self.market.fetch_ohlcv(self.cfg.symbol, self.cfg.timeframe, limit=720)
        df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df.drop_duplicates("timestamp").set_index("timestamp").sort_index().astype(float)
        return df[df.index + self.tf <= self.clock()]  # la vela en curso no cuenta

    # ------------------------------------------------------------- acciones
    def _sell(self, ticker: Ticker, reason: str, urgent: bool) -> None:
        entry = self.store.get("entry_price")
        fill = self.broker.sell_all(ticker, reason, urgent=urgent)
        if fill is None:
            return
        self.risk.record_order()
        self._save_risk_day()
        self.store.set("entry_price", None)
        pnl = ""
        if entry:
            pct = (fill.price / float(entry) - 1) * 100
            pnl = f" | resultado {pct:+.2f} % antes de comisiones"
        self._event("operacion", f"🔴 VENTA {fill.qty:.6f} {self.cfg.symbol} a "
                    f"{fill.price:,.2f} ({reason}){pnl}", notify=True)

    def _buy(self, usd: float, ticker: Ticker, reason: str) -> None:
        fill = self.broker.buy(usd, ticker, reason)
        if fill is None:
            return
        self.risk.record_order()
        self._save_risk_day()
        self.store.set("entry_price", fill.price)
        stop = f" | stop {self.risk.stop_price(fill.price):,.2f}" if self.risk.limits.stop_loss_pct else ""
        self._event("operacion", f"🟢 COMPRA {fill.qty:.6f} {self.cfg.symbol} a "
                    f"{fill.price:,.2f} (≈{fill.qty * fill.price:,.0f} USD){stop}", notify=True)

    # ---------------------------------------------------------------- ciclo
    def _apply_overrides(self) -> None:
        """Ajustes de riesgo cambiados desde la app (ya validados por la API)."""
        from dataclasses import replace

        over = self.store.get("overrides") or {}
        if not over:
            return
        new = replace(self.risk.limits, **{k: float(v) for k, v in over.items()
                                           if hasattr(self.risk.limits, k)})
        if new != self.risk.limits:
            self.risk.limits = new
            log.info("Ajustes de riesgo aplicados: %s", over)

    def step(self) -> None:
        self._apply_overrides()
        now = self.clock()
        raw = self.market.fetch_ticker(self.cfg.symbol)
        ref = (self.store.get("market") or {}).get("price")
        if validate_ticker(raw, ref) is None:
            # Precio imposible (horquilla invertida, cero, salto > 50 %): no se opera con él.
            # No se actualiza last_step: si persiste, el vigilante avisará.
            self._event("riesgo", f"Precio de {self.cfg.symbol} descartado por parecer "
                        f"erróneo: {raw.get('bid')}/{raw.get('ask')} último {raw.get('last')}")
            return
        ticker = Ticker.from_ccxt(raw)
        price = ticker.last
        cash, qty = self.broker.balances()
        equity = cash + qty * price
        in_pos = self.has_position(qty, price)

        prev_day = self.risk._day
        self.risk.new_bar(now.date(), equity)
        if self.risk._day != prev_day:
            self._save_risk_day()

        halted = bool(self.store.get("halted", False))
        paused = bool(self.store.get("paused", False))

        # 1) Parada total por caída máxima desde el pico
        peak = max(float(self.store.get("peak_equity", equity)), equity)
        self.store.set("peak_equity", peak)
        dd = 1 - equity / peak if peak > 0 else 0.0
        if not halted and dd >= self.cfg.max_drawdown_halt_pct:
            self._event("riesgo", f"⛔ PARADA: el capital cayó {dd:.0%} desde su máximo. "
                        "El bot cierra la posición y deja de operar hasta revisión manual "
                        "(tradingbot-run --reset-halt).", notify=True)
            self.store.set("halted", True)
            halted = True
            if in_pos:
                self._sell(ticker, "halt", urgent=True)

        # 2) Stop de emergencia con el precio actual
        entry = self.store.get("entry_price")
        if in_pos and entry and self.risk.limits.stop_loss_pct and \
                ticker.bid <= self.risk.stop_price(float(entry)):
            self._sell(ticker, "stop_loss", urgent=True)
            self.store.set("wait_for_reset", True)

        # 3) Nueva vela cerrada: decidir
        candles = self.closed_candles()
        if len(candles):
            last_ts = candles.index[-1]
            stale = now - (last_ts + self.tf) > self.tf * 2
            if stale:
                # El exchange dejó de publicar velas: decidir con datos viejos sería a ciegas
                if not self.store.get("candles_stale"):
                    self._event("riesgo", f"⚠️ Velas de {self.cfg.symbol} atrasadas (última "
                                f"{last_ts:%d/%m %H:%M} UTC). El bot no decide hasta que vuelvan; "
                                "el stop sigue activo.", notify=True)
                self.store.set("candles_stale", True)
            else:
                if self.store.get("candles_stale"):
                    self._event("info", "Velas del exchange al día otra vez.")
                self.store.set("candles_stale", False)
                if str(last_ts) != self.store.get("last_candle"):
                    self._on_candle(candles, ticker, halted, paused)
                    self.store.set("last_candle", str(last_ts))
            self._save_market(candles, ticker)

        # 4) Registro
        cash, qty = self.broker.balances()
        if self._last_equity_ts is None or now - self._last_equity_ts >= self.EQUITY_EVERY:
            self.store.add_equity(now.isoformat(), price, cash, qty)
            self._last_equity_ts = now
        self.store.set("last_step", now.isoformat())
        self._flush_risk_log()

    def _on_candle(self, candles: pd.DataFrame, ticker: Ticker, halted: bool,
                   paused: bool) -> None:
        target = int(self.strategy.target_position(candles).iloc[-1])
        self.store.set("signal", target)
        cash, qty = self.broker.balances()
        in_pos = self.has_position(qty, ticker.last)
        equity = cash + qty * ticker.last

        if target == 0:
            self.store.set("wait_for_reset", False)
            if in_pos:
                self._sell(ticker, "signal", urgent=False)
            return

        if in_pos:
            return
        if halted:
            log.info("Señal de compra ignorada: bot en parada")
            return
        if paused:
            self._event("info", "Señal de compra ignorada: bot en pausa", notify=True)
            return
        if self.store.get("wait_for_reset", False):
            log.info("Señal de compra ignorada: esperando que la señal se reinicie tras un stop")
            return
        if not self.risk.can_open(equity):
            return
        vol = annualized_volatility(candles["close"]).iloc[-1]
        vol = None if pd.isna(vol) else float(vol)
        size = self.risk.position_size(equity, ticker.ask, vol)
        usd = min(size * ticker.ask, cash)
        if usd < self.cfg.min_order_usd:
            self._event("riesgo", f"Compra descartada: tamaño {usd:.2f} USD bajo el mínimo")
            return
        self._buy(usd, ticker, "signal")

    def _save_market(self, candles: pd.DataFrame, ticker: Ticker) -> None:
        close = candles["close"]
        sma = ind.sma(close, getattr(self.strategy, "window", 300)).iloc[-1]
        vol = annualized_volatility(close).iloc[-1]
        self.store.set("market", {
            "ts": self.clock().isoformat(),
            "price": ticker.last, "bid": ticker.bid, "ask": ticker.ask,
            "spread_bps": (ticker.ask - ticker.bid) / ticker.last * 10_000,
            "sma": None if pd.isna(sma) else float(sma),
            "vol_annual": None if pd.isna(vol) else float(vol),
            "last_candle": str(candles.index[-1]),
        })
        # Últimas velas con la media, para el gráfico del dashboard
        window = getattr(self.strategy, "window", 300)
        tail = pd.DataFrame({"close": close, "sma": ind.sma(close, window)}).tail(360)
        self.store.set("chart", {
            "ts": [str(t) for t in tail.index],
            "close": tail["close"].round(2).tolist(),
            "sma": [None if pd.isna(v) else round(float(v), 2) for v in tail["sma"]],
        })

    # ------------------------------------------------------------ comandos
    def status_text(self) -> str:
        m = self.store.get("market", {}) or {}
        cash, qty = self.broker.balances()
        price = m.get("price") or 0
        eq = cash + qty * price
        sig = {1: "comprado", 0: "fuera"}.get(self.store.get("signal"), "sin señal aún")
        flags = []
        if self.store.get("paused"):
            flags.append("EN PAUSA")
        if self.store.get("halted"):
            flags.append("PARADO POR RIESGO")
        sma = m.get("sma")
        return (f"📊 {self.cfg.symbol} {price:,.2f} | media {sma:,.0f}\n" if sma else
                f"📊 {self.cfg.symbol} {price:,.2f}\n") + (
            f"Modo {self.broker.mode} | señal: {sig}\n"
            f"Capital {eq:,.2f} USD (efectivo {cash:,.2f}, {qty:.6f} BTC)\n"
            f"{' | '.join(flags)}").strip()

    def handle_command(self, cmd: str) -> None:
        if cmd == "/pausa":
            self.store.set("paused", True)
            self._event("info", "⏸️ Pausa: no se abrirán posiciones nuevas "
                        "(las salidas y stops siguen activos).", notify=True)
        elif cmd == "/reanudar":
            self.store.set("paused", False)
            self._event("info", "▶️ Reanudado.", notify=True)
        elif cmd == "/estado":
            self.notifier.send(self.status_text())
        else:
            self.notifier.send("Comandos: /estado /pausa /reanudar")

    def daily_summary(self) -> None:
        today = self.clock().date().isoformat()
        if self.store.get("last_summary") == today:
            return
        if self.clock().hour < self.cfg.daily_summary_hour_utc:
            return
        self.store.set("last_summary", today)
        eq = self.store.frame("equity")
        change = ""
        if len(eq) > 1:
            day_ago = eq[eq["ts"] >= eq["ts"].iloc[-1] - pd.Timedelta(days=1)]
            first = day_ago["equity"].iloc[0]
            change = f"\n24 h: {(eq['equity'].iloc[-1] / first - 1) * 100:+.2f} %"
        self.notifier.send("☀️ Resumen diario\n" + self.status_text() + change)
        if self.clock().weekday() == 0:  # lunes: ¿quién va ganando?
            self.weekly_summary()

    def weekly_summary(self) -> None:
        from .report import build_report, weekly_message

        try:
            rep = build_report(self.cfg, 7, now=pd.Timestamp(self.clock()))
        except Exception:  # noqa: BLE001 — un resumen nunca debe parar el bot
            log.exception("No se pudo preparar el resumen semanal")
            return
        if rep["rows"]:
            self._event("info", weekly_message(rep), notify=True)

    # ----------------------------------------------------------------- loop
    def run_forever(self, sleep=time.sleep, max_steps: int | None = None) -> None:
        self._event("info", f"🤖 Bot iniciado en modo {self.broker.mode.upper()} | "
                    f"{self.cfg.exchange} {self.cfg.symbol} {self.cfg.timeframe} | "
                    f"{self.cfg.strategy}", notify=True)
        steps, backoff = 0, self.cfg.poll_seconds
        while max_steps is None or steps < max_steps:
            steps += 1
            try:
                for cmd in self.notifier.poll_commands():
                    self.handle_command(cmd)
                self.step()
                self.daily_summary()
                backoff = self.cfg.poll_seconds
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # red, exchange en mantenimiento, etc.
                log.exception("Error en el ciclo")
                self._event("error", f"{type(exc).__name__}: {exc}")
                self.notifier.error(f"Error: {type(exc).__name__}: {exc}")
                backoff = min(backoff * 2, 900)
            sleep(backoff)
