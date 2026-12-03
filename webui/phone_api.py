"""
Наряд целиком с телефона (решение владельца 03.12.2026, docs/phone_orders.md).

Сотрудник с правом «Наряды с телефона» создаёт наряд сам: пост, мастера,
услуги — и ведёт его дальше. Команды приходят с сервера (services/
phone_desk.py), делают их те же функции, что и кнопки на компьютере:
проверки смены, постов и цен одни на всех.

Оплаты, скидок и чужих цен здесь нет — это компьютер.
"""
import threading
from datetime import datetime

from config import SessionLocal
from logger import log
from models import Appointment, Employee, Service, WorkOrder
from services import directions
from utils import as_naive, format_phone, get_moscow_time, normalize_plate
from webui import api, orders_api
from webui.api import ApiError

# Частые услуги — на экране сразу, остальные под «Ещё услуги». Владелец
# назвал для шиномонтажа эти восемь; свои у точки — Настройки → «Наряды с телефона»
FREQUENT_KEY = 'phone_services'
FREQUENT_TIRE = ['Съем+Установка', 'Мойка', 'Шиномонтаж', 'Балансировка', 'Герметик обода',
                 'Ремонт жгутом', 'Ремонт кордовой заплаткой', 'Правка диска']
FREQUENT_MAX = 12


# ----------------------------------------------------------------------
# Частые услуги
# ----------------------------------------------------------------------

def _names(db, direction):
    rows = db.query(Service).filter(
        Service.is_active.isnot(False), Service.direction == direction,
        Service.is_partner.isnot(True), Service.is_custom.isnot(True)).order_by(Service.id).all()
    # Шины на хранение принимают на компьютере: размер, акт, место
    from services.tire_storage_service import takes_in
    names = {}
    for row in rows:
        if not takes_in(db, row.name):
            names.setdefault(row.name, bool(row.is_extra))
    return names


def _saved(db):
    import json
    from services.settings_service import SettingsService
    try:
        data = json.loads(SettingsService(db).get(FREQUENT_KEY, '') or '{}')
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def frequent(db, direction):
    """Что показать сразу — по порядку. Не настраивали — обычный набор."""
    names = _names(db, direction)
    saved = _saved(db).get(direction)
    if isinstance(saved, list):
        return [n for n in saved if n in names]
    if direction == directions.TIRE:
        found = []
        for wanted in FREQUENT_TIRE:
            # «Правка диска» у точки может зваться «Правка литого диска»
            name = wanted if wanted in names else next(
                (n for n in names if wanted.startswith('Правка') and n.startswith('Правка')), None)
            if name:
                found.append(name)
        if len(found) >= 3:
            return found
    main = [n for n, extra in names.items() if not extra]
    return main[:8]


def set_frequent(db, direction, names):
    import json
    from services.settings_service import SettingsService
    if direction not in (directions.TIRE, directions.WASH):
        raise ApiError('Нет такого направления')
    known = _names(db, direction)
    clean = []
    for name in names or []:
        if name in known and name not in clean:
            clean.append(name)
    if len(clean) > FREQUENT_MAX:
        raise ApiError(f'Частых услуг — не больше {FREQUENT_MAX}: остальные есть под «Ещё услуги»')
    data = _saved(db)
    data[direction] = clean
    SettingsService(db).set(FREQUENT_KEY, json.dumps(data, ensure_ascii=False))
    return clean


# ----------------------------------------------------------------------
# Новости для компьютера: наряд поменяли с телефона
# ----------------------------------------------------------------------

_news = {'seq': 0, 'order': None, 'text': ''}
_LOCK = threading.Lock()


def _tell(order_id, text=''):
    with _LOCK:
        _news.update(seq=_news['seq'] + 1, order=order_id, text=text)


def news():
    """«Наряды» на компьютере спрашивают сами: поменялось — перерисовать."""
    from webui import orders_api
    with _LOCK:
        return dict(_news, car=orders_api.waiting_car())


# ----------------------------------------------------------------------
# Наряд
# ----------------------------------------------------------------------

def _int(value, what):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f'{what}: не понятно, что выбрано')


def _view(data):
    """Из наряда для компьютера — то, что нужно на телефоне."""
    blocks = []
    for b in data['blocks']:
        timing = b.get('timing') or {}
        blocks.append({k: b.get(k) for k in ('direction', 'title', 'note', 'timed', 'post', 'post_chip',
                                             'workers', 'workers_title', 'workers_edit')}
                      | {'timing': {k: timing.get(k) for k in ('state', 'begin', 'end', 'left', 'late', 'missing',
                                                               'minutes', 'done', 'move_to')} if timing else None})
    return {'id': data['id'], 'plate': data['plate'], 'car': data['car_title'], 'paid': data['paid'],
            'client': ({'name': data['client']['name'], 'phone': data['client']['phone']}
                       if data['client'] else None),
            'customer': data['customer'],
            'blocks': blocks,
            'items': [{k: i[k] for k in ('id', 'name', 'service_name', 'direction', 'block', 'quantity', 'price', 'total',
                                         'discount', 'goods', 'partner', 'wheels', 'wheels_ask', 'custom')}
                      for i in data['items']],
            'total': data['total'], 'told': data['told'], 'recommendations': data['recommendations'],
            'can_add': [{'key': d, 'title': directions.TITLES[d]} for d in data['can_add']],
            'known_class': data['known_class'], 'truck': data['truck'],
            'warning': data['post_warning'], 'message': data.get('message') or ''}


def _changed(data, text=''):
    _tell(data['id'], text)
    return _view(data)


def order(args):
    return _view(api.order(_int(args.get('id'), 'Наряд')))


# --- Новый наряд ------------------------------------------------------

def _booking(db, plate):
    """Записан на сегодня и ещё не приехал — ближайшая запись."""
    today = as_naive(get_moscow_time()).date()
    rows = [a for a in db.query(Appointment).filter(Appointment.status == Appointment.STATUS_SCHEDULED).all()
            if a.scheduled_at is not None and as_naive(a.scheduled_at).date() == today
            and normalize_plate(a.license_plate or '') == plate]
    return min(rows, key=lambda a: as_naive(a.scheduled_at)) if rows else None


def start(args):
    """Шаг 1: кто приехал — что знаем о машине."""
    form = orders_api.create_form(args.get('plate'))
    db = SessionLocal()
    try:
        plate = form['plate']
        opened = None
        for row in db.query(WorkOrder).filter(WorkOrder.status != 'paid', WorkOrder.is_deleted.isnot(True)).order_by(
                WorkOrder.id.desc()).limit(60).all():
            if row.car is not None and row.car.license_plate == plate:
                opened = row.id
                break
        booked = _booking(db, plate)
        booking = None
        if booked is not None:
            from services.live_queue_service import LiveQueueService
            direction = booked.direction or directions.TIRE
            booking = {'time': as_naive(booked.scheduled_at).strftime('%H:%M'), 'direction': direction}
            if direction in [d['key'] for d in form['directions']]:
                form['chosen'] = [direction]
            if not form['diameter'] and direction == directions.TIRE:
                form['diameter'] = LiveQueueService(db).booking_diameter(booked) or ''
            if not form['client']['id'] and form['clients']:
                phone = booked.client_phone or ''
                form['client'].update(name=booked.client_name or '', phone=format_phone(phone) if phone else '')
        keep = ('plate', 'clients', 'directions', 'chosen', 'common_class', 'wash_classes', 'wash_class',
                'diameters', 'diameter', 'vehicles', 'vehicle_type', 'client')
        return {k: form[k] for k in keep} | {'booking': booking, 'open_order': opened}
    finally:
        db.close()


def client(args):
    """Вписали телефон — сразу видно, знаем ли клиента."""
    return orders_api.client_lookup(args.get('phone'), args.get('plate'))


def _services(db, direction, vehicle_type, diameter, wash_class):
    """Услуги с ценой для этой машины: частые — отдельно, по порядку."""
    from services.order_service import OrderService
    from services.wheel_service import WheelSettings
    wheels = WheelSettings(db)
    often = frequent(db, direction)
    rows = db.query(Service).filter(
        Service.is_active.isnot(False), Service.direction == direction,
        Service.is_partner.isnot(True), Service.is_custom.isnot(True),
        Service.vehicle_type.in_([vehicle_type or 'car', 'all'])).order_by(Service.name).all()
    unique = {}
    for row in rows:
        if row.name not in unique or row.vehicle_type == vehicle_type:
            unique[row.name] = row
    from services.tire_storage_service import takes_in
    result = []
    for row in unique.values():
        if takes_in(db, row.name):
            continue
        price = OrderService.price_for(row, diameter, wash_class)
        result.append({'id': row.id, 'name': row.name, 'price': round(float(price or 0), 2),
                       'group': getattr(row, 'group_name', None) or '', 'goods': bool(row.is_goods),
                       'editable': bool(row.editable_price), 'wheels': wheels.asks(row.name),
                       'often': often.index(row.name) + 1 if row.name in often else 0})
    return result


def _wheels_of(db, vehicle_type):
    """Колёса этой машины — отметить, где ремонтировали."""
    from services import vehicle_classes
    from services.wheel_service import wheels_for
    return [list(w) for w in wheels_for('truck' if vehicle_classes.is_truck(db, vehicle_type) else 'car')]


def _staff(db, direction, keep=()):
    """Кого можно поставить на работу: свои у шиномонтажа и мойки, сначала те, кто на смене."""
    from services import tariff
    if not tariff.allowed(db, 'staff'):
        return []
    if direction == directions.TIRE and not directions.tire_assign(db):
        return []
    people, on_shift = api._people(db, direction, keep)
    people = people[:8] + [p for p in people[8:] if p.id in keep]
    return [{'id': p.id, 'name': api._short(db, p.id), 'on_shift': p.id in on_shift} for p in people]


def work(args):
    """Шаг 2: посты, люди и услуги по каждому направлению."""
    from services import vehicle_classes
    db = SessionLocal()
    try:
        api._need_shift(db)
        plate = normalize_plate(args.get('plate') or '')
        booked = _booking(db, plate)
        vehicle, wash_class = vehicle_classes.pair(db, args.get('vehicle_type') or 'car', args.get('wash_class') or None, None)
        result = []
        for direction in [d for d in directions.enabled(db) if d in (args.get('directions') or [])]:
            posts, best = orders_api.post_choices(db, direction, booked)
            result.append({'direction': direction, 'title': directions.title(db, direction),
                           'people_title': 'Мойщики' if direction == directions.WASH else 'Мастера',
                           'posts': posts, 'post': best, 'people': _staff(db, direction),
                           'services': _services(db, direction, vehicle, args.get('diameter'), wash_class),
                           'wheels': _wheels_of(db, vehicle)})
        if not result:
            raise ApiError('Отметьте, на что приехал: шиномонтаж или мойка')
        return {'blocks': result, 'truck': vehicle_classes.is_truck(db, vehicle)}
    finally:
        db.close()


def _add(order_id, rows):
    """Услуги в наряд. Возвращает, что не добавилось и почему."""
    from services.order_service import OrderService
    failed = []
    db = SessionLocal()
    try:
        target = api._open_order(db, order_id)
        service = OrderService(db)
        for row in rows or []:
            found = db.query(Service).filter(Service.id == _int(row.get('id'), 'Услуга')).first()
            name = found.name if found is not None else 'услуга'
            try:
                quantity = max(1, min(99, int(row.get('qty') or 1)))
                wheels = api._wheels(row.get('wheels')) if row.get('wheels') else None
                item = service.add_service_to_order(target.id, int(row['id']), wheels=wheels,
                                                    quantity=None if wheels else quantity)
                # Цена «в наряде» — её вписывают сразу; у остальных — прайс
                if found.editable_price and row.get('price') not in (None, ''):
                    price = float(str(row['price']).replace(',', '.'))
                    if price < 0:
                        raise ValueError('цена не меньше нуля')
                    service.update_item_price(item.id, price)
            except (ValueError, TypeError, ApiError) as e:
                db.rollback()
                failed.append(f'{name}: {e}')
        return failed
    finally:
        db.close()


def _cover(order_id, arrival_id):
    """Снимок машины с телефона — обложкой наряда; качаем в фоне."""
    def worker():
        import os
        from services.arrival_service import ArrivalService, covers_dir
        from services.sync_service import SyncService
        db = SessionLocal()
        try:
            data = SyncService(db).arrival_photo(arrival_id)
            path = os.path.join(covers_dir(), f'arrival_{int(arrival_id)}.jpg')
            with open(path, 'wb') as f:
                f.write(data)
            row = db.query(WorkOrder).filter(WorkOrder.id == order_id).first()
            if row is not None:
                ArrivalService(db).attach(row, path)
                ArrivalService(db).done(arrival_id, order_id)
                _tell(order_id)
        except Exception as e:
            db.rollback()
            log.warning(f'Обложка наряда №{order_id} с телефона не скачалась: {e}')
        finally:
            db.close()
    threading.Thread(target=worker, daemon=True).start()


def create(args):
    """Создать наряд: сразу пост, люди и услуги."""
    blocks = {b.get('direction'): b for b in args.get('blocks') or [] if isinstance(b, dict)}
    wanted = [d for d in (directions.TIRE, directions.WASH) if d in blocks]
    plate = normalize_plate(args.get('plate') or '')
    db = SessionLocal()
    try:
        booked = _booking(db, plate)
        booked_key = None
        if booked is not None and (booked.direction or directions.TIRE) in wanted:
            from services.booking_gateway import get_booking
            booked_key = get_booking(db).key_of(booked)
    finally:
        db.close()

    # Пост — только у того, с чего начинаем; второй займём при переводе
    first = next((d for d in wanted if blocks[d].get('post')), None)
    made = orders_api.create({
        **({'start': first, 'post': blocks[first]['post']} if first else {}),
        'plate': plate, 'directions': wanted, 'vehicle_type': args.get('vehicle_type'),
        'wash_class': args.get('wash_class'), 'diameter': args.get('diameter'),
        'client_id': args.get('client_id'), 'client_name': args.get('client_name'),
        'client_phone': args.get('client_phone'),
        'performers': (blocks.get(directions.TIRE) or {}).get('people') or []})
    order_id = made['id']

    # Наряд уже есть. Что не вышло дальше — скажем, а не потеряем наряд
    notes = [made['message'].replace('Наряд создан. ', '')] if made.get('message') else []
    if booked_key is not None:
        db = SessionLocal()
        try:
            from services.booking_gateway import get_booking
            get_booking(db).mark_arrived(booked_key)
        except Exception as e:
            db.rollback()
            log.warning(f'Запись {plate} не отметилась «Приехал»: {e}')
        finally:
            db.close()
    for direction in wanted:
        block = blocks[direction]
        try:
            if direction == directions.WASH and block.get('people'):
                api.set_workers(order_id, direction, block['people'])
        except (ApiError, ValueError) as e:
            notes.append(str(e))
        notes += _add(order_id, block.get('services'))
    data = api.save(order_id)
    if str(args.get('arrival_id') or '').isdigit():
        _cover(order_id, int(args['arrival_id']))
    data['message'] = '. '.join(notes)
    return _changed(data, f'С телефона: наряд {plate}')


# --- Открытый наряд ---------------------------------------------------

def add(args):
    order_id = _int(args.get('id'), 'Наряд')
    failed = _add(order_id, args.get('services'))
    data = api.save(order_id)
    data['message'] = '. '.join(failed)
    return _changed(data)


def qty(args):
    return _changed(api.update_item(_int(args.get('id'), 'Наряд'), _int(args.get('item'), 'Строка'),
                                    quantity=args.get('qty')))


def remove(args):
    return _changed(api.delete_item(_int(args.get('id'), 'Наряд'), _int(args.get('item'), 'Строка')))


def custom(args):
    from webui import deposit_api
    return _changed(deposit_api.add_custom(_int(args.get('id'), 'Наряд'), args))


def customers(args):
    """Кого поставить заказчиком — те же, что на компьютере."""
    from webui import deposit_api
    return deposit_api.order_customers(_int(args.get('id'), 'Наряд'))


def customer(args):
    from webui import deposit_api
    return _changed(deposit_api.set_customer(_int(args.get('id'), 'Наряд'), args.get('uid'), args.get('name')))


def choices(args):
    """Что выбрать в открытом наряде: посты и люди направления, услуги."""
    order_id, direction = _int(args.get('id'), 'Наряд'), args.get('direction')
    db = SessionLocal()
    try:
        row = api._open_order(db, order_id)
        if direction not in directions.parse(row.directions):
            raise ApiError('Этого направления в наряде нет')
        from services.salary_service import ids_of
        from services.wash_timing import timing_for
        timing = timing_for(db, direction)
        workers = list(ids_of(getattr(row, timing.WORKERS)))
        return {'posts': [{'post': p['post'], 'free': p['tone'] == 'free', 'text': p['status'], 'current': p['current']}
                          for p in api.posts(order_id, direction)['posts']],
                'people': _staff(db, direction, workers), 'workers': workers,
                'services': _services(db, direction, row.vehicle_type, row.wheel_diameter, row.wash_class),
                'wheels': _wheels_of(db, row.vehicle_type), 'direction': direction,
                'title': directions.title(db, direction),
                'people_title': 'Мойщики' if direction == directions.WASH else 'Мастера',
                'post': next((b['post'] for b in api.order(order_id)['blocks'] if b['direction'] == direction), None)}
    finally:
        db.close()


def place(args):
    """Пост и люди открытого наряда."""
    order_id, direction = _int(args.get('id'), 'Наряд'), args.get('direction')
    if args.get('people') is not None:
        api.set_workers(order_id, direction, args['people'])
    if args.get('post'):
        now = next((b['post'] for b in api.order(order_id)['blocks'] if b['direction'] == direction), None)
        if now != _int(args['post'], 'Пост'):
            api.set_post(order_id, direction, args['post'])
    return _changed(api.save(order_id))


def direction(args):
    """«Добавить мойку» — класс или диаметр спрашивает телефон, если не знаем."""
    return _changed(api.add_direction(_int(args.get('id'), 'Наряд'), args.get('direction'),
                                      args.get('wash_class'), args.get('diameter')))


def move_posts(args):
    """Перевести машину на мойку или шиномонтаж: куда поставить (03.12.2026)."""
    return api.posts(_int(args.get('id'), 'Наряд'), args.get('target'))


def move(args):
    data = api.move(_int(args.get('id'), 'Наряд'), args.get('source'), args.get('target'),
                    args.get('wash_class'), args.get('diameter'), args.get('post'))
    return _changed(data, f'С телефона: {data["plate"]} — перевели')


def extra(args):
    """Из чего выбрать класс мойки или диаметр для второго направления."""
    from services import vehicle_classes
    db = SessionLocal()
    try:
        return {'wash_classes': vehicle_classes.options(db, directions.WASH), 'diameters': orders_api.DIAMETERS}
    finally:
        db.close()


def reco(args):
    order_id = _int(args.get('id'), 'Наряд')
    orders_api.recommendations(order_id, args.get('text'))
    return _changed(api.order(order_id))


def done(args):
    """«Готово» — и сразу сказать клиенту."""
    from services.sync_service import SyncService
    order_id = _int(args.get('id'), 'Наряд')
    data = api.done(order_id, args.get('direction'), tell=False)
    db = SessionLocal()
    try:
        row = api._open_order(db, order_id)
        # Делают ещё и второе направление — забирать рано
        if any((b.get('timing') or {}).get('state') not in (None, 'done') for b in data['blocks']):
            data['message'] = 'Отмечено'
        else:
            ok, how = SyncService(db).tell_ready(row)
            if ok:
                row.client_told_at = get_moscow_time()
                db.commit()
                data = api.order(order_id)
                data['message'] = 'Клиенту сказали: машина готова'
            else:
                data['message'] = f'Отмечено. {how}. Скажите клиенту сами'
    finally:
        db.close()
    return _changed(data)


def reopen(args):
    return _changed(api.reopen(_int(args.get('id'), 'Наряд'), args.get('direction')))


def quick(args):
    """Быстрые кнопки: «Забрать на покраску» и свои у точки."""
    return orders_api.quick_list(args.get('direction'), args.get('id'))


def quick_fire(args):
    return orders_api.quick_fire(args)


def qr(args):
    """Ссылка клиента — QR-кодом на экране телефона."""
    text = str(args.get('text') or '')[:300]
    if not text.startswith('http'):
        raise ApiError('Ссылки нет')
    return {'matrix': orders_api._qr(text)}


OPS = {f.__name__: f for f in (order, start, client, work, create, add, qty, remove, custom, customers, customer, choices, place,
                               direction, extra, move_posts, move, reco, done, reopen, quick, quick_fire, qr)}


def run(op, args, employee_id):
    """Команда сотрудника. Право проверяем и здесь: сервер мог не узнать, что его сняли."""
    from webui import phone_calendar
    action = OPS.get(op)
    calendar, need = phone_calendar.OPS.get(op, (None, 0))
    if action is None and calendar is None:
        raise ApiError('Обновите программу в цеху: она этого ещё не умеет')
    db = SessionLocal()
    try:
        person = db.query(Employee).filter(Employee.id == employee_id).first()
        if calendar is not None:
            access = int(person.calendar_access or 0) if person is not None and person.is_active is not False else 0
            if not access & need:
                what = ('Календарь в телефоне вам не включён' if not access else
                        'Задачи в календаре вам не включены' if need == phone_calendar.TASKS else
                        'Записывать машины в календарь вам не включено')
                raise ApiError(what + '. Меняют в программе: «Настройки» → «Сотрудники»')
            args = dict(args or {}, _access=access, _who=person.title)
            action = calendar
        elif person is None or person.is_active is False or not person.can_orders:
            raise ApiError('Наряды с телефона вам не включены. Включают в программе: «Настройки» → «Сотрудники»')
    finally:
        db.close()
    began = datetime.now()
    answer = action(args if isinstance(args, dict) else {})
    if op not in ('order', 'start', 'client', 'work', 'choices', 'quick', 'extra', 'move_posts', 'qr', 'customers',
                  'cal_day', 'cal_form', 'cal_car'):
        log.info(f'С телефона (сотрудник №{employee_id}): {op}, '
                 f'{(datetime.now() - began).total_seconds():.1f} с')
    return answer


ROUTES = [('GET', ('api', 'orders', 'phone-news'), lambda p, b, q: news())]
PAGES = {}
NAV = {}
