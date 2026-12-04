"""
Скидка клиента (решение владельца 04.12.2026): начальная — за имя и телефон,
накопительная — +1% за каждые N ₽, которые клиент оплатил, и не больше предела.
Всё задаёт точка: «Настройки» → «Клиенты и календарь» → «Скидка клиента».

Процент запоминается в наряде (WorkOrder.client_discount) в момент, когда в нём
появился клиент: поменяли правила — открытый наряд не переписывается.
"""
from sqlalchemy import and_, or_

from models import Car, WorkOrder

ON_KEY = 'client_discount_on'
# Что вписывает точка: ключ настройки, сколько без неё, от, до
FIELDS = {
    'start': ('client_discount_start', 5, 0, 100),
    'step': ('client_discount_step', 10000, 1, 10000000),
    'max': ('client_discount_max', 10, 1, 100),
}


def rules(db):
    from services.settings_service import SettingsService
    settings = SettingsService(db)
    result = {name: min(high, max(low, settings.get_int(key, default)))
              for name, (key, default, low, high) in FIELDS.items()}
    result['on'] = settings.get(ON_KEY, '0') == '1'
    return result


def set_on(db, on):
    from services.settings_service import SettingsService
    now = rules(db)
    if on and now['max'] < now['start']:
        SettingsService(db).set(FIELDS['max'][0], str(now['start']))
    SettingsService(db).set(ON_KEY, '1' if on else '0')


def save(db, name, value):
    from services.settings_service import SettingsService
    if name not in FIELDS:
        raise ValueError('Такой настройки нет')
    key, _default, low, high = FIELDS[name]
    text = ''.join(str(value if value is not None else '').split()).rstrip('%₽')
    if not text.isdecimal() or not low <= int(text) <= high:
        raise ValueError('Сумма — целым числом, больше нуля' if name == 'step'
                         else f'Скидка — целым числом от {low} до {high}')
    number, now = int(text), rules(db)
    if now['on'] and name == 'max' and number < now['start']:
        raise ValueError(f"Наибольшая скидка не меньше начальной — сейчас {now['start']}%")
    if now['on'] and name == 'start' and number > now['max']:
        raise ValueError(f"Начальная скидка не больше наибольшей — сейчас {now['max']}%")
    SettingsService(db).set(key, str(number))
    return number


def paid(db, client):
    """
    Сколько клиент оплатил сам: его наряды без возвращённого. Наряды
    заказчика-юрлица не считаем — за них платила организация.
    """
    cars = [row.id for row in db.query(Car.id).filter(Car.client_id == client.id)]
    mine = WorkOrder.client_id == client.id
    if cars:
        mine = or_(mine, and_(WorkOrder.client_id.is_(None), WorkOrder.car_id.in_(cars)))
    rows = db.query(WorkOrder.total_amount, WorkOrder.refunded_amount).filter(
        mine, WorkOrder.status == 'paid', WorkOrder.is_deleted.isnot(True),
        WorkOrder.counterparty_uid.is_(None))
    return round(sum(max(0.0, float(total or 0) - float(back or 0)) for total, back in rows), 2)


def state(db, client):
    """{'percent', 'on', 'paid', 'next', 'left'}: next — следующий процент, left — сколько до него ₽."""
    rule = rules(db)
    start = rule['start'] if client is not None and client.name and client.phone else 0
    result = {'percent': start, 'on': rule['on'], 'paid': 0.0, 'next': None, 'left': 0.0}
    if client is None or not rule['on']:
        return result
    total = paid(db, client)
    steps = int(total // rule['step'])
    percent = max(start, min(rule['max'], start + steps))
    result.update(percent=percent, paid=total)
    if percent < rule['max']:
        result.update(next=percent + 1, left=round((steps + 1) * rule['step'] - total, 2))
    return result


def rub(value):
    return f'{float(value or 0):,.0f} ₽'.replace(',', ' ')


def text(info):
    """«скидка 7%, до 8% — ещё 1 600 ₽»; сказать нечего — пусто."""
    if info['next']:
        return f"скидка {info['percent']}%, до {info['next']}% — ещё {rub(info['left'])}"
    return f"скидка {info['percent']}%" if info['percent'] else ''


def of_order(order):
    """Скидка клиента в наряде. У нарядов до 04.12.2026 — прежние 5%."""
    if not order.auto_discount:
        return 0
    return 5 if order.client_discount is None else int(order.client_discount)


def put(db, order, client):
    """Клиент появился в наряде — запомнить его скидку."""
    order.client_discount = state(db, client)['percent']
    order.auto_discount = order.client_discount > 0
