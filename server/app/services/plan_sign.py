"""
Подпись тарифа для программы цеха (решение владельца 30.11.2026: «чтобы
нельзя было обойти бесплатную → платную, всегда проверка с сервером»).

Сервер в ответе на обмен отдаёт тариф точки, подписанный своим ключом.
Программа знает только открытую половину ключа (зашита в неё при сборке)
и принимает тариф лишь с верной подписью, своей точки и не просроченный.
Поправить тариф в базе программы или подставить свой сервер — бесполезно:
подписать тариф может только этот сервер.

Ключ не хранится отдельным файлом: он выводится из SERVER_SECRET_KEY
(он и так есть в .env, его берегут — без него не войти ни в кабинет, ни
в дашборд). Поэтому ключ один у всех рабочих процессов, переживает
выкладки и восстанавливается вместе с .env. Сменили SERVER_SECRET_KEY —
сменился и ключ: тогда программу точек нужно пересобрать (tools/plan_key).
"""
import base64
import hashlib
import json
from datetime import timedelta

from app.config import settings
from app.utils import now as shop_now

# Сколько живёт подписанный тариф без обмена. Обмен идёт раз в несколько
# минут; нет связи дольше — платное в программе закрывается до обмена
VALID_DAYS = 3
VALID_DAYS_OWN = 30

_cache = {}


def _private():
    secret = settings.SECRET_KEY or ''
    if secret not in _cache:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        seed = hashlib.sha256(('tireshop-plan-sign:' + secret).encode('utf-8')).digest()
        _cache.clear()
        _cache[secret] = Ed25519PrivateKey.from_private_bytes(seed)
    return _cache[secret]


def public_key():
    """Открытая половина — base64, её зашивают в программу."""
    from cryptography.hazmat.primitives import serialization
    raw = _private().public_key().public_bytes(serialization.Encoding.Raw,
                                               serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode('ascii')


def sign_plan(plan, key_hash, own=False):
    """
    {'data': строка JSON, 'sig': подпись}. В данных — что открыто, чья
    точка (отпечаток ключа обмена) и до какого момента тариф годен.
    """
    issued = shop_now().replace(microsecond=0)
    payload = {
        'v': 1,
        'features': list(plan.get('features') or []),
        'own': bool(own),
        'key': key_hash or '',
        'issued_at': issued.isoformat(),
        'valid_until': (issued + timedelta(days=VALID_DAYS_OWN if own else VALID_DAYS)).isoformat(),
    }
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    sig = _private().sign(b'tireshop-plan:' + data.encode('utf-8'))
    return {'data': data, 'sig': base64.b64encode(sig).decode('ascii')}
