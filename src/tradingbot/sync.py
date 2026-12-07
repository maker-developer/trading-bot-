"""Puente con Supabase: la app del iPhone funciona desde cualquier lugar.

La Mac mini no abre ningún puerto: este proceso SALE hacia Supabase para

1. subir cada 30 s una copia de lo que muestra la app (estado, capital, gráfico,
   operaciones, actividad, ajustes) a la tabla `bot_snapshots`;
2. revisar cada pocos segundos la tabla `bot_commands` (órdenes que la app dejó) y
   aplicarlas con exactamente las mismas reglas que la API local
   (`tradingbot.api.COMMANDS`). Las órdenes con más de 10 minutos caducan.

Necesita en .env (solo en la Mac, nunca en Git ni en la app):

  SUPABASE_URL=https://xxxx.supabase.co
  SUPABASE_SERVICE_ROLE_KEY=...      # clave secreta (sb_secret_... o service_role)
  SUPABASE_OWNER_EMAIL=tu@correo     # el usuario con el que entras en la app

Uso:
  tradingbot-sync                    # proceso continuo (lo arranca launchd)
  tradingbot-sync --once             # una sincronización y salir
  tradingbot-sync --create-user      # crea tu usuario de la app (pide la contraseña)
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from .api import (COMMANDS, CommandError, build_status, chart_payload, equity_payload,
                  events_payload, lab_payload, settings_payload, trades_payload)
from .config import Config
from .live import load_dotenv
from .store import Store

log = logging.getLogger("tradingbot.sync")

EQUITY_PERIODS = (7, 30, 90, 365, 3650)
COMMAND_TTL = timedelta(minutes=10)


class SupabaseError(RuntimeError):
    pass


class Supabase:
    """Cliente mínimo de la API REST de Supabase (sin dependencias extra)."""

    def __init__(self, url: str, key: str, timeout: float = 15) -> None:
        if not url.startswith("https://"):
            raise SupabaseError("SUPABASE_URL debe empezar por https://")
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout
        cafile = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
        self._ctx = ssl.create_default_context(cafile=cafile) if cafile else None

    def request(self, method: str, path: str, body=None, prefer: str | None = None):
        headers = {"apikey": self.key, "Accept": "application/json"}
        if not self.key.startswith("sb_"):  # claves antiguas (JWT service_role)
            headers["Authorization"] = f"Bearer {self.key}"
        data = None
        if body is not None:
            data = json.dumps(body, allow_nan=False, default=str).encode()
            headers["Content-Type"] = "application/json"
        if prefer:
            headers["Prefer"] = prefer
        req = urllib.request.Request(self.url + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode(errors="replace")
            raise SupabaseError(f"{method} {path.split('?')[0]} → {e.code}: {detail}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SupabaseError(f"Sin conexión con Supabase: {e}") from None
        return json.loads(raw) if raw else None

    # --- usuarios (API de administración, solo con la clave secreta) ---

    def find_user_id(self, email: str) -> str | None:
        page = 1
        while True:
            res = self.request("GET", f"/auth/v1/admin/users?page={page}&per_page=100")
            users = res.get("users", []) if isinstance(res, dict) else res or []
            for u in users:
                if (u.get("email") or "").lower() == email.lower():
                    return u["id"]
            if len(users) < 100:
                return None
            page += 1

    def create_user(self, email: str, password: str) -> str:
        res = self.request("POST", "/auth/v1/admin/users",
                           {"email": email, "password": password, "email_confirm": True})
        return res["id"]


def _clean(obj):
    """JSON válido: NaN/inf → null."""
    if isinstance(obj, float) and (obj != obj or obj in (float("inf"), float("-inf"))):
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def snapshots(cfg: Config, store: Store) -> dict[str, dict]:
    snap = {
        "status": build_status(cfg, store),
        "chart": chart_payload(store),
        "trades": trades_payload(store),
        "events": events_payload(store),
        "settings": settings_payload(cfg, store),
    }
    for days in EQUITY_PERIODS:
        snap[f"equity_{days}"] = equity_payload(store, days)
    from .report import PERIODS, build_report

    for days in PERIODS:
        snap[f"report_{days}"] = build_report(cfg, days)
    lab = lab_payload(cfg)
    snap["lab"] = lab
    if lab.get("available"):
        from .lab import STRATEGIES

        for sid in STRATEGIES:
            detail = lab_payload(cfg, sid)["strategies"]
            if detail:
                snap[f"lab_{sid}"] = detail[0]
    return {k: _clean(v) for k, v in snap.items()}


def _parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class Bridge:
    def __init__(self, cfg: Config, sb: Supabase, owner: str, clock=None, notifier=None) -> None:
        self.cfg = cfg
        self.sb = sb
        self.owner = owner
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.notifier = notifier

    def watchdog(self) -> list[str]:
        """Vigilante: este proceso es independiente del bot y del laboratorio, así que
        puede avisar si alguno se cuelga o se cae (y cuando vuelve)."""
        from .api import health_payload

        store = Store(self.cfg.db_path)
        alerts = []
        try:
            h = health_payload(self.cfg, store)
            checks = [("bot", "El bot principal", h["bot_ok"], h["bot_age_min"])]
            if h["lab_age_min"] is not None:
                checks.append(("lab", "El laboratorio", h["lab_ok"], h["lab_age_min"]))
            for key, name, ok, age in checks:
                was_ok = store.get(f"watch_{key}_ok", True)
                if was_ok and not ok:
                    mins = "nunca" if age is None else f"hace {age:.0f} min"
                    alerts.append(f"⚠️ {name} no responde (última señal: {mins}). "
                                  "Revisa la Mac mini.")
                elif not was_ok and ok:
                    alerts.append(f"✅ {name} vuelve a funcionar.")
                if was_ok != ok:
                    store.set(f"watch_{key}_ok", ok)
                    store.add_event("riesgo" if not ok else "info", alerts[-1])
        finally:
            store.close()
        for msg in alerts:
            if self.notifier is not None:
                self.notifier.send(msg)
            log.warning(msg)
        return alerts

    def push(self) -> None:
        store = Store(self.cfg.db_path)
        try:
            snap = snapshots(self.cfg, store)
        finally:
            store.close()
        now = self.clock().isoformat()
        rows = [{"owner": self.owner, "kind": k, "data": v, "updated_at": now}
                for k, v in snap.items()]
        self.sb.request("POST", "/rest/v1/bot_snapshots?on_conflict=owner,kind", rows,
                        prefer="resolution=merge-duplicates,return=minimal")

    def process_commands(self) -> int:
        q = urllib.parse.urlencode({"owner": f"eq.{self.owner}", "status": "eq.pending",
                                    "order": "id.asc", "limit": "20",
                                    "select": "id,action,payload,created_at"})
        pending = self.sb.request("GET", f"/rest/v1/bot_commands?{q}") or []
        for cmd in pending:
            status, result = self._apply(cmd)
            self.sb.request(
                "PATCH", f"/rest/v1/bot_commands?id=eq.{int(cmd['id'])}&status=eq.pending",
                {"status": status, "result": _clean(result),
                 "processed_at": self.clock().isoformat()},
                prefer="return=minimal")
        return len(pending)

    def _apply(self, cmd: dict) -> tuple[str, dict]:
        action = cmd.get("action")
        if self.clock() - _parse_ts(cmd["created_at"]) > COMMAND_TTL:
            return "expired", {"detail": "La orden llegó tarde (más de 10 min) y no se aplicó."}
        if action not in COMMANDS:
            return "error", {"detail": "Orden no permitida"}
        store = Store(self.cfg.db_path)
        try:
            out = COMMANDS[action](self.cfg, store, cmd.get("payload") or {})
            return "done", out
        except CommandError as e:
            return "error", {"detail": e.detail}
        finally:
            store.close()

    def prune(self) -> None:
        old = (self.clock() - timedelta(days=7)).isoformat()
        q = urllib.parse.urlencode({"owner": f"eq.{self.owner}", "status": "neq.pending",
                                    "created_at": f"lt.{old}"})
        self.sb.request("DELETE", f"/rest/v1/bot_commands?{q}", prefer="return=minimal")

    def run_forever(self, push_every: float = 30, poll_every: float = 4) -> None:
        last_push = last_prune = last_watch = 0.0
        failures = 0
        while True:
            now = time.monotonic()
            if now - last_watch >= 60:
                last_watch = now
                try:
                    self.watchdog()
                except Exception:  # noqa: BLE001 — el vigilante tampoco debe tumbar el puente
                    log.exception("Error en el vigilante")
            try:
                changed = self.process_commands()
                now = time.monotonic()
                if changed or now - last_push >= push_every:
                    self.push()
                    last_push = now
                if now - last_prune >= 3600:
                    self.prune()
                    last_prune = now
                if failures:
                    log.info("Conexión con Supabase recuperada")
                failures = 0
            except SupabaseError as e:
                failures += 1
                if failures in (1, 10) or failures % 100 == 0:
                    log.warning("%s (intento %d)", e, failures)
            except Exception:  # noqa: BLE001 — el puente nunca debe tumbarse
                failures += 1
                log.exception("Error inesperado en el puente")
            time.sleep(min(poll_every * (2 ** min(failures, 4)), 60) if failures else poll_every)


def client_from_env() -> Supabase:
    url = os.environ.get("SUPABASE_URL", "").strip()
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise SystemExit("Faltan SUPABASE_URL y SUPABASE_SERVICE_ROLE_KEY en .env (GUIA.md, paso 5c).")
    return Supabase(url, key)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Puente del bot con Supabase (app desde cualquier lugar)")
    p.add_argument("--env", default=".env")
    p.add_argument("--once", action="store_true", help="Sincronizar una vez y salir")
    p.add_argument("--create-user", action="store_true",
                   help="Crear el usuario de la app con SUPABASE_OWNER_EMAIL")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(args.env)
    sb = client_from_env()
    email = os.environ.get("SUPABASE_OWNER_EMAIL", "").strip()
    if not email:
        raise SystemExit("Falta SUPABASE_OWNER_EMAIL en .env: el correo con el que entrarás en la app.")

    if args.create_user:
        if sb.find_user_id(email):
            print(f"El usuario {email} ya existe.")
            return
        pw = getpass.getpass(f"Contraseña nueva para {email} (mín. 12 caracteres): ")
        if len(pw) < 12 or pw != getpass.getpass("Repítela: "):
            raise SystemExit("Las contraseñas no coinciden o son demasiado cortas.")
        sb.create_user(email, pw)
        print(f"Usuario {email} creado. Úsalo para entrar en la app.")
        return

    owner = sb.find_user_id(email)
    if not owner:
        raise SystemExit(f"No existe el usuario {email}. Créalo con: tradingbot-sync --create-user")
    cfg = Config.from_env()
    cfg.validate()
    Store(cfg.db_path).close()
    from .run import build_notifier

    bridge = Bridge(cfg, sb, owner, notifier=build_notifier(cfg, prefix=""))
    if args.once:
        n = bridge.process_commands()
        bridge.push()
        print(f"Sincronizado. Órdenes procesadas: {n}")
        return
    log.info("Puente con Supabase activo para %s", email)
    bridge.run_forever()


if __name__ == "__main__":
    main()
