"""Configuración del bot.

Todo tiene un valor por defecto sensato (el de research/INFORME.md). Se puede
cambiar con variables de entorno BOT_<NOMBRE>, normalmente desde el archivo .env.
Ejemplo: BOT_PAPER_CAPITAL=5000
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields
from pathlib import Path

LIVE_CONFIRM_TEXT = "si-dinero-real"


@dataclass
class Config:
    # Modo: "paper" simula con precios reales; "live" opera con dinero real.
    mode: str = "paper"
    exchange: str = "kraken"
    symbol: str = "BTC/USD"
    timeframe: str = "4h"

    # Estrategia elegida en la investigación
    strategy: str = "sma_trend"
    sma_window: int = 300
    sma_band: float = 0.02

    # Capital
    paper_capital: float = 10_000.0
    max_live_capital: float = 0.0   # en live: USD máximos que el bot puede usar
    paper_fee_pct: float = 0.008    # comisión simulada (taker de Kraken, conservador)
    paper_slippage_pct: float = 0.0005

    # Capa de riesgo
    max_position_pct: float = 1.0
    target_vol_annual: float = 0.5
    stop_loss_pct: float = 0.15
    max_daily_loss_pct: float = 0.10
    max_orders_per_day: int = 4
    max_drawdown_halt_pct: float = 0.50
    min_order_usd: float = 10.0

    # Funcionamiento
    poll_seconds: int = 60
    db_path: str = "data/bot.sqlite"
    daily_summary_hour_utc: int = 13  # 9:00 en Miami en horario de verano, 8:00 en invierno

    # Telegram (opcional)
    telegram_token: str = ""
    telegram_chat_id: str = ""

    # Avisos push al iPhone (opcional, GUIA.md paso 5d). La clave .p8 vive solo en la Mac.
    apns_key_file: str = ""
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_topic: str = "com.robertomejias.botbtc"

    # Laboratorio de estrategias en papel (tradingbot-lab)
    lab_db_path: str = "data/lab.sqlite"
    lab_funding_8h: float = 0.0001   # funding supuesto de perpetuos (≈ media histórica)

    # Vigilancia: aviso si el bot o el laboratorio no dan señales de vida
    stale_minutes: int = 10

    # Claves del exchange (solo modo live)
    api_key: str = ""
    api_secret: str = ""
    live_confirm: str = ""

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Config":
        env = dict(os.environ if env is None else env)
        aliases = {  # nombres cortos ya usados en .env.example
            "telegram_token": "TELEGRAM_BOT_TOKEN",
            "telegram_chat_id": "TELEGRAM_CHAT_ID",
            "api_key": "EXCHANGE_API_KEY",
            "api_secret": "EXCHANGE_API_SECRET",
        }
        values = {}
        for f in fields(cls):
            raw = env.get(f"BOT_{f.name.upper()}", env.get(aliases.get(f.name, ""), None))
            if raw is None or raw == "":
                continue
            default = f.default
            if isinstance(default, bool):
                values[f.name] = raw.lower() in ("1", "true", "si", "sí", "yes")
            elif isinstance(default, int):
                values[f.name] = int(raw)
            elif isinstance(default, float):
                values[f.name] = float(raw)
            else:
                values[f.name] = raw
        return cls(**values)

    def validate(self) -> None:
        if self.mode not in ("paper", "live"):
            raise ValueError("BOT_MODE debe ser 'paper' o 'live'")
        if self.mode == "live":
            if self.live_confirm != LIVE_CONFIRM_TEXT:
                raise ValueError(
                    f"Modo live bloqueado. Para operar con dinero real pon "
                    f"BOT_LIVE_CONFIRM={LIVE_CONFIRM_TEXT} en .env")
            if not self.api_key or not self.api_secret:
                raise ValueError("Faltan EXCHANGE_API_KEY / EXCHANGE_API_SECRET")
            if self.max_live_capital <= 0:
                raise ValueError("Define BOT_MAX_LIVE_CAPITAL (USD máximos para el bot)")
        if not 0 < self.max_position_pct <= 1:
            raise ValueError("BOT_MAX_POSITION_PCT debe estar entre 0 y 1 (sin apalancamiento)")
        if self.stale_minutes < 2:
            raise ValueError("BOT_STALE_MINUTES debe ser al menos 2")
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.lab_db_path).parent.mkdir(parents=True, exist_ok=True)

    def public_dict(self) -> dict:
        """Configuración sin secretos, para logs y dashboard."""
        hidden = {"telegram_token", "api_key", "api_secret", "apns_key_file"}
        return {f.name: ("***" if f.name in hidden and getattr(self, f.name) else
                         getattr(self, f.name)) for f in fields(self)}
