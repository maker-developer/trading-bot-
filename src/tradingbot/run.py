"""Arranque del bot 24/7.

  tradingbot-run                 # bucle continuo (modo papel por defecto)
  tradingbot-run --once          # un solo ciclo y sale (para probar)
  tradingbot-run --status        # muestra el estado guardado
  tradingbot-run --pause / --resume
  tradingbot-run --reset-halt    # reactivar tras una parada por caída máxima
  tradingbot-run --reset-paper   # borrar la simulación y empezar de cero
"""

from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .brokers import LiveBroker, PaperBroker
from .config import Config
from .data import ccxt_client
from .engine import Engine
from .live import load_dotenv
from .notifier import MultiNotifier, Notifier
from .push import ApnsSender, PushNotifier
from .store import Store

log = logging.getLogger("tradingbot")


def setup_logging(db_path: str, filename: str = "bot.log") -> None:
    log_file = Path(db_path).with_name(filename)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (logging.StreamHandler(sys.stdout),
              RotatingFileHandler(log_file, maxBytes=5_000_000, backupCount=3)):
        h.setFormatter(fmt)
        root.addHandler(h)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def make_exchange(cfg: Config):
    params = {}
    if cfg.mode == "live":
        params.update(apiKey=cfg.api_key, secret=cfg.api_secret)
    return ccxt_client(cfg.exchange, **params)


def build_notifier(cfg: Config, prefix: str = "") -> MultiNotifier:
    """Telegram (si está configurado) + avisos push a los iPhones registrados.
    Los iPhones se guardan en la base del bot principal; el laboratorio la lee."""
    telegram = Notifier(cfg.telegram_token, cfg.telegram_chat_id, prefix=prefix)
    sender = ApnsSender.from_config(cfg)
    push = PushNotifier(sender, Store(cfg.db_path)) if sender else None
    return MultiNotifier(telegram, push)


def build(cfg: Config) -> Engine:
    store = Store(cfg.db_path)
    exchange = make_exchange(cfg)
    if cfg.mode == "live":
        broker = LiveBroker(exchange, cfg.symbol, store, cfg.max_live_capital)
    else:
        broker = PaperBroker(store, cfg.paper_capital, cfg.paper_fee_pct, cfg.paper_slippage_pct)
    prefix = "[PAPEL] " if cfg.mode == "paper" else "[REAL] "
    return Engine(cfg, exchange, broker, store, build_notifier(cfg, prefix))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Bot de trading 24/7 (BTC spot, sin apalancamiento)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--once", action="store_true", help="Un ciclo y salir")
    g.add_argument("--status", action="store_true")
    g.add_argument("--pause", action="store_true")
    g.add_argument("--resume", action="store_true")
    g.add_argument("--reset-halt", action="store_true")
    g.add_argument("--reset-paper", action="store_true")
    p.add_argument("--env", default=".env", help="Archivo de configuración")
    args = p.parse_args(argv)

    load_dotenv(args.env)
    cfg = Config.from_env()
    try:
        cfg.validate()
    except ValueError as exc:
        sys.exit(f"Configuración no válida: {exc}")

    if args.reset_paper:
        if cfg.mode != "paper":
            sys.exit("--reset-paper solo funciona en modo papel")
        for suffix in ("", "-wal", "-shm"):
            Path(cfg.db_path + suffix).unlink(missing_ok=True)
        print("Simulación borrada. El próximo arranque empieza con "
              f"{cfg.paper_capital:,.0f} USD.")
        return

    setup_logging(cfg.db_path)
    log.info("Configuración: %s", cfg.public_dict())
    engine = build(cfg)

    if args.status:
        print(engine.status_text())
        return
    if args.pause or args.resume:
        engine.handle_command("/pausa" if args.pause else "/reanudar")
        return
    if args.reset_halt:
        cash, qty = engine.broker.balances()
        price = (engine.store.get("market") or {}).get("price") or 0
        engine.store.set("halted", False)
        engine.store.set("peak_equity", cash + qty * price)
        engine._event("info", "Parada reiniciada manualmente.", notify=True)
        return
    if args.once:
        engine.step()
        print(engine.status_text())
        return
    try:
        engine.run_forever()
    except KeyboardInterrupt:
        engine._event("info", "Bot detenido por el usuario.", notify=True)


if __name__ == "__main__":
    main()
