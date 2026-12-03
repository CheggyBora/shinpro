"""
Настройки, которыми цех управляет работой приложения.

Значения приходят при обмене. Пока цех ничего не прислал, берутся
те же числа, что стоят в программе шиномонтажа по умолчанию —
приложение должно вести себя предсказуемо с первого дня.
"""
from app.models import ShopSetting
from app.utils import now as shop_now

DEFAULTS = {
    # Время на запись по колёсам — те же значения, что в цеху
    'booking_minutes_assembled': '30',
    'booking_minutes_tires': '60',
    'booking_minutes_unknown': '60',

    # Шаг сетки окон, которые предлагаем клиенту. Час: на полчаса
    # не успеть даже перекидку с приёмом и выдачей машины
    'booking_slot_step': '60',

    # Постов под запись на дни, которые в цеху отдельно не настраивали
    'booking_posts': '1',

    # Чем подтверждать номер при первом входе. Ключи приезжают из цеха:
    # менять их должен владелец, а не тот, у кого есть доступ к серверу
    'call_provider': '',
    'call_token': '',
    'sms_provider': '',
    'sms_key': '',
    'sms_sender': '',

    # Часы, в которые предлагаем записаться. 24:00 — до полуночи
    'booking_opens_at': '07:00',
    'booking_closes_at': '24:00',

    # За сколько дней вперёд клиент может записаться. Дальше не пускаем:
    # цех не знает, кто будет работать через два месяца
    'booking_days_ahead': '14',

    # За сколько часов до времени записи её ещё можно отменить
    # в приложении. Позже — только звонком, чтобы окно не пропало зря
    'booking_cancel_hours': '2',

    # Через сколько минут молчания цеха очередь считается устаревшей
    'queue_stale_minutes': '15',

    # Куда слать код подтверждения при первом заходе в кабинет:
    # sms — на тот же телефон (проще человеку, но платно)
    # email — письмом (бесплатно, но адрес придётся спросить)
    'verify_channel': 'sms',

    # Бот и получатели для сообщений о комплектах со склада.
    # Приходят из настроек цеха при обмене
    'telegram_token': '',
    'telegram_chats': '',

    # Свои получатели по видам сообщений, через запятую. Пусто — те же,
    # что для сводки по смене (docs/calendar.md)
    'telegram_chats_storage': '',
    'telegram_chats_paint': '',
    'telegram_chats_digest': '',
    'telegram_chats_task': '',

    # Сводка задач владельцу: утром — что на сегодня, вечером — что
    # осталось не отмечено. Присылает цех
    'task_digest_enabled': '1',
    'task_digest_morning': '09:00',
    'task_digest_evening': '20:00',

    # Хранение и сезон. Значения те же, что в программе цеха: пока цех
    # не прислал свои, приложение должно считать так же, как он
    # Принимает ли точка запись через интернет. Присылает цех
    'booking_enabled': '1',
    # Посты и живая очередь на сезон. Выключено — по QR встать нельзя,
    # «Я на месте» в кабинете не показывается. Присылает цех
    'live_queue_enabled': '1',
    # Запись шиномонтажа «по сезону» (решение владельца 02.12.2026): вне
    # сезона кабинет её не предлагает. Даты — те же, что у сезона в цеху
    'booking_season': '0',
    # Классы машин точки (03.12.2026): [{"key", "title"}]. Присылает цех;
    # пусто — старая программа, классы из коробки
    'wash_classes': '',
    'tire_classes': '',
    # Закрыли пост (заболел, ремонт) — клиентам меньше окон (03.12.2026)
    'posts_limits': '',
    # Записаться на шиномонтаж — не раньше чем за столько часов (02.12.2026)
    'booking_lead_hours': '2',
    'live_queue_autumn_from': '01.10',
    'live_queue_spring_from': '01.04',
    'live_queue_season_days': '45',
    # Работает ли точка ещё и мойкой. Присылает цех; по умолчанию нет —
    # у шиномонтажа без мойки лишний переключатель в календаре только
    # путает (docs/calendar.md)
    'direction_wash': '0',
    # Шиномонтаж на точке. Присылает цех; по умолчанию включён — так было
    # всегда, до мойки другого направления не было
    'direction_tire': '1',

    # Запись на мойку (docs/booking_wash.md). Свои посты, часы, шаг и
    # длительность: мойка — не шиномонтаж, и машина на ней занимает
    # свой пост, а не пост шиномонтажа. По умолчанию запись выключена —
    # пока цех не включил её у себя, кабинет её не предлагает
    'wash_booking_enabled': '0',
    'wash_booking_posts': '2',
    'wash_booking_opens_at': '09:00',
    'wash_booking_closes_at': '21:00',
    'wash_booking_slot_step': '30',
    'wash_booking_minutes': '30',

    # Склад (docs/stock.md). По умолчанию выключен: расходник у услуги —
    # сумма в рублях, остатков нет. Присылает цех вместе со снимком
    # склада. stock_snapshot_at — когда снимок доехал сюда (ISO)
    'stock_enabled': '0',
    'stock_snapshot_at': '',

    # Наряд по фото машины (docs/order_photo.md): снимок с телефона,
    # номер распознаётся, снимок — обложка наряда. Включается отдельно
    # для шиномонтажа и мойки; присылает цех. По умолчанию выключено
    'arrival_photo_tire': '0',
    'arrival_photo_wash': '0',

    'storage_warn_days': '7',

    # Фото колёс при сдаче на хранение в кабинете мастера и показывать ли
    # их клиенту — два выключателя цеха (решение владельца 29.11.2026).
    # По умолчанию оба выключены
    'storage_photo_enabled': '0',
    'storage_photo_client': '0',

    # За сколько дней записываться с выдачей комплекта со склада.
    # Комплект надо найти и привезти — в тот же день это не делается
    'storage_lead_days': '2',
    'season_autumn_at': '01.10',
    'season_spring_at': '10.04',
    'season_reminders_enabled': '1',

    # Калькулятор покраски: размеры, цены и дополнения одной строкой.
    # Присылает цех; пока не прислал, калькулятор в кабинете не
    # показывается — выдумывать цены на покраску нельзя
    'paint_config': '',

    'shop_name': 'Шиномонтаж',
    'shop_phone': '',
    'shop_address': '',
}


def _shop_id(shop):
    """Точка может прийти объектом или номером — принимаем оба."""
    if shop is None:
        return None
    return getattr(shop, 'id', shop)


def get(db, key, default=None, shop=None):
    """
    Настройка точки.

    Настройки присылает цех, и у каждой точки они свои: разные часы
    работы, разное время на колесо, разное название в чеке. Без точки
    берём значение по умолчанию — выдумывать, чьи настройки подойдут,
    нельзя.
    """
    row = db.query(ShopSetting).filter(
        ShopSetting.key == key,
        ShopSetting.shop_id == _shop_id(shop)).first()

    if row is not None and row.value is not None:
        return row.value
    if default is not None:
        return default
    return DEFAULTS.get(key)


def get_int(db, key, default=None, shop=None):
    try:
        return int(float(get(db, key, default, shop)))
    except (TypeError, ValueError):
        return int(float(DEFAULTS.get(key, 0)))


def set_value(db, key, value, commit=True, shop=None, when=None):
    """
    Записать настройку точки.

    when — когда её поменяли. Часть настроек правят с двух сторон: часы
    записи и посты меняют и в цеху, и владелец из дашборда. Разошлись —
    прав тот, кто поставил позже, а для этого время правки должно быть
    именно временем правки, а не временем, когда данные доехали.

    Запись того же значения метку не двигает: обмен присылает все
    настройки целиком каждый раз, и без этой проверки цех «выигрывал»
    бы у дашборда просто тем, что вышел на связь.
    """
    shop_id = _shop_id(shop)
    row = db.query(ShopSetting).filter(
        ShopSetting.key == key,
        ShopSetting.shop_id == shop_id).first()

    if row is None:
        row = ShopSetting(key=key, shop_id=shop_id)
        db.add(row)

    fresh = None if value is None else str(value)
    if row.value != fresh or row.updated_at is None:
        row.value = fresh
        row.updated_at = when or shop_now()

    if commit:
        db.commit()
    return row


# Что считается выключением. Всё остальное — включено, в том числе
# пустое и непонятное: выключенная запись закрывает точку для клиентов,
# и приходить к этому по умолчанию, из-за сбоя или старой версии
# программы, нельзя. Выключают осознанно — галочкой в цеху или
# кнопкой в дашборде
OFF = ('0', 'false', 'no', 'нет', 'выкл')


def is_on(value):
    """Включено ли. Непонятное считаем включённым, а не наоборот."""
    return str(value).strip().lower() not in OFF


def live_queue_on(db, shop):
    """Ведёт ли точка посты и живую очередь (сезон)."""
    return is_on(get(db, 'live_queue_enabled', shop=shop))


def class_titles(db, shop, direction):
    """Классы машин точки по порядку: {ключ: название}; цех не присылал — {}."""
    import json
    try:
        rows = json.loads(get(db, 'wash_classes' if direction == 'wash' else 'tire_classes', shop=shop) or '[]')
    except ValueError:
        return {}
    if not isinstance(rows, list):
        return {}
    return {str(r['key'])[:16]: str(r.get('title') or r['key'])[:30]
            for r in rows if isinstance(r, dict) and r.get('key')}


def posts_limit(db, shop, direction, day):
    """Сколько постов под запись осталось в этот день; None — закрытых нет."""
    import json
    from app.utils import now
    try:
        days = json.loads(get(db, 'posts_limits', shop=shop) or '{}').get(direction) or {}
        value = days.get(day.isoformat(), days.get('*') if day > now().date() else None)
        return None if value is None else max(0, int(value))
    except (ValueError, TypeError, AttributeError):
        return None


def wash_on(db, shop):
    """
    Работает ли точка мойкой.

    Здесь наоборот: пустое — выключено. is_on считает непонятное
    включённым, чтобы сбой не закрыл запись, а мойка, включённая по
    ошибке, лишь показала бы владельцу пустой чужой календарь.
    """
    return is_on(get(db, 'direction_wash', shop=shop) or '0')


def tire_on(db, shop):
    """Работает ли точка шиномонтажом (пустое — да: так было всегда)."""
    return is_on(get(db, 'direction_tire', shop=shop) or '1')


def shop_on(db, shop):
    """Работает ли у точки магазин (08.11.2026). Пустое — выключено."""
    return is_on(get(db, 'direction_shop', shop=shop) or '0')


def booking_in_season(db, shop, today=None):
    """
    Запись шиномонтажа «всегда» — всегда да; «по сезону» — только с
    «осенью с» и «весной с» столько-то дней (как в программе цеха).
    """
    from datetime import date, timedelta
    if not is_on(get(db, 'booking_season', shop=shop) or '0'):
        return True
    today = today or shop_now().date()
    try:
        days = max(1, int(get(db, 'live_queue_season_days', shop=shop) or 45))
    except ValueError:
        days = 45
    for key, default in (('live_queue_autumn_from', '01.10'), ('live_queue_spring_from', '01.04')):
        raw = str(get(db, key, shop=shop) or default)
        for year in (today.year - 1, today.year):
            try:
                day, month = (int(x) for x in raw.split('.')[:2])
                start = date(year, month, day)
            except (ValueError, TypeError):
                day, month = (int(x) for x in default.split('.'))
                start = date(year, month, day)
            if start <= today <= start + timedelta(days=days - 1):
                return True
    return False


def tire_booking_on(db, shop, today=None):
    """Принимает ли точка запись на шиномонтаж прямо сейчас: включена и в сезон."""
    return bool(shop is not None and shop.booking_enabled and booking_in_season(db, shop, today))


def wash_booking_on(db, shop):
    """
    Принимает ли точка запись на мойку через кабинет.

    Нужны оба выключателя: мойка на объекте работает и запись на неё
    включена. Пустое здесь тоже выключено — по той же причине, что у
    wash_on: включённая по ошибке запись привела бы человека на мойку,
    которой нет.
    """
    return (wash_on(db, shop)
            and is_on(get(db, 'wash_booking_enabled', shop=shop) or '0'))


def arrival_photo_directions(db, shop):
    """
    Для каких направлений включён наряд по фото машины: ['tire', 'wash'].

    Пустое — выключено, как у мойки. Мойка — только если точка вообще
    работает мойкой: иначе телефон предложил бы направление, которого нет.
    """
    found = []
    if is_on(get(db, 'arrival_photo_tire', shop=shop) or '0'):
        found.append('tire')
    if wash_on(db, shop) and is_on(get(db, 'arrival_photo_wash', shop=shop) or '0'):
        found.append('wash')
    return found


def storage_photo_on(db, shop):
    """Фото колёс при сдаче на хранение — вкладка «Хранение» у мастеров."""
    return tire_on(db, shop) and is_on(get(db, 'storage_photo_enabled', shop=shop) or '0')


def storage_photo_client(db, shop):
    """Показывать эти фото клиенту в кабинете."""
    return storage_photo_on(db, shop) and is_on(get(db, 'storage_photo_client', shop=shop) or '0')


def stock_on(db, shop):
    """
    Ведёт ли точка склад.

    Пустое — выключено, как у мойки: включённый по ошибке склад показал
    бы владельцу пустой раздел и ничего бы не сломал, но и пользы бы
    не принёс.
    """
    return is_on(get(db, 'stock_enabled', shop=shop) or '0')


def updated_at(db, key, shop=None):
    """Когда настройку поменяли здесь. None — такой настройки нет."""
    row = db.query(ShopSetting).filter(
        ShopSetting.key == key,
        ShopSetting.shop_id == _shop_id(shop)).first()
    return row.updated_at if row is not None else None


def all_values(db, shop=None):
    """Все настройки точки с подставленными значениями по умолчанию."""
    values = dict(DEFAULTS)
    rows = db.query(ShopSetting).filter(
        ShopSetting.shop_id == _shop_id(shop)).all()

    for row in rows:
        if row.value is not None:
            values[row.key] = row.value
    return values

def title(db, shop):
    """
    Как называть точку человеку.

    Берём название, присланное цехом. Нет его — собственное имя точки,
    под которым её завели.

    Отдельной функцией, потому что обычное get() здесь не годится: не
    найдя настройки, оно возвращает значение по умолчанию — «Шиномонтаж».
    Оно непустое, и запасное имя до дела не доходит. На одной точке это
    незаметно, а на двух обе называются одинаково, и человеку нечего
    выбирать.
    """
    if shop is None:
        return DEFAULTS.get('shop_name')

    return get(db, 'shop_name', '', shop=shop) or shop.name


def address(db, shop):
    """Адрес точки: присланный цехом или записанный при заведении."""
    if shop is None:
        return None

    return get(db, 'shop_address', '', shop=shop) or shop.address
