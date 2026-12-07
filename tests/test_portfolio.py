import numpy as np
import pandas as pd
import pytest

from tradingbot.portfolio import (Costs, PortfolioParams, simulate, sma_band_signal, stats,
                                  target_weights, trend_signal)


def bars(prices, freq="1D"):
    idx = pd.date_range("2020-01-01", periods=len(prices), freq=freq, tz="UTC")
    p = pd.Series(prices, index=idx, dtype=float)
    return pd.DataFrame({"open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume": 1.0})


def test_signal_bounds_and_direction():
    up = pd.Series(np.linspace(100, 300, 400))
    down = pd.Series(np.linspace(300, 100, 400))
    assert trend_signal(up, 1).iloc[-1] == pytest.approx(1.0)
    assert trend_signal(down, 1).iloc[-1] == pytest.approx(-1.0)
    s = trend_signal(pd.Series(np.random.default_rng(0).normal(0, 1, 400).cumsum() + 100), 1)
    assert s.between(-1, 1).all()


def test_signal_has_no_lookahead():
    p = pd.Series(np.random.default_rng(3).normal(0, 1, 500).cumsum() + 200)
    full = trend_signal(p, 1)
    cut = trend_signal(p.iloc[:300], 1)
    assert np.allclose(full.iloc[:300], cut)


def test_sma_band_signal_holds_inside_band():
    p = pd.Series([100.0] * 60 + [110] * 5 + [100.5] * 5)
    s = sma_band_signal(p, 50, 0.02)
    assert s.iloc[62] == 1.0      # rompió la banda hacia arriba
    assert s.iloc[-1] == 1.0      # vuelve cerca de la media: dentro de la banda, mantiene


def test_buy_and_hold_accounting():
    """Peso 1 constante y sin costes: el capital sigue exactamente al precio."""
    b = bars(np.linspace(100, 200, 50))
    w = pd.DataFrame({"X": 1.0}, index=b.index)
    res = simulate({"X": b}, w, Costs(fee=0, slippage=0), rebalance_every=1, rebalance_band=1.0)
    assert res.equity.iloc[-1] / res.equity.iloc[0] == pytest.approx(200 / 100)


def test_fees_reduce_equity_once():
    b = bars([100.0] * 10)
    w = pd.DataFrame({"X": 1.0}, index=b.index)
    res = simulate({"X": b}, w, Costs(fee=0.01, slippage=0), rebalance_every=1)
    assert res.equity.iloc[-1] == pytest.approx(10_000 * 0.99)
    assert res.turnover.sum() == pytest.approx(1.0)


def test_short_profits_when_price_falls_and_pays_borrow():
    b = bars(np.linspace(100, 50, 30))
    w = pd.DataFrame({"X": -1.0}, index=b.index)
    res = simulate({"X": b}, w, Costs(fee=0, slippage=0), rebalance_every=1, rebalance_band=1.0)
    assert res.equity.iloc[-1] > 10_000 * 1.4
    res2 = simulate({"X": b}, w, Costs(fee=0, slippage=0, short_borrow_annual=0.44),
                    rebalance_every=1, rebalance_band=1.0)
    assert res2.equity.iloc[-1] < res.equity.iloc[-1]


def test_leverage_liquidation():
    p = [100.0] * 5 + [60.0] * 5           # -40 % con 3x: se pierde la garantía
    b = bars(p)
    b.loc[b.index[5], "low"] = 60
    w = pd.DataFrame({"X": 3.0}, index=b.index)
    res = simulate({"X": b}, w, Costs(fee=0, slippage=0), rebalance_every=100, rebalance_band=0)
    assert res.liquidations == 1
    assert res.equity.iloc[-1] < 10_000 * 0.2


def test_delisted_asset_is_closed_at_last_price():
    b = bars([100.0, 50.0, 1.0, np.nan, np.nan])
    w = pd.DataFrame({"X": 0.5}, index=b.index)
    res = simulate({"X": b}, w, Costs(fee=0, slippage=0), rebalance_every=1, rebalance_band=0)
    assert (res.weights["X"].iloc[3:] == 0).all()
    assert res.equity.iloc[-1] == pytest.approx(res.equity.iloc[2])


def test_target_weights_respect_limits():
    rng = np.random.default_rng(5)
    idx = pd.date_range("2020-01-01", periods=500, freq="1D", tz="UTC")
    closes = pd.DataFrame({c: 100 * np.exp(np.cumsum(rng.normal(0, 0.03, 500))) for c in "ABC"},
                          index=idx)
    for p in (PortfolioParams(rebalance_every=1),
              PortfolioParams(rebalance_every=1, long_only=False, max_gross=1.5, target_vol=0.9)):
        w = target_weights(closes, p)
        assert (w.abs().sum(axis=1) <= p.max_gross + 1e-9).all()
        if p.long_only:
            assert (w >= 0).all().all()


def test_stats_basic():
    idx = pd.date_range("2020-01-01", periods=366, freq="1D", tz="UTC")
    eq = pd.Series(np.linspace(100, 200, 366), index=idx)
    s = stats(eq)
    assert s["cagr_pct"] == pytest.approx(100, rel=0.01)
    assert s["max_dd_pct"] == 0
