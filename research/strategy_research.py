"""Investigación de estrategias sobre BTC con comisiones reales de EE. UU.

Uso:
  PYTHONPATH=src python research/strategy_research.py data/BTCUSDT_1h.csv > research/resultados.md

Método para no engañarse:
- In-sample (IS) 2017-2022: se exploran parámetros.
- Out-of-sample (OOS) 2023-2026: solo se mira al final, sin volver a ajustar.
- Se prefiere una zona de parámetros que funcione en general, no el mejor punto.
"""

from __future__ import annotations

import itertools
import sys

import pandas as pd

from tradingbot import data
from tradingbot.backtest import CostModel, run_backtest
from tradingbot.metrics import summary
from tradingbot.risk import RiskLimits
from tradingbot.strategy import BuyAndHold, Donchian, SmaCross, SmaTrend

SPLIT = "2023-01-01"
COSTS = {
    # Kraken Pro nivel 1 (jul-2026): 0,40 % maker / 0,80 % taker; + slippage
    "maker": CostModel(fee_pct=0.004, slippage_pct=0.0005),
    "taker": CostModel(fee_pct=0.008, slippage_pct=0.0005),
}
RISK = {
    "100%": RiskLimits(max_position_pct=1.0, max_daily_loss_pct=1.0, stop_loss_pct=None),
    "vol50": RiskLimits(max_position_pct=1.0, max_daily_loss_pct=1.0, stop_loss_pct=None,
                        target_vol_annual=0.5),
}


def candidates(tf: str):
    k = 6 if tf == "4h" else 1  # en 4h, mismas duraciones en días
    yield BuyAndHold()
    for w, b in itertools.product([20, 50, 100, 150, 200], [0.0, 0.02, 0.05]):
        yield SmaTrend(window=w * k, band=b)
    for e, x in itertools.product([20, 50, 100], [10, 20, 50]):
        if x <= e:
            yield Donchian(entry=e * k, exit=x * k)
    for f, s in [(10, 50), (20, 100), (50, 200)]:
        yield SmaCross(fast=f * k, slow=s * k)


def label(st) -> str:
    if isinstance(st, SmaTrend):
        return f"sma_trend({st.window},{st.band})"
    if isinstance(st, Donchian):
        return f"donchian({st.entry},{st.exit})"
    if isinstance(st, SmaCross):
        return f"sma_cross({st.fast},{st.slow})"
    return st.name


def evaluate(df: pd.DataFrame, st, costs, risk, capital: float = 10_000) -> dict:
    """Mide IS y OOS por separado. Cada tramo recibe velas previas solo para
    calentar indicadores; no se opera ni se mide en ellas."""
    out = {}
    for name, part in [("IS", df[df.index < SPLIT]), ("OOS", df[df.index >= SPLIT])]:
        warm = df[df.index < part.index[0]].tail(1300)
        full = pd.concat([warm, part])
        target = st.target_position(full)

        class Cut:  # estrategia que solo actúa dentro del tramo medido
            name = st.name

            def target_position(self, d):
                t = target.reindex(d.index).fillna(0).astype(int)
                return t.where(d.index >= part.index[0], 0)

        res = run_backtest(full, Cut(), capital, costs, risk)
        res.equity = res.equity.loc[part.index[0]:]
        res.position = res.position.loc[part.index[0]:]
        out[name] = summary(res)
    return out


def main(path: str) -> None:
    raw = data.load_csv(path)
    rows = []
    for tf in ["1D", "4h"]:
        df = data.resample(raw, tf)
        for st, (cname, costs), (rname, risk) in itertools.product(
                list(candidates(tf)), COSTS.items(), RISK.items()):
            r = evaluate(df, st, costs, risk)
            rows.append({
                "tf": tf, "estrategia": label(st), "costes": cname, "riesgo": rname,
                "IS_cagr": r["IS"]["cagr_pct"], "IS_dd": r["IS"]["max_drawdown_pct"],
                "IS_sharpe": r["IS"]["sharpe"], "IS_trades": r["IS"]["operaciones"],
                "OOS_cagr": r["OOS"]["cagr_pct"], "OOS_dd": r["OOS"]["max_drawdown_pct"],
                "OOS_sharpe": r["OOS"]["sharpe"], "OOS_trades": r["OOS"]["operaciones"],
            })
            print(".", end="", file=sys.stderr, flush=True)
    res = pd.DataFrame(rows)
    res.to_csv("research/resultados.csv", index=False)
    for (tf, c, r), g in res.groupby(["tf", "costes", "riesgo"]):
        print(f"\n## {tf} | comisiones {c} | posición {r}\n")
        print(g.sort_values("IS_sharpe", ascending=False).head(12)
              .drop(columns=["tf", "costes", "riesgo"]).round(2).to_string(index=False))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/BTCUSDT_1h.csv")
