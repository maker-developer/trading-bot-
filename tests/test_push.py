import base64
import json

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tradingbot.notifier import MultiNotifier, Notifier
from tradingbot.push import ApnsSender, PushNotifier, register_device, valid_device_token
from tradingbot.store import Store

TOKEN = "a1" * 32


class Resp:
    def __init__(self, code, reason=""):
        self.status_code = code
        self._reason = reason

    def json(self):
        return {"reason": self._reason}


class FakeHTTP:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def post(self, url, headers, content):
        self.calls.append((url, headers, json.loads(content)))
        return self.answers.pop(0)


@pytest.fixture
def key_file(tmp_path):
    key = ec.generate_private_key(ec.SECP256R1())
    p = tmp_path / "AuthKey_TEST.p8"
    p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    return str(p), key.public_key()


def test_jwt_is_valid_es256(key_file):
    path, pub = key_file
    s = ApnsSender(path, "KEYID12345", "TEAMID1234", "com.x.app", client=FakeHTTP([]))
    jwt = s._token()
    h, c, sig = jwt.split(".")
    pad = lambda x: x + "=" * (-len(x) % 4)  # noqa: E731
    assert json.loads(base64.urlsafe_b64decode(pad(h))) == {"alg": "ES256", "kid": "KEYID12345"}
    assert json.loads(base64.urlsafe_b64decode(pad(c)))["iss"] == "TEAMID1234"
    raw = base64.urlsafe_b64decode(pad(sig))
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    pub.verify(der, f"{h}.{c}".encode(), ec.ECDSA(hashes.SHA256()))  # lanza si es inválida
    assert s._token() == jwt  # se reutiliza mientras no caduque


def test_send_tries_sandbox_then_production(key_file, tmp_path):
    http = FakeHTTP([Resp(400, "BadDeviceToken"), Resp(200)])
    s = ApnsSender(key_file[0], "K", "T", "com.x.app", client=http)
    store = Store(str(tmp_path / "b.sqlite"))
    register_device(store, TOKEN, "iPhone")
    n = PushNotifier(s, store).send("hola", critical=True)
    assert n == 1
    assert "sandbox" in http.calls[0][0] and "api.push.apple.com" in http.calls[1][0]
    assert http.calls[1][1]["apns-topic"] == "com.x.app"
    assert http.calls[1][2]["aps"]["interruption-level"] == "time-sensitive"
    assert store.get("push_devices")[0]["env"] == "production"  # recordado para la próxima


def test_register_device_validation(tmp_path):
    store = Store(str(tmp_path / "b.sqlite"))
    assert valid_device_token(TOKEN)
    for bad in ("", "xyz", "a" * 10, None, 123):
        with pytest.raises(ValueError):
            register_device(store, bad)
    for i in range(7):
        register_device(store, f"{i:02x}" * 32)
    assert len(store.get("push_devices")) == 5


def test_multinotifier_never_raises(tmp_path):
    class Boom:
        enabled = True

        def send(self, *a, **k):
            raise RuntimeError("red caída")

    m = MultiNotifier(Notifier(), Boom())
    m.send("⛔ prueba")  # no debe lanzar
    m.error("algo")
