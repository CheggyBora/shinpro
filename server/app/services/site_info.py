"""
Контакты и реквизиты для сайта программы (владелец 01.12.2026: «чтобы
могли настраиваться» и «должна заполняться информация»).

Владелец сервера вписывает их в «Заказчиках» → «Сайт», а сайт сам
подставляет: подвал, страница «Связь», договор-оферта, политика обработки
персональных данных. Поменяли — сразу на сайте.
"""
import json
import re

from app.services import shop_settings, tenancy

KEY = 'platform_site_info'

# (ключ, подпись, публичное ли — видно на сайте)
FIELDS = [
    ('phone', 'Телефон', True),
    ('telegram', 'Telegram (ник или ссылка)', True),
    ('whatsapp', 'WhatsApp (номер)', True),
    ('email', 'Почта', True),
    ('hours', 'Часы работы поддержки', True),
    ('legal_form', 'ИП или ООО', True),
    ('legal_name', 'Название: ИП Иванов И. И. / ООО «Заезд»', True),
    ('inn', 'ИНН', True),
    ('ogrn', 'ОГРН / ОГРНИП', True),
    ('address', 'Юридический адрес', True),
    ('bank', 'Банк и счёт — для счетов (на сайте не показываем)', False),
]
LIMIT = 300


class SiteInfoError(ValueError):
    """Текст — для человека."""


def _home_shop(db):
    home = tenancy.home_account(db)
    if home is None or not home.shops:
        return None
    return sorted(home.shops, key=lambda row: row.id)[0]


def load(db):
    shop = _home_shop(db)
    if shop is None:
        return {}
    try:
        data = json.loads(shop_settings.get(db, KEY, shop=shop) or '{}')
    except ValueError:
        data = {}
    return {key: str(data.get(key) or '') for key, _title, _public in FIELDS}


def public(db):
    """То, что видно на сайте всем."""
    data = load(db)
    return {key: data.get(key, '') for key, _title, shown in FIELDS if shown}


def save(db, values):
    shop = _home_shop(db)
    if shop is None:
        raise SiteInfoError('Нет своей организации на сервере')
    clean = {}
    for key, title, _public in FIELDS:
        value = ' '.join(str((values or {}).get(key) or '').split())
        value = re.sub(r'[<>]', '', value)[:LIMIT]
        if key == 'inn' and value and not re.fullmatch(r'\d{10}|\d{12}', value):
            raise SiteInfoError('ИНН — 10 цифр у ООО или 12 у ИП')
        if key == 'ogrn' and value and not re.fullmatch(r'\d{13}|\d{15}', value):
            raise SiteInfoError('ОГРН — 13 цифр, ОГРНИП — 15')
        clean[key] = value
    shop_settings.set_value(db, KEY, json.dumps(clean, ensure_ascii=False), shop=shop)
    return load(db)


def fields():
    return [{'key': key, 'title': title, 'public': shown} for key, title, shown in FIELDS]
