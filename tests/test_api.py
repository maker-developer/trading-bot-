import pytest
from fastapi.testclient import TestClient

from tradingbot.api import create_app
from tradingbot.brokers import PaperBroker
from tradingbot.config import Config
from tradingbot.engine import Engine
from tradingbot.store import Store

from test_engine import Clock, FakeMarket, Recorder

TOKEN = "secreto-de-prueba"
H = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def setup(tmp_path):
    cfg = Config(sma_window=5, sma_band=0.0, paper_fee_pct=0.0, paper_slippage_pct=0.0,
                 db_path=str(tmp_path / "bot.sqlite"))
    store = Store(cfg.db_path)
    market = FakeMarket([100] * 10 + [101, 102, 103, 104, 105])
    broker = PaperBroker(store, 10_000, 0, 0)
    eng = Engine(cfg, market, broker, store, Recorder(), clock=Clock(market))
    eng.step()
    return cfg, eng, TestClient(create_app(cfg, TOKEN))


def test_requires_token(setup):
    _, _, c = setup
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/status").status_code == 401
    assert c.get("/api/status", headers={"Authorization": "Bearer otro"}).status_code == 401


def test_status_and_data(setup):
    cfg, eng, c = setup
    st = c.get("/api/status", headers=H).json()
    assert st["mode"] == "paper" and st["signal"] == 1 and st["btc"] > 0
    assert st["settings"]["stop_loss_pct"] == cfg.stop_loss_pct
    assert c.get("/api/trades", headers=H).json()["trades"][0]["side"] == "buy"
    assert len(c.get("/api/chart", headers=H).json()["points"]) > 0
    assert len(c.get("/api/equity", headers=H).json()["points"]) >= 1
    assert any("COMPRA" in e["message"] for e in c.get("/api/events", headers=H).json()["events"])


def test_pause_resume_from_app_reaches_engine(setup):
    _, eng, c = setup
    assert c.post("/api/pause", headers=H).json()["paused"] is True
    assert eng.store.get("paused") is True
    assert c.post("/api/resume", headers=H).json()["paused"] is False


def test_settings_are_bounded_and_applied(setup):
    _, eng, c = setup
    r = c.put("/api/settings", headers=H, json={"stop_loss_pct": 0.10, "max_position_pct": 0.5})
    assert r.status_code == 200 and r.json()["settings"]["stop_loss_pct"] == 0.10
    eng.step()
    assert eng.risk.limits.stop_loss_pct == 0.10 and eng.risk.limits.max_position_pct == 0.5
    # fuera de límites o claves no permitidas
    assert c.put("/api/settings", headers=H, json={"stop_loss_pct": 0.9}).status_code == 400
    assert c.put("/api/settings", headers=H, json={"mode": "live"}).status_code == 400
    assert c.put("/api/settings", headers=H, json={"max_position_pct": 2}).status_code == 400


def test_reset_halt(setup):
    _, eng, c = setup
    assert c.post("/api/reset-halt", headers=H).status_code == 409
    eng.store.set("halted", True)
    assert c.post("/api/reset-halt", headers=H).json()["halted"] is False
