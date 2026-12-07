"""Cartera de tendencia multi-activo (investigación y bot usan este mismo código).

Idea, en palabras simples:

1. Señal por activo = "votación" de varios indicadores de tendencia con distintos
   plazos (de ~3 semanas a ~1 año). Cada voto vale +1 (sube) o -1 (baja); la
   señal es la media, entre -1 y +1. No depende de acertar un único parámetro.
2. Tamaño por volatilidad: un activo muy agitado recibe menos peso, para que
   cada uno aporte un riesgo parecido.
3. La cartera entera se escala a una volatilidad objetivo y nunca supera el
   apalancamiento máximo permitido (1 = sin apalancamiento).
4. Solo se rebalancea si el cambio de peso merece la comisión.

La decisión se toma con el cierre de la vela t y se aplica al rendimiento de
t a t+1 (en cripto, que no cierra nunca, el cierre de t es la apertura de t+1).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Plazos de la votación, en días. Elegidos de antemano (rango clásico de la
# literatura de "trend following", 1 a 12 meses), no optimizados.
DEFAULT_LOOKBACKS = (20, 40, 60, 90, 120, 180, 250)


def bars_per_day(index: pd.DatetimeIndex) -> int:
    step = pd.Series(index).diff().median()
    return max(1, round(pd.Timedelta(days=1) / step)) if pd.notna(step) else 1


def trend_votes(close: pd.Series, bpd: int,
                lookbacks: tuple[int, ...] = DEFAULT_LOOKBACKS) -> pd.DataFrame:
    """Votos (+1/-1) de tres familias de tendencia para cada plazo.

    - media: precio sobre / bajo su media móvil
    - momento: precio sobre / bajo el de hace N días
    - canal: precio en la mitad alta / baja de su rango de N días
    Sin datos suficientes, el voto es 0 (neutral).
    """
    votes = {}
    for d in lookbacks:
        n = d * bpd
        sma = close.rolling(n, min_periods=n).mean()
        votes[f"sma{d}"] = np.sign(close - sma)
        votes[f"mom{d}"] = np.sign(close / close.shift(n) - 1)
        hi = close.rolling(n, min_periods=n).max()
        lo = close.rolling(n, min_periods=n).min()
        votes[f"chan{d}"] = np.sign(close - (hi + lo) / 2)
    return pd.DataFrame(votes, index=close.index).fillna(0.0)


def trend_signal(close: pd.Series, bpd: int,
                 lookbacks: tuple[int, ...] = DEFAULT_LOOKBACKS) -> pd.Series:
    """Media de los votos: -1 (bajista unánime) ... +1 (alcista unánime)."""
    return trend_votes(close, bpd, lookbacks).mean(axis=1)


def sma_band_signal(close: pd.Series, n: int, band: float, long_only: bool = True) -> pd.Series:
    """Estrategia original: +1 sobre media*(1+banda); fuera (o -1) bajo media*(1-banda)."""
    m = close.rolling(n, min_periods=n).mean()
    s = pd.Series(np.nan, index=close.index)
    s[close > m * (1 + band)] = 1.0
    s[close < m * (1 - band)] = 0.0 if long_only else -1.0
    return s.ffill().fillna(0.0)


def realized_vol(close: pd.Series, bpd: int, days: int = 30) -> pd.Series:
    """Volatilidad anualizada (EWMA de ~30 días)."""
    r = np.log(close).diff()
    var = (r ** 2).ewm(span=days * bpd, min_periods=days * bpd // 2).mean()
    return np.sqrt(var * 365 * bpd)


@dataclass(frozen=True)
class PortfolioParams:
    lookbacks: tuple[int, ...] = DEFAULT_LOOKBACKS
    long_only: bool = True
    # Corto: solo si la señal es claramente bajista (evita cortos en mercados de lado)
    short_threshold: float = 0.0
    target_vol: float = 0.40        # volatilidad anual objetivo de la cartera
    asset_vol_cap: float = 1.5      # ningún activo pesa más de 1,5 veces su "parte"
    max_gross: float = 1.0          # suma de |pesos| máxima (1 = sin apalancamiento)
    max_asset_weight: float = 1.0   # tope por activo (fracción del capital)
    rebalance_every: int = 6        # velas entre revisiones (6 x 4h = 1 día)
    rebalance_band: float = 0.05    # no operar cambios de peso menores a esto
    vol_days: int = 30
    cov_days: int = 90
    # "vote": votación de tendencias (por defecto). "sma": una sola media con banda
    # (la estrategia original del bot), para comparar señales a igual tamaño.
    signal: str = "vote"
    sma_days: int = 50
    sma_band: float = 0.02
    # Señal todo/nada: con voto > 0 se toma la posición entera (menos operaciones)
    discrete: bool = False


def target_weights(closes: pd.DataFrame, p: PortfolioParams) -> pd.DataFrame:
    """Pesos objetivo por vela (fracción del capital; negativo = corto)."""
    bpd = bars_per_day(closes.index)
    sig, vol = {}, {}
    for c in closes:
        if p.signal == "sma":
            s = sma_band_signal(closes[c], p.sma_days * bpd, p.sma_band, p.long_only)
        else:
            s = trend_signal(closes[c], bpd, p.lookbacks)
            if p.discrete:
                s = np.sign(s.where(s.abs() > 1e-9, 0.0))
        if p.long_only:
            s = s.clip(lower=0)
        else:
            s = s.where((s > 0) | (s < -p.short_threshold), 0.0)
        sig[c], vol[c] = s, realized_vol(closes[c], bpd, p.vol_days)
    sig, vol = pd.DataFrame(sig), pd.DataFrame(vol)
    available = closes.notna() & vol.notna() & (vol > 0)
    # Cada activo disponible aporta el mismo riesgo: peso = señal * (objetivo/N) / vol
    n = available.sum(axis=1).replace(0, np.nan)
    raw = sig * (p.target_vol / vol).clip(upper=p.asset_vol_cap * 3)
    raw = raw.div(n, axis=0).where(available, 0.0).fillna(0.0)
    raw = raw.clip(-p.max_asset_weight, p.max_asset_weight)

    # Escalar la cartera a la volatilidad objetivo con la covarianza reciente
    rets = np.log(closes).diff()
    cov = rets.ewm(span=p.cov_days * bpd, min_periods=p.cov_days * bpd // 3).cov()
    scale = pd.Series(1.0, index=closes.index)
    w_arr = raw.to_numpy()
    for i, t in enumerate(closes.index):
        if i % p.rebalance_every and i != len(closes) - 1:
            continue  # solo hace falta en las velas de revisión
        w = w_arr[i]
        if not np.any(w):
            continue
        try:
            c = cov.loc[t].reindex(index=closes.columns, columns=closes.columns).to_numpy()
        except KeyError:
            continue
        c = np.nan_to_num(c)
        pv = float(np.sqrt(max(w @ c @ w, 0) * 365 * bpd))
        if pv > 0:
            scale.iloc[i] = min(p.target_vol / pv, 3.0)
    w = raw.mul(scale, axis=0)
    gross = w.abs().sum(axis=1)
    over = (gross / p.max_gross).clip(lower=1.0)
    return w.div(over, axis=0).clip(-p.max_asset_weight * p.max_gross,
                                    p.max_asset_weight * p.max_gross)


@dataclass(frozen=True)
class Costs:
    fee: float = 0.008             # por lado, sobre el valor negociado
    slippage: float = 0.0005
    # Coste anual de mantener cortos en spot con margen (préstamo). 0 en perpetuos.
    short_borrow_annual: float = 0.0
    use_funding: bool = False      # perpetuos: los largos pagan funding, los cortos lo cobran
    default_funding_8h: float = 0.0001  # si no hay dato histórico (≈ 11 % anual)


@dataclass
class SimResult:
    equity: pd.Series
    weights: pd.DataFrame
    turnover: pd.Series
    fees: pd.Series
    funding: pd.Series
    liquidations: int = 0
    worst_intrabar: float = 0.0
    notes: list[str] = field(default_factory=list)


def simulate(bars: dict[str, pd.DataFrame], targets: pd.DataFrame, costs: Costs,
             funding: dict[str, pd.Series] | None = None, rebalance_every: int = 6,
             rebalance_band: float = 0.05, maintenance: float = 0.05,
             capital: float = 10_000.0) -> SimResult:
    """Simula la cartera vela a vela con pesos que derivan entre rebalanceos,
    comisiones, slippage, funding/préstamo y riesgo de liquidación intravela."""
    idx = targets.index
    cols = list(targets.columns)
    close = pd.DataFrame({c: bars[c]["close"] for c in cols}).reindex(idx)
    low = pd.DataFrame({c: bars[c]["low"] for c in cols}).reindex(idx)
    high = pd.DataFrame({c: bars[c]["high"] for c in cols}).reindex(idx)
    alive = close.notna().to_numpy()
    ret = close.pct_change(fill_method=None).fillna(0.0).to_numpy()
    prev = close.shift().to_numpy()
    lo_r = np.nan_to_num(low.to_numpy() / prev - 1)
    hi_r = np.nan_to_num(high.to_numpy() / prev - 1)
    tgt = targets.fillna(0.0).to_numpy()
    bpd = bars_per_day(idx)

    fund = np.zeros_like(tgt)
    if costs.use_funding:
        per_bar_default = costs.default_funding_8h * 3 / bpd
        for j, c in enumerate(cols):
            f = (funding or {}).get(c)
            if f is not None and len(f):
                # tasa por 8 h -> por vela; antes del primer dato, el valor por defecto
                s = (f.reindex(idx, method="ffill") * 3 / bpd).fillna(per_bar_default)
                fund[:, j] = s.to_numpy()
            else:
                fund[:, j] = per_bar_default
    borrow = costs.short_borrow_annual / (365 * bpd)

    eq = 1.0
    w = np.zeros(len(cols))
    eq_out, w_out = np.empty(len(idx)), np.empty_like(tgt)
    turn_out, fee_out, fund_out = np.zeros(len(idx)), np.zeros(len(idx)), np.zeros(len(idx))
    liq, worst = 0, 0.0
    tc = costs.fee + costs.slippage
    for i in range(len(idx)):
        # 1) Rendimiento de la vela con los pesos que se tenían
        if i > 0 and np.any(w):
            adverse = np.where(w > 0, lo_r[i], hi_r[i])
            intrabar = float(np.sum(w * adverse))  # peor caso: todos a la vez
            worst = min(worst, intrabar)
            gross = float(np.abs(w).sum())
            if gross > 1 and 1 + intrabar <= gross * maintenance:
                liq += 1  # el exchange habría cerrado todo: se pierde casi todo
                eq *= max(gross * maintenance, 0.0)
                w = np.zeros(len(cols))
            else:
                carry = float(np.sum(w * fund[i])) if costs.use_funding else 0.0
                carry += float(np.sum(np.abs(np.minimum(w, 0)))) * borrow
                r_p = float(np.sum(w * ret[i])) - carry
                fund_out[i] = carry
                eq *= 1 + r_p
                w = w * (1 + ret[i]) / (1 + r_p) if 1 + r_p > 0 else np.zeros(len(cols))
        # Activo que deja de cotizar (p. ej. retirado): la posición se liquida al
        # último precio conocido, que ya está incluido en el rendimiento.
        w = np.where(alive[i], w, 0.0)
        # 2) Rebalanceo en las velas de revisión
        if i % rebalance_every == 0:
            diff = np.where(alive[i], tgt[i], 0.0) - w
            flip = np.sign(tgt[i]) != np.sign(w)
            trade = (np.abs(diff) > rebalance_band) | (flip & (np.abs(diff) > 1e-9))
            if np.any(trade):
                d = np.where(trade, diff, 0.0)
                cost = float(np.abs(d).sum()) * tc
                eq *= 1 - cost
                w = np.where(trade, w + d, w) / (1 - cost)
                turn_out[i] = float(np.abs(d).sum())
                fee_out[i] = cost
        eq_out[i] = eq
        w_out[i] = w
    return SimResult(
        equity=pd.Series(eq_out * capital, index=idx, name="equity"),
        weights=pd.DataFrame(w_out, index=idx, columns=cols),
        turnover=pd.Series(turn_out, index=idx), fees=pd.Series(fee_out, index=idx),
        funding=pd.Series(fund_out, index=idx), liquidations=liq, worst_intrabar=worst)


def stats(equity: pd.Series, turnover: pd.Series | None = None,
          fees: pd.Series | None = None) -> dict:
    """Métricas anuales a partir de la curva de capital."""
    eq = equity.dropna()
    if len(eq) < 2 or eq.iloc[0] <= 0:
        return {}
    daily = eq.resample("1D").last().dropna()
    r = daily.pct_change().dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    total = eq.iloc[-1] / eq.iloc[0]
    cagr = total ** (1 / years) - 1 if years > 0 and total > 0 else -1.0
    vol = r.std() * np.sqrt(365)
    down = r[r < 0].std() * np.sqrt(365)
    dd = (eq / eq.cummax() - 1).min()
    monthly = eq.resample("ME").last().pct_change().dropna()
    out = {
        "cagr_pct": cagr * 100,
        "vol_pct": vol * 100,
        "sharpe": r.mean() / r.std() * np.sqrt(365) if r.std() > 0 else 0.0,
        "sortino": r.mean() * 365 / down if down > 0 else 0.0,
        "max_dd_pct": dd * 100,
        "calmar": cagr / abs(dd) if dd < 0 else 0.0,
        "peor_mes_pct": monthly.min() * 100 if len(monthly) else 0.0,
        "meses_positivos_pct": (monthly > 0).mean() * 100 if len(monthly) else 0.0,
    }
    if turnover is not None:
        out["rotacion_anual"] = turnover.sum() / years if years > 0 else 0.0
    if fees is not None:
        out["comisiones_anual_pct"] = fees.sum() / years * 100 if years > 0 else 0.0
    return out
