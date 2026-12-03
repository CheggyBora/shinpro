"""
«Запуск» в дашборде заказчика (решение владельца 30.11.2026).

Всё подключение — список шагов с галочками. Что сервер видит сам
(программа на связи, прайс пришёл, мастера заведены, логотип, Telegram) —
отмечается само. Чего не видно (ссылка в Яндекс Картах) — владелец
отмечает «Сделано». Шаги не из тарифа не показываются.

Плюс «Запись на вашем сайте»: адрес их сайта (ему разрешено встраивать
окно записи) и готовый кусочек кода для кнопки «Записаться онлайн».
"""
import json
import re
from urllib.parse import urlsplit

from app.models import Account, Shop
from app.services import plans, shop_settings

MARKS_KEY = 'launch_marks'


def _shops(account):
    return sorted(account.shops, key=lambda row: row.id)


def _marks(db, account):
    shops = _shops(account)
    if not shops:
        return set()
    try:
        return set(json.loads(shop_settings.get(db, MARKS_KEY, shop=shops[0]) or '[]'))
    except ValueError:
        return set()


MANUAL = {'maps'}


def mark(db, account, key, done=True):
    shops = _shops(account)
    if not shops or key not in MANUAL:
        return
    marks = _marks(db, account)
    if done:
        marks.add(key)
    else:
        marks.discard(key)
    shop_settings.set_value(db, MARKS_KEY, json.dumps(sorted(marks)), shop=shops[0])


def steps(db, account):
    """[{key, title, done, hint, action, manual}] — по тарифу."""
    from app.models import ShopService, ShopEmployee, MasterDevice
    from app.services import notify, reviews
    shops = _shops(account)
    ids = [shop.id for shop in shops]
    have = set(plans.features(db, account))
    marks = _marks(db, account)
    out = []

    def add(key, title, done, hint, action=None, manual=False):
        out.append({'key': key, 'title': title, 'done': bool(done) or key in marks,
                    'hint': hint, 'action': action, 'manual': manual})

    add('program', 'Программа в цеху подключена',
        any(shop.last_sync_at for shop in shops),
        'Скачайте программу и введите код из раздела «Точки».', 'points')
    add('price', 'Прайс заполнен',
        ids and db.query(ShopService).filter(ShopService.shop_id.in_(ids)).count() > 0,
        'Программа: раздел «Прайс». Сюда он приходит при обмене.')
    add('staff', 'Мастера и администраторы заведены',
        ids and db.query(ShopEmployee).filter(ShopEmployee.shop_id.in_(ids),
                                              ShopEmployee.is_active.is_(True)).count() > 0,
        'Программа: «Настройки» → «Сотрудники».')
    if 'master' in have:
        add('master', 'Телефоны мастеров подключены',
            ids and db.query(MasterDevice).filter(MasterDevice.shop_id.in_(ids),
                                                  MasterDevice.is_active.is_(True)).count() > 0,
            'Программа: «Наряды» → QR для мастеров — мастер наводит камеру телефона.')
    if 'branding' in have:
        add('brand', 'Логотип и цвет', account.logo or account.brand_color,
            'Их видят клиенты на странице записи и в кабинете.', 'brand')
    if 'booking' in have:
        add('site', 'Кнопка «Записаться онлайн» на вашем сайте', account.site_url,
            'Впишите адрес сайта ниже и вставьте кусочек кода — подойдёт Тильда, WordPress, любой конструктор.')
        add('maps', 'Ссылка на запись в Яндекс Картах и 2ГИС', False,
            'В карточке организации: «Запись онлайн» или «Сайт» — адрес вашей записи.', None, True)
    if 'cabinet' in have:
        add('reviews', 'Ссылки для отзывов', reviews.links_of(account),
            'После оплаты клиенту — QR: отзыв на Яндекс Картах, 2ГИС или сайте.', 'brand')
    if 'telegram' in have:
        add('telegram', 'Telegram: отчёты себе',
            account.telegram_bot_token or (shops and notify.is_configured(db, shops[0])),
            'Сводка за смену, напоминания о балансе, заявки.', 'telegram')
    return out


# ----------------------------------------------------------------------
# Свой сайт: кому разрешено встраивать окно записи
# ----------------------------------------------------------------------

_HOST_RE = re.compile(r'^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')


class SiteError(ValueError):
    """Текст — для человека."""


def clean_site(raw):
    """«koleso.ru», «https://www.koleso.ru/контакты» → «koleso.ru». Пусто — убрать."""
    text = (raw or '').strip().lower()
    if not text:
        return None
    if '://' not in text:
        text = 'https://' + text
    try:
        host = (urlsplit(text).hostname or '').strip('.')
    except ValueError:
        host = ''
    try:
        host = host.encode('idna').decode('ascii')
    except UnicodeError:
        raise SiteError('Адрес сайта выглядит неправильно')
    if host.startswith('www.'):
        host = host[4:]
    if not _HOST_RE.match(host):
        raise SiteError('Адрес сайта выглядит неправильно. Пример: koleso.ru')
    return host


def set_site(db, account, raw):
    account.site_url = clean_site(raw)
    db.commit()
    _frame_cache.clear()
    return account.site_url


_frame_cache = {}


def frame_ancestors(db, account_id):
    """Значение для Content-Security-Policy: кому можно показывать запись в окне."""
    if account_id is None:
        return None
    import time
    cached = _frame_cache.get(account_id)
    if cached and time.monotonic() - cached[0] < 60:
        return cached[1]
    account = db.get(Account, account_id)
    value = None
    if account is not None and account.site_url and plans.has(db, account_id, 'booking'):
        host = account.site_url
        value = f"frame-ancestors 'self' https://{host} https://www.{host}"
    # Минуту помним: тариф или адрес сменили — подхватится сам
    _frame_cache[account_id] = (time.monotonic(), value)
    return value


def snippet(db, account):
    """Кусочек кода для сайта и простая ссылка."""
    from app.services.onboarding import addresses
    lk = addresses(db, account).get('lk')
    shops = _shops(account)
    if not lk or not shops:
        return None
    slug = shops[0].slug
    return {
        'button': f'<script src="{lk}/z/widget.js" data-shop="{slug}" async></script>',
        'link': f'{lk}/z/{slug}',
        'site': account.site_url,
    }
