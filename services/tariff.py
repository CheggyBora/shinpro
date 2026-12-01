"""
Тариф точки (решение владельца 30.11.2026).

Сервер в ответе на каждый обмен говорит, что открыто организации, и
подписывает это своим ключом. Программа прячет то, чего в тарифе нет:
мойку, магазин, склад, хранение, календарь с покраской, партнёров,
заказчиков, фото мастеров, Telegram.

Обойти нельзя (владелец 30.11.2026: «всегда проверка с сервером»):
  · верит программа только подписи сервера. Открытая половина ключа
    зашита в неё при сборке (services/plan_key.py), подписать тариф может
    только наш сервер — правка базы программы или свой сервер не помогут;
  · тариф привязан к точке: в подписи — отпечаток её ключа обмена,
    чужой тариф с другого компьютера не подходит;
  · тариф живёт несколько дней (3, у «своих» — 30) и обновляется при каждом
    обмене. Нет связи дольше — платное закрывается до обмена;
  · перевели часы назад — программа это видит и тоже закрывает платное.
Нет подписанного тарифа — как бесплатный «Лайт».

Наряды, касса, клиенты, прайс и зарплата есть всегда: программа в цеху
не останавливается ни за неоплату, ни без связи.
"""
import base64
import hashlib
import json
from datetime import datetime, timedelta

KEY = 'plan_info'
CLOCK_KEY = 'plan_clock'       # самое позднее время на часах, которое видели

# Ключи — те же, что на сервере (server/app/services/plans.py)
TITLES = {
    'clients': 'Клиенты, машины и история визитов',
    'plates': 'Наряд по фото: номер распознаётся сам',
    'staff': 'Назначение сотрудников на наряд',
    'storage': 'Хранение шин',
    'stock': 'Склад с остатками и списанием расходников',
    'salary': 'Подсчёт зарплаты',
    'payouts': 'Выдача зарплаты и ведомость',
    'posts': 'Посты, график и живая очередь',
    'paint': 'Покраска дисков',
    'wash': 'Мойка и детейлинг',
    'shop': 'Магазин',
    'tasks': 'Календарь задач',
    'partners': 'Контрагенты: работы у партнёров',
    'customers': 'Контрагенты: заказчики и депозит',
    'booking': 'Онлайн-запись и кнопка на сайте',
    'dashboard': 'Дашборд со статистикой',
    'cabinet': 'Кабинет клиента, отзывы, напоминания',
    'telegram': 'Отчёты и уведомления в Telegram',
    'master': 'Кабинет мастера: фото и видео клиенту, фото колёс',
    'branding': 'Свой домен и логотип',
}

# Что открыто без подписанного тарифа — как «Старт» на сервере: наряды,
# касса, клиенты, прайс; направления (шиномонтаж, мойка, магазин) — всегда
LITE = ['wash', 'shop', 'staff', 'salary']

SIGN_PREFIX = b'tireshop-plan:'
# Часы перевели назад больше чем на столько — подозрительно
CLOCK_SLACK = timedelta(hours=2)

# Почему платное закрыто — для замочков
NONE, OK, EXPIRED, BAD, CLOCK = 'none', 'ok', 'expired', 'bad', 'clock'
REASONS = {
    NONE: 'Подключите программу к серверу по коду',
    EXPIRED: 'Нет связи с сервером несколько дней — откроется после обмена',
    BAD: 'Тариф не подтверждён сервером — откроется после обмена',
    CLOCK: 'Часы компьютера переведены назад — поставьте верную дату',
}

_verified = {}


def _now():
    return datetime.now()


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def _public_key():
    from services.plan_key import PUBLIC_KEY
    return PUBLIC_KEY


LICENSE_PREFIX = b'tireshop-license:'


def _check(public_b64, prefix, data, sig):
    """Верна ли подпись ключом public_b64. Ошибки — False."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64)).verify(
            base64.b64decode(sig, validate=True), prefix + data.encode('utf-8'))
        return True
    except (ImportError, InvalidSignature, ValueError, TypeError):
        return False


def license_payload(blob):
    """
    Лицензия сервера клиента (единоразовая покупка), если её подписал наш
    ключ. Иначе None. В ней — ключ его сервера и какие функции куплены.
    """
    try:
        signed = json.loads(blob) if isinstance(blob, str) else blob
        data, sig = signed['data'], signed['sig']
    except (TypeError, ValueError, KeyError):
        return None
    public = _public_key()
    if not public or not isinstance(data, str) or not _check(public, LICENSE_PREFIX, data, sig):
        return None
    try:
        payload = json.loads(data)
    except ValueError:
        return None
    return payload if isinstance(payload, dict) and payload.get('server_key') else None


def verify(signed, sync_key, license_blob=None):
    """
    Данные подписанного тарифа, если подпись верна и он для этой точки.
    Иначе None. Срок здесь не смотрим — его смотрит state().

    Подпись — нашего сервера. Или сервера клиента по лицензии: тогда
    цепочка «наш ключ → лицензия → ключ его сервера → тариф», и открыто
    не больше, чем куплено в лицензии.
    """
    if not isinstance(signed, dict):
        return None
    data, sig = signed.get('data'), signed.get('sig')
    if not isinstance(data, str) or not isinstance(sig, str):
        return None
    cache_key = (data, sig, sync_key, license_blob if isinstance(license_blob, str) else None)
    if cache_key in _verified:
        return _verified[cache_key]
    payload = None
    public = _public_key()
    limit = None
    trusted = bool(public) and _check(public, SIGN_PREFIX, data, sig)
    if not trusted and license_blob:
        lic = license_payload(license_blob)
        if lic and _check(lic['server_key'], SIGN_PREFIX, data, sig):
            trusted = True
            limit = set(lic.get('features') or [])
    if trusted:
        try:
            payload = json.loads(data)
        except ValueError:
            payload = None
        mine = hashlib.sha256((sync_key or '').encode('utf-8')).hexdigest()
        if not isinstance(payload, dict) or not isinstance(payload.get('features'), list)                 or not sync_key or payload.get('key') != mine:
            payload = None
        elif limit is not None:
            payload = dict(payload, features=[key for key in payload['features'] if key in limit])
    if len(_verified) > 50:
        _verified.clear()
    _verified[cache_key] = payload
    return payload


def _stored(db):
    raw = _settings(db).get(KEY, '') or ''
    try:
        value = json.loads(raw) if raw else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _sync_key(db):
    try:
        from services.sync_service import SyncService
        return SyncService(db).get_key() or ''
    except Exception:
        return ''


def _clock_ok(db):
    """Часы не переведены назад: запоминаем самое позднее время, что видели."""
    settings = _settings(db)
    now = _now()
    try:
        seen = datetime.fromisoformat(settings.get(CLOCK_KEY, '') or '')
    except ValueError:
        seen = None
    if seen is not None and now < seen - CLOCK_SLACK:
        return False
    if seen is None or now > seen + timedelta(minutes=30):
        try:
            settings.set(CLOCK_KEY, now.replace(microsecond=0).isoformat())
        except Exception:
            pass
    return True


def state(db):
    """(почему, данные подписанного тарифа или None)."""
    plan = _stored(db)
    if plan is None or not plan.get('signed'):
        return NONE, None
    payload = verify(plan.get('signed'), _sync_key(db), plan.get('license'))
    if payload is None:
        return BAD, None
    if not _clock_ok(db):
        return CLOCK, None
    try:
        issued = datetime.fromisoformat(payload['issued_at'])
        until = datetime.fromisoformat(payload['valid_until'])
    except (KeyError, TypeError, ValueError):
        return BAD, None
    now = _now()
    # Часы на сутки раньше, чем тариф выдан, — их перевели назад
    if now < issued - timedelta(days=1):
        return CLOCK, None
    if now > until:
        return EXPIRED, None
    return OK, payload


def info(db):
    """
    Тариф для показа: подписанные функции плюс подписи для людей
    (название, баланс). None — подтверждённого тарифа нет (как «Лайт»).
    """
    reason, payload = state(db)
    if reason != OK:
        return None
    plan = _stored(db) or {}
    out = {key: plan.get(key) for key in ('name', 'state', 'state_title', 'balance', 'until', 'where')}
    out['features'] = [key for key in payload['features'] if key in TITLES]
    out['own'] = bool(payload.get('own'))
    out['valid_until'] = payload.get('valid_until')
    return out


def allowed(db, key):
    """Открыта ли функция. Нет подтверждённого сервером тарифа — как «Лайт»."""
    try:
        data = info(db)
    except Exception:
        data = None
    if data is None:
        return key in LITE
    return key in data['features']


def where(db, key):
    """В каком тарифе есть функция — для замочка «Есть в тарифе Про»."""
    plan = _stored(db) or {}
    return (plan.get('where') or {}).get(key)


def lock_text(db, key):
    reason, _payload = state(db)
    if reason != OK:
        return REASONS.get(reason, REASONS[BAD])
    found = where(db, key)
    return f'Есть в тарифе «{found}»' if found else 'Нет в вашем тарифе'


def locked(db):
    """Что закрыто: [(ключ, название, почему)]."""
    data = info(db)
    have = data['features'] if data is not None else LITE
    return [(key, TITLES.get(key, key), lock_text(db, key)) for key in TITLES if key not in have]


def summary(db):
    """Для настроек: название, состояние, баланс, что закрыто."""
    reason, _payload = state(db)
    if reason == NONE:
        return None
    data = info(db)
    if data is None:
        return {'name': '', 'own': False, 'state': reason, 'state_title': REASONS.get(reason, ''),
                'balance': None, 'until': None,
                'locked': [{'key': k, 'title': t, 'lock': l} for k, t, l in locked(db)]}
    return {'name': data.get('name') or '', 'own': bool(data.get('own')),
            'state': data.get('state') or '', 'state_title': data.get('state_title') or '',
            'balance': data.get('balance'), 'until': data.get('until'),
            'locked': [{'key': k, 'title': t, 'lock': l} for k, t, l in locked(db)]}


def adopt(db, plan):
    """
    Принять тариф из ответа сервера — только с верной подписью для этой
    точки. Возвращает True, если открытое изменилось — тогда окно
    перерисовывает разделы.
    """
    if not isinstance(plan, dict) or verify(plan.get('signed'), _sync_key(db), plan.get('license')) is None:
        return False
    settings = _settings(db)
    before = info(db)
    value = json.dumps(plan, ensure_ascii=False, sort_keys=True)
    if (settings.get(KEY, '') or '') == value:
        return False
    settings.set(KEY, value)
    after = info(db)
    have = lambda data: sorted(data['features']) if data else sorted(LITE)  # noqa: E731
    return have(before) != have(after)
