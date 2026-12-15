"""
Данные и действия экрана «Наряды» в новом виде.

Каждая функция получает свою сессию базы (сервер многопоточный) и
возвращает словарь для JSON. Ошибки, которые надо показать человеку, —
ApiError с понятным текстом; проверки — те же, что в старом экране:
открытая смена, мастера, цена партнёра и т. д. (их делают сами services).
"""
import os
import re
from datetime import timedelta
from functools import lru_cache

from config import SessionLocal
from models import WorkOrder, WorkOrderItem, Service, Employee
from services import directions
from utils import get_moscow_time, as_naive


class ApiError(Exception):
    """Ошибка для человека: текст показывается как есть."""


def _db():
    return SessionLocal()


def _money(value):
    return round(float(value or 0), 2)


def _when(moment, day):
    from services.wash_timing import WashTiming
    return WashTiming.when_text(moment, day) if moment is not None else None


def _name(db, employee_id):
    row = db.query(Employee).filter(Employee.id == employee_id).first()
    return (row.name or f'№{row.id}') if row is not None else f'№{employee_id}'


def _short(db, employee_id):
    return _name(db, employee_id).split()[0]


def _shift_open(db):
    from services.shift_service import ShiftService
    return ShiftService(db).get_current_shift() is not None


def _need_shift(db):
    if not _shift_open(db):
        raise ApiError('Смена закрыта: откройте смену в «Сотрудниках»')


def _order(db, order_id):
    order = db.query(WorkOrder).filter(WorkOrder.id == int(order_id),
                                       WorkOrder.is_deleted.isnot(True)).first()
    if order is None:
        raise ApiError('Наряд не найден')
    return order


def _open_order(db, order_id):
    order = _order(db, order_id)
    if order.status == 'paid':
        raise ApiError('Наряд уже оплачен')
    _need_shift(db)
    return order


# ----------------------------------------------------------------------
# Доска постов
# ----------------------------------------------------------------------

def board():
    """
    Посты колонками: на каждом — машина, которую делают, и те, что ждут
    за ней. Отдельная колонка — открытые наряды без поста.
    """
    from services.wash_timing import lanes
    db = _db()
    try:
        now = as_naive(get_moscow_time())
        today = now.date()
        columns = []
        placed = set()
        for timing in lanes(db):
            blocks = timing.blocks(today)
            for post in range(1, timing.total() + 1):
                cards = []
                for order in timing.queue(post, now):
                    placed.add((order.id, timing.DIRECTION))
                    cards.append(_card(db, timing, order, now))
                free = timing.free_at(post, now)
                if post in blocks and not cards:
                    status, tone = f'закрыт · {blocks[post]}', 'muted'
                elif not cards:
                    status, tone = 'свободен', 'free'
                elif cards[0]['state'] == 'late':
                    status, tone = f"+{cards[0]['late']} мин", 'late'
                elif cards[0]['state'] == 'preparing':
                    status, tone = 'готовится', 'wait'
                else:
                    # До скольки занят машиной, что на посту; ждущие — числом
                    first = timing.due(timing.queue(post, now)[0]) or free
                    status, tone = 'до ' + _when(first, today), 'work'
                waiting = sum(1 for c in cards if c['state'] == 'preparing') if cards and \
                    cards[0]['state'] != 'preparing' else max(0, len(cards) - 1)
                if waiting:
                    status += f' · +{waiting} ждёт'
                columns.append({'lane': timing.DIRECTION, 'title': f'{timing.TITLE} {post}',
                                'post': post, 'status': status, 'tone': tone,
                                'blocked': blocks.get(post), 'cards': cards})
        # Наряды без поста: режим «Без постов» или пост ещё не выбран
        loose = []
        since = now - timedelta(hours=18)
        for order in db.query(WorkOrder).filter(
                WorkOrder.status != 'paid', WorkOrder.is_deleted.isnot(True),
                WorkOrder.created_at >= since).order_by(WorkOrder.id).all():
            dirs = directions.parse(order.directions)
            if any((order.id, d) in placed for d in dirs):
                continue
            loose.append({'order_id': order.id, 'plate': order.car.license_plate if order.car else '—',
                          'meta': ', '.join(directions.TITLES.get(d, d) for d in dirs) or 'наряд',
                          'state': 'loose', 'progress': None, 'late': 0})
        if loose:
            columns.append({'lane': 'none', 'title': 'Без поста', 'post': None, 'status': f'{len(loose)}',
                            'tone': 'muted', 'blocked': None, 'cards': loose})
        lanes_present = sorted({c['lane'] for c in columns if c['lane'] != 'none'})
        enabled = [d for d in directions.enabled(db) if d in (directions.TIRE, directions.WASH)]
        return {'now': now.strftime('%H:%M'), 'shift_open': _shift_open(db),
                'lanes': lanes_present, 'enabled': enabled, 'columns': columns}
    finally:
        db.close()


def _card(db, timing, order, now):
    from services.salary_service import ids_of
    state = timing.state(order, now)
    today = now.date()
    workers = ', '.join(_short(db, i) for i in ids_of(getattr(order, timing.WORKERS)))
    minutes = timing.order_minutes(order)
    progress = None
    late = 0
    if state in ('work', 'late'):
        due = timing.due(order)
        late = timing.late_minutes(order, now)
        begin = as_naive(timing._start(order))
        total = max(1.0, (due - begin).total_seconds())
        progress = min(1.0, max(0.0, (now - begin).total_seconds() / total))
        meta = (f'{workers} · ' if workers else '') + (
            f'опаздывает {late} мин' if late else f'до {_when(due, today)}')
    else:
        _begin, end = timing.forecast(order, now=now)
        meta = 'ждёт · готова ≈ ' + _when(end, today) if end else 'ждёт'
    names = [i.service.name for i in timing.lines(order) if i.service is not None][:3]
    return {'order_id': order.id, 'plate': order.car.license_plate if order.car else '—',
            'meta': meta, 'services': ', '.join(names), 'state': state,
            'progress': progress, 'late': late, 'minutes': minutes}


# ----------------------------------------------------------------------
# Наряд
# ----------------------------------------------------------------------

def order(order_id):
    db = _db()
    try:
        return _order_json(db, _order(db, order_id))
    finally:
        db.close()


PARTNER = 'partner'   # блок «Работы у партнёров» (как ui/order_screen/blocks.py)


def _block_of(item):
    """В каком блоке строка — как block_of в ui/order_screen/blocks.py."""
    if getattr(item, 'partner_task_uid', None):
        return PARTNER
    return getattr(item, 'direction', None) or 'tire'


def _who(db, order, item, washers, block):
    """Колонка «Кто делал» / «Продал» — как refresh_items в ui/order_screen/items.py."""
    from services.salary_service import ids_of
    if block == PARTNER:
        return ''
    direction = getattr(item, 'direction', None) or 'tire'
    own = ids_of(getattr(item, 'employee_ids', None))
    if direction == directions.SHOP:
        return _title(db, item.employee_id) if item.employee_id else 'выбрать ▾'
    if own:
        return ', '.join(_name(db, i) for i in own)
    if direction == directions.TIRE:
        return 'как в наряде'
    if direction == directions.WASH and washers:
        return ', '.join(_name(db, i) for i in washers)
    if directions.assigned(db, direction):
        return _title(db, item.employee_id) if item.employee_id else 'выбрать ▾'
    return ''


def _title(db, employee_id):
    row = db.query(Employee).filter(Employee.id == employee_id).first()
    return row.title if row is not None else f'№{employee_id}'


def _who_edit(db, direction, block):
    """Как choose_item_employee: продавец — один, мойка и шиномонтаж с выбором мастеров — несколько."""
    if block == PARTNER:
        return None
    if direction == directions.SHOP:
        return 'one' if directions.shop_pay_on(db) else None
    if direction == directions.WASH or directions.tire_assign(db):
        return 'many'
    return None


def _time_lines(db, order, service, paid):
    """Время и «не сохранено» — как refresh_time_display в ui/order_screen/timing.py."""
    from services.wash_timing import WashTiming, minutes_text
    have = directions.parse(order.directions)
    if directions.TIRE not in have and directions.WASH in have:
        minutes = WashTiming(db).order_minutes(order)
        waiting = order.wash_started_at is None and not paid
        return (f'Мойка: {minutes_text(minutes)}' if minutes else '',
                '«Сохранить» — пойдёт отсчёт мойки' if waiting and not (order.planned_minutes or 0) else '',
                None)
    saved = order.planned_minutes or 0
    try:
        current = service.calculate_planned_minutes(order.id)
    except Exception:
        db.rollback()
        current = saved
    text = f'Время: {saved} мин' if saved else 'Время: не сохранено'
    if paid or current == saved:
        return text, '', None
    from services.settings_service import SettingsService
    try:
        autosave = SettingsService(db).get_int('order_autosave_minutes')
    except Exception:
        autosave = 3
    return text, f'не сохранено — станет {current} мин', (autosave if autosave and autosave > 0 else None)


def _car_tasks(db, order):
    """Задачи календаря по этой машине — как refresh_tasks в ui/order_screen/widget.py."""
    from services.calendar_service import CalendarService
    from webui.calendar_api import _colors
    plate = order.car.license_plate if order.car else ''
    try:
        tasks = CalendarService(db).for_plate(plate)
    except Exception:
        db.rollback()
        return []
    rows = []
    for task in tasks:
        partner = bool(getattr(task, 'partner_kind', None))
        # Работа партнёра этого наряда — в его блоке «Работы у партнёров»
        if partner and task.order_id == order.id:
            continue
        when = f'{task.due_date:%d.%m}' + (f' {task.due_time}' if task.due_time else '')
        text = f'Задача · {when} · {task.title}'
        if task.note:
            text += f' — {task.note.splitlines()[0][:80]}'
        rows.append({'id': task.id, 'text': text, 'partner': partner, 'color': _colors(task.category)[0]})
    return rows


def _stored(db, order):
    """Комплекты машины на хранении — пункты «Выдать» и «Заказать со склада»."""
    from models import TireStorage
    from services.calendar_service import storage_title
    if directions.TIRE not in directions.parse(order.directions) or order.car is None:
        return []
    try:
        rows = db.query(TireStorage).filter(TireStorage.car_number == order.car.license_plate,
                                            TireStorage.status == 'stored').order_by(TireStorage.id).all()
    except Exception:
        db.rollback()
        return []
    return [{'id': s.id, 'title': f'№{s.id} · {storage_title(s)}'} for s in rows]


def _paid_masters(db, order):
    """Мастера оплаченного наряда — из начислений (как update_employees_display)."""
    from models import SalaryTransaction
    ids = []
    for t in db.query(SalaryTransaction).filter(SalaryTransaction.work_order_id == order.id).all():
        if t.employee_id not in ids:
            ids.append(t.employee_id)
    return ('Начислено: ' + ', '.join(_name(db, i) for i in ids)) if ids else ''


@lru_cache(maxsize=256)
def _thumb_of(path, stamp, width, height):
    from webui.calendar_api import _thumb
    return _thumb(path, width, height)


def _cover_thumb(db, order, width, height):
    from services.arrival_service import cover_file
    path = cover_file(order, db)
    if not path:
        return None
    try:
        # Наряд перерисовывается после каждой правки — снимок сжимаем один раз
        return _thumb_of(path, os.path.getmtime(path), width, height)
    except OSError:
        return None


def _post_warning(db, order, paid):
    """
    Пост держит запись (02.12.2026): наряд не успевает до записи на своём
    посту или ему не нашлось поста — сказать приёмщику прямо в наряде.
    """
    if paid or 'tire' not in (order.directions or 'tire').split(','):
        return None
    try:
        from services.live_queue_service import LiveQueueService
        queue = LiveQueueService(db)
        if not queue.enabled():
            return None
        if not order.post_number:
            return ('Поста нет: свободные посты заняты или ждут запись. '
                    'Выберите пост («Пост ▾»), когда освободится тот, где машина успеет до записи.')
        return queue.booking_conflict(order)
    except Exception:
        db.rollback()
        return None


def _order_json(db, order):
    from services import tariff as _tariff
    staff_on = _tariff.allowed(db, 'staff')
    from services.order_service import OrderService
    from services.salary_service import ids_of, SalaryService
    from services.shop_service import ShopService
    from services.wash_timing import timing_for, minutes_text
    from services.wheel_service import WheelSettings, item_title
    from services.live_queue_service import LiveQueueService
    from utils import short_stamp, format_phone
    service = OrderService(db)
    now = as_naive(get_moscow_time())
    today = now.date()
    paid = order.status == 'paid'
    sale = ShopService.is_sale(order)
    dirs = [] if sale else [d for d in directions.parse(order.directions)
                            if d in (directions.TIRE, directions.WASH)]
    items = service.get_order_items(order.id)
    salary = SalaryService(db)
    many_admins = not paid and len(salary.admins_on_shift()) >= 2
    admins = salary.order_admins(order) if many_admins else {}

    def admin_text(direction):
        admin = admins.get(direction)
        return 'Админ: ' + ((admin.name or f'№{admin.id}') if admin is not None else 'выбрать') + ' ▾'

    tire_assign = directions.tire_assign(db)
    queue_on = LiveQueueService(db).enabled()
    from services import vehicle_classes
    washers = service.wash_masters(order)
    blocks = []
    for direction in dirs:
        timing = timing_for(db, direction)
        timed = timing.total() > 0
        wash = direction == directions.WASH
        workers = [{'id': i, 'name': _short(db, i)} for i in ids_of(getattr(order, timing.WORKERS))]
        block = {'direction': direction, 'title': directions.title(db, direction),
                 'note': (vehicle_classes.title(db, order.wash_class, directions.WASH) if wash
                          else ' · '.join(x for x in (
                              vehicle_classes.title(db, order.vehicle_type or 'car'),
                              order.wheel_diameter) if x)),
                 'timed': timed, 'post': timing._post(order) if timed else None,
                 # Пост шиномонтажа — когда он по постам или машина уже на посту
                 'post_chip': not paid and timed and (wash or bool(order.post_number) or queue_on),
                 'workers': workers,
                 'workers_title': 'Мойщики' if wash else 'Мастера',
                 # Мастера нажимаются, только когда их выбирают на наряд
                 # Назначать сотрудников — с «Стандарта» (01.12.2026)
                 'workers_edit': not paid and (wash or tire_assign) and staff_on,
                 'admin': admin_text(direction) if many_admins else None,
                 'add_list': not paid,
                 'columns': {'min': wash or timed,
                             'who': 'Кто делал' if (wash or tire_assign) else None},
                 'timing': None}
        if timed:
            state = timing.state(order, now)
            minutes = timing.order_minutes(order)
            info = {'state': state, 'minutes': minutes, 'minutes_text': minutes_text(minutes),
                    'missing': timing.missing(order) if state == 'preparing' else []}
            if state == 'preparing':
                ahead = timing.ahead(order)
                begin, end = timing.forecast(order)
                info.update(begin=_when(begin, today), end=_when(end, today),
                            ahead=(ahead[0].car.license_plate if ahead and ahead[0].car else None))
            elif state in ('work', 'late'):
                due = timing.due(order)
                begin = as_naive(timing._start(order))
                # Работу начали, а пост не выбран (режим постов включили
                # позже) — окончание просто от начала, наряд должен открыться
                if due is None:
                    due = begin + timedelta(minutes=minutes or 0)
                left = (due - now).total_seconds() / 60
                info.update(begin=begin.strftime('%H:%M'), end=_when(due, today),
                            left=minutes_text(max(0, left)), late=timing.late_minutes(order, now),
                            progress=min(1.0, max(0.0, (now - begin).total_seconds()
                                                  / max(1.0, (due - begin).total_seconds()))))
            else:
                done = as_naive(timing._done(order)) if timing._done(order) else None
                spent = ''
                if done and timing._start(order):
                    used = (done - as_naive(timing._start(order))).total_seconds() / 60
                    spent = f'ушло {minutes_text(used)} из {minutes_text(minutes)}'
                info.update(done=done.strftime('%H:%M') if done else None, spent=spent)
            other = directions.WASH if direction == directions.TIRE else directions.TIRE
            info['move_to'] = (other if order.status != 'paid' and state in ('preparing', 'work', 'late')
                               and other in directions.enabled(db)
                               and timing_for(db, other).total() > 0
                               and (other not in dirs or timing_for(db, other)._done(order) is None) else None)
            block['timing'] = info
        blocks.append(block)
    # Товары магазина и работы партнёров — своими блоками, когда они есть
    kinds = {_block_of(i) for i in items}
    if sale or directions.SHOP in kinds:
        pay_on = directions.shop_pay_on(db)
        blocks.append({'direction': directions.SHOP, 'title': 'Магазин',
                       'note': 'товары · кто продал — «Продал»' if pay_on else 'товары',
                       'timed': False, 'post': None, 'post_chip': False, 'workers': [], 'workers_edit': False,
                       'admin': admin_text(directions.SHOP) if many_admins and directions.admin_shop_on(db) else None,
                       'add_list': False, 'columns': {'min': False, 'who': 'Продал' if pay_on else None},
                       'timing': None})
    if PARTNER in kinds:
        blocks.append({'direction': PARTNER, 'title': 'Работы у партнёров',
                       'note': 'только наша цена · щелчок — карточка работы',
                       'timed': False, 'post': None, 'post_chip': False, 'workers': [], 'workers_edit': False,
                       'admin': None, 'add_list': False, 'columns': {'min': False, 'who': 'Статус'},
                       'timing': None})
    wheels = WheelSettings(db)
    rows = []
    from services.partner_service import PartnerService, STATUS_TITLES
    from services import discount_limits
    low_discount, high_discount = discount_limits.limits(db)
    partners = PartnerService(db)
    for item in items:
        direction = getattr(item, 'direction', None) or 'tire'
        block = _block_of(item)
        line_timing = timing_for(db, direction)
        name = item.service.name if item.service else f'Позиция №{item.id}'
        job = partners.job(item.partner_task_uid) if block == PARTNER else None
        rows.append({'id': item.id, 'name': item_title(item) if item.service else name, 'service_name': name,
                     'direction': direction, 'block': block,
                     'quantity': item.quantity, 'price': _money(item.price),
                     'discount': item.discount_percent or 0, 'discount_manual': bool(item.discount_manual),
                     'min_discount': min(low_discount, service.max_discount_for(item)),
                     'max_discount': min(high_discount, service.max_discount_for(item)),
                     'total': _money(service.item_total(item)),
                     'minutes': (line_timing.line_minutes(item, order.wash_class)
                                 if line_timing.is_line(item) and line_timing.total() > 0 else None),
                     'editable_price': bool(item.service and item.service.editable_price),
                     'custom': bool(item.service and getattr(item.service, 'is_custom', False)),
                     'goods': bool(getattr(item, 'is_goods', False)),
                     'partner': block == PARTNER,
                     'job_id': job.id if job is not None else None,
                     'who': (STATUS_TITLES.get(job.partner_status, '') if job is not None else '')
                     if block == PARTNER else _who(db, order, item, washers, block),
                     'who_edit': _who_edit(db, direction, block),
                     'who_ids': list(ids_of(getattr(item, 'employee_ids', None))) or (
                         [item.employee_id] if item.employee_id else []),
                     'wheels': getattr(item, 'wheels', None) or '',
                     'wheels_ask': bool(item.service and (item.wheels or wheels.asks(item.service.name)))})
    total = service.calculate_total(order.id)
    full = sum(service.item_total_without_discount(i) for i in items)
    client = order.client
    group = None
    if client is not None:
        from services.client_group_service import ClientGroupService
        try:
            found = ClientGroupService(db).group_of(client.id)
            group = found.code if found is not None else None
        except Exception:
            db.rollback()
    consumables = service.calculate_consumables(order.id)
    time_text, unsaved, autosave = _time_lines(db, order, service, paid)
    stamp = f'создан {short_stamp(order.created_at)}'
    if order.paid_at:
        stamp += f' · пробит {short_stamp(order.paid_at)}'
    told = getattr(order, 'client_told_at', None)
    return {'customer': _customer(db, order, paid), 'id': order.id, 'plate': order.car.license_plate if order.car else '—',
            'car_title': order.car.title if order.car else '',
            'car_brand': (order.car.brand or '') if order.car else '', 'car_model': (order.car.model or '') if order.car else '',
            'created': as_naive(order.created_at).strftime('%H:%M') if order.created_at else '',
            'stamp': stamp, 'status': order.status, 'paid': paid, 'sale': sale,
            'refunded': _money(order.refunded_amount or 0),
            'truck': vehicle_classes.is_truck(db, order.vehicle_type),
            # Общие классы: класс уже выбран — «+ Мойка» его не спрашивает
            'known_class': (vehicle_classes.wash_class(db, order.wash_class or order.vehicle_type)
                            if vehicle_classes.is_common(db) else None),
            'warranty': ((f'гарантия · по наряду №{order.warranty_of_id}' if order.warranty_of_id else 'гарантия')
                         if getattr(order, 'is_warranty', False) else None),
            'cover': _cover_thumb(db, order, 300, 224),
            'client': ({'id': client.id, 'name': client.name or '',
                        'phone': format_phone(client.phone) if client.phone else '',
                        'discount': _client_discount(db, order, client, paid), 'group': group}
                       if client is not None else None),
            'told': as_naive(told).strftime('%H:%M') if told else None,
            'recommendations': order.recommendations or '',
            'tasks': _car_tasks(db, order), 'stored': _stored(db, order),
            'post_warning': _post_warning(db, order, paid),
            'can_delete': order.status == 'draft',
            'directions': dirs, 'can_add': [] if sale else [d for d in directions.enabled(db)
                                                            if d not in dirs and d in (directions.TIRE, directions.WASH)],
            'can_shop': not paid and not sale and directions.shop_on(db),
            'can_partner': not paid and not sale,
            'blocks': blocks, 'items': rows, 'total': _money(total), 'full': _money(full),
            'general_discount': order.general_discount or 0,
            'rim_discount': order.rim_discount or 0,
            'discounts': discount_limits.choices(db), 'rim_discounts': discount_limits.choices(db, (10, 20)),
            # Скидка на диски — про правку дисков, это шиномонтаж: у мойки её нет
            'show_rim': directions.TIRE in dirs,
            'salary_note': (f'Расходники: {consumables:.0f} ₽ · База для ЗП: '
                            f'{service.calculate_salary_base(order.id):.0f} ₽') if consumables > 0 else '',
            'time_text': time_text, 'unsaved': unsaved, 'autosave_minutes': autosave,
            'paid_masters': _paid_masters(db, order) if paid else '',
            'planned_minutes': order.planned_minutes or 0, 'shift_open': _shift_open(db)}


def _client_discount(db, order, client, paid):
    """«скидка 7%, до 8% — ещё 1 600 ₽» рядом с именем клиента."""
    from services import client_discount
    info = {'percent': 0, 'next': None, 'left': 0}
    if not paid:
        info.update(client_discount.state(db, client))
    percent = client_discount.of_order(order)
    if percent != info['percent']:
        # В наряде — своя, запомненная: правила или сумма с тех пор поменялись
        info.update(percent=percent, next=None)
    return client_discount.text(info)


def _customer(db, order, paid):
    """
    Заказчик-юрлицо наряда (решение владельца 29.11.2026): депозит и его
    скидка. can — можно выбрать или завести нового («Заказчик ▾»).
    """
    from services import tariff
    from services.deposit_service import DepositService, money
    service = DepositService(db)
    try:
        current = service.party(order.counterparty_uid) if order.counterparty_uid else None
    except Exception:
        current = None
    can = not paid and tariff.allowed(db, 'customers')
    if current is None:
        return {'can': can, 'uid': None} if can else None
    balance = service.balance(current.uid)
    return {'can': can, 'uid': current.uid, 'name': current.name, 'balance': balance,
            'balance_text': money(balance), 'discount': int(order.party_discount or 0),
            'open_orders': service.open_orders(current.uid)}


def open_orders():
    """Вкладки сверху: открытые (неоплаченные) наряды за последние дни."""
    from services.order_service import OrderService
    from services.shop_service import ShopService
    db = _db()
    try:
        rows = OrderService(db).unpaid_orders()
        # Обложка на вкладке: когда открыто пять нарядов, машину находишь
        # глазами, а не по номеру (как в ui/orders_tab.py)
        return {'orders': [{'id': o.id, 'plate': o.car.license_plate if o.car else '—',
                            'directions': directions.parse(o.directions),
                            'sale': ShopService.is_sale(o),
                            'thumb': _cover_thumb(db, o, 48, 36)} for o in rows]}
    finally:
        db.close()


def _card_state(db, order, dirs, now):
    """Что с машиной одной строкой: (вид, текст). Вид: work, late, wait, pay."""
    from services.wash_timing import minutes_text, timing_for
    rows = []
    for direction in dirs:
        timing = timing_for(db, direction)
        if timing.total() > 0:
            post = timing._post(order)
            rows.append((timing, timing.state(order, now),
                         f'{"Мойка" if direction == directions.WASH else "Пост"} {post}' if post else ''))
    for timing, state, place in rows:
        if state in ('work', 'late'):
            late = timing.late_minutes(order, now)
            due = timing.due(order)
            left = max(0, (due - now).total_seconds() / 60) if due else 0
            text = f'опаздывает {late} мин' if late else f'ещё {minutes_text(left)}'
            return ('late' if late else 'work'), ' · '.join(x for x in (place, text) if x)
    for _timing, state, place in rows:
        if state == 'preparing':
            return 'wait', f'{place} · не начат' if place else 'Ждёт пост'
    return ('pay', 'К оплате') if rows else ('work', 'Открыт')


def order_cards():
    """«Все наряды» (решение владельца 03.12.2026): открытые машины карточками."""
    from services.order_service import OrderService
    from services.shop_service import ShopService
    db = _db()
    try:
        service = OrderService(db)
        now = as_naive(get_moscow_time())
        cards = []
        for order in service.unpaid_orders():
            if ShopService.is_sale(order):
                continue
            dirs = [d for d in directions.parse(order.directions) if d in (directions.TIRE, directions.WASH)]
            kind, text = _card_state(db, order, dirs, now)
            cards.append({'id': order.id, 'plate': order.car.license_plate if order.car else '—',
                          'kind': kind, 'text': text, 'photo': _cover_thumb(db, order, 440, 280),
                          'client': (order.client.name or '') if order.client is not None else '',
                          'total': _money(service.calculate_total(order.id))})
        return {'cards': cards}
    finally:
        db.close()


def service_buttons(direction, order_id=None, query=''):
    """
    Кнопки услуг слева (как в старом экране): название, цена для открытого
    наряда (диаметр, класс машины) и минуты. Наряда нет — цена из прайса,
    если она одна на все диаметры.
    """
    from services.order_service import OrderService
    from services import search_service, service_layout
    from services.tire_storage_service import takes_in
    from services.wash_timing import service_minutes
    db = _db()
    try:
        order = None
        if order_id:
            order = db.query(WorkOrder).filter(WorkOrder.id == int(order_id)).first()
        from services import vehicle_classes
        vehicle = order.vehicle_type if order is not None else vehicle_classes.tire_class(db, 'car')
        rows = db.query(Service).filter(
            Service.is_active.isnot(False), Service.direction == direction,
            Service.is_partner.isnot(True), Service.is_custom.isnot(True),
            Service.vehicle_type.in_([vehicle or 'car', 'all'])).order_by(Service.id).all()
        unique = {}
        for row in rows:
            if row.name not in unique or row.vehicle_type == vehicle:
                unique[row.name] = row
        rows = service_layout.arrange(db, direction, list(unique.values()))
        if query:
            rows = search_service.filter_rows(rows, query, lambda s: dict(texts=[s.name]))
        from services.wheel_service import WheelSettings
        wheels = WheelSettings(db)
        result = []
        for row in rows:
            if order is not None:
                price = OrderService.price_for(row, order.wheel_diameter, order.wash_class)
            else:
                price = row.flat_price
            minutes = (service_minutes(row, order.wash_class if order else None)
                       if direction == directions.WASH else (row.duration_minutes or 0))
            result.append({'id': row.id, 'name': row.name, 'goods': bool(row.is_goods),
                           'group': getattr(row, 'group_name', None) or '',
                           'price': _money(price) if price is not None else None,
                           'minutes': minutes or None, 'wheels': wheels.asks(row.name),
                           'editable': bool(row.editable_price), 'storage': takes_in(db, row.name)})
        # Услуги одной группы — вместе: «Мойка», потом «Детейлинг» (01.12.2026).
        # Расставили сами — как расставили
        if not service_layout.places(db, direction) and any(item['group'] for item in result):
            order_of = {}
            for item in result:
                order_of.setdefault(item['group'], len(order_of))
            result.sort(key=lambda item: order_of[item['group']])
        return {'services': _with_packages(db, direction, order, result, query)}
    finally:
        db.close()


def timeline(day=None, lane=None, appointments=None, db=None, key_of=None):
    """
    График постов с часами (согласован 27–28.11.2026): посты строками, время
    сверху. lane — только шиномонтаж или только мойка; appointments и key_of —
    записи из шлюза записи (раздел «Запись»: свои или с сервера).
    """
    from datetime import date as _date
    from services.wash_timing import WashBoard
    from services.appointment_service import AppointmentService
    own = db is None
    db = db or _db()
    try:
        now = as_naive(get_moscow_time())
        try:
            day = _date.fromisoformat(day) if day else now.date()
        except ValueError:
            raise ApiError('Дата — как 2026-11-28')
        if appointments is None:
            rows = AppointmentService(db).get_for_day(day, include_cancelled=False)
            appointments = [(r, r.post_column or 0) for r in rows]
        data = WashBoard(db, only=lane).day(day, now=now, appointments=appointments)
        start, end = data['start'], data['end']
        span = max(60.0, (end - start).total_seconds() / 60)

        def pos(moment):
            return round(max(0.0, min(1.0, (moment - start).total_seconds() / 60 / span)), 5)

        posts = []
        for post in data['posts']:
            cards = []
            for card in post['cards']:
                left = pos(card['draw_begin'])
                cards.append({
                    'order_id': card.get('order_id'), 'kind': card['kind'], 'state': card['state'],
                    'caption': card['caption'], 'late': card['late'], 'minutes': card['minutes'],
                    'left': left, 'width': max(0.0, pos(card['draw_finish']) - left),
                    'segments': [{'short': s['short'], 'minutes': s['minutes'], 'color': s['color']}
                                 for s in card['segments']],
                    'booking_key': (str((key_of or (lambda a: a.id))(card['appointment']))
                                    if card['kind'] == 'booking' else None)})
            posts.append({'lane': post['lane'], 'title': post['title'], 'status': post['status'],
                          'tone': post['tone'], 'blocked': post['blocked'], 'cards': cards})
        hours = []
        moment = start
        while moment < end:
            hours.append({'label': moment.strftime('%H:%M'), 'left': pos(moment)})
            moment += timedelta(hours=1)
        return {'day': day.isoformat(), 'today': day == now.date(),
                'now': pos(now) if day == now.date() else None, 'now_text': now.strftime('%H:%M'),
                'hours': hours, 'posts': posts, 'lanes': data['lanes'],
                # Ось: с какой минуты суток и сколько минут — щелчок по пустому
                # месту в «Записи» мойки превращается во время записи
                'axis_start': start.hour * 60 + start.minute if start.date() == day else 0,
                'axis_span': span}
    finally:
        if own:
            db.close()


def create_order(plate, direction=None, wash_class=None, diameter=None):
    from services.order_service import OrderService
    db = _db()
    try:
        _need_shift(db)
        plate = (plate or '').strip().upper()
        if not plate:
            raise ApiError('Впишите номер машины')
        direction = direction or directions.enabled(db)[0]
        try:
            order = OrderService(db).create_order(
                plate, diameter or '', 'car', create_client=False, directions=[direction],
                wash_class=wash_class if direction == directions.WASH else None)
        except ValueError as e:
            raise ApiError(str(e))
        # Шиномонтаж по постам — на первый свободный, как в старом экране
        if direction == directions.TIRE and order.post_number is None:
            from services.live_queue_service import LiveQueueService
            queue = LiveQueueService(db)
            if queue.enabled():
                order.post_number = queue.first_free_post()
                db.commit()
        return {'id': order.id}
    finally:
        db.close()


def services(order_id, direction, query=''):
    """Услуги направления с ценой для этого наряда; поиск — умный."""
    from services.order_service import OrderService
    from services import search_service, service_layout
    from services.tire_storage_service import takes_in
    from services.wash_timing import service_minutes
    db = _db()
    try:
        order = _order(db, order_id)
        rows = db.query(Service).filter(
            Service.is_active.isnot(False), Service.direction == direction,
            Service.is_partner.isnot(True), Service.is_custom.isnot(True),
            Service.vehicle_type.in_([order.vehicle_type or 'car', 'all'])).order_by(Service.name).all()
        unique = {}
        for row in rows:
            if row.name not in unique or row.vehicle_type == order.vehicle_type:
                unique[row.name] = row
        rows = service_layout.arrange(db, direction, list(unique.values()))
        if query:
            rows = search_service.filter_rows(rows, query, lambda s: dict(texts=[s.name]))
        from services.wheel_service import WheelSettings
        wheels = WheelSettings(db)
        result = []
        for row in rows:
            minutes = (service_minutes(row, order.wash_class) if direction == directions.WASH
                       else (row.duration_minutes or 0))
            result.append({'id': row.id, 'name': row.name, 'goods': bool(row.is_goods),
                           'group': getattr(row, 'group_name', None) or '',
                           'price': _money(OrderService.price_for(row, order.wheel_diameter, order.wash_class)),
                           'minutes': minutes or None, 'wheels': wheels.asks(row.name),
                           'editable': bool(row.editable_price), 'storage': takes_in(db, row.name)})
        # Окно «+ услуга» рисует группы заголовками — услуги группы вместе
        if any(item['group'] for item in result):
            order_of = {}
            for item in result:
                order_of.setdefault(item['group'], len(order_of))
            result.sort(key=lambda item: order_of[item['group']])
        return {'services': _with_packages(db, direction, order, result, query)}
    finally:
        db.close()


def _with_packages(db, direction, order, result, query=''):
    """
    Комплексы (16.12.2026) — кнопками среди услуг: подходящие диаметру и классу
    наряда. Место — то, куда перетащили в «Порядке кнопок»; не ставили — в конце.
    """
    from services import search_service, service_layout
    from services.package_service import PackageService
    if direction not in (directions.TIRE, directions.WASH):
        return result
    service = PackageService(db)
    packs = service.buttons(direction, order)
    if query:
        packs = search_service.filter_rows(packs, query, lambda p: dict(texts=[p.name]))
    if not packs:
        return result
    items = []
    for p in packs:
        price = service.price(p, order)
        items.append({'package': p.id, 'id': None, 'name': p.name, 'goods': False, 'group': '',
                      'parts': service.parts_text(p), 'price': _money(price) if price is not None else None,
                      'minutes': None, 'wheels': False, 'editable': False, 'storage': False,
                      '_place': p.button_order})
    places = service_layout.places(db, direction)
    if not places:
        for item in items:
            item.pop('_place')
        return result + items
    big = 10 ** 6
    merged = [(places.get(r['name'], big), 0, i, r) for i, r in enumerate(result)]
    for i, it in enumerate(items):
        place = it.pop('_place')
        merged.append((big if place is None else place, 1, i, it))
    merged.sort(key=lambda m: (m[0], m[1], m[2]))
    return [m[3] for m in merged]


def add_package(order_id, package_id):
    """Комплекс в наряд: строки по порядку, с количеством; пропущенное — сообщением."""
    from services.package_service import PackageService
    db = _db()
    try:
        order = _open_order(db, order_id)
        try:
            added, skipped = PackageService(db).apply(order.id, int(package_id))
        except (TypeError, ValueError) as e:
            raise ApiError(str(e) if str(e) else 'Комплекс не найден')
        db.refresh(order)
        result = _order_json(db, order)
        message = ('Добавлено: ' + ', '.join(added)) if added else 'Ничего не добавлено'
        if skipped:
            message += '. Не добавлено: ' + '; '.join(skipped)
        result['package_message'] = message
        result['package_skipped'] = skipped
        return result
    finally:
        db.close()


def _wheels(value):
    """Колёса со схемы: ['ПЛ', 'ЗП'] — только известные обозначения."""
    from services.wheel_service import CAR_WHEELS, TRUCK_WHEELS, SPARE
    known = {code for code, _ in CAR_WHEELS + TRUCK_WHEELS + [SPARE]}
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(v, str) or v not in known for v in value):
        raise ApiError('Непонятные колёса')
    return value[:12]


def add_item(order_id, service_id, wheels=None):
    """Услуга в наряд; у ремонта и правки — с колёсами со схемы (ui/wheel_picker.py)."""
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        from services.tire_storage_service import takes_in
        chosen = db.query(Service).filter(Service.id == int(service_id)).first()
        if chosen is not None and takes_in(db, chosen.name):
            raise ApiError('Шины сначала принимают: «Ещё» → «Принять на хранение». Цена встанет в наряд сама')
        try:
            OrderService(db).add_service_to_order(order.id, int(service_id), wheels=_wheels(wheels))
        except ValueError as e:
            raise ApiError(str(e))
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def update_item(order_id, item_id, quantity=None, minutes=None, price=None, discount=None, wheels=None):
    from services.order_service import OrderService
    from services.wash_timing import timing_for
    db = _db()
    try:
        order = _open_order(db, order_id)
        item = db.query(WorkOrderItem).filter(WorkOrderItem.id == int(item_id),
                                              WorkOrderItem.work_order_id == order.id).first()
        if item is None:
            raise ApiError('Строка не найдена')
        service = OrderService(db)
        if quantity is not None:
            try:
                quantity = int(quantity)
            except (TypeError, ValueError):
                raise ApiError('Количество — целым числом')
            if not 1 <= quantity <= 99:
                raise ApiError('Количество — от 1 до 99')
            if item.storage_id and quantity != 1:
                raise ApiError('Одна строка — один комплект. Ещё один — кнопкой «Хранение шин»')
            service.update_item_full(item.id, quantity, item.price, item.discount_percent or 0)
        if price is not None:
            if not (item.service and item.service.editable_price):
                raise ApiError('У этой услуги цена из прайса')
            try:
                price = float(str(price).replace(',', '.'))
            except ValueError:
                raise ApiError('Цена — числом')
            if price < 0:
                raise ApiError('Цена не меньше нуля')
            service.update_item_price(item.id, price)
        if minutes is not None:
            try:
                timing_for(db, getattr(item, 'direction', None) or 'tire').set_line_minutes(item, minutes)
            except ValueError as e:
                raise ApiError(str(e))
        if discount is not None:
            # Скидка на строку (как edit_discount): от 0 до максимума услуги;
            # заданную руками общая скидка больше не перезаписывает
            from services import discount_limits
            low, limit = discount_limits.for_line(db, service.max_discount_for(item))
            if service.max_discount_for(item) <= 0:
                raise ApiError(f'Для услуги «{item.service.name}» скидка не предусмотрена')
            try:
                value = int(discount)
            except (TypeError, ValueError):
                raise ApiError('Скидка — целым числом')
            try:
                discount_limits.check(value, low, limit)
                service.set_item_discount(item.id, value)
            except ValueError as e:
                raise ApiError(str(e))
        if wheels is not None:
            try:
                service.set_item_wheels(item.id, _wheels(wheels))
            except ValueError as e:
                raise ApiError(str(e))
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def delete_item(order_id, item_id):
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        item = db.query(WorkOrderItem).filter(WorkOrderItem.id == int(item_id),
                                              WorkOrderItem.work_order_id == order.id).first()
        if item is None:
            raise ApiError('Строка не найдена')
        if getattr(item, 'partner_task_uid', None):
            raise ApiError('Работу у партнёра убирают в её карточке — щёлкните по строке')
        from services.tire_storage_service import lying
        if lying(db, [item.storage_id]):
            raise ApiError(f'Комплект №{item.storage_id} лежит на хранении. Сначала выдайте его: '
                           '«Ещё» → «Выдать с хранения» — потом строку можно убрать')
        OrderService(db).delete_item(item.id)
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def set_discount(order_id, percent):
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        try:
            percent = int(percent)
        except (TypeError, ValueError):
            raise ApiError('Скидка — числом')
        from services import discount_limits
        try:
            discount_limits.check(percent, *discount_limits.limits(db))
        except ValueError as e:
            raise ApiError(str(e))
        OrderService(db).update_general_discount(order.id, percent)
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def save(order_id):
    """«Сохранить»: состав согласован, время зафиксировано, на постах — отсчёт."""
    from services.order_service import OrderService
    from services.wash_timing import lanes
    db = _db()
    try:
        order = _open_order(db, order_id)
        OrderService(db).save_order_composition(order.id)
        notes = []
        today = as_naive(get_moscow_time()).date()
        for timing in lanes(db):
            if timing.DIRECTION not in directions.parse(order.directions):
                continue
            if timing.start_if_ready(order):
                notes.append(f'{timing.TITLE}: отсчёт пошёл, до {_when(timing.due(order), today)}')
            elif timing._start(order) is None:
                missing = timing.missing(order)
                if not timing._post(order) and _elsewhere(db, order, timing.DIRECTION):
                    continue          # второе направление ждёт перевода
                if missing:
                    notes.append(f'{timing.TITLE}: выберите — ' + ', '.join(missing))
                elif timing.ahead(order):
                    notes.append(f'{timing.TITLE}: пост занят — отсчёт пойдёт сам')
        db.refresh(order)
        result = _order_json(db, order)
        result['message'] = 'Сохранено' + ('. ' + '. '.join(notes) if notes else '')
        return result
    finally:
        db.close()


def _unfinished(db, order):
    """Направление наряда, где есть услуги, а «Готово» ещё нет: «Мойка»."""
    from services.wash_timing import lanes
    return next((t.TITLE for t in lanes(db) if t.DIRECTION in directions.parse(order.directions)
                 and t._done(order) is None and (t._start(order) is not None or t.lines(order))), None)


def done(order_id, direction, tell=True):
    from services.wash_timing import timing_for
    db = _db()
    try:
        order = _open_order(db, order_id)
        try:
            timing_for(db, direction).done(order)
        except ValueError as e:
            raise ApiError(str(e))
        message = 'Готово'
        left = _unfinished(db, order)
        if left:
            # Приехал и на шиномонтаж, и на мойку: забирать ещё рано
            message += f'. Осталось: {left.lower()} — клиенту скажем в конце'
            tell = False
        if tell and order.client is not None and order.client.phone:
            try:
                from services.sync_service import SyncService
                ok, _how = SyncService(db).tell_ready(order)
                if ok:
                    order.client_told_at = get_moscow_time()
                    db.commit()
                    message += ' · клиенту написали'
            except Exception:
                pass
        db.refresh(order)
        result = _order_json(db, order)
        result['message'] = message
        return result
    finally:
        db.close()


def reopen(order_id, direction):
    from services.wash_timing import timing_for
    db = _db()
    try:
        order = _open_order(db, order_id)
        try:
            timing_for(db, direction).reopen(order)
        except ValueError as e:
            raise ApiError(str(e))
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def posts(order_id, direction):
    """Посты направления: когда освободится и когда будет готова эта машина."""
    from services.wash_timing import timing_for
    db = _db()
    try:
        order = _order(db, order_id)
        timing = timing_for(db, direction)
        now = as_naive(get_moscow_time())
        today = now.date()
        blocks = timing.blocks(today)
        rows = []
        for n in range(1, timing.total() + 1):
            if n in blocks and n != timing._post(order):
                continue
            others = [o for o in timing.queue(n, now) if o.id != order.id]
            free = timing.free_at(n, now, without=order if n == timing._post(order) else None)
            late = timing.late_minutes(others[0], now) if others else 0
            if late:
                status, tone = f'опаздывает {late} мин', 'late'
            elif others:
                status, tone = 'занят до ' + _when(free, today), 'busy'
            else:
                status, tone = 'свободен', 'free'
            _begin, end = timing.forecast(order, post=n, now=now)
            rows.append({'post': n, 'title': f'{timing.TITLE} {n}', 'status': status, 'tone': tone,
                         'ready': _when(end, today) if end is not None and timing.order_minutes(order) else None,
                         'current': n == timing._post(order)})
        return {'posts': rows}
    finally:
        db.close()


def set_post(order_id, direction, post):
    db = _db()
    try:
        order = _open_order(db, order_id)
        post = int(post)
        if direction == directions.WASH:
            from services.wash_posts import WashPosts
            try:
                WashPosts(db).set_post(order, post)
            except ValueError as e:
                raise ApiError(str(e))
        else:
            from services.live_queue_service import LiveQueueService, QueueError
            try:
                LiveQueueService(db).set_order_post(order.id, post, queue_behind=True)
            except QueueError as e:
                raise ApiError(str(e))
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def _people(db, direction=None, keep=()):
    """
    Кого можно выбрать: сначала те, кто на смене, потом остальные. direction —
    только кто на нём работает и кто уже выбран (keep); нет таких — все.
    """
    from services.employee_role_service import works_in
    from models import WorkShift
    on_shift = {s.employee_id for s in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()}
    people = db.query(Employee).filter(Employee.is_active.isnot(False)).order_by(Employee.id).all()
    if any(works_in(e, direction) for e in people):
        people = [e for e in people if works_in(e, direction) or e.id in keep]
    return sorted(people, key=lambda e: (e.id not in on_shift, e.id)), on_shift


def staff(direction=None):
    """Выбрать мастеров, мойщиков, кто делал строку: на смене — первыми."""
    db = _db()
    try:
        people, on_shift = _people(db)
        here = {e.id for e in _people(db, direction)[0]}
        return {'people': [{'id': e.id, 'name': e.name or f'№{e.id}', 'on_shift': e.id in on_shift, 'here': e.id in here}
                           for e in people]}
    finally:
        db.close()


def set_workers(order_id, direction, ids):
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        ids = [int(i) for i in ids or []]
        service = OrderService(db)
        if direction == directions.WASH:
            service.set_wash_masters(order.id, ids)
        else:
            service.set_order_masters(order.id, ids)
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def _elsewhere(db, order, direction):
    """Машина сейчас на посту другого направления."""
    from services.wash_timing import lanes
    return any(t._post(order) and t._done(order) is None for t in lanes(db)
               if t.DIRECTION != direction and t.DIRECTION in directions.parse(order.directions))


def add_direction(order_id, direction, wash_class=None, diameter=None):
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        try:
            OrderService(db).add_direction(order.id, direction, wash_class, diameter)
        except ValueError as e:
            raise ApiError(str(e))
        # Машина ещё на другом посту — этот займёт, когда переведут (03.12.2026)
        from services.wash_timing import timing_for
        if _elsewhere(db, order, direction):
            setattr(order, timing_for(db, direction).POST, None)
            db.commit()
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def move(order_id, source, target, wash_class=None, diameter=None, post=None):
    """
    Машина едет с шиномонтажа на мойку или обратно: часть, которую делали,
    — «Готово», другое направление добавляется (если его не было) и встаёт
    на свой пост. Клиенту — «перевели», а не «готова».
    """
    from services.order_service import OrderService
    from services.wash_timing import timing_for
    db = _db()
    try:
        order = _open_order(db, order_id)
        timing = timing_for(db, source)
        if timing._start(order) is None:
            # Ещё не начинали — пост просто освобождается
            setattr(order, timing.POST, None)
            db.commit()
        elif timing._done(order) is None:
            timing.done(order)
        if target not in directions.parse(order.directions):
            try:
                OrderService(db).add_direction(order.id, target, wash_class, diameter)
            except ValueError as e:
                raise ApiError(str(e))
        db.refresh(order)
        message = ''
        if str(post or '').isdigit():
            try:
                set_post(order.id, target, post)
            except ApiError as e:
                message = str(e)
            db.refresh(order)
        from services import client_status
        client_status.say(db, order, client_status.MOVE, target)
        # Приехала на новый пост, люди и услуги выбраны — отсчёт пошёл
        timing_for(db, target).start_if_ready(order)
        db.refresh(order)
        result = _order_json(db, order)
        result['message'] = message
        return result
    finally:
        db.close()


def _pay_parts(db, raw, total):
    """
    Раздельно частями (решение владельца 02.12.2026): 2–3 части любыми
    способами — ППР 3 000 + карта 2 400 (+ наличные). Последняя часть —
    остаток. Возвращает части с названием, видом, комиссией и номером операции.
    """
    from services import payment_methods as pm
    rows = [r for r in (raw or []) if isinstance(r, dict)]
    if not 2 <= len(rows) <= 3:
        raise ApiError('Раздельно — от 2 до 3 частей')
    parts, seen, left = [], set(), round(total, 2)
    for i, row in enumerate(rows):
        way = pm.get(db, row.get('method_id'))
        if way is None:
            raise ApiError('Выберите способ оплаты у каждой части')
        if way['id'] in seen:
            raise ApiError(f'«{way["name"]}» выбран дважды — объедините в одну часть')
        seen.add(way['id'])
        if i == len(rows) - 1:
            amount = left
        else:
            try:
                text = str(row.get('amount') or '').replace(',', '.').replace(' ', '').replace(' ', '')
                amount = round(float(text), 2) if text else 0.0
            except ValueError:
                raise ApiError(f'Сумма «{way["name"]}» — числом')
        if amount <= 0:
            raise ApiError(f'Сумма «{way["name"]}» должна быть больше нуля — части в сумме не больше {total:.0f} ₽'
                           if i == len(rows) - 1 else f'Впишите, сколько «{way["name"]}»')
        left = round(left - amount, 2)
        ref = re.sub(r'\s+', ' ', str(row.get('ref') or '')).strip()[:30]
        if way['ask_ref'] and way['kind'] != 'cash' and not ref:
            raise ApiError(f'Впишите номер операции «{way["name"]}» — чек терминала или перевода')
        parts.append({'id': way['id'], 'name': way['name'], 'kind': way['kind'], 'amount': amount,
                      'fee': pm.fee(way, amount), 'ref': ref, 'net': bool(way['salary_net'])})
    return parts


def pay(order_id, method, cash=None, expected_total=None, review=False, rest=None, method_id=None, ref=None,
        parts=None):
    """
    «Пробить»: те же шаги, что в старом окне оплаты — состав зафиксирован,
    сумма не поменялась, работы закончены, зарплата начислена, чек
    напечатан. Проверки (мойщики, администратор, цена партнёра) — в
    SalaryService.process_payment, текст ошибки — человеку.
    """
    from services.order_service import OrderService
    from services.salary_service import SalaryService
    db = _db()
    try:
        order = _open_order(db, order_id)
        service = OrderService(db)
        service.save_order_composition(order.id)
        total = service.calculate_total(order.id)
        if expected_total is not None and abs(float(expected_total) - total) > 0.009:
            raise ApiError(f'Сумма изменилась: стало {total:.2f} ₽. Проверьте и пробейте снова')
        from services import tariff
        if tariff.allowed(db, 'salary') and not order.employee_ids and SalaryService(db)._work_of(order.id):
            raise ApiError('В наряде нет мастеров — выберите, кто делал шиномонтаж')
        cash_amount = None
        deposit_amount = None
        split = None
        if method == 'mixed' and parts:
            split = _pay_parts(db, parts, total)
            cash_amount = round(sum(p['amount'] for p in split if p['kind'] == 'cash'), 2)
            if not any(p['kind'] != 'cash' for p in split):
                method, cash_amount, split = 'cash', None, None
            elif cash_amount <= 0:
                # Без наличных (ППР + карта) — для кассы и зарплаты это безнал целиком
                method, cash_amount = 'card', None
        elif method == 'mixed':
            try:
                cash_amount = float(str(cash).replace(',', '.'))
            except (TypeError, ValueError):
                raise ApiError('Впишите, сколько наличными')
        elif method == 'deposit':
            # С депозита сколько есть; не хватило — остаток наличными или
            # картой (решение владельца 29.11.2026). Не доплатили — открыт
            from services.deposit_service import DepositService, money as _rub
            if not order.counterparty_uid:
                raise ApiError('В наряде не выбран заказчик — с депозита платить некому')
            have = DepositService(db).balance(order.counterparty_uid)
            if have <= 0:
                raise ApiError(f'На депозите {_rub(have)} — пополните его или платите наличными/картой')
            deposit_amount = round(min(have, total), 2)
            left = round(total - deposit_amount, 2)
            if left > 0:
                if rest not in ('cash', 'card'):
                    raise ApiError(f'На депозите {_rub(have)}, не хватает {_rub(left)} — '
                                   f'выберите, чем доплатят остаток')
                cash_amount = left if rest == 'cash' else 0.0
            else:
                cash_amount = 0.0
        # Свой способ оплаты (02.12.2026): название, комиссия, номер операции
        from services import payment_methods as pm
        way = pm.get(db, method_id) if method_id else None
        if way is None:
            way = pm.get(db, 'cash' if method == 'cash' else 'card')
        if method == 'cash' and way['kind'] != 'cash':
            method = 'card'
        elif method == 'card' and way['kind'] == 'cash':
            method = 'cash'
        if method in ('mixed', 'deposit') and way['kind'] == 'cash':
            way = pm.get(db, 'card')
        noncash = {'cash': 0.0, 'card': total, 'mixed': total - (cash_amount or 0),
                   'deposit': total - (deposit_amount or 0) - (cash_amount or 0)}[method]
        noncash = round(max(0.0, noncash), 2)
        ref = re.sub(r'\s+', ' ', str(ref or '')).strip()[:60]
        if not split and way['ask_ref'] and noncash > 0 and not ref:
            raise ApiError(f'Впишите номер операции «{way["name"]}» — чек терминала или перевода')
        fee = pm.fee(way, noncash)
        net = (total - fee) / total if way['salary_net'] and fee and total else None
        if split:
            # Комиссия — по каждой части своим способом; «зарплата после
            # комиссии» — только у тех способов, где это включено
            fee = round(sum(p['fee'] for p in split), 2)
            held = round(sum(p['fee'] for p in split if p['net']), 2)
            net = (total - held) / total if held and total else None
            noncash = round(sum(p['amount'] for p in split if p['kind'] != 'cash'), 2)
        try:
            service.finish_work(order.id)
            SalaryService(db).process_payment(order.id, method, total, cash_amount, deposit_amount, net)
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        cash_way = pm.get(db, 'cash')
        order.pay_method_id = way['id'] if noncash > 0 or way['kind'] == 'cash' else cash_way['id']
        order.pay_name = (way['name'] if noncash > 0 or way['kind'] == 'cash' else cash_way['name'])[:60]
        order.pay_fee = fee or None
        order.pay_ref = ref or None
        order.pay_parts = None
        if split:
            import json as _json
            other = [p for p in split if p['kind'] != 'cash']
            order.pay_method_id = other[0]['id']
            order.pay_name = ' + '.join(p['name'] for p in other)[:60]
            order.pay_ref = '; '.join(f"{p['name']}: {p['ref']}" for p in split if p['ref'])[:60] or None
            order.pay_parts = _json.dumps([{k: p[k] for k in ('id', 'name', 'kind', 'amount', 'fee', 'ref')}
                                           for p in split], ensure_ascii=False)
        db.commit()
        # «Предложить оставить отзыв» — через час в кабинет клиента
        if review and order.client_id:
            order.ask_review = True
            db.commit()
        printed = _print_receipt(db, order, total)
        return {'ok': True, 'total': _money(total), 'printed': printed,
                'message': 'Пробито: ' + f'{total:,.2f}'.replace(',', ' ').replace('.00', '') + ' ₽' + ('' if printed else ' · чек не напечатан')}
    finally:
        db.close()


def _print_receipt(db, order, total):
    """Чек — как в старом окне: термопринтер или лист A4."""
    import os
    import platform
    from services.print_service import PrintService
    from services.order_service import OrderService
    from services.settings_service import SettingsService
    try:
        items = OrderService(db).get_order_items(order.id)
        settings = SettingsService(db)
        printer = PrintService()
        if settings.get('thermal_receipt_enabled', '0') == '1':
            path = printer.generate_thermal_receipt(order, items, total,
                                                    width_mm=settings.get_int('thermal_receipt_width', 58))
        else:
            path = printer.generate_receipt(order, items, total)
        if os.environ.get('TIRE_NO_PRINT') == '1':
            return True
        if platform.system() == 'Windows':
            os.startfile(path, 'print')
        return True
    except Exception:
        return False
