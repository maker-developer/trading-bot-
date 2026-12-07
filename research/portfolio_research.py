"""Investigación v2: votación de tendencias, varias monedas, cortos y apalancamiento.

Uso (datos de data.binance.vision, ver research/INFORME_V2.md):
  PYTHONPATH=src python research/portfolio_research.py <carpeta_datos>

Reglas para no engañarse (las mismas del informe v1, más estrictas):
- Elección SOLO con 2018-2022 (in-sample). 2023-2026 se mira al final.
- Parámetros elegidos de antemano por la literatura, no optimizados; se mide
  cuánto cambia el resultado al moverlos (sensibilidad), no se busca el mejor.
- Universo con monedas que murieron (LUNA, FTT) para evitar el sesgo de
  supervivencia. Cada moneda entra tras 1 año cotizando.
- Comisiones reales, funding histórico de perpetuos, préstamo en cortos con
  margen, liquidación si una vela se lleva la garantía.
- Remuestreo por bloques (bootstrap) para ver el rango de resultados posibles.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from tradingbot import data
from tradingbot.backtest import CostModel, run_backtest
from tradingbot.portfolio import Costs, PortfolioParams, simulate, stats, target_weights
from tradingbot.risk import RiskLimits
from tradingbot.strategy import SmaTrend

SPLIT = pd.Timestamp("2023-01-01", tz="UTC")
START = pd.Timestamp("2018-01-01", tz="UTC")
DEAD = {"LUNA": "2022-05-13 03:00", "FTT": "2022-11-15 04:00"}
KRAKEN = ["BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "LTC", "LINK", "AVAX", "DOT", "BCH"]
UNIVERSES = {
    "BTC": ["BTC"],
    "BTC+ETH": ["BTC", "ETH"],
    "BTC+ETH+SOL": ["BTC", "ETH", "SOL"],
    "11 monedas + muertas": KRAKEN + ["LUNA", "FTT"],
}
COSTS = {
    # Kraken Pro spot nivel 1 (jul-2026): 0,40 % maker / 0,80 % taker
    "spot_taker": Costs(fee=0.008, slippage=0.0005),
    "spot_maker": Costs(fee=0.004, slippage=0.0005),
    # Perpetuos regulados en EE. UU.: comisiones publicadas muy dispares (0,02-0,15 %).
    # Se usa 0,10 % por lado como caso prudente, más funding histórico.
    "perp": Costs(fee=0.001, slippage=0.0005, use_funding=True),
    "perp_caro": Costs(fee=0.0025, slippage=0.001, use_funding=True),
    # Cortos en spot con margen: 0,02 % cada 4 h de rollover ≈ 44 % anual
    "margen": Costs(fee=0.004, slippage=0.0005, short_borrow_annual=0.44),
}


def load(folder: Path) -> tuple[dict, dict]:
    bars, funding = {}, {}
    for f in sorted(folder.glob("*USDT_1h.csv")):
        a = f.name.split("USDT")[0]
        df = data.load_csv(f)
        if a in DEAD:
            df = df[df.index <= pd.Timestamp(DEAD[a], tz="UTC")]
        df4 = data.resample(df, "4h")
        # Cada moneda solo es elegible tras un año cotizando
        df4 = df4[df4.index >= df4.index[0] + pd.Timedelta(days=365)]
        bars[a] = df4
        fp = folder / f"{a}USDT_funding.csv"
        if fp.exists():
            fr = pd.read_csv(fp)
            s = pd.Series(fr["last_funding_rate"].to_numpy(),
                          index=pd.to_datetime(fr["calc_time"], unit="ms", utc=True))
            funding[a] = s[~s.index.duplicated()].sort_index()
    return bars, funding


def closes_for(bars: dict, assets: list[str]) -> pd.DataFrame:
    idx = bars["BTC"].index
    return pd.DataFrame({a: bars[a]["close"] for a in assets}).reindex(idx)


def run(bars, funding, assets, p: PortfolioParams, costs: Costs):
    closes = closes_for(bars, assets)
    w = target_weights(closes, p)
    return simulate(bars, w, costs, funding, p.rebalance_every, p.rebalance_band)


def segment_stats(res, start, end=None) -> dict:
    sl = slice(start, end)
    eq = res.equity.loc[sl]
    s = stats(eq, res.turnover.loc[sl], res.fees.loc[sl])
    w = res.weights.loc[sl]
    s["expuesto_pct"] = (w.abs().sum(axis=1) > 0.05).mean() * 100
    s["apalanc_medio"] = w.abs().sum(axis=1).mean()
    s["liquidaciones"] = res.liquidations
    return s


def buy_hold(bars, asset="BTC") -> pd.Series:
    c = bars[asset]["close"]
    return c / c.iloc[0] * 10_000


def current_bot(bars) -> pd.Series:
    """Estrategia actual del bot: BTC, sma_trend(300, 2 %) en 4h, vol 50 %, taker."""
    df = bars["BTC"]
    res = run_backtest(df, SmaTrend(window=300, band=0.02), 10_000,
                       CostModel(fee_pct=0.008, slippage_pct=0.0005),
                       RiskLimits(max_position_pct=1.0, max_daily_loss_pct=1.0,
                                  stop_loss_pct=0.15, target_vol_annual=0.5))
    return res.equity


def row(name, eq_or_res, extra=None) -> dict:
    out = {"estrategia": name}
    for seg, a, b in (("IS", START, SPLIT - pd.Timedelta(hours=1)), ("OOS", SPLIT, None)):
        if isinstance(eq_or_res, pd.Series):
            s = stats(eq_or_res.loc[a:b])
        else:
            s = segment_stats(eq_or_res, a, b)
        out.update({f"{seg}_{k}": v for k, v in s.items()})
    out.update(extra or {})
    return out


def block_bootstrap(equity: pd.Series, n: int = 1000, block: int = 30, seed: int = 7):
    """Remuestrea bloques de 30 días de rendimientos diarios para estimar el rango
    de CAGR y caída máxima que podría haber salido con otra secuencia."""
    r = equity.resample("1D").last().pct_change().dropna().to_numpy()
    rng = np.random.default_rng(seed)
    k = int(np.ceil(len(r) / block))
    cagr, dd = [], []
    for _ in range(n):
        starts = rng.integers(0, len(r) - block, k)
        path = np.concatenate([r[s:s + block] for s in starts])[:len(r)]
        eq = np.cumprod(1 + path)
        cagr.append(eq[-1] ** (365 / len(path)) - 1)
        dd.append((eq / np.maximum.accumulate(eq) - 1).min())
    q = lambda x, p: float(np.percentile(x, p) * 100)  # noqa: E731
    return {"cagr_p5": q(cagr, 5), "cagr_p50": q(cagr, 50), "cagr_p95": q(cagr, 95),
            "dd_p5": q(dd, 5), "dd_p50": q(dd, 50), "prob_perder_pct": float(np.mean(np.array(cagr) < 0) * 100)}


def yearly(eqs: dict[str, pd.Series]) -> pd.DataFrame:
    out = {}
    for k, e in eqs.items():
        y = e.resample("YE").last()
        y = pd.concat([pd.Series([e.iloc[0]], index=[e.index[0]]), y])
        out[k] = (y.pct_change().dropna() * 100).round(1)
        out[k].index = out[k].index.year
    return pd.DataFrame(out)


def fmt(df: pd.DataFrame, cols: list[str]) -> str:
    return df[cols].round(2).to_markdown(index=False)


def main(folder: str) -> None:
    bars, funding = load(Path(folder))
    for a in list(bars):
        bars[a] = bars[a][bars[a].index >= START - pd.Timedelta(days=400)]
    base = PortfolioParams()
    rows, curves = [], {}

    print("Referencias...", file=sys.stderr)
    bh = buy_hold(bars)
    curves["Comprar y mantener BTC"] = bh
    rows.append(row("Comprar y mantener BTC", bh))
    cb = current_bot(bars)
    curves["Bot actual (BTC sma_trend)"] = cb
    rows.append(row("Bot actual (BTC sma_trend, taker)", cb))

    print("Solo compras (spot)...", file=sys.stderr)
    for uname, assets in UNIVERSES.items():
        for cname in ("spot_taker", "spot_maker"):
            res = run(bars, funding, assets, base, COSTS[cname])
            rows.append(row(f"Votación largo | {uname} | {cname}", res))
            if cname == "spot_maker":
                curves[f"Votación largo {uname}"] = res.equity

    print("Largo/corto y apalancamiento...", file=sys.stderr)
    for uname in ("BTC", "BTC+ETH+SOL", "11 monedas + muertas"):
        for lev, tv in ((1.0, 0.4), (2.0, 0.6), (3.0, 0.9)):
            p = replace(base, long_only=False, short_threshold=0.0, max_gross=lev, target_vol=tv)
            for cname in ("perp", "perp_caro"):
                res = run(bars, funding, UNIVERSES[uname], p, COSTS[cname])
                rows.append(row(f"Largo/corto x{lev:g} vol{tv:.0%} | {uname} | {cname}", res))
                if cname == "perp" and uname == "11 monedas + muertas":
                    curves[f"Largo/corto x{lev:g} {uname}"] = res.equity
        p = replace(base, max_gross=2.0, target_vol=0.6)
        res = run(bars, funding, UNIVERSES[uname], p, COSTS["perp"])
        rows.append(row(f"Solo largo x2 vol60% | {uname} | perp", res))
    p = replace(base, long_only=False)
    res = run(bars, funding, UNIVERSES["BTC+ETH+SOL"], p, COSTS["margen"])
    rows.append(row("Largo/corto x1 | BTC+ETH+SOL | margen spot", res))

    print("Sensibilidad...", file=sys.stderr)
    sens = []
    U = UNIVERSES["11 monedas + muertas"]
    variants = {
        "base": base,
        "plazos cortos (20-60 d)": replace(base, lookbacks=(20, 40, 60)),
        "plazos largos (120-250 d)": replace(base, lookbacks=(120, 180, 250)),
        "un solo plazo (90 d)": replace(base, lookbacks=(90,)),
        "vol objetivo 25 %": replace(base, target_vol=0.25),
        "vol objetivo 60 %": replace(base, target_vol=0.6),
        "revisión cada 4 h": replace(base, rebalance_every=1),
        "revisión semanal": replace(base, rebalance_every=42),
        "banda 2 %": replace(base, rebalance_band=0.02),
        "banda 10 %": replace(base, rebalance_band=0.10),
    }
    for name, p in variants.items():
        res = run(bars, funding, U, p, COSTS["spot_maker"])
        sens.append(row(name, res))
    ls = replace(base, long_only=False)
    for name, p in {"L/C base": ls,
                    "L/C corto solo si señal < -0,3": replace(ls, short_threshold=0.3),
                    "L/C corto solo si señal < -0,6": replace(ls, short_threshold=0.6),
                    "L/C plazos largos": replace(ls, lookbacks=(120, 180, 250))}.items():
        res = run(bars, funding, U, p, COSTS["perp"])
        sens.append(row(name, res))

    res_df, sens_df = pd.DataFrame(rows), pd.DataFrame(sens)
    out = Path("research")
    res_df.to_csv(out / "cartera_resultados.csv", index=False)
    sens_df.to_csv(out / "cartera_sensibilidad.csv", index=False)

    cols = ["estrategia", "IS_cagr_pct", "IS_max_dd_pct", "IS_sharpe", "IS_calmar",
            "OOS_cagr_pct", "OOS_max_dd_pct", "OOS_sharpe", "OOS_calmar",
            "OOS_comisiones_anual_pct", "OOS_liquidaciones"]
    cols = [c for c in cols if c in res_df.columns]
    print("# Resultados de la investigación v2\n")
    print("IS = 2018-2022 (elección). OOS = 2023-oct 2026 (comprobación).\n")
    print(fmt(res_df.fillna(0), cols))
    print("\n## Sensibilidad (11 monedas + muertas)\n")
    print(fmt(sens_df.fillna(0), [c for c in cols if c in sens_df.columns]))
    print("\n## Rendimiento por año (%)\n")
    print(yearly({k: v.loc[START:] for k, v in curves.items()}).to_markdown())
    print("\n## Remuestreo por bloques (2018-2026, 1000 caminos)\n")
    bs = {k: block_bootstrap(v.loc[START:]) for k, v in curves.items()}
    print(pd.DataFrame(bs).T.round(1).to_markdown())
    print("\n## Estrategias del laboratorio (velas diarias, como en vivo)\n")
    print(lab_table(bars, funding).to_markdown(index=False))


def lab_table(bars4h: dict, funding: dict) -> pd.DataFrame:
    """Mismas estrategias que corre `tradingbot-lab`, con velas diarias y revisión
    diaria (Kraken da 720 velas diarias: suficiente para plazos de 250 días)."""
    from tradingbot.lab import KRAKEN_UNIVERSE
    from tradingbot.lab import STRATEGIES as LAB

    bars = {a: data.resample(b, "1D") for a, b in bars4h.items()}
    curves = {}
    for sid, spec in LAB.items():
        daily = []
        for sl in spec.sleeves:
            assets = [s.split("/")[0] for s in sl.symbols if s.split("/")[0] in bars]
            if sl.symbols == KRAKEN_UNIVERSE:  # con las monedas que murieron
                assets += [a for a in DEAD if a in bars]
            res = run(bars, funding, assets, sl.params, COSTS[sl.cost_key])
            daily.append(res.equity.loc[START:].pct_change().fillna(0) * sl.weight)
        curves[spec.name] = (1 + sum(daily)).cumprod() * 10_000
    curves["Comprar y mantener BTC"] = buy_hold(bars).loc[START:]
    rows = []
    for k, eq in curves.items():
        r = {"estrategia": k}
        for seg, a, b in (("IS", START, SPLIT - pd.Timedelta(days=1)), ("OOS", SPLIT, None)):
            s = stats(eq.loc[a:b])
            r.update({f"{seg}_{m}": s[m] for m in ("cagr_pct", "max_dd_pct", "calmar")})
        y = eq.resample("YE").last()
        y = pd.concat([pd.Series([eq.iloc[0]], index=[eq.index[0]]), y]).pct_change().dropna()
        r["peor_año_pct"] = y.min() * 100
        b = block_bootstrap(eq)
        r.update({"boot_cagr_p5": b["cagr_p5"], "boot_cagr_p50": b["cagr_p50"],
                  "boot_dd_p50": b["dd_p50"], "boot_dd_p5": b["dd_p5"]})
        rows.append(r)
    return pd.DataFrame(rows).round(1)


if __name__ == "__main__":
    main(sys.argv[1])
