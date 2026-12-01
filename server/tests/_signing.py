"""Пробный ключ подписи версий для проверок: настоящий ключ лежит у владельца."""
import base64
import hashlib
import os
import tempfile

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.services import onboarding

_key = Ed25519PrivateKey.generate()
_pub = os.path.join(tempfile.gettempdir(), 'tire_test_release_key.pub')
with open(_pub, 'w', encoding='ascii') as _file:
    _file.write(base64.b64encode(_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode('ascii'))
onboarding.RELEASE_KEY_FILE = _pub


_version = [202611300000]


def sign(data, version=None):
    """Подпись файла так же, как tools/release_key.py sign: «версия:подпись»."""
    if version is None:
        _version[0] += 1
        version = _version[0]
    digest = hashlib.sha256(data).hexdigest()
    raw = _key.sign(onboarding.SIGN_PREFIX + f'{version}:{digest}'.encode('ascii'))
    return f'{version}:' + base64.b64encode(raw).decode('ascii')
