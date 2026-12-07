"""Alertas por Telegram (opcional).

Cómo obtener los datos (5 minutos):
1. En Telegram, habla con @BotFather, envía /newbot y copia el token.
2. Escribe cualquier mensaje a tu bot nuevo.
3. Abre https://api.telegram.org/bot<TOKEN>/getUpdates y copia "chat":{"id": ...}.
4. Pon TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID en .env.

Comandos que entiende el bot (solo desde tu chat):
/estado  /pausa  /reanudar  /ayuda
"""

from __future__ import annotations

import json
import logging
import time
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

API = "https://api.telegram.org/bot{token}/{method}"
COMMANDS = {"/estado", "/pausa", "/reanudar", "/ayuda", "/start"}


class Notifier:
    """Sin token, solo escribe en el log: el bot funciona igual."""

    def __init__(self, token: str = "", chat_id: str = "", prefix: str = "") -> None:
        self.token, self.chat_id, self.prefix = token, str(chat_id), prefix
        self._offset: int | None = None
        self._last_error_sent = 0.0

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def _call(self, method: str, params: dict, timeout: float = 15) -> dict:
        url = API.format(token=self.token, method=method)
        body = urllib.parse.urlencode(params).encode()
        with urllib.request.urlopen(url, data=body, timeout=timeout) as resp:
            return json.loads(resp.read())

    def send(self, text: str) -> None:
        text = f"{self.prefix}{text}"
        log.info("AVISO: %s", text)
        if not self.enabled:
            return
        try:
            self._call("sendMessage", {"chat_id": self.chat_id, "text": text})
        except Exception as exc:  # una alerta fallida nunca debe parar el bot
            log.warning("Telegram no disponible: %s", exc)

    def error(self, text: str, every_seconds: float = 1800) -> None:
        """Errores repetidos: como mucho un aviso cada 30 minutos."""
        now = time.monotonic()
        if now - self._last_error_sent >= every_seconds or self._last_error_sent == 0:
            self._last_error_sent = now
            self.send(f"⚠️ {text}")
        else:
            log.warning(text)

    def poll_commands(self) -> list[str]:
        """Devuelve los comandos nuevos enviados desde el chat autorizado."""
        if not self.enabled:
            return []
        params = {"timeout": 0}
        if self._offset is not None:
            params["offset"] = self._offset
        try:
            data = self._call("getUpdates", params)
        except Exception as exc:
            log.debug("getUpdates falló: %s", exc)
            return []
        first_poll = self._offset is None
        commands = []
        for upd in data.get("result", []):
            self._offset = upd["update_id"] + 1
            msg = upd.get("message") or {}
            if str(msg.get("chat", {}).get("id")) != self.chat_id:
                continue  # ignora a cualquier otra persona
            cmd = (msg.get("text") or "").strip().split()[0:1]
            if cmd and cmd[0].lower() in COMMANDS:
                commands.append(cmd[0].lower())
        if first_poll and self._offset is None:
            self._offset = 0
        # Al arrancar se descartan mensajes viejos: un /pausa de ayer no debe aplicarse hoy.
        return [] if first_poll else commands


class MultiNotifier:
    """Envía cada aviso por todos los canales configurados (Telegram y push al
    iPhone). Los comandos solo llegan por Telegram."""

    def __init__(self, telegram: Notifier, push=None) -> None:
        self.telegram, self.push = telegram, push
        self.prefix = telegram.prefix
        self._last_error_sent = 0.0

    @property
    def enabled(self) -> bool:
        return self.telegram.enabled or bool(self.push and self.push.enabled)

    def send(self, text: str) -> None:
        self.telegram.send(text)
        if self.push is not None:
            try:
                critical = text.startswith(("⛔", "💥", "⚠️"))
                self.push.send(text, title=f"Bot BTC {self.prefix.strip()}".strip(),
                               critical=critical)
            except Exception as exc:  # un aviso fallido nunca debe parar el bot
                log.warning("Aviso push fallido: %s", exc)

    def error(self, text: str, every_seconds: float = 1800) -> None:
        now = time.monotonic()
        if now - self._last_error_sent >= every_seconds or self._last_error_sent == 0:
            self._last_error_sent = now
            self.send(f"⚠️ {text}")
        else:
            log.warning(text)

    def poll_commands(self) -> list[str]:
        return self.telegram.poll_commands()
