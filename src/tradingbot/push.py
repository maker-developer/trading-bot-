"""Notificaciones push nativas al iPhone (Apple Push Notification service).

La app registra su "token de dispositivo" (por la API de casa o por Supabase) y el
bot avisa directamente en la pantalla de bloqueo: compras, ventas, riesgo, errores
y si el bot deja de responder.

Configuración (una vez, ver GUIA.md, paso 5d):
  BOT_APNS_KEY_FILE=secrets/AuthKey_XXXXXXXXXX.p8   # clave de Apple, solo en la Mac
  BOT_APNS_KEY_ID=XXXXXXXXXX
  BOT_APNS_TEAM_ID=XXXXXXXXXX
  BOT_APNS_TOPIC=com.robertomejias.botbtc            # bundle id de la app

Sin esos datos el bot funciona igual: las alertas quedan en el registro y en la app.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

log = logging.getLogger(__name__)

HOSTS = {"production": "https://api.push.apple.com",
         "sandbox": "https://api.sandbox.push.apple.com"}
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{64,200}$")
DEVICES_KEY = "push_devices"


def valid_device_token(token: object) -> bool:
    return isinstance(token, str) and bool(TOKEN_RE.fullmatch(token))


def register_device(store, token: str, name: str = "") -> list[dict]:
    """Guarda (o refresca) un iPhone que quiere recibir avisos."""
    if not valid_device_token(token):
        raise ValueError("Token de dispositivo no válido")
    devices = [d for d in (store.get(DEVICES_KEY) or []) if d.get("token") != token]
    devices.append({"token": token.lower(), "name": str(name)[:60],
                    "env": None, "added": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    store.set(DEVICES_KEY, devices[-5:])  # como mucho 5 dispositivos
    return devices[-5:]


class ApnsSender:
    """Envía avisos con una clave .p8 (JWT ES256) por HTTP/2."""

    JWT_TTL = 50 * 60  # Apple acepta tokens de hasta 1 h; se renuevan a los 50 min

    def __init__(self, key_file: str, key_id: str, team_id: str, topic: str,
                 client=None, clock=time.time) -> None:
        self.key_id, self.team_id, self.topic = key_id, team_id, topic
        self._key_pem = Path(key_file).read_bytes()
        self._client = client
        self._clock = clock
        self._jwt: tuple[str, float] | None = None

    @classmethod
    def from_config(cls, cfg) -> "ApnsSender | None":
        if not (cfg.apns_key_file and cfg.apns_key_id and cfg.apns_team_id):
            return None
        try:
            return cls(cfg.apns_key_file, cfg.apns_key_id, cfg.apns_team_id, cfg.apns_topic)
        except OSError as exc:
            log.warning("Avisos push desactivados: no se pudo leer la clave de Apple (%s)", exc)
            return None

    def _token(self) -> str:
        now = self._clock()
        if self._jwt and now - self._jwt[1] < self.JWT_TTL:
            return self._jwt[0]
        import base64

        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

        def b64(b: bytes) -> str:
            return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

        header = b64(json.dumps({"alg": "ES256", "kid": self.key_id}).encode())
        claims = b64(json.dumps({"iss": self.team_id, "iat": int(now)}).encode())
        key = serialization.load_pem_private_key(self._key_pem, password=None)
        der = key.sign(f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        r, s = decode_dss_signature(der)
        jwt = f"{header}.{claims}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
        self._jwt = (jwt, now)
        return jwt

    def _http(self):
        if self._client is None:
            import httpx

            self._client = httpx.Client(http2=True, timeout=15)
        return self._client

    def send(self, token: str, title: str, body: str, env: str | None = None,
             critical: bool = False) -> tuple[bool, str | None]:
        """Devuelve (enviado, entorno que funcionó). Prueba los dos entornos de Apple
        si no se sabe cuál usa el iPhone (las apps instaladas desde Xcode usan sandbox)."""
        payload = {"aps": {"alert": {"title": title, "body": body[:900]},
                           "sound": "default",
                           "interruption-level": "time-sensitive" if critical else "active"}}
        headers = {"authorization": f"bearer {self._token()}", "apns-topic": self.topic,
                   "apns-push-type": "alert", "apns-priority": "10"}
        for e in ([env] if env else ["sandbox", "production"]):
            try:
                r = self._http().post(f"{HOSTS[e]}/3/device/{token}", headers=headers,
                                      content=json.dumps(payload))
            except Exception as exc:  # red caída: nunca parar el bot por un aviso
                log.warning("APNs no disponible: %s", exc)
                return False, env
            if r.status_code == 200:
                return True, e
            reason = ""
            try:
                reason = r.json().get("reason", "")
            except ValueError:
                pass
            if reason in ("BadDeviceToken", "BadEnvironmentKeyInToken") and not env:
                continue  # probar el otro entorno
            log.warning("APNs rechazó el aviso (%s %s)", r.status_code, reason)
            return False, env
        return False, None


class PushNotifier:
    """Envía cada aviso a todos los iPhones registrados."""

    def __init__(self, sender: ApnsSender | None, store, app_name: str = "Bot BTC") -> None:
        self.sender, self.store, self.app_name = sender, store, app_name

    @property
    def enabled(self) -> bool:
        return self.sender is not None and bool(self.store.get(DEVICES_KEY))

    def send(self, text: str, title: str | None = None, critical: bool = False) -> int:
        if self.sender is None:
            return 0
        devices = self.store.get(DEVICES_KEY) or []
        sent, changed = 0, False
        for d in devices:
            ok, env = self.sender.send(d["token"], title or self.app_name, text,
                                       d.get("env"), critical)
            if ok:
                sent += 1
                if env and d.get("env") != env:
                    d["env"], changed = env, True
        if changed:
            self.store.set(DEVICES_KEY, devices)
        return sent
