"""Capa de riesgo.

Es la última palabra antes de ejecutar una orden: ninguna estrategia (ni la IA
en el futuro) puede saltársela. En producción vivirá en el servidor, junto al
motor de ejecución.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class RiskLimits:
    max_position_pct: float = 0.5      # fracción máxima del capital en una posición
    max_daily_loss_pct: float = 0.03   # pérdida diaria que bloquea nuevas entradas
    max_orders_per_day: int = 10
    stop_loss_pct: float | None = 0.05  # cierre forzado si la posición pierde esto
    # Volatilidad anual objetivo: si el mercado está muy agitado, la posición se
    # reduce para que el riesgo sea parecido en cualquier época. None = desactivado.
    target_vol_annual: float | None = None


@dataclass
class RiskManager:
    limits: RiskLimits = field(default_factory=RiskLimits)
    _day: date | None = None
    _day_start_equity: float = 0.0
    _orders_today: int = 0
    log: list[str] = field(default_factory=list)

    def new_bar(self, day: date, equity: float) -> None:
        if day != self._day:
            self._day = day
            self._day_start_equity = equity
            self._orders_today = 0

    def daily_loss_pct(self, equity: float) -> float:
        if self._day_start_equity <= 0:
            return 0.0
        return max(0.0, 1 - equity / self._day_start_equity)

    def can_open(self, equity: float) -> bool:
        if self._orders_today >= self.limits.max_orders_per_day:
            self.log.append(f"{self._day}: bloqueado, límite de órdenes diarias")
            return False
        if self.daily_loss_pct(equity) >= self.limits.max_daily_loss_pct:
            self.log.append(f"{self._day}: bloqueado, pérdida diaria máxima alcanzada")
            return False
        return True

    def can_close(self) -> bool:
        # Cerrar siempre está permitido: reduce el riesgo.
        return True

    def position_size(self, equity: float, price: float,
                      realized_vol_annual: float | None = None) -> float:
        """Cantidad del activo a comprar respetando el tamaño máximo y, si está
        configurado, el objetivo de volatilidad."""
        frac = self.limits.max_position_pct
        tv = self.limits.target_vol_annual
        if tv is not None and realized_vol_annual and realized_vol_annual > 0:
            frac = min(frac, tv / realized_vol_annual)
        return (equity * frac) / price

    def stop_hit(self, entry_price: float, low_price: float) -> bool:
        sl = self.limits.stop_loss_pct
        return sl is not None and low_price <= entry_price * (1 - sl)

    def stop_price(self, entry_price: float) -> float:
        assert self.limits.stop_loss_pct is not None
        return entry_price * (1 - self.limits.stop_loss_pct)

    def record_order(self) -> None:
        self._orders_today += 1
