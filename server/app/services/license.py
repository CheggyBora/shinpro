"""
Лицензия для сервера клиента — «единоразово, на их сервер» (владелец 30.11.2026).

    Наш сервер («Заказчики» → «Лицензии»): организация, её домен, уровень,
    точек, обновления до, ключ её сервера  →  файл лицензии с нашей подписью
          ↓
    Сервер клиента (SERVER_LICENSE_FILE): работает только для его
    организации и только с функциями из лицензии. Ни регистрации, ни
    списаний, ни других заказчиков
          ↓
    Программы его точек проверяют цепочку: наш ключ подписал лицензию,
    в лицензии — ключ его сервера, этим ключом подписан тариф.

Подделать нельзя: подписать лицензию может только наш сервер (ключ из его
SERVER_SECRET_KEY). Перенести на другой сервер нельзя: в лицензии домен и
ключ того сервера, для которого она выписана.
"""
import base64
import json
import os
from datetime import date

from app.config import settings
from app.utils import now as shop_now

PREFIX = b'tireshop-license:'
CENTRAL_KEY_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'central_key.pub')


class LicenseError(ValueError):
    """Текст — для человека."""


# ----------------------------------------------------------------------
# Наш сервер: выписать лицензию
# ----------------------------------------------------------------------

def _clean_domain(raw):
    from app.services.launch import clean_site, SiteError
    try:
        host = clean_site(raw)
    except SiteError:
        raise LicenseError('Домен выглядит неправильно. Пример: koleso.ru')
    if not host:
        raise LicenseError('Впишите домен сервера клиента')
    return host


def issue(db, org, domain, plan_id, max_shops, updates_until, server_key, staff_id=None):
    """Выписать лицензию. Возвращает строку базы (в ней и сам файл)."""
    from app.models import License, Plan
    from app.services import plan_sign, plans
    org = ' '.join((org or '').split())[:200]
    if not org:
        raise LicenseError('Впишите организацию')
    domain = _clean_domain(domain)
    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if plan is None:
        raise LicenseError('Выберите уровень')
    try:
        raw_key = base64.b64decode((server_key or '').strip(), validate=True)
    except ValueError:
        raw_key = b''
    if len(raw_key) != 32:
        raise LicenseError('Ключ сервера клиента — 44 знака, его показывает manage.py plan-key на том сервере')
    try:
        until = date.fromisoformat((updates_until or '').strip())
    except ValueError:
        raise LicenseError('Дата «обновления до» выглядит неправильно')
    if max_shops is not None and int(max_shops) < 1:
        raise LicenseError('Точек — хотя бы одна')

    row = License(org=org, domain=domain, plan_name=plan.name, features=plan.features,
                  max_shops=int(max_shops) if max_shops else None, updates_until=until,
                  server_key=base64.b64encode(raw_key).decode('ascii'),
                  issued_at=shop_now().replace(microsecond=0), staff_id=staff_id)
    db.add(row)
    db.flush()
    payload = {'v': 1, 'id': row.id, 'org': org, 'domain': domain, 'plan': plan.name,
               'features': plans.split(plan.features), 'max_shops': row.max_shops,
               'updates_until': until.isoformat(), 'server_key': row.server_key,
               'issued_at': row.issued_at.isoformat()}
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    sig = plan_sign._private().sign(PREFIX + data.encode('utf-8'))
    row.blob = json.dumps({'data': data, 'sig': base64.b64encode(sig).decode('ascii')},
                          ensure_ascii=False)
    db.commit()
    return row


def out(row):
    return {'id': row.id, 'org': row.org, 'domain': row.domain, 'plan': row.plan_name,
            'max_shops': row.max_shops, 'updates_until': row.updates_until.isoformat(),
            'issued_at': row.issued_at.isoformat(), 'file': row.blob}


# ----------------------------------------------------------------------
# Проверка: и на сервере клиента, и в программе — одним способом
# ----------------------------------------------------------------------

def central_key():
    """Открытая половина нашего ключа (её вшивают в сборку для клиента)."""
    try:
        with open(CENTRAL_KEY_FILE, encoding='ascii') as file:
            value = file.read().strip()
        return value or None
    except OSError:
        return None


def verify(blob, public_b64):
    """Данные лицензии, если подпись нашего ключа верна. Иначе None."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        signed = json.loads(blob) if isinstance(blob, str) else blob
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64)).verify(
            base64.b64decode(signed['sig'], validate=True), PREFIX + signed['data'].encode('utf-8'))
        payload = json.loads(signed['data'])
        return payload if isinstance(payload, dict) else None
    except (ImportError, InvalidSignature, ValueError, TypeError, KeyError):
        return None


# ----------------------------------------------------------------------
# Сервер клиента
# ----------------------------------------------------------------------

_cache = {'key': None, 'value': None}


def mode():
    """Сервер работает по лицензии (у клиента), а не как наш общий."""
    return bool(settings.LICENSE_FILE)


def _domain_ok(domain):
    names = set(settings.HOME_HOSTS or [])
    if settings.PLATFORM_DOMAIN:
        names.add(settings.PLATFORM_DOMAIN)
    return any(name == domain or name.endswith('.' + domain) for name in names)


def current():
    """
    Действующая лицензия этого сервера или None (нет файла, подпись не
    наша, не тот домен, не тот ключ сервера).
    """
    path = settings.LICENSE_FILE
    if not path:
        return None
    try:
        stamp = (path, os.path.getmtime(path), settings.SECRET_KEY)
    except OSError:
        return None
    if _cache['key'] == stamp:
        return _cache['value']
    value = None
    try:
        with open(path, encoding='utf-8') as file:
            blob = file.read()
        public = central_key()
        payload = verify(blob, public) if public else None
        from app.services import plan_sign
        if payload and _domain_ok(payload.get('domain', '')) \
                and payload.get('server_key') == plan_sign.public_key():
            value = dict(payload, blob=blob)
    except OSError:
        value = None
    _cache['key'], _cache['value'] = stamp, value
    return value


def problem():
    """Почему лицензия не действует — для manage.py и журнала."""
    if not mode():
        return None
    if not os.path.isfile(settings.LICENSE_FILE):
        return f'Нет файла лицензии: {settings.LICENSE_FILE}'
    if not central_key():
        return 'В сборке нет нашего ключа (app/central_key.pub)'
    try:
        with open(settings.LICENSE_FILE, encoding='utf-8') as file:
            payload = verify(file.read(), central_key())
    except OSError as e:
        return f'Файл лицензии не читается: {e}'
    if payload is None:
        return 'Подпись лицензии не наша — файл испорчен или подделан'
    if not _domain_ok(payload.get('domain', '')):
        return f'Лицензия выписана для домена {payload.get("domain")}, а сервер на другом'
    from app.services import plan_sign
    if payload.get('server_key') != plan_sign.public_key():
        return 'Лицензия выписана для другого сервера (не тот ключ). Нужна новая'
    return None


def install(path):
    """manage.py license-install: проверить файл и положить на место."""
    if not mode():
        raise LicenseError('Сначала впишите SERVER_LICENSE_FILE в .env')
    with open(path, encoding='utf-8') as file:
        blob = file.read()
    public = central_key()
    if not public or verify(blob, public) is None:
        raise LicenseError('Это не наша лицензия: подпись не сходится')
    os.makedirs(os.path.dirname(os.path.abspath(settings.LICENSE_FILE)), exist_ok=True)
    with open(settings.LICENSE_FILE, 'w', encoding='utf-8') as file:
        file.write(blob)
    _cache['key'] = None
    reason = problem()
    if reason:
        raise LicenseError(reason)
    return current()
