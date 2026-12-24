"""
Раздел «Настройки» в новом виде. Разделы, поля, проверки и подтверждения —
те же, что в старом экране (ui/settings_tab.py, ui/settings_dialog.py и
окна, которые оттуда открываются: ui/call_key_check.py, CategoriesEditor из
ui/cash_tab.py, ui/task_sections_editor.py, ui/counterparties_editor.py,
ui/partner_ui.py (услуга партнёра, работа у партнёра), ui/client_groups_editor.py,
ui/employee_roles_editor.py, ui/wheel_services_editor.py,
ui/queue_settings_editor.py, ui/service_buttons_dialog.py):

  · вход по PIN администратора, «Закрыть доступ»;
  · слева разделы двумя группами — «Эта точка» и «Программа и связь»,
    справа выбранный раздел; поиск по настройкам (services/search_service);
  · поля, которые в старом окне ждали «Сохранить», сохраняются так же —
    всё правильное сохраняется, неправильное остаётся как было и
    называется («Сохранено не всё»); галочки и списки — сразу;
  · выключено — не видно: мойка, очередь, посты, магазин — только когда
    включены (как в старом окне).

Ключи звонков и SMS старый экран прячет точками — здесь они не уходят
на страницу вовсе: страница знает только «ключ сохранён», а сам ключ
отдаётся по кнопке «Показать». Токен бота старый экран не показывал —
не показываем и здесь. В журнал и в тексты ошибок ключи не попадают.
"""
import json
import os
import secrets
import threading
import time

from logger import log
from services import directions
from webui.api import ApiError, _db

# Главное окно ставит сюда «настройки поменялись» (как в booking_api)
on_changed = None


def _changed(what='settings'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _nudge(reason):
    try:
        from services import sync_nudge
        sync_nudge.request(reason)
    except Exception:
        pass


# ----------------------------------------------------------------------
# Вход по PIN (как экран входа старого раздела «Настройки»)
# ----------------------------------------------------------------------

NEED_PIN = 'Введите ПИН администратора'
_keys = []
_keys_lock = threading.Lock()
MAX_KEYS = 50


def _check(key):
    with _keys_lock:
        if not key or not any(secrets.compare_digest(str(key), k) for k in _keys):
            raise ApiError(NEED_PIN)


def login(pin):
    from services import AuthService
    db = _db()
    try:
        if not AuthService(db).verify_pin(str(pin or '').strip()):
            raise ApiError('Неверный ПИН-код')
        key = secrets.token_urlsafe(18)
        with _keys_lock:
            _keys.append(key)
            del _keys[:-MAX_KEYS]
        return {'key': key}
    finally:
        db.close()


# Депозиты и оплата партнёрам — под ПИНом администратора (владелец 04.12.2026),
# приходные и расходные ордера — без него. Выключается в «Смена и касса»
NEED_ADMIN = 'Нужен ПИН администратора'


def money_pin_on():
    from services.settings_service import SettingsService
    db = _db()
    try:
        return SettingsService(db).get('cash_pin', '1') == '1'
    finally:
        db.close()


def money(handler):
    """Действие с деньгами: без ПИНа администратора не выполняется."""
    def guarded(p, b, q):
        if money_pin_on():
            from services import AuthService
            pin = str((b or {}).get('pin') or '').strip()
            if not pin:
                raise ApiError(NEED_ADMIN)
            db = _db()
            try:
                if not AuthService(db).verify_pin(pin):
                    raise ApiError('Неверный ПИН-код')
            finally:
                db.close()
        return handler(p, b, q)
    return guarded


def logout(key):
    with _keys_lock:
        if key in _keys:
            _keys.remove(key)
    return {'ok': True}


def _done(_result):
    """Ответ сервиса не нужен странице — только «готово»."""
    return {'ok': True}


def _errors():
    """Ошибки сервисов, текст которых написан для человека."""
    from services.calendar_service import TaskError
    from services.cash_service import CashError
    from services.partner_service import PartnerError
    from services.task_sections import SectionError
    from services.live_queue_service import QueueError
    return (ValueError, TaskError, CashError, PartnerError, SectionError, QueueError)


def _run(key, work, changed=True):
    """Под ключом PIN, своя сессия базы; понятная ошибка — человеку, в базе откат."""
    _check(key)
    db = _db()
    try:
        try:
            result = work(db)
        except ApiError:
            db.rollback()
            raise
        except _errors() as e:
            db.rollback()
            raise ApiError(str(e))
        if changed:
            _changed()
        return result if result is not None else {'ok': True}
    finally:
        db.close()


def _int(value, what='Номер'):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _scrub(text, *values):
    """Ключ в тексте ошибки — точками: тексты ошибок видят и пишут в журнал."""
    text = str(text)
    for value in values:
        if value and len(value) >= 4:
            text = text.replace(value, '•••')
    return text


# ----------------------------------------------------------------------
# Проверки полей — те же, что в ui/settings_dialog.py (там они в окне Tk;
# отсюда окно не берём, поэтому три маленькие функции повторены здесь)
# ----------------------------------------------------------------------

def _looks_like_time(value):
    """«07:00» или «24:00» (полночь — конец дня)."""
    try:
        hours, minutes = [int(part) for part in str(value).split(':')]
    except (ValueError, AttributeError):
        return False
    if hours == 24:
        return minutes == 0
    return 0 <= hours <= 23 and 0 <= minutes <= 59


def _minutes_of(value):
    hours, minutes = [int(part) for part in str(value).split(':')]
    return hours * 60 + minutes


def _looks_like_day_month(value):
    """«01.10» — день и месяц без года (проверка грубая, как в старом окне)."""
    try:
        day, month = [int(part) for part in str(value).split('.')]
    except (ValueError, AttributeError):
        return False
    return 1 <= month <= 12 and 1 <= day <= 31


def _no_posts(db):
    from services.live_queue_service import LiveQueueService
    return LiveQueueService(db).no_posts()


# ----------------------------------------------------------------------
# Разделы и блоки: что видно (выключено — не видно) и что ищется
# ----------------------------------------------------------------------

# Структура, утверждённая владельцем: ОБЩИЕ и по направлениям. Группа
# выключенного направления не показывается вовсе. (ключ, заголовок, когда видна)
GROUPS = [
    ('Общие', None, [
        ('company', 'Название и реквизиты', 'Как называется точка: шапка программы, чек, акт хранения'),
        ('what', 'Что работает', 'Шиномонтаж, мойка, магазин, склад, наряд по фото'),
        ('shift', 'Смена и касса', 'Закрытие смены, предел скидки, статьи ордеров'),
        ('payments', 'Способы оплаты', 'Наличные, карта, СБП, безнал — комиссия и правила'),
        ('classes', 'Классы машин', 'Названия классов для шиномонтажа и мойки — раздельные или общие'),
        ('people', 'Сотрудники', 'Кто работает: категория, ставка, ПИН и права в телефоне'),
        ('masters', 'Мастера и зарплата', 'Кто делит наряд, от чего считается, категории'),
        ('clients', 'Клиенты и календарь', 'Группы клиентов, накопительная скидка, разделы задач'),
        ('print', 'Печать и отчёты', 'Наклейки, чек на термопринтере, папка для отчётов'),
        ('sync', 'Связь с сервером', 'Подключение по коду, дашборд и сайт записи'),
        ('telegram', 'Telegram', 'Бот, кому какие сообщения'),
        ('verify', 'Вход по звонку', 'Подтверждение номера в дашборде и на сайте записи'),
    ]),
    ('Шиномонтаж', 'tire', [
        ('tire_queue', 'Время работы, посты и запись', 'Время работы шиномонтажа, посты, запись через интернет'),
        ('tire_orders', 'Наряды и кнопки', 'Как ведётся наряд, порядок кнопок услуг, выбор колеса'),
        ('tire_storage', 'Хранение шин', 'Срок хранения, вызов со склада, сезонная перекидка'),
        ('parties_tire', 'Контрагенты', 'Поставщики шин, правка дисков, партнёры шиномонтажа'),
    ]),
    ('Мойка', 'wash', [
        ('wash', 'Время работы, посты и запись', 'Время работы мойки, посты и их часы, запись на мойку'),
        ('parties_wash', 'Контрагенты', 'Поставщики химии и расходников мойки'),
    ]),
    ('Магазин', 'shop', [
        ('shop', 'Продажи и зарплата', 'Процент с продаж продавцу и администратору'),
        ('parties_shop', 'Контрагенты', 'Поставщики товаров магазина'),
    ]),
]
PAGE_TITLES = {key: title for _g, _n, pages in GROUPS for key, title, _a in pages}
GROUP_OF = {key: (group, need) for group, need, pages in GROUPS for key, _t, _a in pages}

# Прежние адреса разделов (page=, block=) — куда они переехали: ссылки из
# других разделов не ломаются. '' — блок не указан
MOVED = {
    'intake': {'': 'tire_queue', 'queue': 'tire_queue', 'tirehours': 'tire_queue', 'booking': 'tire_queue',
               'wash': 'wash', 'washhours': 'wash', 'washbooking': 'wash'},
    'orders': {'': 'tire_orders'},
    'clients': {'storage': 'tire_storage'},
    'calendar': {'': 'clients'},
    'company': {'print': 'print', 'folder': 'print'},
    # Контрагенты теперь у каждого направления свои — первый видимый из них
    'parties': {'': ['parties_tire', 'parties_wash', 'parties_shop']},
    'masters': {'shop': 'shop'},
}

# (раздел, блок, заголовок, слова для поиска, когда виден)
BLOCKS = [
    ('company', 'details', 'Название и реквизиты',
     'название коротко шапка бренд риф подзаголовок юридическое лицо инн адрес телефон почта чек', None),
    ('what', 'directions', 'Что работает на этом объекте',
     'шиномонтаж мойка направления переключатель магазин продажа товаров аксессуары', None),
    ('what', 'stock', 'Склад', 'вести склад остатки товаров материалов минус нет на складе продавать', None),
    ('what', 'photo', 'Наряд по фото машины', 'qr номер по фото обложка наряда телефон', None),
    ('what', 'phone', 'Наряды с телефона', 'телефон сотрудник создаёт наряд частые услуги кнопки на телефоне', None),
    ('shift', 'autoclose', 'Автоматическое закрытие смены', 'закрывать забытую смену время сводка telegram', None),
    ('shift', 'discount', 'Скидка в наряде', 'максимальная скидка ограничение процент от до предел наряд', None),
    ('shift', 'money', 'Деньги под паролем', 'пин пароль администратор касса депозит оплата партнёру', None),
    ('shift', 'cash', 'Статьи кассовых ордеров', 'статьи прихода расхода касса ордер зарплата наличные', None),
    ('payments', 'list', 'Способы оплаты',
     'способ оплаты наличные карта сбп перевод терминал безнал счёт комиссия банк эквайринг номер операции', None),
    ('classes', 'list', 'Классы машин', 'класс машины тип транспорта легковой джип седан кроссовер минивэн категория с грузовой общие раздельные название добавить убрать', None),
    ('people', 'list', 'Сотрудники',
     'сотрудник мастер мойщик новый добавить убрать уволить имя номер категория ставка процент зарплата пин для телефона '
     'партнёры наряды с телефона календарь в телефоне права', None),
    ('people', 'visible', 'Заработок в телефоне', 'мастера видят свой заработок зарплата телефон', None),
    ('masters', 'tire', 'Мастера шиномонтажа', 'выбирать мастеров на каждый наряд делят смена', 'tire'),
    ('masters', 'sound', 'Звук «Зарплата!»', 'звук голос зарплата за смену аудио выключить', None),
    ('masters', 'salary', 'От чего считается зарплата',
     'выручка минус расходники администратор процент мастера мойщики', None),
    ('masters', 'minimum', 'Минимум за смену', 'минимальная оплата труда почасовая часы доплата 5000 оклад гарантия', None),
    ('masters', 'roles', 'Категории сотрудников', 'категория не начислять услуги администратор один на смене', None),
    ('clients', 'groups', 'Группы клиентов', 'группа код как говорить допы', None),
    ('clients', 'discount', 'Скидка клиента', 'накопительная скидка автоскидка процент клиенту постоянный лояльность бонус сумма оплатил растёт', None),
    ('clients', 'sections', 'Разделы задач', 'календарь раздел задач переименовать скрыть цвет рабочая хранение шины покраска', None),
    ('print', 'print', 'Печать', 'наклейки комплекты шин размер термопринтер чек ширина ленты', None),
    ('print', 'folder', 'Папка для сохранения отчётов', 'папка отчёты выгрузка', None),
    ('sync', 'update', 'Обновление программы', 'проверить обновления новая версия обновить программу', None),
    ('sync', 'main', 'Приложение для клиентов',
     'обмен сервер адрес ключ обмена подключить по коду проверить связь обменяться восстановить копия базы дашборд', None),
    ('telegram', 'bot', '1. Бот', 'бот telegram проверить связь botfather токен подключить отключить сменить', None),
    ('telegram', 'people', '2. Люди', 'получатели старт ссылка на бота обновить список добавить вручную', None),
    ('telegram', 'routes', '3. Что кому отправлять', 'отчёт за смену задачи склад хранение покраска сводка задач утром вечером кому получатели уведомления', None),
    ('telegram', 'parties', '4. Контрагенты в Telegram', 'контрагенты ник старт', None),
    ('telegram', 'quick', '5. Быстрые кнопки', 'быстрые кнопки покраска хранение забрать отвезти привезти шаблон текст задача одной кнопкой', None),
    ('verify', 'call', 'Подтверждение номера звонком', 'flashcall ключ звонок пробный вход', None),
    ('verify', 'sms', 'Код в SMS — запасной путь', 'sms.ru ключ имя отправителя код', None),
    ('tire_queue', 'work', 'Время работы и посты',
     'время работы шиномонтаж работает с до часы точки посты работаем с постами без постов выключить', 'tire'),
    ('tire_queue', 'tirehours', 'Шиномонтаж — посты', 'часы поста работает с до сколько постов открывается при открытии смены спрашивать каждый день не спрашивать', 'tire_posts'),
    ('tire_queue', 'booking', 'Запись через интернет',
     'принимать запись всегда по сезону осенью весной сезон часы записывать с до постов под запись машин в час '
     'шаг окон колёса в сборе шины россыпью не выяснили минут услуги за комплект', 'tire'),
    ('tire_orders', 'main', 'Наряды', 'базовое время наряда автосохранение', 'tire'),
    ('tire_orders', 'buttons', 'Кнопки услуг в наряде', 'порядок кнопок расставить перетащить раскладка', 'tire'),
    ('wash', 'washbuttons', 'Кнопки услуг мойки в наряде', 'порядок кнопок расставить перетащить раскладка мойка', 'wash'),
    ('tire_orders', 'wheels', 'Выбор колеса', 'схема машины колёса ремонт жгутом правка диска', 'tire'),
    ('tire_storage', 'storage', 'Хранение и сезон',
     'хранение шин срок хранения месяцев предупредить вызов со склада сезонная перекидка осенью весной напоминание',
     'tire'),
    ('tire_storage', 'oldbase', 'Хранение из старой программы',
     'старая программа старая база перенос хранения комплекты с чистого листа стереть', 'tire'),
    ('tire_storage', 'storagephoto', 'Фото колёс при сдаче',
     'фото колёс диски снимки повреждения хранение кабинет мастера телефон показывать клиенту личный кабинет',
     'tire'),
    ('wash', 'wash', 'Мойка', 'постов мойки прайс мойки', 'wash'),
    ('wash', 'washhours', 'Мойка — посты', 'постов мойки часы постов мойки принимает запись время работы мойки с до сколько постов при открытии смены спрашивать каждый день не спрашивать', 'wash'),
    ('wash', 'washbooking', 'Запись на мойку', 'запись на мойку личный кабинет шаг окон сколько занимает', 'wash'),
    ('parties_tire', 'main', 'Контрагенты шиномонтажа', 'шины диски контрагент поставщик партнёр услуги партнёра работа у партнёра задача telegram ник инн телефон почта', 'tire'),
    ('parties_wash', 'main', 'Контрагенты мойки', 'мойка химия контрагент поставщик партнёр услуги партнёра работа у партнёра задача telegram ник инн телефон почта', 'wash'),
    ('parties_shop', 'main', 'Контрагенты магазина', 'магазин товары контрагент поставщик партнёр услуги партнёра работа у партнёра задача telegram ник инн телефон почта', 'shop'),
    ('shop', 'shop', 'Процент с продаж магазина',
     'магазин продажи процент продавец администратор наценка закупка бонус ставка магазина', 'shop'),
]


def _flags(db):
    tire = directions.tire_on(db)
    return {'tire': tire, 'wash': directions.wash_on(db), 'shop': directions.shop_on(db),
            'tire_posts': tire and not _no_posts(db)}


def _visible(flags):
    """Видимые блоки: и сам блок, и группа его раздела — включены."""
    return [(page, block, title, words) for page, block, title, words, need in BLOCKS
            if (need is None or flags.get(need)) and (GROUP_OF[page][1] is None or flags.get(GROUP_OF[page][1]))]

def search(key, query):
    """Умный поиск по настройкам: блоки, которые сейчас видны."""
    from services import search_service

    def work(db):
        rows = [{'page': page, 'block': block, 'title': title, 'words': words,
                 'page_title': f'{GROUP_OF[page][0]} → {PAGE_TITLES[page]}'}
                for page, block, title, words in _visible(_flags(db))]
        found = search_service.filter_rows(rows, query or '', lambda r: dict(
            texts=[r['title'], r['page_title']] + r['words'].split()))
        return {'rows': [{k: r[k] for k in ('page', 'block', 'title', 'page_title')} for r in found[:30]]}
    return _run(key, work, changed=False)


# ----------------------------------------------------------------------
# Поля под общей кнопкой «Сохранить» (как в старом окне)
# ----------------------------------------------------------------------

NUMERIC = [
    ('booking_posts', 'tire_queue', 'Постов под запись'),
    ('booking_slot_step', 'tire_queue', 'Шаг окон, мин'),
    # Записаться — не раньше чем за N часов (02.12.2026); шаг — всегда час
    ('booking_lead_hours', 'tire_queue', 'Записывать не позже чем за, ч'),
    ('booking_minutes_assembled', 'tire_queue', 'На колёса в сборе, мин'),
    ('booking_minutes_tires', 'tire_queue', 'На шины россыпью, мин'),
    ('booking_minutes_unknown', 'tire_queue', 'Если не выяснили, мин'),
    ('order_base_minutes', 'tire_orders', 'Базовое время наряда, мин'),
    ('queue_buffer_percent', 'tire_orders', 'Запас к прогнозу очереди, %'),
    ('order_autosave_minutes', 'tire_orders', 'Автосохранение наряда через, мин (0 — выкл.)'),
    ('default_posts', 'tire_queue', 'Постов шиномонтажа'),
    ('storage_months', 'tire_storage', 'Срок хранения, месяцев (0 — без срока)'),
    ('storage_warn_days', 'tire_storage', 'Предупредить за, дней'),
    ('storage_lead_days', 'tire_storage', 'Вызов со склада за, суток'),
]
TIMES = [('booking_opens_at', 'tire_queue', 'Записывать с'),
         ('booking_closes_at', 'tire_queue', 'Записывать до (24:00 — полночь)')]
SEASONS = [('season_autumn_at', 'tire_storage', 'Осенью напомнить (дд.мм)'),
           ('season_spring_at', 'tire_storage', 'Весной напомнить (дд.мм)')]
FLAGS = [('booking_enabled', 'tire_queue'), ('season_reminders_enabled', 'tire_storage'),
         ('storage_photo_enabled', 'tire_storage'), ('storage_photo_client', 'tire_storage'),
         ('shift_autoclose_enabled', 'shift'), ('shift_report_to_telegram', 'shift'), ('cash_pin', 'shift'),
         ('label_printing_enabled', 'print'), ('thermal_receipt_enabled', 'print'),
         ('sync_enabled', 'sync')]
TEXTS = [('shift_autoclose_time', 'shift', 'Время закрытия'), ('label_size', 'print', 'Размер наклейки, мм'),
         ('thermal_receipt_width', 'print', 'Ширина ленты, мм'),
         ('export_folder', 'print', 'Папка для сохранения отчётов'),
         ('sync_server_url', 'sync', 'Адрес сервера'), ('sync_server_key', 'sync', 'Ключ обмена'),
         ('sms_sender', 'verify', 'Имя отправителя')]
BRAND_MAX = 30
# Ключи звонков и SMS: на страницу не отдаются, меняются только если вписали новый
SECRETS = {'call_token': 'Ключ flashcall.ru', 'sms_key': 'Ключ sms.ru'}


def _form(db):
    from services.settings_service import SettingsService
    from services.company_service import COMPANY_FIELDS
    from services.sync_service import SyncService
    settings = SettingsService(db)
    form = {key: str(settings.get_int(key)) for key, _p, _t in NUMERIC}
    for key, _p, _t in TIMES + SEASONS:
        form[key] = settings.get(key) or ''
    form['booking_enabled'] = settings.is_on('booking_enabled')
    form['season_reminders_enabled'] = settings.get('season_reminders_enabled', '1') == '1'
    # Фото колёс при сдаче на хранение и показ клиенту (решение владельца 29.11.2026)
    form['storage_photo_enabled'] = settings.get('storage_photo_enabled', '0') == '1'
    form['storage_photo_client'] = settings.get('storage_photo_client', '0') == '1'
    form['shift_autoclose_enabled'] = settings.get('shift_autoclose_enabled', '1') == '1'
    form['shift_report_to_telegram'] = settings.get('shift_report_to_telegram', '1') == '1'
    form['cash_pin'] = settings.get('cash_pin', '1') == '1'
    form['label_printing_enabled'] = settings.get('label_printing_enabled', '0') == '1'
    form['thermal_receipt_enabled'] = settings.get('thermal_receipt_enabled', '0') == '1'
    form['shift_autoclose_time'] = settings.get('shift_autoclose_time', '09:05')
    form['label_size'] = settings.get('label_size', '58x40')
    form['thermal_receipt_width'] = settings.get('thermal_receipt_width', '58')
    form['export_folder'] = settings.get('export_folder', '') or ''
    sync = SyncService(db)
    form['sync_enabled'] = settings.get('sync_enabled', '0') == '1'
    form['sync_server_url'] = sync.get_url()
    form['sync_server_key'] = sync.get_key()      # старый экран показывает его открыто
    form['sms_sender'] = settings.get('sms_sender', '') or ''
    form['brand_name'] = settings.get('brand_name', '') or ''
    form['wash_title'] = settings.get('wash_title', '') or ''
    for key, _title in COMPANY_FIELDS:
        value = settings.get_raw(key)
        form[key] = value if value is not None else (settings.get(key, '') or '')
    return form


def _labels(db):
    from services.company_service import COMPANY_FIELDS
    labels = {key: [page, title] for key, page, title in NUMERIC + TIMES + SEASONS + TEXTS}
    if _no_posts(db):
        labels['booking_posts'] = ['tire_queue', 'Машин в час под запись']
    for key, title in COMPANY_FIELDS:
        labels[key] = ['company', title]
    labels['brand_name'] = ['company', 'Коротко — для шапки']
    labels['wash_title'] = ['what', 'Как называется: мойка, детейлинг']
    for key, title in SECRETS.items():
        labels[key] = ['verify', title]
    return labels


def save(key, values, secret_values=None, create_folder=None):
    """
    «Сохранить»: всё правильное сохраняется, неправильное остаётся как было
    и называется (решение владельца 30.10.2026 — ошибка в одном поле не
    останавливает остальные). Папки нет — сначала спрашиваем, создать ли.
    """
    from services.settings_service import SettingsService
    from services.sync_service import SyncService
    from services.company_service import COMPANY_FIELDS
    values = values if isinstance(values, dict) else {}
    secret_values = secret_values if isinstance(secret_values, dict) else {}

    def text(name):
        return str(values.get(name) if values.get(name) is not None else '').strip()

    def flag(name):
        return values.get(name) is True or str(values.get(name)).lower() in ('1', 'true')

    def work(db):
        settings = SettingsService(db)
        labels = _labels(db)
        problems = []

        def bad(name, why, *also):
            page, title = labels.get(name, ['', name])
            problems.append({'key': name, 'also': list(also), 'page': page,
                             'page_title': PAGE_TITLES.get(page, ''), 'title': title.rstrip(':'), 'text': why})

        folder = text('export_folder')
        folder_ok = True
        if 'export_folder' in values and folder and not os.path.isdir(folder):
            if create_folder is None:
                return {'ask_folder': folder}
            if not create_folder:
                folder_ok = False
                bad('export_folder', f'папки «{folder}» нет')
            else:
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError as e:
                    folder_ok = False
                    bad('export_folder', f'папку не создать: {e}')

        for name, _p, _t in NUMERIC:
            if name not in values:
                continue
            value = text(name)
            if not value.isdigit():
                bad(name, f'«{value}» — нужно целое число')
                continue
            settings.set(name, int(value), commit=False)

        hours = {}
        for name, _p, _t in TIMES:
            if name not in values:
                continue
            value = text(name)
            if not _looks_like_time(value):
                bad(name, f'«{value}» — нужно время, как 07:00')
                continue
            hours[name] = value
        # Закрытие раньше открытия — окон в кабинете не будет вовсе
        opens, closes = hours.get('booking_opens_at'), hours.get('booking_closes_at')
        if opens and closes and _minutes_of(opens) >= _minutes_of(closes):
            bad('booking_opens_at', f'с {opens} до {closes} — закрытие раньше открытия; '
                                    f'круглосуточно — с 00:00 до 24:00', 'booking_closes_at')
            hours.pop('booking_opens_at')
            hours.pop('booking_closes_at')
        for name, value in hours.items():
            settings.set(name, value, commit=False)

        for name, _p, _t in SEASONS:
            if name not in values:
                continue
            value = text(name)
            if not _looks_like_day_month(value):
                bad(name, f'«{value}» — нужна дата, как 01.10')
                continue
            settings.set(name, value, commit=False)

        # Время закрытия смены — в старом окне список с правкой руками;
        # здесь та же проверка, что у часов записи
        if 'shift_autoclose_time' in values:
            value = text('shift_autoclose_time')
            if not _looks_like_time(value) or value == '24:00':
                bad('shift_autoclose_time', f'«{value}» — нужно время, как 09:05')
            else:
                settings.set('shift_autoclose_time', value, commit=False)

        for name, _page in FLAGS:
            if name in values and name != 'sync_enabled':
                settings.set(name, '1' if flag(name) else '0', commit=False)
        for name, _title in COMPANY_FIELDS:
            if name in values:
                settings.set(name, text(name), commit=False)
        if folder_ok and 'export_folder' in values:
            settings.set('export_folder', folder, commit=False)
        # Коротко — для шапки (решение владельца): до 30 знаков, пусто — берётся «Название»
        if 'brand_name' in values:
            brand = ' '.join(text('brand_name').split())
            if len(brand) > BRAND_MAX:
                bad('brand_name', f'{len(brand)} знаков — для шапки не длиннее {BRAND_MAX}')
            else:
                settings.set('brand_name', brand, commit=False)
        # Второе направление — своё название (01.12.2026): «Детейлинг» и т. п.
        if 'wash_title' in values:
            from services.directions import WASH_TITLE_MAX
            wash_title = ' '.join(text('wash_title').split())
            if len(wash_title) > WASH_TITLE_MAX:
                bad('wash_title', f'{len(wash_title)} знаков — не длиннее {WASH_TITLE_MAX}')
            else:
                settings.set('wash_title', wash_title, commit=False)
        for name in ('label_size', 'thermal_receipt_width', 'sms_sender'):
            if name in values:
                settings.set(name, text(name), commit=False)

        # Ключи звонков и SMS — только если вписали новый (или стёрли).
        # Провайдер включается сам, как только есть ключ
        keys = {}
        for name in SECRETS:
            keys[name] = (settings.get(name, '') or '').strip()
            if name in secret_values:
                keys[name] = str(secret_values.get(name) or '').strip()
                settings.set(name, keys[name], commit=False)
        settings.set('call_provider', 'flashcall' if keys['call_token'] else 'off', commit=False)
        settings.set('sms_provider', 'smsru' if keys['sms_key'] else 'off', commit=False)

        if any(name in values for name in ('sync_server_url', 'sync_server_key', 'sync_enabled')):
            sync = SyncService(db)
            sync.save_settings(text('sync_server_url') if 'sync_server_url' in values else sync.get_url(),
                               text('sync_server_key') if 'sync_server_key' in values else sync.get_key(),
                               flag('sync_enabled') if 'sync_enabled' in values else sync.is_enabled())
        db.commit()
        # Часы записи и приём записи клиент видит сразу
        _nudge('изменены настройки')
        if problems:
            return {'saved': False, 'problems': problems,
                    'message': 'Не сохранено — эти поля остались как были. Всё остальное сохранено.'}
        return {'saved': True, 'message': 'Настройки сохранены. Название в шапке окна обновится '
                                          'после перезапуска программы.'}
    return _run(key, work)


def secret(key, name):
    """«Показать» у ключа: только по кнопке и только под PIN."""
    from services.settings_service import SettingsService
    if name not in SECRETS:
        raise ApiError('Такого ключа нет')
    return _run(key, lambda db: {'value': SettingsService(db).get(name, '') or ''}, changed=False)


# ----------------------------------------------------------------------
# Что видно на странице
# ----------------------------------------------------------------------

def _money_text(value):
    if value is None:
        return '—'
    return f'{value:,.0f} ₽'.replace(',', ' ')


def _call_usage(settings):
    """Входы по звонку за месяц (сервер присылает при обмене) — строкой."""
    try:
        data = json.loads(settings.get('call_usage', '') or '{}')
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get('count') is None:
        return None
    total = f"{float(data.get('sum') or 0):.2f}".replace('.', ',')
    return f"За {data.get('month') or 'месяц'}: {int(data['count'])} входов по звонку ≈ {total} ₽ (по 20 копеек)"


def _plan(db):
    """Тариф точки — что сказал сервер при последнем обмене (30.11.2026)."""
    from services import tariff
    data = tariff.summary(db)
    if data is None:
        return None
    if not data['name']:
        # Тариф не подтверждён (нет связи, часы) — так и говорим
        data['line'] = data['state_title'] + ' · сейчас как «Старт»'
    elif data['own']:
        data['line'] = 'Свой — всё открыто'
    else:
        parts = [f"Тариф «{data['name']}»", data['state_title']]
        if data.get('balance') is not None and data['state'] != 'free':
            parts.append(f"на балансе {data['balance']:,.2f} ₽".replace(',', ' ').replace('.', ','))
        if data.get('until') and data['state'] == 'active':
            day = data['until']
            parts.append(f'хватит до {day[8:10]}.{day[5:7]}.{day[:4]}')
        data['line'] = ' · '.join(p for p in parts if p)
    return data


def _phone(db):
    """Наряды с телефона: частые услуги направлений и кому включено."""
    from models import Employee
    from webui import phone_api
    people = db.query(Employee).filter(Employee.can_orders.is_(True), Employee.is_active.isnot(False)).all()
    return {'often': {d: phone_api.frequent(db, d) for d in directions.enabled(db)},
            'titles': {d: directions.title(db, d) for d in directions.enabled(db)},
            'people': [p.title for p in people]}


def phone_names(key, direction, query=''):
    from services import search_service
    from webui import phone_api

    def work(db):
        have = phone_api.frequent(db, direction)
        names = sorted(n for n in phone_api._names(db, direction) if n not in have)
        return {'names': search_service.filter_rows(names, query or '', lambda n: dict(texts=[n]))}
    return _run(key, work, changed=False)


def phone_change(key, direction, add=None, remove=None, up=None):
    from webui import phone_api

    def work(db):
        names = phone_api.frequent(db, direction)
        if remove:
            names = [n for n in names if n != remove]
        if up in names:
            i = names.index(up)
            names.insert(max(0, i - 1), names.pop(i))
        phone_api.set_frequent(db, direction, names + [str(n) for n in add or [] if n])
    return _run(key, work)


def _what(db):
    from services.settings_service import SettingsService
    settings = SettingsService(db)
    from services import tariff
    # Тариф (30.11.2026): закрытое — с замочком «Есть в тарифе …» вместо галочки
    locks = {key: (None if tariff.allowed(db, key) else tariff.lock_text(db, key))
             for key in ('wash', 'shop', 'stock', 'master', 'posts', 'plates')}
    return {'tire': directions.tire_on(db), 'wash': directions.wash_on(db), 'shop': directions.shop_on(db),
            'stock': settings.get('stock_enabled') == '1', 'stock_negative': directions.stock_negative(db),
            'photo': {d: settings.get(f'arrival_photo_{d}') == '1' for d in ('tire', 'wash')},
            'phone': _phone(db), 'locks': locks}


def _queue(db):
    """
    Посты и запись шиномонтажа (решение владельца 02.12.2026): живой
    очереди нет; посты — вкл/выкл; запись — всегда или по сезону.
    """
    from services.live_queue_service import (LiveQueueService, AUTUMN_FROM_KEY, AUTUMN_FROM_DEFAULT,
                                             SPRING_FROM_KEY, SPRING_FROM_DEFAULT, SEASON_DAYS_KEY,
                                             SEASON_DAYS_DEFAULT)
    from utils import as_naive, get_moscow_time
    service = LiveQueueService(db)
    settings = service._settings()
    season = service.booking_season()
    note = ''
    if season:
        today = as_naive(get_moscow_time()).date()
        from datetime import timedelta as _td
        # И окна следующего года: в декабре ближайший сезон — весной
        both = service.season_windows(today) + service.season_windows(today + _td(days=366))
        windows = sorted({(s, e) for s, e in both if e >= today})
        now = service.in_season(today)
        if windows:
            start, end = windows[0]
            note = (f'Сейчас сезон — запись открыта до {end:%d.%m}.' if now
                    else f'Сейчас не сезон — запись через интернет закрыта. Откроется {start:%d.%m}.')
    return {'posts': service.mode() == 'on', 'season': season, 'note': note,
            'autumn': settings.get(AUTUMN_FROM_KEY, AUTUMN_FROM_DEFAULT) or AUTUMN_FROM_DEFAULT,
            'spring': settings.get(SPRING_FROM_KEY, SPRING_FROM_DEFAULT) or SPRING_FROM_DEFAULT,
            'days': settings.get_int(SEASON_DAYS_KEY, SEASON_DAYS_DEFAULT),
            'work': {k: settings.get(k) or '' for k in ('tire_work_opens_at', 'tire_work_closes_at')},
            'kits': {'assembled': service.kit(True), 'tires': service.kit(False)}}


def _tire_hours(db):
    from services.wash_timing import TireTiming
    from services.live_queue_service import LiveQueueService
    from services.settings_service import SettingsService
    timing = TireTiming(db)
    count = max(LiveQueueService(db).posts_total(), SettingsService(db).get_int('default_posts', 2))
    return [{'post': n, 'opens': timing.hours(n)[0], 'closes': timing.hours(n)[1]} for n in range(1, count + 1)]


def _wash(db):
    from services.settings_service import SettingsService
    from services.wash_timing import WashTiming
    settings = SettingsService(db)
    timing = WashTiming(db)
    return {'posts': directions.wash_posts(db),
            'hours': [{'post': n, 'opens': timing.hours(n)[0], 'closes': timing.hours(n)[1],
                       'takes': timing.takes_booking(n)} for n in range(1, directions.wash_posts(db) + 1)],
            'booking': settings.get('wash_booking_enabled') == '1',
            'work': {k: settings.get(k) or '' for k in ('wash_work_opens_at', 'wash_work_closes_at')},
            'fields': {k: settings.get(k) or '' for k in ('wash_booking_opens_at', 'wash_booking_closes_at',
                                                           'wash_booking_slot_step', 'wash_booking_minutes')}}


def _masters(db):
    on = directions.enabled(db)
    shop = directions.shop_on(db)
    names = ' и '.join(t for d, t in (('tire', 'шиномонтажа'), ('wash', 'мойки')) if d in on)
    hint = (f"Процент администратора — с выручки {names}, со всех услуг, кроме исключённых (Категории "
            "мастеров → «Администратор»). Товары наряда — при базе «от выручки» входят, при «минус "
            "расходники» нет; так же у мастеров" + (" и мойщиков" if 'wash' in on else "") + ". "
            + ("Магазин — по правилам в «Магазин → Продажи и зарплата». " if shop else "")
            + "Начисляется тем, кто отметился на смене, сверху — мастерам не меньше. Двое и больше на "
            "смене — процент получает выбранный в наряде. Ставка — в «Настройки» → "
            "«Сотрудники».")
    from services.settings_service import SettingsService as _S
    return {'tire_assign': directions.tire_assign(db), 'assign_locked': directions.wash_on(db),
            'salary_sound': _S(db).get('salary_sound', '1') != '0',
            'shift_minimum': _S(db).get('shift_minimum', '0') == '1',
            'bases': [{'direction': d, 'title': t, 'value': directions.salary_base(db, d)}
                      for d, t in (('tire', 'Шиномонтаж'), ('wash', 'Мойка')) if d in on],
            'admin_base': directions.admin_salary_base(db),
            'admin_paint': directions.admin_paint_on(db), 'admin_partner': directions.admin_partner_on(db),
            'shop': {'pay': directions.shop_pay_on(db), 'admin': directions.admin_shop_on(db),
                     'base': directions.shop_salary_base(db)} if shop else None,
            'admin_hint': hint}


def _roles(db):
    from services.employee_role_service import EmployeeRoleService
    return [{'id': r.id, 'title': r.title, 'excluded': len(r.excluded)} for r in EmployeeRoleService(db).offered()]


def _groups(db):
    from services.client_group_service import ClientGroupService
    service = ClientGroupService(db)
    return [{'id': g.id, 'code': g.code, 'title': g.title, 'hint': g.hint or ''} for g in service.groups()]


WHERE = {('tire',): 'Шиномонтаж', ('wash',): 'Мойка', ('tire', 'wash'): 'Шиномонтаж и мойка'}


def _sections(db):
    from services import task_sections
    rows = []
    for row in task_sections.load(db):
        state = 'скрыт' if row['hidden'] else 'есть'
        if row['builtin']:
            state += ' · встроенный'
        rows.append({'key': row['key'], 'title': row['title'], 'where': WHERE.get(tuple(row['directions']), ''),
                     'state': state, 'hidden': row['hidden'], 'builtin': row['builtin'],
                     'fg': row['colors'][0], 'bg': row['colors'][1]})
    return rows


def _route_rows(db):
    from services import telegram_outbox, task_sections
    wash = directions.wash_on(db)
    # Подписи — что именно придёт и когда (решение владельца 02.12.2026)
    rows = [('shift', 'Отчёт за смену — когда закрыли смену')]
    for section in task_sections.load(db):
        if section['hidden'] or (not wash and section['directions'] == ['wash']):
            continue
        rows.append((telegram_outbox.task_kind(section['key']), f"Задачи: {section['title']} — поставили в календаре"))
    rows += [('storage', 'Хранение шин — отвезти на склад, привезти со склада'),
             ('paint', 'Покраска дисков — оформили в калькуляторе, забрать готовые'),
             ('digest', 'Сводка задач — утром и вечером')]
    return rows


def _effective(db, telegram, kind):
    from services import telegram_outbox
    if kind == 'shift':
        return {r.chat_id for r in telegram.get_recipients() if r.chat_id and r.enabled}
    return {r.chat_id for r in telegram_outbox.recipients(db, kind)}


def _program_version(db):
    """Какая версия стоит: 202612030048 → «03.12.2026 00:48»; не знаем — пусто."""
    from services import updater
    v = str(updater.installed_version(db) or '')
    return f'{v[6:8]}.{v[4:6]}.{v[:4]} {v[8:10]}:{v[10:12]}' if len(v) == 12 else ''


def _classes(db):
    """Классы машин (решение владельца 03.12.2026): что показать и править."""
    from services import vehicle_classes as vc
    cfg = vc.config(db)
    both = directions.tire_on(db) and directions.wash_on(db)
    names = ([vc.COMMON] if cfg['mode'] == vc.COMMON else
             [name for name, on in ((vc.TIRE, directions.tire_on(db)), (vc.WASH, directions.wash_on(db))) if on])
    titles = {vc.TIRE: 'Шиномонтаж', vc.WASH: directions.title(db, directions.WASH), vc.COMMON: 'Общие классы'}
    return {'common': cfg['mode'] == vc.COMMON, 'both': both, 'max': vc.MAX_CLASSES,
            'lists': [{'name': n, 'title': titles[n], 'truck': n != vc.WASH,
                       'rows': [{'key': r['key'], 'title': r['title'], 'truck': r['truck']}
                                for r in cfg[n] if not r['hidden']]} for n in names]}


def classes_do(key, body):
    """Правка классов: общие/раздельные, добавить, переименовать, порядок, грузовой, убрать."""
    from services import vehicle_classes as vc
    body = body or {}
    name, cls = body.get('list'), str(body.get('class') or '')
    actions = {
        'mode': lambda db: vc.set_mode(db, bool(body.get('common'))),
        'add': lambda db: vc.add(db, name, body.get('title'), body.get('like')),
        'rename': lambda db: vc.rename(db, name, cls, body.get('title')),
        'move': lambda db: vc.move(db, name, cls, 1 if body.get('step') == 1 else -1),
        'truck': lambda db: vc.set_truck(db, name, cls, bool(body.get('on'))),
        'remove': lambda db: vc.remove(db, name, cls, str(body.get('to') or ''))}
    if body.get('do') not in actions:
        raise ApiError('Непонятный запрос')

    def work(db):
        try:
            actions[body['do']](db)
        except vc.ClassError as e:
            raise ApiError(str(e))
        _nudge('классы машин')
        return {'ok': True}
    return _run(key, work)


def _quick(db):
    """Быстрые кнопки (02.12.2026): сами кнопки, разделы календаря, что можно спрашивать."""
    from services import quick_buttons, task_sections
    return {'buttons': quick_buttons.all_buttons(db),
            'sections': [[s['key'], s['title'] + (' · скрыт' if s['hidden'] else '')] for s in task_sections.load(db)],
            'ask': [[k, quick_buttons.ASK_TITLES[k]] for k in quick_buttons.ASK],
            'max': quick_buttons.MAX_BUTTONS}


def quick_save(key, body):
    from services import quick_buttons

    def work(db):
        try:
            quick_buttons.save(db, (body or {}).get('buttons'))
        except quick_buttons.QuickError as e:
            raise ApiError(str(e))
        return {'ok': True, 'message': 'Быстрые кнопки сохранены'}
    return _run(key, work)


def _telegram(db):
    from services import TelegramService
    from services.settings_service import SettingsService
    from services.calendar_service import CalendarService
    telegram = TelegramService(db)
    settings = SettingsService(db)
    recipients = telegram.get_recipients()
    rows = _route_rows(db)
    chosen = {kind: sorted(_effective(db, telegram, kind)) for kind, _t in rows}
    gets, tasks = {}, {}
    for kind, title in rows:
        for chat in chosen[kind]:
            if title.startswith('Задачи: '):
                tasks.setdefault(chat, []).append(title[len('Задачи: '):])
            else:
                gets.setdefault(chat, []).append(title.split(' — ')[0])

    def what(chat):
        parts = list(gets.get(chat, [])[:1])
        if tasks.get(chat):
            parts.append('задачи: ' + ', '.join(tasks[chat]))
        parts += gets.get(chat, [])[1:]
        return '; '.join(parts) or 'ничего'

    parties = []
    for party in CalendarService(db).counterparties():
        if not party.telegram or party.deleted:
            continue
        parties.append({'name': party.name, 'nick': '@' + party.telegram,
                        'ok': bool(telegram.chat_of(party.telegram)),
                        'state': ('✓ подключён — задачи придут лично' if telegram.chat_of(party.telegram)
                                  else '✗ ещё не нажал «Старт» — отправьте ему «Ссылку на бота»')})
    bot = telegram.bot_name()
    return {'bot': bot, 'bot_local': bool(telegram.local_bot()) and not telegram.org_bot(),
            'people': [{'index': i, 'name': r.name or '—', 'nick': ('@' + r.username) if r.username else '—',
                        'gets': what(r.chat_id), 'chat': r.chat_id, 'title': r.title,
                        'raw_name': r.name} for i, r in enumerate(recipients)],
            'columns': [{'chat': r.chat_id, 'title': r.title} for r in recipients if r.chat_id],
            'rows': [{'kind': k, 'title': t} for k, t in rows], 'chosen': chosen,
            'digest': {'on': settings.is_on('task_digest_enabled'),
                       'morning': settings.get('task_digest_morning') or '',
                       'evening': settings.get('task_digest_evening') or ''},
            'parties': parties}


def state(key):
    """Всё, что нужно странице: что включено, поля, списки редакторов."""
    from services import payment_methods as pay_methods
    from services.shift_service import asks_posts
    from services.settings_service import SettingsService
    from services.cash_service import CashService
    from services.wheel_service import WheelSettings
    from services.sync_service import SyncService
    from services.label_service import LABEL_SIZES
    from services.export_service import get_default_exports_dir
    from services.company_service import COMPANY_FIELDS
    from services import client_discount, discount_limits
    from models.cash import KIND_IN, KIND_OUT

    def work(db):
        flags = _flags(db)
        settings = SettingsService(db)
        visible = {}
        for page, block, _title, _words in _visible(flags):
            visible.setdefault(page, []).append(block)
        cash = CashService(db)
        wheels = WheelSettings(db)
        last = SyncService(db).last_success()
        return {
            # Группа выключенного направления не показывается вовсе; раздел — если в нём что-то видно
            'groups': [{'title': g, 'pages': [{'key': k, 'title': t, 'about': a} for k, t, a in pages if k in visible]}
                       for g, need, pages in GROUPS if need is None or flags.get(need)],
            'moved': MOVED,
            'visible': visible, 'flags': flags, 'no_posts': _no_posts(db), 'ask_posts': {d: asks_posts(db, d) for d in (directions.TIRE, directions.WASH)},
            'form': _form(db), 'labels': _labels(db),
            'company_fields': [[k, t] for k, t in COMPANY_FIELDS],
            'label_sizes': list(LABEL_SIZES), 'default_export': get_default_exports_dir(),
            'autoclose_times': sorted([f'{h:02d}:00' for h in range(24)] + ['09:05']),
            'secrets': {name: bool((settings.get(name, '') or '').strip()) for name in SECRETS},
            'call_usage': _call_usage(settings),
            'what': _what(db),
            'queue': _queue(db) if flags['tire'] else None,
            'tire_hours': _tire_hours(db) if flags['tire_posts'] else None,
            'wash': _wash(db) if flags['wash'] else None,
            'wheels': {'enabled': wheels.enabled(), 'names': wheels.names()},
            'masters': _masters(db), 'roles': _roles(db),
            'cash': {'out': cash.categories(KIND_OUT), 'in': cash.categories(KIND_IN)},
            'discount': discount_limits.limits(db),
            'client_discount': client_discount.rules(db),
            'payments': [pay_methods.out(m) for m in pay_methods.all_methods(db)],
            'pay_kinds': [[k, t] for k, t in pay_methods.KINDS.items()],
            'groups_list': _groups(db),
            'sections': _sections(db), 'section_where': list(WHERE.values()) if flags['wash'] else None,
            'telegram': _telegram(db),
            'quick': _quick(db),
            'classes': _classes(db),
            'program_version': _program_version(db),
            'sync_last': f'Последний обмен: {last:%d.%m.%Y %H:%M}' if last else '',
            'plan': _plan(db),
        }
    return _run(key, work, changed=False)


# ----------------------------------------------------------------------
# Что работает: направления, магазин, склад, наряд по фото — сразу
# ----------------------------------------------------------------------

def set_directions(key, tire, wash):
    def work(db):
        try:
            directions.set_enabled(db, bool(tire), bool(wash))
        except ValueError as e:
            raise ApiError(str(e))
        return {'ok': True}
    return _run(key, work)


def set_switch(key, name, value):
    """Галочки и переключатели, которые в старом окне сохранялись сразу."""
    from services.settings_service import SettingsService
    from services.stock_service import StockService
    from services.wheel_service import WheelSettings
    choices = {'stock_negative': ('warn', 'block'), 'salary_base_tire': ('revenue', 'minus'),
               'salary_base_wash': ('revenue', 'minus'), 'salary_base_admin': ('revenue', 'minus'),
               'shop_salary_base': ('sale', 'margin')}
    flags = {'wash_booking_enabled', 'task_digest_enabled', 'live_queue_auto_call', 'salary_sound', 'shift_ask_posts',
             'shift_ask_wash_posts', 'shift_minimum'}
    on = value is True or str(value).lower() in ('1', 'true')

    def work(db):
        settings = SettingsService(db)
        if name == 'shop':
            directions.set_shop_on(db, on)
        elif name == 'stock':
            StockService(db).set_enabled(on)
        elif name == 'tire_assign':
            if directions.wash_on(db):
                raise ApiError('Мойка включена — мастеров шиномонтажа всегда выбирают в наряде')
            directions.set_tire_assign(db, on)
        elif name in ('photo_tire', 'photo_wash'):
            directions.set_photo_on(db, name.split('_')[1], on)
        elif name == 'shop_pay':
            directions.set_shop_pay_on(db, on)
        elif name == 'admin_shop':
            directions.set_admin_shop_on(db, on)
        elif name == 'admin_paint':
            directions.set_admin_paint_on(db, on)
        elif name == 'admin_partner':
            directions.set_admin_partner_on(db, on)
        elif name == 'wheels':
            WheelSettings(db).set_enabled(on)
        elif name in flags:
            settings.set(name, '1' if on else '0')
        elif name in choices:
            if value not in choices[name]:
                raise ApiError('Такого варианта нет')
            settings.set(name, value)
        else:
            raise ApiError('Такой настройки нет')
        return {'ok': True}
    return _run(key, work)


# ----------------------------------------------------------------------
# Приём машин: очередь, часы постов, мойка — сразу
# ----------------------------------------------------------------------

def queue_mode(key, mode):
    """«Работаем с постами»: 'on' или 'off' (02.12.2026)."""
    from services.live_queue_service import LiveQueueService
    if mode not in ('off', 'on'):
        raise ApiError('Такого режима нет')

    def work(db):
        LiveQueueService(db).set_mode(mode)
    return _run(key, work)


def booking_season(key, on):
    """Запись шиномонтажа: всегда или по сезону (02.12.2026)."""
    from services.live_queue_service import LiveQueueService
    return _run(key, lambda db: LiveQueueService(db).set_booking_season(bool(on)))


def discount_limit(key, name, value):
    """«Скидка в наряде: от … до …» (03.12.2026)."""
    from services import discount_limits
    if name not in ('min', 'max'):
        raise ApiError('Такой настройки нет')
    return _run(key, lambda db: {'ok': True, 'value': str(discount_limits.save(db, name, value))})


def client_discount_rule(key, name, value):
    """«Скидка клиента»: начальная и накопительная (04.12.2026)."""
    from services import client_discount

    def work(db):
        if name == 'on':
            client_discount.set_on(db, value is True or str(value).lower() in ('1', 'true'))
        else:
            client_discount.save(db, name, value)
        return {'ok': True}
    return _run(key, work)


WORK_HOURS = ('tire_work_opens_at', 'tire_work_closes_at', 'wash_work_opens_at', 'wash_work_closes_at')


def work_hours(key, name, value):
    """Время работы шиномонтажа и мойки — отдельно от часов записи (02.12.2026)."""
    if name not in WORK_HOURS:
        raise ApiError('Такой настройки нет')
    text = str(value or '').strip().replace('.', ':')
    if text and ':' not in text and text.isdigit():
        text = f'{int(text):02d}:00'
    parts = text.split(':')
    if len(parts) != 2 or not all(p.isdigit() for p in parts) or not (
            0 <= int(parts[0]) <= 24 and 0 <= int(parts[1]) < 60) or (int(parts[0]) == 24 and int(parts[1])):
        raise ApiError(f'«{value}» — не время. Нужно ЧЧ:ММ, например 09:00 (полночь — 24:00)')
    text = f'{int(parts[0]):02d}:{parts[1]:0>2}'

    def work(db):
        from services.settings_service import SettingsService
        settings = SettingsService(db)
        pair = name.rsplit('_', 2)[0]
        opens = text if name.endswith('opens_at') else settings.get(f'{pair}_opens_at')
        closes = text if name.endswith('closes_at') else settings.get(f'{pair}_closes_at')
        if opens and closes and _minutes_of(closes) <= _minutes_of(opens):
            raise ApiError(f'с {opens} до {closes} — закрытие раньше открытия; круглосуточно — с 00:00 до 24:00')
        settings.set(name, text)
        return {'ok': True, 'value': text}
    return _run(key, work, changed=True)


def queue_day(key, name, value):
    from services.live_queue_service import LiveQueueService, _day_month, AUTUMN_FROM_KEY, SPRING_FROM_KEY
    if name not in (AUTUMN_FROM_KEY, SPRING_FROM_KEY):
        raise ApiError('Такой настройки нет')
    text = str(value or '').strip()
    if _day_month(text, 2024) is None:     # високосный: 29.02 тоже дата
        raise ApiError(f'«{text}» — не дата. Нужно дд.мм, например 01.10')
    return _run(key, lambda db: LiveQueueService(db)._settings().set(name, text))


def queue_number(key, name, value):
    from services.live_queue_service import LiveQueueService, SEASON_DAYS_KEY
    if name not in (SEASON_DAYS_KEY,):
        raise ApiError('Такой настройки нет')
    number = max(0, _int(value, 'Минуты' if name != SEASON_DAYS_KEY else 'Дни'))
    if name == SEASON_DAYS_KEY:
        number = max(1, min(120, number))
    return _run(key, lambda db: LiveQueueService(db)._settings().set(name, str(number)))


def _price_names(db, have, query=''):
    """Работы из прайса, которых ещё нет в списке; поиск умный (опечатки, раскладка)."""
    from models import Service
    from services import search_service
    rows = db.query(Service.name).filter(Service.is_active.isnot(False), Service.is_goods.isnot(True)).distinct().all()
    names = sorted({name for (name,) in rows if name and name not in set(have)})
    return search_service.filter_rows(names, query or '', lambda n: dict(texts=[n]))


def kit_names(key, assembled, query=''):
    from services.live_queue_service import LiveQueueService
    return _run(key, lambda db: {'names': _price_names(db, LiveQueueService(db).kit(bool(assembled)), query)},
                changed=False)


def kit_change(key, assembled, add=None, remove=None):
    from services.live_queue_service import LiveQueueService

    def work(db):
        service = LiveQueueService(db)
        names = service.kit(bool(assembled))
        if remove:
            names = [n for n in names if n != remove]
        if add:
            names = names + [str(n) for n in add if n]
        service.set_kit(bool(assembled), names)
    return _run(key, work)


def tire_hours(key, post, opens, closes):
    from services.wash_timing import TireTiming
    post = _int(post, 'Пост')

    def work(db):
        timing = TireTiming(db)
        if (str(opens or '').strip(), str(closes or '').strip()) == timing.hours(post):
            return {'ok': True}
        try:
            saved = timing.set_hours(post, opens, closes)
        except ValueError as e:
            raise ApiError(str(e))
        return {'ok': True, 'saved': list(saved)}
    return _run(key, work)


def wash_posts(key, count):
    from services.settings_service import SettingsService
    from services.wash_timing import WashTiming
    value = max(1, min(20, _int(count, 'Постов мойки')))

    def work(db):
        if not directions.wash_on(db):
            raise ApiError('Мойка выключена (Настройки → «Что работает»)')
        if str(value) == str(directions.wash_posts(db)):
            return {'ok': True}
        SettingsService(db).set(directions.WASH_POSTS_KEY, str(value))
        WashTiming(db).sync_booking_posts()
    return _run(key, work)


def wash_hours(key, post, opens, closes):
    from services.wash_timing import WashTiming
    post = _int(post, 'Пост')

    def work(db):
        timing = WashTiming(db)
        if (str(opens or '').strip(), str(closes or '').strip()) == timing.hours(post):
            return {'ok': True}
        try:
            saved = timing.set_hours(post, opens, closes)
        except ValueError as e:
            raise ApiError(str(e))
        return {'ok': True, 'saved': list(saved)}
    return _run(key, work)


def wash_takes(key, post, yes):
    from services.wash_timing import WashTiming
    post = _int(post, 'Пост')
    return _run(key, lambda db: _done(WashTiming(db).set_takes_booking(post, bool(yes))))


def wash_booking(key, name, value):
    """Поле записи на мойку — сохраняется, когда ушли из поля (как в старом окне)."""
    from services.settings_service import SettingsService
    from services.calendar_service import clean_time, TaskError
    if name not in ('wash_booking_opens_at', 'wash_booking_closes_at', 'wash_booking_slot_step',
                    'wash_booking_minutes'):
        raise ApiError('Такой настройки нет')
    text = str(value or '').strip()
    if name.endswith('_at'):
        try:
            text = clean_time(text)
        except TaskError as e:
            raise ApiError(str(e))
    else:
        try:
            text = str(max(1, int(text)))
        except ValueError:
            raise ApiError('Нужно число')

    def work(db):
        if text:
            SettingsService(db).set(name, text)
        return {'ok': True, 'value': text or ''}
    return _run(key, work)


# ----------------------------------------------------------------------
# Наряды: кнопки услуг, выбор колеса
# ----------------------------------------------------------------------

def _lane(value):
    return directions.WASH if value == directions.WASH else directions.TIRE


def layout(key, direction=None):
    """Сетка кнопок наряда — в том же порядке, что видит приёмщик."""
    from webui import api as orders

    def work(db):
        from models import Service
        from services import service_layout
        lane = _lane(direction)
        rows = orders.service_buttons(lane)['services']
        seen = {r['name'] for r in rows}
        # Услуги только других классов машин — тоже в сетке
        more = db.query(Service).filter(
            Service.is_active.isnot(False), Service.direction == lane, Service.is_partner.isnot(True),
            Service.is_custom.isnot(True)).order_by(Service.id).all()
        # Комплексы — тоже кнопки: в списке как «pkg:<номер>», подпись — название
        titles = {}
        for r in rows:
            if r.get('package'):
                titles[f"{service_layout.PACKAGE_PREFIX}{r['package']}"] = 'Комплекс: ' + r['name']
        names = [f"{service_layout.PACKAGE_PREFIX}{r['package']}" if r.get('package') else r['name'] for r in rows]
        names += [s.name for s in more if s.name not in seen]
        from services.package_service import PackageService
        for p in PackageService(db).all(lane):
            key = f'{service_layout.PACKAGE_PREFIX}{p.id}'
            titles[key] = 'Комплекс: ' + p.name
            if key not in names:
                names.append(key)
        order = service_layout.places(db, lane)
        names = list(dict.fromkeys(names))
        if order:
            packs = {f'{service_layout.PACKAGE_PREFIX}{p.id}': p.button_order for p in PackageService(db).all(lane)}

            def place(n):
                value = packs.get(n) if n in packs else order.get(n)
                return 10 ** 6 if value is None else value
            names.sort(key=place)
        return {'names': names, 'titles': titles, 'direction': lane, 'changed': bool(order)}
    return _run(key, work, changed=False)


def layout_save(key, direction, names):
    from services.service_layout import save_places
    if not isinstance(names, list) or not names:
        raise ApiError('Нет ни одной кнопки')

    def work(db):
        save_places(db, _lane(direction), [str(n) for n in names if n])
        return {'message': 'Порядок сохранён'}
    return _run(key, work)


def layout_reset(key, direction):
    from services.service_layout import save_places

    def work(db):
        save_places(db, _lane(direction), [])
    _run(key, work)
    return layout(key, direction)


# ----------------------------------------------------------------------
# Хранение из старой программы (владелец 18.12.2026): только кнопкой здесь
# ----------------------------------------------------------------------

def _old_base():
    from services import start_over
    path = start_over.find()
    if not path:
        raise ApiError('Старой базы нет. Положите папку «старая» с файлом tire_shop.db рядом с программой')
    return path


def old_base(key):
    """Что лежит в старой базе — ничего не меняя."""
    from services import old_storage, start_over

    def work(db):
        path = start_over.find()
        if not path:
            return {'found': False}
        info = old_storage.summary(path)
        return {'found': True, 'path': info['path'], 'stored': info['stored'],
                'released': info['released'], 'last': info['last']}
    return _run(key, work, changed=False)


def old_base_take(key):
    """Добавить комплекты, которых ещё нет. Ничего не стирает."""
    from services import old_storage

    def work(db):
        result = old_storage.take(db, _old_base())
        return {'message': f"Добавлено комплектов: {result['moved']}, уже были: {result['had']}"}
    return _run(key, work)


def old_base_start_over(key):
    """С чистого листа, хранение из старой: только если сервер разрешил этой точке."""
    from services import start_over
    from services.sync_service import SyncService, SyncError

    def work(db):
        path = _old_base()
        try:
            allowed = SyncService(db)._call('GET', '/sync/start-over').get('allowed')
        except SyncError as e:
            raise ApiError(f'Нет связи с сервером: {e}')
        if not allowed:
            raise ApiError('Очистку этой точки сервер не разрешил — ничего не стёрто')
        result = start_over.run(db, path)
        try:
            start_over.put_away(path)
        except OSError as e:
            log.warning(f'Папка со старой базой не переименована: {e}')
        return {'message': f"Программа чистая. На хранении — {result['stored']} комплектов"}
    return _run(key, work)


def wheel_names(key, query=''):
    from services.wheel_service import WheelSettings
    return _run(key, lambda db: {'names': _price_names(db, WheelSettings(db).names(), query)}, changed=False)


def wheel_change(key, add=None, remove=None):
    from services.wheel_service import WheelSettings

    def work(db):
        wheels = WheelSettings(db)
        if remove:
            wheels.remove(remove)
        if add:
            wheels.set_names(wheels.names() + [str(n) for n in add if n])
    return _run(key, work)


def wheel_scheme(key):
    """«Посмотреть схему»: колёса легковой и грузовой — ничего не сохраняет."""
    from services.wheel_service import wheels_for
    _check(key)
    return {'car': [list(w) for w in wheels_for('car')], 'truck': [list(w) for w in wheels_for('truck')]}


# ----------------------------------------------------------------------
# Мастера и зарплата: категории мастеров
# ----------------------------------------------------------------------

def role(key, role_id):
    from services.employee_role_service import EmployeeRoleService
    role_id = _int(role_id, 'Категория')

    def work(db):
        service = EmployeeRoleService(db)
        row = service.get(role_id)
        if row is None:
            raise ApiError('Категория не найдена')
        excluded = row.excluded
        groups = [list(g) for g in service.service_groups(row)]
        note = '' if groups else 'Мойщикам — только процент мойки, исключать нечего.'
        if len(groups) == 1:
            groups[0][0] = None
        shown = {name for _t, names in groups for name in names}
        admin_note = ''
        if row.is_admin:
            admin_note = ('Товары наряда (вентили, грузики, химия): при базе «от выручки» процент идёт и с них, '
                          'при «минус расходники» — нет.'
                          + (' Магазин — по правилам в «Магазин → Продажи и зарплата».' if directions.shop_on(db) else ''))
        gone = sorted(excluded - set(service.service_names()))
        return {'id': row.id, 'title': row.title, 'alone': row.can_work_alone is not False,
                'admin': bool(row.is_admin), 'groups': [{'title': t, 'names': n} for t, n in groups],
                'places': [[d, directions.title(db, d)] for d in directions.enabled(db)] + [['both', 'И там, и там']]
                if len(directions.enabled(db)) > 1 and not row.is_admin else [], 'place': row.place or 'both',
                'excluded': sorted(excluded & shown), 'note': note, 'admin_note': admin_note,
                'gone': gone, 'employees': service.count_employees(row.id)}
    return _run(key, work, changed=False)


def role_add(key, title):
    from services.employee_role_service import EmployeeRoleService
    return _run(key, lambda db: {'id': EmployeeRoleService(db).add(title or '').id})


def role_rename(key, role_id, title):
    from services.employee_role_service import EmployeeRoleService
    role_id = _int(role_id, 'Категория')
    return _run(key, lambda db: _done(EmployeeRoleService(db).rename(role_id, title or '')))


def role_delete(key, role_id):
    from services.employee_role_service import EmployeeRoleService
    role_id = _int(role_id, 'Категория')
    return _run(key, lambda db: {'moved': EmployeeRoleService(db).delete(role_id)})


def role_excluded(key, role_id, names):
    """Галочки услуг: невидимое здесь (мойка у мастерской категории) сохраняем как было."""
    from services.employee_role_service import EmployeeRoleService
    role_id = _int(role_id, 'Категория')

    def work(db):
        service = EmployeeRoleService(db)
        row = service.get(role_id)
        if row is None:
            raise ApiError('Категория не найдена')
        shown = {n for _t, group in service.service_groups(row) for n in group}
        keep = row.excluded - shown
        service.set_excluded(role_id, {str(n) for n in (names or []) if n in shown} | keep)
    return _run(key, work)


def role_flag(key, role_id, name, value):
    from services.employee_role_service import EmployeeRoleService
    role_id = _int(role_id, 'Категория')
    if name not in ('alone', 'admin', 'place'):
        raise ApiError('Такой настройки нет')

    def work(db):
        service = EmployeeRoleService(db)
        if name == 'alone':
            service.set_can_work_alone(role_id, bool(value))
        elif name == 'place':
            service.set_place(role_id, value)
        else:
            service.set_admin(role_id, bool(value))
    return _run(key, work)


# ----------------------------------------------------------------------
# Смена и касса: статьи ордеров; клиенты: группы; календарь: разделы
# ----------------------------------------------------------------------

def cash_categories(key, kind, names):
    from services.cash_service import CashService
    from models.cash import KIND_IN, KIND_OUT
    if kind not in (KIND_IN, KIND_OUT):
        raise ApiError('Приход или расход?')
    if not isinstance(names, list):
        raise ApiError('Нужен список статей')
    return _run(key, lambda db: {'names': CashService(db).set_categories(kind, names)})


def payments_save(key, methods):
    """Способы оплаты целиком (services/payment_methods, 02.12.2026)."""
    from services import payment_methods as pm

    def work(db):
        try:
            return {'methods': [pm.out(m) for m in pm.save(db, methods)], 'message': 'Способы оплаты сохранены'}
        except pm.MethodError as e:
            raise ApiError(str(e))
    return _run(key, work)


def group_save(key, group_id, code, title, hint):
    from services.client_group_service import ClientGroupService

    def work(db):
        service = ClientGroupService(db)
        if group_id is None:
            service.add(code, title, hint)
        else:
            service.update(_int(group_id, 'Группа'), code, title, hint)
    return _run(key, work)


def group_info(key, group_id):
    from services.client_group_service import ClientGroupService
    group_id = _int(group_id, 'Группа')
    return _run(key, lambda db: {'clients': ClientGroupService(db).count_clients(group_id)}, changed=False)


def group_delete(key, group_id):
    from services.client_group_service import ClientGroupService
    group_id = _int(group_id, 'Группа')
    return _run(key, lambda db: _done(ClientGroupService(db).delete(group_id)))


def section_add(key, title, where=None):
    from services import task_sections

    def work(db):
        chosen = ['tire']
        if directions.wash_on(db):
            chosen = next((list(k) for k, v in WHERE.items() if v == where), ['tire'])
        return {'key': task_sections.add(db, title, chosen)['key']}
    return _run(key, work)


def section_rename(key, section, title):
    from services import task_sections
    return _run(key, lambda db: task_sections.rename(db, section, title))


def section_color(key, section):
    from services import task_sections

    def work(db):
        row = next((r for r in task_sections.load(db) if r['key'] == section), None)
        if row is None:
            raise ApiError('Такого раздела нет')
        if row['builtin']:
            raise ApiError('Цвет меняется только у своих разделов: у встроенных он одинаковый '
                           'в цеху и в дашборде.')
        task_sections.set_color(db, section, row.get('color', 0) + 1)
    return _run(key, work)


def section_hidden(key, section):
    from services import task_sections

    def work(db):
        row = next((r for r in task_sections.load(db) if r['key'] == section), None)
        if row is None:
            raise ApiError('Такого раздела нет')
        task_sections.set_hidden(db, section, not row['hidden'])
    return _run(key, work)


# ----------------------------------------------------------------------
# Контрагенты, их услуги, работа у партнёра, задача с контрагентом
# ----------------------------------------------------------------------

PARTY_FIELDS = [('name', 'Название'), ('kind', 'Чем занимается'), ('contact', 'Контакт'),
                ('phone', 'Телефон'), ('email', 'Почта'), ('address', 'Адрес'),
                ('inn', 'ИНН'), ('telegram', 'Telegram'), ('note', 'Заметка')]


# Контрагенты у каждого направления свои (решение владельца): шиномонтаж,
# мойка, магазин. У магазина — direction='shop'
PARTY_DIRECTIONS = {'tire': directions.tire_on, 'wash': directions.wash_on, 'shop': directions.shop_on}


def _party_direction(db, direction):
    if direction not in PARTY_DIRECTIONS:
        raise ApiError('Такого направления нет')
    if not PARTY_DIRECTIONS[direction](db):
        raise ApiError({'tire': 'Шиномонтаж выключен', 'wash': 'Мойка выключена', 'shop': 'Магазин выключен'}[direction]
                       + ' — включите в «Что работает»')
    return direction


def parties(key, direction='tire', query=''):
    from services.calendar_service import CalendarService
    from services import search_service

    def work(db):
        where = _party_direction(db, direction)
        rows = [{'uid': p.uid, 'name': p.name, 'kind': p.kind or '',
                 'executor': p.is_executor is not False, 'customer': bool(p.is_customer)}
                for p in CalendarService(db).counterparties(where)]
        found = search_service.filter_rows(rows, query or '', lambda r: dict(texts=[r['name'], r['kind']]))
        return {'direction': where, 'rows': found, 'total': len(rows), 'fields': PARTY_FIELDS}
    return _run(key, work, changed=False)


def _telegram_hint(db, nick):
    from services import TelegramService
    if not nick:
        return ('Ник в Telegram, например @ivan_shiny. Задача с этим контрагентом придёт ему лично — '
                'если он нажал «Старт» у бота.')
    if TelegramService(db).chat_of(nick):
        return f'✓ @{nick} пишет боту — задачи с ним уходят ему в Telegram.'
    return (f'@{nick} ещё не писал боту. Попросите открыть бота и нажать «Старт» — '
            'задачи начнут приходить ему сами.')


def _party(db, uid):
    from services.calendar_service import CalendarService
    row = CalendarService(db).counterparty(uid)
    if row is None or row.deleted:
        raise ApiError('Контрагент не найден')
    return row


def party(key, uid):
    from services.calendar_service import CalendarService
    from services import partner_service as ps

    def work(db):
        row = _party(db, uid)
        offers = []
        for offer in ps.PartnerService(db).offerings(row.uid):
            if (offer.salary_to or ps.SAL_NONE) == ps.SAL_NONE:
                salary = 'никому'
            else:
                how = ps.MODE_TITLES.get(offer.salary_mode, '')
                value = '' if offer.salary_mode == ps.MODE_MARGIN_ALL else f' {offer.salary_value or 0:g}'
                salary = f'{ps.SALARY_TO_TITLES.get(offer.salary_to, "")}: {how}{value}'
            offers.append({'uid': offer.uid, 'name': offer.name, 'our': _money_text(offer.our_price),
                           'theirs': _money_text(offer.partner_price), 'salary': salary})
        tasks = [('✓ ' if t.done_at else '') + f'{t.due_date:%d.%m.%y} · {t.title}'
                 for t in CalendarService(db).tasks_of_counterparty(row.uid)]
        values = {k: (('@' + getattr(row, k)) if k == 'telegram' and getattr(row, k) else (getattr(row, k) or ''))
                  for k, _t in PARTY_FIELDS}
        return {'uid': row.uid, 'values': values, 'hint': _telegram_hint(db, row.telegram),
                'offerings': offers, 'tasks': tasks, 'direction': row.direction or 'tire',
                'is_executor': row.is_executor is not False, 'is_customer': bool(row.is_customer),
                'discount': int(row.discount_percent or 0)}
    return _run(key, work, changed=False)


def party_hint(key, nick):
    from services.calendar_service import clean_telegram
    try:
        nick = clean_telegram(nick)
    except Exception:
        nick = None
    return _run(key, lambda db: {'hint': _telegram_hint(db, nick)}, changed=False)


def party_save(key, uid, values, direction='tire'):
    from services.calendar_service import CalendarService
    values = values if isinstance(values, dict) else {}

    def work(db):
        row = _party(db, uid) if uid else None
        # Новый — в направлении страницы, где нажали «+ Добавить»
        where = (row.direction or 'tire') if row is not None else _party_direction(db, direction)
        fields = {k: str(values.get(k) or '') for k, _t in PARTY_FIELDS}
        fields['direction'] = where
        # Кто он: исполнитель, заказчик или оба (решение владельца 29.11.2026)
        if 'is_executor' in values or 'is_customer' in values:
            fields['is_executor'] = bool(values.get('is_executor'))
            fields['is_customer'] = bool(values.get('is_customer'))
            if not fields['is_executor'] and not fields['is_customer']:
                raise ApiError('Отметьте, кто он: исполнитель, заказчик или оба')
        if 'discount_percent' in values:
            fields['discount_percent'] = values.get('discount_percent') if fields.get('is_customer', True) else 0
        saved = CalendarService(db).save_counterparty(row, **fields)
        if row is None and saved.direction != where:
            # save_counterparty знает только 'tire' и 'wash' (services/calendar_service.py);
            # контрагент магазина — 'shop', ставим сами, сервис не трогаем
            saved.direction = where
            db.commit()
        return {'uid': saved.uid, 'message': f'«{saved.name}» сохранён'}
    return _run(key, work)


def party_discount(pin, uid, discount):
    """Скидка заказчика прямо из наряда: ПИН — тот же, что у «Настроек»."""
    from services.calendar_service import CalendarService
    key = login(pin)['key']

    def work(db):
        row = CalendarService(db).save_counterparty(_party(db, uid), name=_party(db, uid).name,
                                                    is_customer=True, discount_percent=discount)
        return {'message': f'{row.name}: скидка {row.discount_percent or 0}%'}
    try:
        return _run(key, work)
    finally:
        logout(key)


def party_delete(key, uid):
    from services.calendar_service import CalendarService

    def work(db):
        row = _party(db, uid)
        CalendarService(db).delete_counterparty(row)
        return {'message': f'«{row.name}» удалён'}
    return _run(key, work)


def _people(db):
    """
    Кто может оформить и кому начислять — как people_on_shift в ui/shop_tab.py
    (окно Tk, отсюда его не берём): сначала на смене, администратор первым.
    """
    from models import Employee, WorkShift
    from services.employee_role_service import EmployeeRoleService
    roles = EmployeeRoleService(db)
    on_shift = {s.employee_id for s in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()}
    people = db.query(Employee).filter(Employee.is_active.isnot(False)).order_by(Employee.id).all()
    return sorted(people, key=lambda e: (e.id not in on_shift, not roles.is_admin(e), e.id))


def _salary_rule(salary):
    from services import partner_service as ps
    salary = salary if isinstance(salary, dict) else {}
    return {'salary_to': salary.get('to') or ps.SAL_NONE, 'salary_mode': salary.get('mode') or ps.MODE_MARGIN_PCT,
            'salary_value': str(salary.get('value') or '').strip() or None,
            'salary_people': [_int(p, 'Сотрудник') for p in (salary.get('people') or [])]}


def partner_form(key, party_uid=None):
    """Для окон «Услуга партнёра» и «+ Работа у партнёра»: виды, люди, правила зарплаты."""
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    from services.salary_service import ids_of

    def work(db):
        people = _people(db)
        result = {'kinds': [[k, t] for k, t in ps.KIND_TITLES.items()],
                  'needs_client': [ps.KIND_PAINT, ps.KIND_TIRES],
                  'people': [{'id': p.id, 'title': p.title, 'name': p.name or f'№{p.id}'} for p in people],
                  'creator': people[0].id if len(people) == 1 else None,
                  'salary_to': [[k, t] for k, t in ps.SALARY_TO_TITLES.items()],
                  'modes': [[k, t] for k, t in ps.MODE_TITLES.items()],
                  'default_mode': ps.MODE_MARGIN_PCT, 'sal_none': ps.SAL_NONE, 'sal_people': ps.SAL_PEOPLE,
                  'sal_creator': ps.SAL_CREATOR, 'margin_all': ps.MODE_MARGIN_ALL,
                  'parties': [{'uid': p.uid, 'title': p.name + (f' — {p.kind}' if p.kind else '')}
                              for p in CalendarService(db).counterparties() if p.is_executor is not False]}
        if party_uid:
            result['offerings'] = [
                {'uid': o.uid, 'name': o.name, 'kind': o.kind or ps.KIND_WORK,
                 'our': '' if o.our_price is None else f'{o.our_price:g}',
                 'theirs': '' if o.partner_price is None else f'{o.partner_price:g}',
                 'salary': {'to': o.salary_to or ps.SAL_NONE, 'mode': o.salary_mode or ps.MODE_MARGIN_PCT,
                            'value': f'{o.salary_value:g}' if o.salary_value else '',
                            'people': list(ids_of(o.salary_people)) if o.salary_people else []}}
                for o in ps.PartnerService(db).offerings(party_uid)]
        return result
    return _run(key, work, changed=False)


def offering_save(key, party_uid, uid, body):
    from services.partner_service import PartnerService
    body = body if isinstance(body, dict) else {}

    def work(db):
        _party(db, party_uid)
        service = PartnerService(db)
        offer = service.offering(uid) if uid else None
        if uid and offer is None:
            raise ApiError('Услуга не найдена')
        service.save_offering(offer, counterparty_uid=party_uid, name=str(body.get('name') or ''),
                              kind=body.get('kind'), our_price=body.get('our'),
                              partner_price=body.get('theirs'), **_salary_rule(body.get('salary')))
    return _run(key, work)


def offering_delete(key, uid):
    from services.partner_service import PartnerService

    def work(db):
        service = PartnerService(db)
        offer = service.offering(uid)
        if offer is None:
            raise ApiError('Услуга не найдена')
        service.delete_offering(offer)
    return _run(key, work)


def job_create(key, body):
    """«+ Работа у партнёра» из карточки контрагента — как JobDialog без наряда."""
    from services import partner_service as ps
    from services.partner_service import PartnerService, PartnerError
    body = body if isinstance(body, dict) else {}

    def work(db):
        people = {p.id: p for p in _people(db)}
        creator = None
        if body.get('creator_id') not in (None, ''):
            creator = people.get(_int(body.get('creator_id'), 'Кто оформил'))
        party_row = _party(db, body.get('party')) if body.get('party') else None
        if party_row is None:
            raise PartnerError('Выберите партнёра')
        rule = _salary_rule(body.get('salary'))
        if rule['salary_to'] == ps.SAL_CREATOR and creator is None:
            raise PartnerError('Выберите, кто оформил: ему начисляется')
        text = lambda name: (str(body.get(name) or '')).strip() or None
        task = PartnerService(db).create_job(
            party_row.uid, body.get('name') or '', body.get('our') or '', text('theirs'),
            kind=body.get('kind') or ps.KIND_WORK, salary=rule,
            creator_id=creator.id if creator else None, needs_client=bool(body.get('needs_client')),
            created_by=creator.title if creator else None,
            plate=text('plate'), client_name=text('client'), client_phone=text('phone'))
        _changed('partners')
        return {'message': f'Оформлено: {ps.number_of(task)} · {task.title}'}
    return _run(key, work)


def task_form(key, party_uid):
    from services import task_sections
    from models import calendar as cal

    def work(db):
        row = _party(db, party_uid)
        direction = row.direction or 'tire'
        task_sections.refresh(db)
        keys = cal.CATEGORIES_BY_DIRECTION.get(direction, [cal.WORK])
        default = 'tires' if direction == 'tire' else 'supply'
        from utils import as_naive, get_moscow_time
        return {'sections': [[k, cal.CATEGORY_TITLES.get(k, k)] for k in keys],
                'section': default if default in keys else keys[0],
                'today': f'{as_naive(get_moscow_time()).date():%d.%m.%Y}',
                'personal': f'Контрагенту лично: {row.name}  @{row.telegram}' if row.telegram else None}
    return _run(key, work, changed=False)


def task_create(key, body):
    """«+ Задача с ним»: задача календаря с этим контрагентом, сразу в Telegram (как окно задачи)."""
    from services.calendar_service import CalendarService
    body = body if isinstance(body, dict) else {}

    def work(db):
        row = _party(db, body.get('party'))
        service = CalendarService(db)
        task = service.create(title=str(body.get('title') or ''), due_date=body.get('day'),
                              category=body.get('section'), due_time=body.get('time') or None,
                              end_time=body.get('end') or None, note=str(body.get('note') or '').strip() or None,
                              counterparty_uid=row.uid, created_by='Цех', direction=row.direction or 'tire')
        try:
            service.announce(task, chats=None, personal=body.get('personal', True) is not False)
        except Exception as e:
            db.rollback()
            log.error(f'Задача не встала в очередь Telegram: {e}')
        _changed('calendar')
        return {'message': 'Задача сохранена'}
    return _run(key, work)


# ----------------------------------------------------------------------
# Telegram
# ----------------------------------------------------------------------

def _no_bot():
    return ApiError('Бот ещё не подключён: «1. Бот» выше — вставьте токен от @BotFather и нажмите «Подключить».')


def tg_fetch(key):
    from services import TelegramService

    def work(db):
        telegram = TelegramService(db)
        if not telegram.bot_name():
            raise _no_bot()
        try:
            added, seen = telegram.fetch_people()
        except Exception as e:
            db.rollback()
            raise ApiError('Не удалось спросить у бота: ' + _scrub(e, telegram.get_token()))
        _nudge('получатели Telegram')
        if added:
            return {'message': f'Добавлено: {added}. Отметьте в «Что кому отправлять», что им слать.'}
        if seen:
            return {'message': 'Новых нет — все, кто писал, уже в списке.'}
        return {'message': 'Боту никто не написал. Дайте человеку ссылку (кнопка «Ссылка на бота») и попросите '
                           'нажать «Старт». Он появится здесь после обмена с сервером — обычно в пределах минуты.'}
    return _run(key, work)


def tg_link(key):
    from services import TelegramService

    def work(db):
        telegram = TelegramService(db)
        if not telegram.bot_name():
            raise _no_bot()
        try:
            link = telegram.bot_link()
        except Exception as e:
            raise ApiError('Не удалось узнать имя бота: ' + _scrub(e, telegram.get_token()))
        return {'link': link}
    return _run(key, work, changed=False)


def tg_recipient(key, index, name, chat_id):
    from services import TelegramService, Recipient

    def work(db):
        telegram = TelegramService(db)
        people = telegram.get_recipients()
        chat = str(chat_id or '').strip()
        if not chat:
            raise ApiError('Номер чата обязателен')
        if index is None:
            if any(r.chat_id == chat for r in people):
                raise ApiError('Такой номер чата уже в списке')
            people.append(Recipient(chat, str(name or '').strip(), True))
        else:
            i = _int(index, 'Получатель')
            if not 0 <= i < len(people):
                raise ApiError('Получатель не найден')
            if any(r.chat_id == chat for n, r in enumerate(people) if n != i):
                raise ApiError('Такой номер чата уже в списке')
            old = people[i]
            people[i] = Recipient(chat, str(name or '').strip(), old.enabled, old.username)
        telegram.save_recipients(people)
        _nudge('получатели Telegram')
    return _run(key, work)


def tg_remove(key, index):
    from services import TelegramService

    def work(db):
        telegram = TelegramService(db)
        people = telegram.get_recipients()
        i = _int(index, 'Получатель')
        if not 0 <= i < len(people):
            raise ApiError('Получатель не найден')
        del people[i]
        telegram.save_recipients(people)
        _nudge('получатели Telegram')
    return _run(key, work)


def tg_route(key, kind, chats):
    """Строка «что кому» целиком — какой её видно, так и будет."""
    from services import TelegramService, telegram_outbox
    chats = [str(c) for c in (chats or [])]

    def work(db):
        if kind not in {k for k, _t in _route_rows(db)}:
            raise ApiError('Такого сообщения нет')
        telegram = TelegramService(db)
        if kind == 'shift':
            # Отчёт за смену — это «включён» у получателя
            people = telegram.get_recipients()
            for person in people:
                person.enabled = person.chat_id in chats
            telegram.save_recipients(people)
        else:
            known = {r.chat_id for r in telegram.get_recipients()}
            telegram_outbox.set_route(db, kind, [c for c in chats if c in known])
        _nudge('получатели Telegram')
    return _run(key, work)


def tg_digest_time(key, name, value):
    from services.settings_service import SettingsService
    from services.calendar_service import clean_time, TaskError
    if name not in ('task_digest_morning', 'task_digest_evening'):
        raise ApiError('Такой настройки нет')
    try:
        text = clean_time(value)
    except TaskError as e:
        raise ApiError(str(e))

    def work(db):
        if text:
            SettingsService(db).set(name, text)
        return {'ok': True, 'value': text or ''}
    return _run(key, work)


def tg_connect(key, body):
    """
    «1. Бот» → «Подключить» (решение владельца 02.12.2026): токен от
    @BotFather — на сервер, сервер подключает бота, как из дашборда. Токен
    не пишется в журнал и не возвращается на страницу.
    """
    from services.sync_service import SyncService, SyncError
    token = str((body or {}).get('token') or '').strip()

    def work(db):
        if not token:
            return {'ok': False, 'message': 'Вставьте токен от @BotFather — длинная строка вида 123456:ABC…'}
        sync = SyncService(db)
        problem = None
        if sync.is_enabled():
            try:
                answer = sync.connect_bot(token)
                return {'ok': True, 'message': f"✓ Бот @{answer.get('username') or '—'} подключён на сервере. Дальше — "
                                               f"«2. Люди»: «Ссылка на бота» → человек жмёт «Старт» → «Обновить список»."}
            except SyncError as e:
                problem = _scrub(e, token)
                # Сервер ответил, что токен неверный, — отсюда тоже не выйдет
                if 'Unauthorized' in problem or 'Not Found' in problem:
                    return {'ok': False, 'message': 'Телеграм не принял токен — проверьте, что скопировали его целиком'}
        # Сервер не достаёт до Telegram (или нет связи) — бот работает прямо
        # из программы на этом компьютере (02.12.2026)
        from services import TelegramService, TelegramError
        try:
            name = TelegramService(db).connect_local(token)
        except TelegramError as e:
            return {'ok': False, 'message': 'Не удалось подключить бота: ' + _scrub(e, token)
                                            + (f' (сервер: {problem})' if problem else '')}
        return {'ok': True, 'message': f'✓ Бот @{name} подключён к программе на этом компьютере: сервер не достаёт до '
                                       f'Telegram, поэтому сообщения уходят отсюда, пока программа открыта. Дальше — '
                                       f'«2. Люди»: «Ссылка на бота» → человек жмёт «Старт» → «Обновить список».'}
    return _run(key, work)


def tg_disconnect(key):
    from services.sync_service import SyncService, SyncError

    def work(db):
        from services import TelegramService
        telegram = TelegramService(db)
        if telegram.local_bot() and not telegram.org_bot():
            telegram.disconnect_local()
            return {'ok': True, 'message': 'Бот отключён. Сообщения в Telegram не уходят, пока не подключите снова.'}
        sync = SyncService(db)
        try:
            sync.disconnect_bot()
        except SyncError as e:
            return {'ok': False, 'message': str(e)}
        return {'ok': True, 'message': 'Бот отключён. Сообщения в Telegram не уходят, пока не подключите снова.'}
    return _run(key, work)


def _sample_texts(db):
    """
    Примеры сообщений для «Пробной рассылки» (решение владельца 02.12.2026):
    тем же оформлением, что настоящие, на правдоподобных данных. {вид: текст}.
    """
    from datetime import timedelta
    from types import SimpleNamespace
    from services import task_sections
    from services.calendar_service import telegram_text
    from services.shift_report_service import ShiftReportService
    from services.shift_service import ShiftService
    from models import Shift
    from utils import get_moscow_time, as_naive
    now = as_naive(get_moscow_time())
    out = {}
    shift = ShiftService(db).get_current_shift() or db.query(Shift).order_by(Shift.id.desc()).first()
    if shift is not None:
        try:
            report = ShiftReportService(db)
            out['shift'] = report.format_summary(report.build_summary(shift))
        except Exception:
            db.rollback()
    out.setdefault('shift', '<b>Смена закрыта</b>\nВыручка: 48 500 ₽ · нарядов: 23\nналичные: 12 300 ₽ · карта: 36 200 ₽')
    examples = {'paint': ('Забрать на покраску: А123ВС77, R17 — 4 шт.', 'левый передний с бордюром'),
                'storage': ('Отвезти комплект на склад', None), 'tires': ('Заказать шины 225/45 R17 — 4 шт.', None),
                'work': ('Позвонить клиенту по гарантии', None)}
    for section in task_sections.load(db):
        title, note = examples.get(section['key'], (f'Задача раздела «{section["title"]}»', None))
        task = SimpleNamespace(due_date=now.date(), due_time='12:00', end_time=None, category=section['key'],
                               direction=(section['directions'] or ['tire'])[0], title=title,
                               license_plate='А123ВС77', client_name='Иван Петров', note=note, amount=None)
        try:
            out['task_' + section['key']] = telegram_text(task)
        except Exception:
            out['task_' + section['key']] = f'📅 <b>Новая задача</b> · {section["title"]}\n{now:%d.%m} 12:00 — {title}'
    tomorrow = now + timedelta(days=1)
    out['storage'] = (f'<b>Отвезти на склад</b>\n{tomorrow:%d.%m} · №15 — Шины с дисками · 225/45 R17 ×4 · Nokian · литые'
                      f'\nА123ВС77 · Иван Петров · +7 (916) 123-45-67')
    out['paint'] = (f'<b>Покраска дисков</b>\nА123ВС77 · Иван Петров · +7 (916) 123-45-67\nR17 × 4 · Пескоструй'
                    f'\nСумма: 16 000 ₽ · готово к {tomorrow + timedelta(days=2):%d.%m}')
    out['digest'] = (f'<b>Задачи на сегодня, {now:%d.%m}</b>\n• 12:00 Забрать на покраску: А123ВС77, R17 — 4 шт.'
                     f'\n• 15:00 Отвезти комплект на склад')
    return out


def tg_sample(key):
    """
    «Пробная рассылка»: каждому отмеченному — пример каждого его сообщения,
    чтобы посмотреть, как выглядит. Помечены «Пример».
    """
    from services import TelegramService, telegram_outbox

    def work(db):
        telegram = TelegramService(db)
        if not telegram.bot_name():
            raise _no_bot()
        texts = _sample_texts(db)
        queued, names = 0, []
        for kind, title in _route_rows(db):
            text = texts.get(kind)
            if not text or not telegram_outbox.recipients(db, kind):
                continue
            telegram_outbox.queue(db, kind, f'🧪 <i>Пример · {title.split(" — ")[0]}</i>\n\n' + text)
            queued += 1
            names.append(title.split(' — ')[0])
        if not queued:
            return {'ok': False, 'message': 'Никому ничего не отмечено — поставьте галочки в «Что кому отправлять»'}
        try:
            sent = telegram_outbox.flush(db)
        except Exception as e:
            db.rollback()
            return {'ok': False, 'message': 'Примеры в очереди, но не ушли: ' + _scrub(e, telegram.get_token())}
        if sent < queued:
            return {'ok': False, 'message': f'Ушло {sent} из {queued}. Остальные уйдут, когда появится связь с Telegram '
                                            f'(VPN). Что отправляли: ' + ', '.join(names)}
        return {'ok': True, 'message': f'Отправлено примеров: {sent} — ' + ', '.join(names) + '. Посмотрите в Telegram.'}
    return _run(key, work, changed=False)


def tg_test(key):
    from services import TelegramService, TelegramError

    def work(db):
        telegram = TelegramService(db)
        if not telegram.bot_name():
            # Бота ещё нет — попросим сервер об обмене: вдруг его только подключили
            _nudge('проверка бота')
            return {'ok': False, 'message': 'Бот не подключён. Вставьте токен от @BotFather выше и нажмите '
                                            '«Подключить» (или в дашборде → «Оформление» → «Бот в Telegram»).'}
        token = telegram.get_token()
        try:
            name, result = telegram.test_connection()
        except TelegramError as e:
            return {'ok': False, 'message': _scrub(e, token)}
        except Exception as e:
            return {'ok': False, 'message': 'Не удалось проверить: ' + _scrub(e, token)}
        if result is None:
            return {'ok': True, 'message': f'✓ Бот @{name} отвечает. Получателей пока нет: «Ссылка на бота» → '
                                           f'человек жмёт «Старт» → «Обновить список».'}
        return {'ok': result.all_delivered, 'message': _scrub(f'Бот @{name}. {result.summary()}', token)}
    return _run(key, work, changed=False)


# ----------------------------------------------------------------------
# Связь с сервером
# ----------------------------------------------------------------------

def _save_sync(db, body):
    from services.sync_service import SyncService
    sync = SyncService(db)
    # Ключ сервера — sync_key: «key» — это ключ входа в настройки (ПИН), их путать нельзя
    sync.save_settings(str(body.get('url') or ''), str(body.get('sync_key') or ''), bool(body.get('enabled')))
    return sync


def sync_test(key, body):
    from services.sync_service import SyncError
    body = body if isinstance(body, dict) else {}
    if not str(body.get('url') or '').strip() or not str(body.get('sync_key') or '').strip():
        _check(key)
        return {'ok': False, 'message': 'Заполните адрес и ключ'}

    def work(db):
        sync = _save_sync(db, body)     # проверка идёт по сохранённым значениям
        secret_key = sync.get_key()
        try:
            state_ = sync.test_connection()
        except SyncError as e:
            return {'ok': False, 'message': _scrub(e, secret_key)}
        except Exception as e:
            return {'ok': False, 'message': 'Не удалось проверить: ' + _scrub(e, secret_key)}
        return {'ok': True, 'message': f"Связь есть. На сервере клиентов: {state_.get('clients', 0)}, "
                                       f"ждут заявок: {state_.get('pending_appointments', 0)}"}
    return _run(key, work)


def sync_run(key, body):
    body = body if isinstance(body, dict) else {}

    def work(db):
        sync = _save_sync(db, body)
        if not sync.is_enabled():
            return {'ok': False, 'message': 'Сначала включите обмен и заполните адрес с ключом'}
        secret_key = sync.get_key()
        try:
            result = sync.run_once()
        except Exception as e:
            db.rollback()
            return {'ok': False, 'message': _scrub(e, secret_key)}
        return {'ok': True, 'message': f"Готово. Заявок на комплекты: {(result or {}).get('new_storage_requests', 0)}"}
    return _run(key, work)


def sync_connect(key, code, url=None):
    from services.sync_service import SyncService, SyncError
    from models import WorkOrder

    def work(db):
        sync = SyncService(db)
        try:
            answer = sync.connect_by_code(str(code or ''), str(url or '').strip() or None)
        except SyncError as e:
            raise ApiError(_scrub(e, sync.get_key()))
        except Exception as e:
            raise ApiError('Не получилось подключиться: ' + _scrub(e, sync.get_key()))
        lines = [f"Точка «{answer.get('shop')}» подключена к «{answer.get('account')}»."]
        if answer.get('admin_url'):
            line = f"Дашборд: {answer['admin_url']}"
            if answer.get('owner_phone'):
                line += f". Вход по номеру {answer['owner_phone']}, код придёт звонком."
            lines.append(line)
        if answer.get('lk_url'):
            lines.append(f"Запись для клиентов: {answer['lk_url']}")
        try:
            fresh = not db.query(WorkOrder).count()
        except Exception:
            db.rollback()
            fresh = False
        return {'status': f"Подключено: {answer.get('account')} — {answer.get('shop')}", 'lines': lines,
                'fresh': fresh}
    return _run(key, work)


def backup_info(key, fresh=False):
    from services import cloud_backup

    def work(db):
        try:
            info = cloud_backup.latest_info()
        except Exception as e:
            raise ApiError(str(e))
        if not info:
            raise ApiError('Копий базы на сервере нет.')
        question = (f"На сервере есть копия базы от {info['taken']}. "
                    + ("Это новый компьютер? Восстановить — вернутся наряды, клиенты, прайс, сотрудники, "
                       "склад, касса." if fresh else
                       "Заменить ею текущую базу? Всё, что сделано после этой копии, пропадёт. Текущая база "
                       "останется рядом с пометкой damaged.")
                    + " После восстановления программа закроется — откройте её снова.")
        return {'taken': info['taken'], 'question': question}
    return _run(key, work, changed=False)


def restore(key):
    """Поднять базу из копии на сервере; программа потом закрывается (как в старом окне)."""
    from config import get_db_file_path
    from services import cloud_backup
    _check(key)
    try:
        path = get_db_file_path()
        if not path:
            raise cloud_backup.BackupError('База не в файле — восстановить нечего')
        cloud_backup.restore(path)
    except Exception as e:
        raise ApiError(f'Не получилось: {e}')
    log.info('Новый вид: база восстановлена с сервера, программа закрывается')
    threading.Timer(1.5, lambda: os._exit(0)).start()
    return {'message': 'Готово. Программа закроется — откройте её снова.'}


# ----------------------------------------------------------------------
# Вход по звонку: пробный звонок с ключом flashcall.ru
# ----------------------------------------------------------------------

_checks = {}
_checks_lock = threading.Lock()
_check_no = [0]


def call_start(key, token=None, phone=''):
    """
    «Получить номер для звонка». Ключ — из поля, даже несохранённый: проверить
    хотят то, что только что вставили; поле не трогали — сохранённый.
    """
    from services import flashcall
    from services.settings_service import SettingsService
    _check(key)
    db = _db()
    try:
        token = str(token or '').strip() or (SettingsService(db).get('call_token', '') or '').strip()
    finally:
        db.close()
    if not token:
        raise ApiError('Сначала вставьте ключ flashcall.ru')
    try:
        check_id, dial, seconds = flashcall.get_phone(token, phone)
    except flashcall.FlashcallError as e:
        raise ApiError('✗ ' + _scrub(e, token))
    except Exception as e:
        raise ApiError('✗ Не получилось: ' + _scrub(e, token))
    with _checks_lock:
        _check_no[0] += 1
        number = _check_no[0]
        _checks[number] = {'token': token, 'id': check_id, 'until': time.time() + seconds}
    return {'check': number, 'dial': dial, 'seconds': seconds,
            'message': f'Ключ принят. Позвоните на этот номер с {phone} — на это {seconds} сек.'}


def _forget(number):
    with _checks_lock:
        _checks.pop(number, None)


def call_poll(key, number):
    from services import flashcall
    from services.settings_service import SettingsService
    _check(key)
    number = _int(number, 'Проверка')
    with _checks_lock:
        check = _checks.get(number)
    if check is None:
        raise ApiError('Проверка закончилась — начните снова')
    try:
        state_, caller = flashcall.status(check['token'], check['id'])
    except Exception as e:
        if time.time() < check['until']:      # связь моргнула — пробуем ещё
            return {'state': 'wait', 'message': f"Ждём звонка… осталось {max(0, int(check['until'] - time.time()))} сек."}
        _forget(number)
        return {'state': 'bad', 'message': '✗ ' + _scrub(e, check['token'])}
    if state_ == flashcall.CONFIRMED:
        _forget(number)
        text = '✓ Всё работает: звонок' + (f' с {caller}' if caller else '') + ' подтверждён.'
        # Ключ рабочий — сохраняем сразу, «Сохранить» не нужен (решение 30.10.2026)
        db = _db()
        try:
            settings = SettingsService(db)
            settings.set('call_token', check['token'], commit=False)
            settings.set('call_provider', 'flashcall', commit=False)
            db.commit()
        except Exception as e:
            db.rollback()
            return {'state': 'bad', 'message': text + ' Но ключ не сохранился: ' + _scrub(e, check['token'])}
        finally:
            db.close()
        _nudge('ключ звонков')
        _changed()
        return {'state': 'ok', 'message': text + ' Ключ сохранён и отправляется на сервер — через минуту '
                                                 'вход в дашборд будет по звонку.'}
    if state_ == flashcall.EXPIRED or time.time() >= check['until']:
        _forget(number)
        return {'state': 'bad', 'message': 'Звонка не было. Ключ рабочий — номер выдан, но звонок не дошёл: '
                                           'звоните именно с указанного номера, не со скрытого. '
                                           'Можно попробовать ещё раз.'}
    return {'state': 'wait', 'message': f"Ждём звонка… осталось {max(0, int(check['until'] - time.time()))} сек."}


def call_phone(key):
    from services.settings_service import SettingsService
    return _run(key, lambda db: {'phone': SettingsService(db).get('company_phone', '') or ''}, changed=False)


# ----------------------------------------------------------------------

S = ('api', 'settings')

ROUTES = [
    ('POST', S + ('login',), lambda p, b, q: login(b.get('pin'))),
    ('POST', S + ('party', 'discount'), lambda p, b, q: party_discount(b.get('pin'), b.get('uid'), b.get('discount'))),
    ('POST', S + ('logout',), lambda p, b, q: logout(b.get('key'))),
    ('GET', S + ('state',), lambda p, b, q: state(q.get('key'))),
    ('GET', S + ('search',), lambda p, b, q: search(q.get('key'), q.get('q', ''))),
    ('GET', S + ('secret',), lambda p, b, q: secret(q.get('key'), q.get('name'))),
    ('POST', S + ('save',), lambda p, b, q: save(b.get('key'), b.get('values'), b.get('secrets'),
                                                  b.get('create_folder'))),
    ('POST', S + ('directions',), lambda p, b, q: set_directions(b.get('key'), b.get('tire'), b.get('wash'))),
    ('POST', S + ('switch',), lambda p, b, q: set_switch(b.get('key'), b.get('name'), b.get('value'))),
    # Приём машин
    ('POST', S + ('queue', 'mode'), lambda p, b, q: queue_mode(b.get('key'), b.get('mode'))),
    ('POST', S + ('booking', 'season'), lambda p, b, q: booking_season(b.get('key'), b.get('on'))),
    ('POST', S + ('client-discount',), lambda p, b, q: client_discount_rule(b.get('key'), b.get('name'), b.get('value'))),
    ('POST', S + ('discount',), lambda p, b, q: discount_limit(b.get('key'), b.get('name'), b.get('value'))),
    ('POST', S + ('work', 'hours'), lambda p, b, q: work_hours(b.get('key'), b.get('name'), b.get('value'))),
    ('POST', S + ('queue', 'day'), lambda p, b, q: queue_day(b.get('key'), b.get('name'), b.get('value'))),
    ('POST', S + ('queue', 'number'), lambda p, b, q: queue_number(b.get('key'), b.get('name'), b.get('value'))),
    ('GET', S + ('queue', 'names'), lambda p, b, q: kit_names(q.get('key'), q.get('assembled') == '1', q.get('q', ''))),
    ('POST', S + ('queue', 'kit'), lambda p, b, q: kit_change(b.get('key'), b.get('assembled'), b.get('add'),
                                                              b.get('remove'))),
    ('POST', S + ('tire', 'hours'), lambda p, b, q: tire_hours(b.get('key'), b.get('post'), b.get('opens'),
                                                               b.get('closes'))),
    ('POST', S + ('wash', 'posts'), lambda p, b, q: wash_posts(b.get('key'), b.get('count'))),
    ('POST', S + ('wash', 'hours'), lambda p, b, q: wash_hours(b.get('key'), b.get('post'), b.get('opens'),
                                                               b.get('closes'))),
    ('POST', S + ('wash', 'takes'), lambda p, b, q: wash_takes(b.get('key'), b.get('post'), b.get('yes'))),
    ('POST', S + ('wash', 'booking'), lambda p, b, q: wash_booking(b.get('key'), b.get('name'), b.get('value'))),
    # Наряды
    ('GET', S + ('oldbase',), lambda p, b, q: old_base(q.get('key'))),
    ('POST', S + ('oldbase', 'take'), lambda p, b, q: old_base_take(b.get('key'))),
    ('POST', S + ('oldbase', 'start-over'), lambda p, b, q: old_base_start_over(b.get('key'))),
    ('GET', S + ('layout',), lambda p, b, q: layout(q.get('key'), q.get('direction'))),
    ('POST', S + ('layout',), lambda p, b, q: layout_save(b.get('key'), b.get('direction'), b.get('names'))),
    ('POST', S + ('layout', 'reset'), lambda p, b, q: layout_reset(b.get('key'), b.get('direction'))),
    ('GET', S + ('phone', 'names'), lambda p, b, q: phone_names(q.get('key'), q.get('direction'), q.get('q', ''))),
    ('POST', S + ('phone',), lambda p, b, q: phone_change(b.get('key'), b.get('direction'), b.get('add'),
                                                          b.get('remove'), b.get('up'))),
    ('GET', S + ('wheels', 'names'), lambda p, b, q: wheel_names(q.get('key'), q.get('q', ''))),
    ('POST', S + ('wheels',), lambda p, b, q: wheel_change(b.get('key'), b.get('add'), b.get('remove'))),
    ('GET', S + ('wheels', 'scheme'), lambda p, b, q: wheel_scheme(q.get('key'))),
    # Мастера и зарплата
    ('GET', S + ('role', '{id}'), lambda p, b, q: role(q.get('key'), p[3])),
    ('POST', S + ('role',), lambda p, b, q: role_add(b.get('key'), b.get('title'))),
    ('POST', S + ('role', '{id}', 'rename'), lambda p, b, q: role_rename(b.get('key'), p[3], b.get('title'))),
    ('POST', S + ('role', '{id}', 'delete'), lambda p, b, q: role_delete(b.get('key'), p[3])),
    ('POST', S + ('role', '{id}', 'excluded'), lambda p, b, q: role_excluded(b.get('key'), p[3], b.get('names'))),
    ('POST', S + ('role', '{id}', 'flag'), lambda p, b, q: role_flag(b.get('key'), p[3], b.get('name'),
                                                                     b.get('value'))),
    # Касса, группы, разделы задач
    ('POST', S + ('cash',), lambda p, b, q: cash_categories(b.get('key'), b.get('kind'), b.get('names'))),
    ('POST', S + ('payments',), lambda p, b, q: payments_save(b.get('key'), b.get('methods'))),
    ('POST', S + ('group',), lambda p, b, q: group_save(b.get('key'), None, b.get('code'), b.get('title'),
                                                        b.get('hint'))),
    ('POST', S + ('group', '{id}'), lambda p, b, q: group_save(b.get('key'), p[3], b.get('code'), b.get('title'),
                                                               b.get('hint'))),
    ('GET', S + ('group', '{id}'), lambda p, b, q: group_info(q.get('key'), p[3])),
    ('POST', S + ('group', '{id}', 'delete'), lambda p, b, q: group_delete(b.get('key'), p[3])),
    ('POST', S + ('section',), lambda p, b, q: section_add(b.get('key'), b.get('title'), b.get('where'))),
    ('POST', S + ('section', 'rename'), lambda p, b, q: section_rename(b.get('key'), b.get('section'),
                                                                       b.get('title'))),
    ('POST', S + ('section', 'color'), lambda p, b, q: section_color(b.get('key'), b.get('section'))),
    ('POST', S + ('section', 'hidden'), lambda p, b, q: section_hidden(b.get('key'), b.get('section'))),
    # Контрагенты
    ('GET', S + ('parties',), lambda p, b, q: parties(q.get('key'), q.get('direction', 'tire'), q.get('q', ''))),
    ('GET', S + ('party',), lambda p, b, q: party(q.get('key'), q.get('uid'))),
    ('GET', S + ('party', 'hint'), lambda p, b, q: party_hint(q.get('key'), q.get('nick'))),
    ('POST', S + ('party',), lambda p, b, q: party_save(b.get('key'), b.get('uid'), b.get('values'),
                                                        b.get('direction'))),
    ('POST', S + ('party', 'delete'), lambda p, b, q: party_delete(b.get('key'), b.get('uid'))),
    ('GET', S + ('partner', 'form'), lambda p, b, q: partner_form(q.get('key'), q.get('party'))),
    ('POST', S + ('offering',), lambda p, b, q: offering_save(b.get('key'), b.get('party'), b.get('uid'), b)),
    ('POST', S + ('offering', 'delete'), lambda p, b, q: offering_delete(b.get('key'), b.get('uid'))),
    ('POST', S + ('job',), lambda p, b, q: job_create(b.get('key'), b)),
    ('GET', S + ('task', 'form'), lambda p, b, q: task_form(q.get('key'), q.get('party'))),
    ('POST', S + ('task',), lambda p, b, q: task_create(b.get('key'), b)),
    # Telegram
    ('POST', S + ('tg', 'fetch'), lambda p, b, q: tg_fetch(b.get('key'))),
    ('GET', S + ('tg', 'link'), lambda p, b, q: tg_link(q.get('key'))),
    ('POST', S + ('tg', 'recipient'), lambda p, b, q: tg_recipient(b.get('key'), b.get('index'), b.get('name'),
                                                                   b.get('chat_id'))),
    ('POST', S + ('tg', 'remove'), lambda p, b, q: tg_remove(b.get('key'), b.get('index'))),
    ('POST', S + ('tg', 'route'), lambda p, b, q: tg_route(b.get('key'), b.get('kind'), b.get('chats'))),
    ('POST', S + ('tg', 'digest'), lambda p, b, q: tg_digest_time(b.get('key'), b.get('name'), b.get('value'))),
    ('POST', S + ('tg', 'test'), lambda p, b, q: tg_test(b.get('key'))),
    ('POST', S + ('tg', 'sample'), lambda p, b, q: tg_sample(b.get('key'))),
    ('POST', S + ('tg', 'connect'), lambda p, b, q: tg_connect(b.get('key'), b)),
    ('POST', S + ('quick',), lambda p, b, q: quick_save(b.get('key'), b)),
    ('POST', S + ('classes',), lambda p, b, q: classes_do(b.get('key'), b)),
    ('POST', S + ('tg', 'disconnect'), lambda p, b, q: tg_disconnect(b.get('key'))),
    # Связь с сервером
    ('POST', S + ('sync', 'test'), lambda p, b, q: sync_test(b.get('key'), b)),
    ('POST', S + ('sync', 'run'), lambda p, b, q: sync_run(b.get('key'), b)),
    ('POST', S + ('sync', 'connect'), lambda p, b, q: sync_connect(b.get('key'), b.get('code'), b.get('url'))),
    ('GET', S + ('sync', 'backup'), lambda p, b, q: backup_info(q.get('key'), q.get('fresh') == '1')),
    ('POST', S + ('sync', 'restore'), lambda p, b, q: restore(b.get('key'))),
    # Вход по звонку
    ('GET', S + ('call', 'phone'), lambda p, b, q: call_phone(q.get('key'))),
    ('POST', S + ('call', 'start'), lambda p, b, q: call_start(b.get('key'), b.get('token'), b.get('phone'))),
    ('POST', S + ('call', 'poll'), lambda p, b, q: call_poll(b.get('key'), b.get('check'))),
]
PAGES = {'/settings': 'settings.html'}
NAV = {'Настройки': '/settings'}
