import pandas as pd

from tradingbot.config import Config
from tradingbot.lab import STRATEGIES, LabStore
from tradingbot.report import build_report, weekly_message
from tradingbot.store import Store

NOW = pd.Timestamp("2026-12-14T13:00:00Z")


def make(tmp_path):
    cfg = Config(db_path=str(tmp_path / "bot.sqlite"), lab_db_path=str(tmp_path / "lab.sqlite"))
    s = Store(cfg.db_path)
    # Bot en efectivo todo el tiempo; BTC cae de 100 a 80 y rebota a 90.
    for i, px in enumerate([100, 95, 80, 85, 90]):
        ts = (NOW - pd.Timedelta(days=8) + pd.Timedelta(days=2 * i)).isoformat()
        s.add_equity(ts, px, 10_000, 0.0)
    s.close()
    lab = LabStore(cfg.lab_db_path)
    sid_up, sid_down = list(STRATEGIES)[:2]
    for i, (a, b) in enumerate([(10_000, 10_000), (10_500, 9_000), (11_000, 9_500)]):
        ts = (NOW - pd.Timedelta(days=6) + pd.Timedelta(days=3 * i)).isoformat()
        lab.add_lab_equity(ts, sid_up, a, 0, 0, 100)
        lab.add_lab_equity(ts, sid_down, b, 0, 0, 100)
    lab.close()
    return cfg, sid_up, sid_down


def test_ranking_returns_and_drawdowns(tmp_path):
    cfg, sid_up, sid_down = make(tmp_path)
    rep = build_report(cfg, 7, now=NOW)
    by_id = {r["id"]: r for r in rep["rows"]}
    assert rep["rows"][0]["id"] == sid_up and rep["rows"][0]["rank"] == 1
    assert round(by_id[sid_up]["ret_pct"], 1) == 10.0
    assert round(by_id[sid_down]["ret_pct"], 1) == -5.0
    assert round(by_id[sid_down]["max_dd_pct"], 1) == -10.0
    assert by_id["bot"]["ret_pct"] == 0 and by_id["bot"]["max_dd_pct"] == 0
    # BTC: la base es el último precio ANTES del periodo (100, hace 8 días), no el primero dentro (95)
    assert round(by_id["btc"]["ret_pct"], 1) == -10.0 and round(by_id["btc"]["max_dd_pct"], 1) == -20.0
    assert by_id["btc"]["kind"] == "ref"
    assert "Líder esta semana" in rep["headline"] and "lo superan" in rep["headline"]
    assert weekly_message(rep).startswith("📊 Resumen semanal")


def test_since_start_and_no_data(tmp_path):
    cfg, *_ = make(tmp_path)
    rep = build_report(cfg, 0, now=NOW)
    assert round({r["id"]: r for r in rep["rows"]}["btc"]["ret_pct"], 1) == -10.0
    empty = Config(db_path=str(tmp_path / "x.sqlite"), lab_db_path=str(tmp_path / "nope.sqlite"))
    rep = build_report(empty, 7, now=NOW)
    assert rep["rows"] == [] and "no hay datos" in rep["headline"]
