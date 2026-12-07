import asyncio

import pandas as pd
import pytest

from tradingbot import data
from tradingbot.candles import CandleBuilder
from tradingbot.feeds import Quote, ReplayFeed, Trade
from tradingbot.feeds.alpaca import AlpacaFatalError, AlpacaFeed
from tradingbot.live import run
from tradingbot.market_state import MarketState


def ts(s):
    return pd.Timestamp(f"2024-01-01 00:{s}", tz="UTC")


def trade(s, price, size=1.0, side=None):
    return Trade(ts(s), "X", price, size, side)


def test_timeframe_parsing():
    assert data.timeframe_to_timedelta("5m") == pd.Timedelta(minutes=5)
    assert data.timeframe_to_timedelta("1h") == pd.Timedelta(hours=1)
    with pytest.raises(ValueError):
        data.timeframe_to_timedelta("1min")


def test_candle_builder_ohlcv_and_gaps():
    cb = CandleBuilder("1m")
    assert cb.add(trade("00:05", 100)) == []
    cb.add(trade("00:30", 105, 2))
    cb.add(trade("00:50", 99))
    closed = cb.add(trade("03:10", 101))  # salta los minutos 1 y 2
    assert len(closed) == 3
    first = closed[0]
    assert (first.open, first.high, first.low, first.close, first.volume) == (100, 105, 99, 99, 4)
    assert closed[1].volume == 0 and closed[1].close == 99
    assert cb.add(trade("02:59", 50)) == []  # trade atrasado ignorado
    assert len(cb.frame()) == 3


def test_quote_metrics():
    q = Quote(ts("00:00"), "X", 99.0, 3.0, 101.0, 1.0)
    assert q.mid == 100
    assert q.spread_bps == pytest.approx(200)
    assert q.imbalance == pytest.approx(0.5)


def test_market_state_snapshot():
    ms = MarketState(fast=3, slow=5, vol_window=3)
    ms.on_trade(trade("00:00", 100, 3, "buy"))
    ms.on_trade(trade("00:01", 100, 1, "sell"))
    ms.on_quote(Quote(ts("00:02"), "X", 99.9, 1, 100.1, 1))
    bars = data.synthetic(n=50, drift=0.01, volatility=0.001)
    snap = ms.snapshot(bars)
    assert snap.trade_flow == pytest.approx(0.5)
    assert snap.trend == "alcista"
    assert snap.volatility_pct is not None
    assert "precio" in snap.line()


def test_alpaca_parse():
    t = AlpacaFeed.parse({"T": "t", "S": "SPY", "p": 500.1, "s": 10, "t": "2024-01-02T15:00:00Z"})
    assert isinstance(t, Trade) and t.price == 500.1
    q = AlpacaFeed.parse({"T": "q", "S": "SPY", "bp": 500, "bs": 2, "ap": 500.2, "as": 1,
                          "t": "2024-01-02T15:00:00Z"})
    assert isinstance(q, Quote) and q.ask == 500.2
    assert AlpacaFeed.parse({"T": "success", "msg": "authenticated"}) is None
    with pytest.raises(AlpacaFatalError):
        AlpacaFeed.parse({"T": "error", "code": 402, "msg": "auth failed"})


def test_live_run_on_replay_matches_history():
    df = data.synthetic(n=120, freq="1min")
    out = []
    candles = asyncio.run(run(ReplayFeed(df), timeframe="1m", print_every=0, out=out.append))
    rebuilt = candles.frame()
    assert len(rebuilt) == len(df) - 1  # la última vela sigue abierta
    pd.testing.assert_series_equal(rebuilt["close"], df["close"].iloc[:-1], check_names=False,
                                   check_freq=False, check_index_type=False)
    assert any("señal" in line for line in out)
