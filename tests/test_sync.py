import json
import urllib.parse
from datetime import datetime, timedelta, timezone

import pytest

from tradingbot.brokers import PaperBroker
from tradingbot.config import Config
from tradingbot.engine import Engine
from tradingbot.store import Store
from tradingbot.sync import Bridge

from test_engine import Clock, FakeMarket, Recorder

OWNER = "11111111-1111-1111-1111-111111111111"
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


class FakeSupabase:
    """Imita lo justo de PostgREST para las dos tablas."""

    def __init__(self):
        self.snapshots = {}
        self.commands = []
        self.calls = []

    def add_command(self, action, payload=None, owner=OWNER, age=timedelta(seconds=5)):
        cmd = {"id": len(self.commands) + 1, "owner": owner, "action": action,
               "payload": payload or {}, "status": "pending", "result": None,
               "created_at": (NOW - age).isoformat()}
        self.commands.append(cmd)
        return cmd

    def request(self, method, path, body=None, prefer=None):
        json.dumps(body, allow_nan=False)  # lo que se envía debe ser JSON válido
        self.calls.append((method, path))
        table, _, query = path.removeprefix("/rest/v1/").partition("?")
        q = dict(urllib.parse.parse_qsl(query))
        if table == "bot_snapshots" and method == "POST":
            for row in body:
                self.snapshots[(row["owner"], row["kind"])] = row["data"]
            return None
        if table == "bot_commands":
            def match(c):
                for col in ("owner", "status", "id"):
                    if col in q:
                        op, val = q[col].split(".", 1)
                        same = str(c[col]) == val
                        if (op == "eq") != same:
                            return False
                return True
            rows = [c for c in self.commands if match(c)]
            if method == "GET":
                return [dict(c) for c in rows]
            if method == "PATCH":
                for c in rows:
                    c.update(body)
                return None
            if method == "DELETE":
                return None
        raise AssertionError(f"llamada inesperada {method} {path}")


@pytest.fixture
def setup(tmp_path):
    cfg = Config(sma_window=5, sma_band=0.0, paper_fee_pct=0.0, paper_slippage_pct=0.0,
                 db_path=str(tmp_path / "bot.sqlite"), lab_db_path=str(tmp_path / "lab.sqlite"))
    store = Store(cfg.db_path)
    market = FakeMarket([100] * 10 + [101, 102, 103, 104, 105])
    eng = Engine(cfg, market, PaperBroker(store, 10_000, 0, 0), store, Recorder(),
                 clock=Clock(market))
    eng.step()
    sb = FakeSupabase()
    return cfg, eng, sb, Bridge(cfg, sb, OWNER, clock=lambda: NOW)


def test_push_uploads_everything_the_app_shows(setup):
    _, _, sb, bridge = setup
    bridge.push()
    kinds = {k for (o, k) in sb.snapshots if o == OWNER}
    assert {"status", "chart", "trades", "events", "settings", "equity_90"} <= kinds
    assert sb.snapshots[(OWNER, "status")]["btc"] > 0
    assert sb.snapshots[(OWNER, "trades")]["trades"][0]["side"] == "buy"


def test_commands_are_applied_with_the_same_rules(setup):
    _, eng, sb, bridge = setup
    pause = sb.add_command("pause")
    good = sb.add_command("settings", {"stop_loss_pct": 0.1})
    bad = sb.add_command("settings", {"stop_loss_pct": 0.9})
    live = sb.add_command("settings", {"mode": "live"})
    assert bridge.process_commands() == 4
    assert pause["status"] == "done" and eng.store.get("paused") is True
    assert good["status"] == "done" and eng.store.get("overrides")["stop_loss_pct"] == 0.1
    assert bad["status"] == "error" and "entre" in bad["result"]["detail"]
    assert live["status"] == "error"
    eng.step()
    assert eng.risk.limits.stop_loss_pct == 0.1


def test_old_unknown_and_foreign_commands(setup):
    _, eng, sb, bridge = setup
    old = sb.add_command("pause", age=timedelta(minutes=30))
    weird = sb.add_command("withdraw")
    foreign = sb.add_command("pause", owner="22222222-2222-2222-2222-222222222222")
    halt = sb.add_command("reset_halt")
    bridge.process_commands()
    assert old["status"] == "expired" and not eng.store.get("paused")
    assert weird["status"] == "error"
    assert foreign["status"] == "pending"  # de otro usuario: no se toca
    assert halt["status"] == "error" and "no está parado" in halt["result"]["detail"]


def test_lab_and_health_in_snapshots(setup, tmp_path):
    cfg, _, sb, bridge = setup
    bridge.push()
    assert sb.snapshots[(OWNER, "lab")]["available"] is False
    assert "health" in sb.snapshots[(OWNER, "status")]


def test_register_device_command(setup):
    _, eng, sb, bridge = setup
    ok = sb.add_command("register_device", {"token": "ab" * 32, "name": "iPhone"})
    bad = sb.add_command("register_device", {"token": "no-hex"})
    bridge.process_commands()
    assert ok["status"] == "done"
    assert bad["status"] == "error"
    assert eng.store.get("push_devices")[0]["token"] == "ab" * 32


def test_watchdog_alerts_once_and_on_recovery(setup):
    cfg, eng, sb, bridge = setup
    sent = []

    class N:
        def send(self, m):
            sent.append(m)

    bridge.notifier = N()
    eng.store.set("last_step", "2020-01-01T00:00:00+00:00")
    assert len(bridge.watchdog()) == 1 and "no responde" in sent[0]
    assert bridge.watchdog() == []           # no repite el aviso
    eng.store.set("last_step", datetime.now(timezone.utc).isoformat())
    assert "vuelve" in bridge.watchdog()[0]
