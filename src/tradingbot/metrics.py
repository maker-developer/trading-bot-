"""Métricas de rendimiento de un backtest."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .backtest import BacktestResult


def _periods_per_year(index: pd.DatetimeIndex) -> float:
    if len(index) < 2:
        return 1.0
    step = pd.Series(index).diff().median()
    return pd.Timedelta(days=365) / step


def max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    return float((equity / peak - 1).min())


def summary(result: BacktestResult) -> dict[str, float]:
    eq = result.equity
    rets = eq.pct_change().dropna()
    ppy = _periods_per_year(eq.index)
    years = max((eq.index[-1] - eq.index[0]) / pd.Timedelta(days=365), 1e-9)
    total = eq.iloc[-1] / result.initial_capital - 1
    trades = result.trades
    wins = [t for t in trades if t.pnl > 0]
    std = rets.std()
    sharpe = float(rets.mean() / std * np.sqrt(ppy)) if std and std > 0 else 0.0
    return {
        "capital_final": float(eq.iloc[-1]),
        "retorno_total_pct": total * 100,
        "cagr_pct": ((1 + total) ** (1 / years) - 1) * 100 if total > -1 else -100.0,
        "max_drawdown_pct": max_drawdown(eq) * 100,
        "sharpe": sharpe,
        "operaciones": len(trades),
        "win_rate_pct": (len(wins) / len(trades) * 100) if trades else 0.0,
        "comisiones": sum(t.fees for t in trades),
        "exposicion_pct": float((result.position > 0).mean() * 100),
        "stops": sum(1 for t in trades if t.exit_reason == "stop_loss"),
    }


def format_summary(stats: dict[str, float]) -> str:
    lines = []
    for key, value in stats.items():
        if isinstance(value, float):
            lines.append(f"  {key:<20} {value:>12.2f}")
        else:
            lines.append(f"  {key:<20} {value:>12}")
    return "\n".join(lines)
