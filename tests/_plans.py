"""
Пробный ключ сервера для проверок: тариф в программе принимается только
с подписью (services/tariff.py). Настоящий ключ — у сервера.
"""
import base64
import hashlib
import json
import os
from datetime import datetime, timedelta

# Защита: импорт этого файла тянет за собой базу программы. До use_temp_db
# это была бы рабочая база в папке проекта (так и случилось 30.11.2026)
if 'tire_shop_test_' not in os.environ.get('DATABASE_URL', ''):
    raise RuntimeError('Сначала use_temp_db(...), потом import _plans')

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from services import plan_key

KEY = Ed25519PrivateKey.generate()
plan_key.PUBLIC_KEY = base64.b64encode(KEY.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode('ascii')

SYNC_KEY = 'test-sync-key-of-this-shop'


def connect(db):
    """Точка «подключена»: ключ обмена есть — к нему привязан тариф."""
    from services.sync_service import SyncService
    SyncService(db).save_settings('https://example.invalid', SYNC_KEY, False)


def signed(features, own=False, days=3, issued=None, sync_key=SYNC_KEY, key=None):
    issued = (issued or datetime.now()).replace(microsecond=0)
    payload = {'v': 1, 'features': list(features), 'own': own,
               'key': hashlib.sha256(sync_key.encode('utf-8')).hexdigest(),
               'issued_at': issued.isoformat(),
               'valid_until': (issued + timedelta(days=days)).isoformat()}
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    sig = (key or KEY).sign(b'tireshop-plan:' + data.encode('utf-8'))
    return {'data': data, 'sig': base64.b64encode(sig).decode('ascii')}


def plan(features, **extra):
    """Ответ сервера на обмен: подписи для людей + подписанный тариф."""
    sign_args = {k: extra.pop(k) for k in ('own', 'days', 'issued', 'sync_key', 'key') if k in extra}
    return dict(extra, features=list(features), signed=signed(features, **sign_args))
