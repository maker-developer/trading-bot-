from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from tradingbot.lab import (STRATEGIES, Lab, LabStore, Sleeve, StrategySpec, validate_ticker)
from tradingbot.portfolio import PortfolioParams

NOW = pd.Timestamp("2026-12-07 00:05", tz="UTC")
SYMS = ("BTC/USD", "ETH/USD")


def series(n=400, drift=0.004, seed=1, start=100.0):
    rng = np.random.default_rng(seed)
    return start * np.exp(np.cumsum(rng.normal(drift, 0.02, n)))


class Market:
    """Exchange falso: BTC sube con fuerza y ETH baja con fuerza."""

    def __init__(self):
        days = pd.date_range(end=NOW.normalize(), periods=401, freq="1D")  # la última sigue abierta
        self.closes = {"BTC/USD": series(401, 0.006, 1, 30_000), "ETH/USD": series(401, -0.006, 2, 3_000)}
        self.days = days
        self.bad = set()

    def fetch_ohlcv(self, sym, tf, limit=720):
        assert tf == "1d"
        c = self.closes[sym]
        return [[int(t.value // 10**6), x, x, x, x, 1.0] for t, x in zip(self.days, c)][-limit:]

    def fetch_tickers(self, syms):
        out = {}
        for s in syms:
            last = float(self.closes[s][-1])
            out[s] = {"last": last, "bid": last * 0.9999, "ask": last * 1.0001}
            if s in self.bad:
                out[s] = {"last": last, "bid": last * 1.1, "ask": last}  # horquilla invertida
        return out

    def move(self, sym, factor):
        self.closes[sym] = self.closes[sym].copy()
        self.closes[sym][-1] *= factor


P = PortfolioParams(target_vol=0.5, rebalance_every=1, lookbacks=(20, 40, 60))


def specs():
    return {
        "spot": StrategySpec("spot", "Spot", "", "medio", (Sleeve("s", 1.0, SYMS, P),)),
        "ls": StrategySpec("ls", "LC", "", "alto",
                           (Sleeve("lc", 1.0, SYMS, replace(P, long_only=False), "perp"),)),
        "mix": StrategySpec("mix", "Mix", "", "medio",
                            (Sleeve("a", 0.5, ("BTC/USD",), P),
                             Sleeve("b", 0.5, SYMS, replace(P, long_only=False), "perp"))),
    }


@pytest.fixture
def lab(tmp_path):
    clock = {"t": NOW}
    store = LabStore(str(tmp_path / "lab.sqlite"))
    lb = Lab(Market(), store, 10_000, specs=specs(), clock=lambda: clock["t"])
    lb._clock_box = clock
    return lb


def test_rebalance_long_btc_short_eth_only_where_allowed(lab):
    lab.step()
    spot, ls = lab.state("spot"), lab.state("ls")
    assert spot["sleeves"]["s"]["pos"].get("BTC/USD", 0) > 0
    assert "ETH/USD" not in spot["sleeves"]["s"]["pos"]          # spot nunca en corto
    assert spot["sleeves"]["s"]["cash"] >= 0                       # spot sin préstamo
    assert ls["sleeves"]["lc"]["pos"]["ETH/USD"] < 0                # perpetuo: corto en ETH
    assert ls["sleeves"]["lc"]["pos"]["BTC/USD"] > 0
    assert len(lab.store.lab_fills()) > 0
    assert len(lab.store.lab_equity("spot")) == 1


def test_rebalances_once_per_day(lab):
    lab.step()
    n = len(lab.store.lab_fills(limit=1000))
    lab._clock_box["t"] = NOW + pd.Timedelta(hours=1)
    lab.step()
    assert len(lab.store.lab_fills(limit=1000)) == n


def test_fees_charged_and_equity_consistent(lab):
    lab.step()
    board = {r["id"]: r for r in lab.leaderboard()}
    for r in board.values():
        assert r["equity"] < 10_000          # se pagó comisión al entrar
        assert r["equity"] > 9_800


def test_bad_ticker_is_ignored(lab):
    lab.market.bad.add("ETH/USD")
    lab.step()
    assert "ETH/USD" not in lab.state("ls")["sleeves"]["lc"]["pos"]  # sin precio fiable no opera
    ev = lab.store.frame("events")
    assert ev["message"].str.contains("descartado").any()


def test_funding_paid_by_longs(lab):
    lab.step()
    st = lab.state("ls")
    cash0 = st["sleeves"]["lc"]["cash"]
    lab._clock_box["t"] = NOW + pd.Timedelta(hours=8)
    lab.step()
    net = sum(q * lab.store.get("lab_prices")[s] for s, q in st["sleeves"]["lc"]["pos"].items())
    paid = cash0 - lab.state("ls")["sleeves"]["lc"]["cash"]
    assert paid == pytest.approx(net * lab.funding_8h, rel=1e-6)


def test_drawdown_halt_closes_everything(lab):
    lab.step()
    lab.market.move("BTC/USD", 0.6)   # BTC -40 % de golpe (el salto aún pasa el filtro de 50 %)
    lab.market.move("ETH/USD", 1.45)  # y ETH +45 %: castiga al corto
    lab._clock_box["t"] = NOW + pd.Timedelta(minutes=5)
    lab.specs["ls"] = replace(lab.specs["ls"], halt_drawdown=0.05)
    lab.step()
    st = lab.state("ls")
    assert st["halted"]
    assert st["sleeves"]["lc"]["pos"] == {}


def test_mix_splits_capital_between_sleeves(lab):
    lab.step()
    st = lab.state("mix")
    prices = lab.store.get("lab_prices")
    a = lab.sleeve_value(st["sleeves"]["a"], prices)[0]
    b = lab.sleeve_value(st["sleeves"]["b"], prices)[0]
    assert a == pytest.approx(b, rel=0.02)


def test_validate_ticker():
    assert validate_ticker({"last": 100, "bid": 99.9, "ask": 100.1}, 100) is not None
    assert validate_ticker({"last": 100, "bid": 101, "ask": 100}, 100) is None   # invertida
    assert validate_ticker({"last": 0, "bid": 0, "ask": 0}, None) is None
    assert validate_ticker({"last": 300, "bid": 300, "ask": 300}, 100) is None   # salto absurdo
    assert validate_ticker({"last": 100, "bid": 90, "ask": 110}, 100) is None    # horquilla enorme


def test_default_strategies_are_paper_only_and_sane():
    for spec in STRATEGIES.values():
        assert abs(sum(s.weight for s in spec.sleeves) - 1) < 1e-9
        for s in spec.sleeves:
            assert s.venue in ("spot", "perp")
            if s.venue == "spot":
                assert s.params.long_only and s.params.max_gross <= 1
            assert s.params.max_gross <= 2.0      # nunca más de x2
