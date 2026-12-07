import pandas as pd
import pytest

from tradingbot import data
from tradingbot.backtest import CostModel, run_backtest
from tradingbot.metrics import max_drawdown, summary
from tradingbot.risk import RiskLimits
from tradingbot.strategy import BuyAndHold, SmaCross, Strategy


def frame(opens, closes, lows=None, highs=None):
    idx = pd.date_range("2024-01-01", periods=len(opens), freq="1h", tz="UTC")
    lows = lows or [min(o, c) for o, c in zip(opens, closes)]
    highs = highs or [max(o, c) for o, c in zip(opens, closes)]
    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": 1.0},
        index=idx,
    )


class Fixed(Strategy):
    def __init__(self, targets):
        self.targets = targets

    def target_position(self, df):
        return pd.Series(self.targets, index=df.index)


NO_COSTS = CostModel(fee_pct=0, slippage_pct=0)
FULL = RiskLimits(max_position_pct=1.0, max_daily_loss_pct=1.0, stop_loss_pct=None)


def test_signal_executes_next_open_no_lookahead():
    df = frame([100, 110, 120, 130], [105, 115, 125, 135])
    res = run_backtest(df, Fixed([1, 1, 1, 1]), 1000, NO_COSTS, FULL)
    assert res.trades[0].entry_time == df.index[1]
    assert res.trades[0].entry_price == 110


def test_buy_and_hold_without_costs_matches_price_change():
    df = data.synthetic(n=300, seed=1)
    res = run_backtest(df, BuyAndHold(), 1000, NO_COSTS, FULL)
    expected = 1000 * df["close"].iloc[-1] / df["open"].iloc[1]
    assert res.equity.iloc[-1] == pytest.approx(expected)


def test_costs_reduce_result():
    df = data.synthetic(n=500, seed=2)
    free = run_backtest(df, SmaCross(5, 20), 1000, NO_COSTS, FULL)
    paid = run_backtest(df, SmaCross(5, 20), 1000, CostModel(), FULL)
    assert paid.equity.iloc[-1] < free.equity.iloc[-1]


def test_position_size_limit():
    df = frame([100] * 4, [100] * 4)
    limits = RiskLimits(max_position_pct=0.25, max_daily_loss_pct=1, stop_loss_pct=None)
    res = run_backtest(df, Fixed([1, 1, 1, 1]), 1000, NO_COSTS, limits)
    assert res.trades[0].qty * 100 == pytest.approx(250)


def test_stop_loss_and_gap_exit():
    # Entra en 100; la vela siguiente abre en 90 (gap bajo el stop de 95).
    df = frame([100, 100, 90, 90], [100, 100, 90, 90])
    limits = RiskLimits(max_position_pct=1, max_daily_loss_pct=1, stop_loss_pct=0.05)
    res = run_backtest(df, Fixed([1, 1, 1, 1]), 1000, NO_COSTS, limits)
    t = res.trades[0]
    assert t.exit_reason == "stop_loss"
    assert t.exit_price == 90  # sale a la apertura, no al stop
    assert len(res.trades) == 1  # no reentra hasta que la señal vuelva a 0


def test_daily_loss_blocks_new_entries():
    df = frame([100, 100, 80, 80, 80], [100, 100, 80, 80, 80])
    limits = RiskLimits(max_position_pct=1, max_daily_loss_pct=0.05, stop_loss_pct=None)
    res = run_backtest(df, Fixed([1, 1, 0, 1, 1]), 1000, NO_COSTS, limits)
    assert len(res.trades) == 1
    assert any("pérdida diaria" in m for m in res.risk_log)


def test_metrics():
    eq = pd.Series([100, 120, 90, 110.0])
    assert max_drawdown(eq) == pytest.approx(-0.25)
    df = data.synthetic(n=200)
    stats = summary(run_backtest(df, SmaCross(5, 20)))
    assert stats["operaciones"] >= 1
    assert stats["max_drawdown_pct"] <= 0
