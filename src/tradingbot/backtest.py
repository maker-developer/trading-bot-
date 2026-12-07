"""Backtester por eventos, vela a vela.

Reglas para no engañarse:
- La decisión se toma al cierre de la vela t y se ejecuta en la apertura de t+1.
- Cada operación paga comisión y slippage.
- Toda entrada pasa por la capa de riesgo.
- El stop loss se revisa dentro de cada vela con el mínimo (low); si el precio
  abre por debajo del stop (gap), se sale al precio de apertura, no al stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .risk import RiskLimits, RiskManager
from .strategy import Strategy


@dataclass(frozen=True)
class CostModel:
    fee_pct: float = 0.001       # 0.1 % por lado, típico en spot
    slippage_pct: float = 0.0005  # 0.05 % en contra en cada ejecución


@dataclass
class Trade:
    entry_time: pd.Timestamp
    entry_price: float
    qty: float
    exit_time: pd.Timestamp | None = None
    exit_price: float | None = None
    fees: float = 0.0
    exit_reason: str = ""

    @property
    def pnl(self) -> float:
        if self.exit_price is None:
            return 0.0
        return (self.exit_price - self.entry_price) * self.qty - self.fees

    @property
    def return_pct(self) -> float:
        return self.pnl / (self.entry_price * self.qty)


@dataclass
class BacktestResult:
    equity: pd.Series
    position: pd.Series
    trades: list[Trade]
    risk_log: list[str] = field(default_factory=list)
    initial_capital: float = 0.0

    def trades_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "entry_time": t.entry_time,
                    "exit_time": t.exit_time,
                    "entry_price": t.entry_price,
                    "exit_price": t.exit_price,
                    "qty": t.qty,
                    "fees": t.fees,
                    "pnl": t.pnl,
                    "return_pct": t.return_pct,
                    "exit_reason": t.exit_reason,
                }
                for t in self.trades
            ]
        )


def annualized_volatility(close: pd.Series, days: int = 30) -> pd.Series:
    """Volatilidad anualizada de los últimos `days` días (cripto: 365 días/año)."""
    step = pd.Series(close.index).diff().median()
    per_day = max(1, round(pd.Timedelta(days=1) / step)) if pd.notna(step) else 1
    rets = np.log(close).diff()
    return rets.rolling(days * per_day, min_periods=max(2, days * per_day // 2)).std() \
        * np.sqrt(365 * per_day)


def run_backtest(
    df: pd.DataFrame,
    strategy: Strategy,
    initial_capital: float = 10_000.0,
    costs: CostModel = CostModel(),
    limits: RiskLimits = RiskLimits(),
) -> BacktestResult:
    if len(df) < 2:
        raise ValueError("Se necesitan al menos 2 velas")

    target = strategy.target_position(df).reindex(df.index).fillna(0).astype(int)
    risk = RiskManager(limits)
    vol = annualized_volatility(df["close"])

    cash = initial_capital
    qty = 0.0
    trade: Trade | None = None
    trades: list[Trade] = []
    wait_for_reset = False  # tras un stop, esperar a que la señal vuelva a 0

    equity_curve: list[float] = []
    position_curve: list[float] = []
    pending: int | None = None  # objetivo decidido en la vela anterior
    prev_vol: float | None = None  # volatilidad conocida al cierre anterior

    def buy(time: pd.Timestamp, ref_price: float, vol_now: float | None) -> None:
        nonlocal cash, qty, trade
        price = ref_price * (1 + costs.slippage_pct)
        size = min(risk.position_size(cash, price, vol_now),
                   cash / (price * (1 + costs.fee_pct)))
        if size <= 0:
            return
        fee = size * price * costs.fee_pct
        cash -= size * price + fee
        qty = size
        trade = Trade(entry_time=time, entry_price=price, qty=size, fees=fee)
        risk.record_order()

    def sell(time: pd.Timestamp, ref_price: float, reason: str) -> None:
        nonlocal cash, qty, trade
        assert trade is not None
        price = ref_price * (1 - costs.slippage_pct)
        fee = qty * price * costs.fee_pct
        cash += qty * price - fee
        trade.exit_time, trade.exit_price = time, price
        trade.fees += fee
        trade.exit_reason = reason
        trades.append(trade)
        qty, trade = 0.0, None
        risk.record_order()

    for time, bar in df.iterrows():
        o, l, c = bar["open"], bar["low"], bar["close"]
        risk.new_bar(time.date(), cash + qty * o)

        # 1) Ejecutar la decisión de la vela anterior en la apertura.
        if pending is not None:
            if pending == 1 and qty == 0 and not wait_for_reset:
                if risk.can_open(cash):
                    buy(time, o, prev_vol)
            elif pending == 0 and qty > 0 and risk.can_close():
                sell(time, o, "signal")

        # 2) Stop loss dentro de la vela.
        if trade is not None and risk.stop_hit(trade.entry_price, l):
            stop = risk.stop_price(trade.entry_price)
            sell(time, min(o, stop), "stop_loss")
            wait_for_reset = True

        # 3) Marcar a mercado y decidir para la próxima vela.
        equity_curve.append(cash + qty * c)
        position_curve.append(qty)
        pending = int(target.loc[time])
        v = vol.loc[time]
        prev_vol = None if pd.isna(v) else float(v)
        if pending == 0:
            wait_for_reset = False

    # Cerrar posición abierta al final para tener números comparables.
    if trade is not None:
        last_time = df.index[-1]
        sell(last_time, df["close"].iloc[-1], "end_of_data")
        equity_curve[-1] = cash

    return BacktestResult(
        equity=pd.Series(equity_curve, index=df.index, name="equity"),
        position=pd.Series(position_curve, index=df.index, name="position"),
        trades=trades,
        risk_log=risk.log,
        initial_capital=initial_capital,
    )
