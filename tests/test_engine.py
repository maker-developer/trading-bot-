import pandas as pd
import pytest

from tradingbot.brokers import LiveBroker, PaperBroker
from tradingbot.config import LIVE_CONFIRM_TEXT, Config
from tradingbot.engine import Engine
from tradingbot.notifier import Notifier
from tradingbot.store import Store

TF = pd.Timedelta(hours=4)
T0 = pd.Timestamp("2026-01-01", tz="UTC")


class FakeMarket:
    """Imita la parte de ccxt que usa el motor."""

    def __init__(self, closes):
        self.closes = list(closes)
        self.price = self.closes[-1]

    def fetch_ohlcv(self, symbol, timeframe, limit=720):
        rows = []
        for i, c in enumerate(self.closes):
            ts = int((T0 + TF * i).timestamp() * 1000)
            rows.append([ts, c, c * 1.001, c * 0.999, c, 1.0])
        return rows[-limit:]

    def fetch_ticker(self, symbol):
        return {"last": self.price, "bid": self.price * 0.9999, "ask": self.price * 1.0001}

    def add(self, close):
        self.closes.append(close)
        self.price = close


class Clock:
    def __init__(self, market):
        self.market = market

    def __call__(self):
        # justo después de cerrar la última vela del mercado falso
        return T0 + TF * len(self.market.closes) + pd.Timedelta(minutes=1)


class Recorder(Notifier):
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, text):
        self.sent.append(text)


def make(tmp_path, closes, **cfg_kw):
    cfg = Config(sma_window=5, sma_band=0.0, paper_fee_pct=0.0, paper_slippage_pct=0.0,
                 db_path=str(tmp_path / "bot.sqlite"), **cfg_kw)
    store = Store(cfg.db_path)
    market = FakeMarket(closes)
    broker = PaperBroker(store, 10_000, cfg.paper_fee_pct, cfg.paper_slippage_pct)
    notes = Recorder()
    eng = Engine(cfg, market, broker, store, notes, clock=Clock(market))
    return eng, market, store, notes


def test_buys_on_uptrend_and_sells_on_downtrend(tmp_path):
    eng, market, store, notes = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105])
    eng.step()
    cash, qty = eng.broker.balances()
    assert qty > 0 and cash == pytest.approx(0, abs=1e-6)
    assert store.get("entry_price") is not None
    assert any("COMPRA" in s for s in notes.sent)

    for c in [100, 95, 90]:
        market.add(c)
        eng.step()
    cash, qty = eng.broker.balances()
    assert qty == 0 and cash > 0
    fills = store.frame("fills")
    assert list(fills["side"]) == ["buy", "sell"]
    assert len(store.frame("equity")) >= 1


def test_same_candle_is_not_traded_twice_after_restart(tmp_path):
    eng, market, store, _ = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105])
    eng.step()
    eng2 = Engine(eng.cfg, market, eng.broker, store, Recorder(), clock=eng.clock)
    eng2.step()
    assert len(store.frame("fills")) == 1


def test_emergency_stop_and_no_reentry_until_reset(tmp_path):
    eng, market, store, notes = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105],
                                     stop_loss_pct=0.05)
    eng.step()
    market.price = 95  # cae dentro de la vela, antes del cierre
    eng.step()
    assert eng.broker.balances()[1] == 0
    assert store.frame("fills")["reason"].iloc[-1] == "stop_loss"
    assert store.get("wait_for_reset") is True
    market.add(106)  # señal sigue en 1: no debe volver a comprar
    eng.step()
    assert len(store.frame("fills")) == 2


def test_drawdown_halt_closes_and_blocks(tmp_path):
    eng, market, store, notes = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105],
                                     stop_loss_pct=0.0, max_drawdown_halt_pct=0.2)
    eng.step()
    market.price = 80
    eng.step()
    assert store.get("halted") is True
    assert eng.broker.balances()[1] == 0
    assert any("PARADA" in s for s in notes.sent)
    for c in [100, 80, 90, 120, 130]:
        market.add(c)
        eng.step()
    assert eng.broker.balances()[1] == 0


def test_pause_blocks_entries(tmp_path):
    eng, market, store, _ = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105])
    eng.handle_command("/pausa")
    eng.step()
    assert eng.broker.balances()[1] == 0
    eng.handle_command("/reanudar")
    market.add(106)
    eng.step()
    assert eng.broker.balances()[1] > 0


def test_daily_order_limit(tmp_path):
    eng, market, store, _ = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105],
                                 max_orders_per_day=1)
    # Todo ocurre el mismo día para la capa de riesgo (el reloj falso avanza 4 h por vela)
    day = eng.clock().date()
    eng.risk.new_bar = lambda d, e, f=eng.risk.new_bar: f(day, e)
    eng.step()  # 1 orden: compra
    for c in [90, 80, 120, 130]:  # vende (cerrar siempre se permite) y luego no recompra
        market.add(c)
        eng.step()
    assert list(store.frame("fills")["side"]) == ["buy", "sell"]
    assert any("límite de órdenes" in m for m in store.frame("events")["message"])


def test_status_text_and_summary(tmp_path):
    eng, market, store, notes = make(tmp_path, [100] * 10 + [101, 102, 103, 104, 105],
                                     daily_summary_hour_utc=0)
    eng.step()
    assert "Capital" in eng.status_text()
    eng.daily_summary()
    eng.daily_summary()
    assert sum("Resumen diario" in s for s in notes.sent) == 1


def test_config_from_env_and_live_guard(tmp_path):
    cfg = Config.from_env({"BOT_PAPER_CAPITAL": "5000", "BOT_SMA_WINDOW": "200",
                           "TELEGRAM_BOT_TOKEN": "abc", "BOT_DB_PATH": str(tmp_path / "x.db")})
    assert cfg.paper_capital == 5000 and cfg.sma_window == 200 and cfg.telegram_token == "abc"
    assert cfg.public_dict()["telegram_token"] == "***"
    live = Config(mode="live", api_key="k", api_secret="s", max_live_capital=100,
                  db_path=str(tmp_path / "y.db"))
    with pytest.raises(ValueError, match="BOT_LIVE_CONFIRM"):
        live.validate()
    live.live_confirm = LIVE_CONFIRM_TEXT
    live.validate()


class FakeExchange:
    """ccxt falso: la orden límite se llena a medias y el resto va a mercado."""

    def __init__(self):
        self.orders, self.created = {}, []
        self.usd, self.btc = 1_000.0, 0.0

    def load_markets(self):
        return {}

    def market(self, symbol):
        return {"base": "BTC", "quote": "USD", "limits": {"amount": {"min": 0.0001}}}

    def amount_to_precision(self, symbol, a):
        return f"{a:.8f}"

    def price_to_precision(self, symbol, p):
        return f"{p:.1f}"

    def fetch_balance(self):
        return {"free": {"USD": self.usd}, "total": {"USD": self.usd, "BTC": self.btc}}

    def fetch_order_book(self, symbol, limit=5):
        return {"bids": [[100.0, 1]], "asks": [[100.1, 1]]}

    def create_order(self, symbol, type_, side, amount, price=None, params=None):
        oid = str(len(self.created) + 1)
        amount = float(amount)
        filled = amount / 2 if type_ == "limit" else amount
        px = float(price) if price else 100.2
        self.orders[oid] = {"id": oid, "status": "open" if type_ == "limit" else "closed",
                            "filled": filled, "cost": filled * px,
                            "fee": {"cost": filled * px * 0.004}}
        self.created.append((type_, side, amount))
        return {"id": oid}

    def fetch_order(self, oid, symbol):
        return self.orders[oid]

    def cancel_order(self, oid, symbol):
        self.orders[oid]["status"] = "canceled"

    def fetch_open_orders(self, symbol, since=None):
        return [o for o in self.orders.values() if o["status"] == "open"]

    def fetch_my_trades(self, symbol, since=None):
        return getattr(self, "trades", [])


def test_live_broker_reconciles_after_crash_mid_buy(tmp_path):
    """La compra llega a Kraken pero la respuesta se pierde: el bot no debe volver a
    comprar como si no tuviera nada, ni pasarse del tope de capital."""
    import time as _time
    from tradingbot.brokers import Ticker
    ex = FakeExchange()
    real_create = ex.create_order

    def create_then_fail(*a, **kw):
        real_create(*a, **kw)
        now = int(_time.time() * 1000)
        ex.trades = [{"side": "buy", "timestamp": now, "amount": 4.0, "cost": 400.8,
                      "price": 100.2, "fee": {"cost": 3.2}, "order": "1"}]
        ex.usd -= 404.0
        ex.btc += 4.0
        raise TimeoutError("red caída")

    ex.create_order = create_then_fail
    store = Store(str(tmp_path / "live.db"))
    broker = LiveBroker(ex, "BTC/USD", store, max_capital=500, sleep=lambda s: None)
    with pytest.raises(TimeoutError):
        broker.buy(500, Ticker(100, 100.1, 100), "signal")
    assert store.get("live_pending") is None
    assert store.get("live_qty") == pytest.approx(4.0)
    assert store.get("entry_price") == pytest.approx(100.2)
    cash, qty = broker.balances()
    assert qty == pytest.approx(4.0)
    assert cash <= 500 - 4.0 * 100.2 + 1e-6  # el tope sigue respetándose
    assert len(store.frame("fills")) == 1


def test_live_broker_pending_blocks_until_exchange_answers(tmp_path):
    """Si el proceso cayó a mitad de orden y el exchange no responde, no se opera."""
    ex = FakeExchange()
    store = Store(str(tmp_path / "live.db"))
    broker = LiveBroker(ex, "BTC/USD", store, max_capital=500, sleep=lambda s: None)
    store.set("live_qty", 3.0)
    store.set("live_pending", {"side": "sell", "reason": "signal", "since_ms": 0})

    def down(*a, **kw):
        raise ConnectionError("Kraken no responde")

    ex.fetch_my_trades = down
    with pytest.raises(ConnectionError):
        broker.balances()
    # Vuelve la red: la venta se había ejecutado; el bot ya no cree tener BTC
    ex.btc = 2.0  # BTC del usuario
    ex.fetch_my_trades = lambda symbol, since=None: [
        {"side": "sell", "timestamp": 1, "amount": 3.0, "price": 100.0, "order": "9"}]
    assert broker.balances()[1] == 0
    assert store.get("entry_price") is None


def test_live_broker_maker_then_market(tmp_path):
    ex = FakeExchange()
    store = Store(str(tmp_path / "live.db"))
    broker = LiveBroker(ex, "BTC/USD", store, max_capital=500, maker_attempts=1,
                        sleep=lambda s: None)
    assert broker.balances() == (500, 0)  # limitado por max_capital
    from tradingbot.brokers import Ticker
    fill = broker.buy(500, Ticker(100, 100.1, 100), "signal")
    assert [c[0] for c in ex.created] == ["limit", "market"]
    assert fill.qty == pytest.approx(ex.created[0][2])
    assert 100 <= fill.price <= 100.2
    assert len(store.frame("fills")) == 1
    assert store.get("live_qty") == pytest.approx(fill.qty)


def test_live_broker_ignores_btc_user_already_had(tmp_path):
    ex = FakeExchange()
    ex.btc = 2.0  # BTC del usuario, comprado fuera del bot
    store = Store(str(tmp_path / "live.db"))
    broker = LiveBroker(ex, "BTC/USD", store, max_capital=500, sleep=lambda s: None)
    assert broker.balances()[1] == 0
    from tradingbot.brokers import Ticker
    assert broker.sell_all(Ticker(100, 100.1, 100), "signal") is None
    assert ex.created == []


def test_notifier_only_accepts_own_chat():
    n = Notifier("tok", "42")
    updates = {"result": [
        {"update_id": 1, "message": {"chat": {"id": 42}, "text": "/pausa"}},
    ]}
    n._call = lambda method, params, timeout=15: updates
    assert n.poll_commands() == []  # el primer sondeo descarta mensajes viejos
    updates = {"result": [
        {"update_id": 2, "message": {"chat": {"id": 7}, "text": "/pausa"}},
        {"update_id": 3, "message": {"chat": {"id": 42}, "text": "/estado ahora"}},
    ]}
    n._call = lambda method, params, timeout=15: updates
    assert n.poll_commands() == ["/estado"]


def test_env_example_parses(tmp_path, monkeypatch):
    from tradingbot.live import load_dotenv

    for k in list(__import__("os").environ):
        if k.startswith("BOT_") or k.startswith("TELEGRAM_") or k.startswith("EXCHANGE_"):
            monkeypatch.delenv(k, raising=False)
    load_dotenv(".env.example")
    cfg = Config.from_env()
    assert cfg.mode == "paper" and cfg.exchange == "kraken" and cfg.sma_window == 300
    assert cfg.max_drawdown_halt_pct == 0.5 and cfg.telegram_token == ""
    import os

    for k in [k for k in os.environ if k.startswith(("BOT_", "TELEGRAM_", "EXCHANGE_", "ALPACA_"))]:
        os.environ.pop(k)  # limpiar lo que cargó load_dotenv
