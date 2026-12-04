"""
«Наряды» в новом виде — всё, что было в старом экране сверх состава
наряда (ui/orders_tab.py, ui/order_screen/*, ui/photo_dialog.py,
ui/arrival_dialog.py, ui/review_qr.py, ui/shop_tab.py → ShopPicker):

  · создание наряда с клиентом, направлениями, диаметром, колёсами;
  · машина с телефона (наряд по фото) и QR для телефона;
  · лента задач на сегодня и задачи по машине;
  · обложка крупно, рекомендации, скидка на диски, автосохранение;
  · меню «Ещё»: готово клиенту, фото мастеров, удалить наряд;
  · кто делал строку, администратор наряда, товар из магазина;
  · проверки перед оплатой, просмотр чека, QR для отзыва.

Считают и проверяют services — те же, что у старого экрана; код, что
жил только в Tk-файле, повторён здесь коротко с пометкой «как в ui/...».
"""
import os
import threading

from logger import log
from services import directions
from utils import get_moscow_time, as_naive, normalize_plate, normalize_phone, format_phone
from webui.api import ApiError, _db, _order, _open_order, _order_json, _need_shift, _people

SHIFT_CLOSED = ('Смена закрыта. Откройте смену: без неё наряды не создаются, '
                'не меняются и не пробиваются.')
DIAMETERS = [f'R{n}' for n in range(13, 25)]
WHEELS = [('', 'Не выяснено'), ('assembled', 'В сборе (на дисках)'), ('tires', 'Без дисков (только шины)')]
STRIP_LIMIT = 6


def _int(value, what='Номер'):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _qr(url):
    """QR квадратиками: строки из 0 и 1 — страница рисует их сама (как draw_qr в ui/photo_dialog.py)."""
    try:
        import qrcode
    except ImportError:
        raise ApiError('Не хватает библиотеки qrcode — переустановите программу')
    code = qrcode.QRCode(box_size=1, border=2)
    code.add_data(url)
    code.make(fit=True)
    return [''.join('1' if dark else '0' for dark in row) for row in code.get_matrix()]


# ---------------------------------------------------------------------------
# Верх экрана: QR, «График постов», лента задач на сегодня
# ---------------------------------------------------------------------------

def top(mode=None):
    """
    Что показывать над нарядами (как ui/orders_tab.py): QR — где наряд по
    фото включён, «График постов» — когда есть посты, лента задач.
    """
    from services.calendar_service import CalendarService
    from services.wash_timing import lanes
    from webui.calendar_api import _colors
    db = _db()
    try:
        mode = mode if mode in (directions.TIRE, directions.WASH) else directions.enabled(db)[0]
        try:
            qr = directions.photo_on(db, mode)
        except Exception:
            db.rollback()
            qr = False
        tasks, more = [], 0
        try:
            service = CalendarService(db)
            found = service.strip()
            wash = directions.wash_on(db)
            today = as_naive(get_moscow_time()).date()
            for task in found[:STRIP_LIMIT]:
                when = task.due_time or ''
                if task.due_date < today:
                    when = f'{task.due_date:%d.%m}'
                text = f'{when} {task.title}'.strip()
                # Календарь общий: задачи мойки помечены «М»
                if wash and (task.direction or 'tire') == 'wash':
                    text = f'М · {text}'
                if task.license_plate and task.license_plate not in text:
                    text += f' · {task.license_plate}'
                tasks.append({'id': task.id, 'text': text[:48], 'state': service.state(task),
                              'color': _colors(task.category)[0], 'partner': bool(task.partner_kind)})
            more = max(0, len(found) - STRIP_LIMIT)
        except Exception as e:
            db.rollback()
            log.warning(f'Лента задач не прочиталась: {e}')
        from services import vehicle_classes
        return {'qr': qr, 'board': bool(lanes(db)), 'tasks': tasks, 'more': more,
                'wash_classes': vehicle_classes.options(db, directions.WASH)}
    finally:
        db.close()


def _car_size(car, order=None):
    """Размер для быстрой кнопки: что сдавали на хранение (225/45 R17), иначе диаметр наряда."""
    from services import tire_sizes
    rows = tire_sizes.load(getattr(car, 'tire_sizes', None)) if car is not None else []
    if rows:
        return ' + '.join(r['size'] for r in rows)
    return (order.wheel_diameter if order is not None else None) or (car.wheel_diameter if car is not None else '') or ''


def quick_list(mode=None, order_id=None):
    """
    Быстрые кнопки (решение владельца 02.12.2026): какие показать, машины в
    цеху (для календаря — выбрать номер) и что подставить из наряда.
    """
    from models import WorkOrder
    from services import quick_buttons, tariff
    db = _db()
    try:
        if not tariff.allowed(db, 'tasks'):
            return {'buttons': [], 'cars': [], 'prefill': None}
        mode = mode if mode in (directions.TIRE, directions.WASH) else directions.enabled(db)[0]
        cars, seen = [], set()
        open_orders = db.query(WorkOrder).filter(WorkOrder.status != 'paid', WorkOrder.is_deleted == False) \
            .order_by(WorkOrder.id.desc()).limit(40).all()  # noqa: E712
        for order in open_orders:
            if order.car is None or order.car.license_plate in seen:
                continue
            seen.add(order.car.license_plate)
            cars.append({'plate': order.car.license_plate, 'size': _car_size(order.car, order),
                         'title': order.car.title})
        prefill = None
        if order_id and str(order_id).isdigit():
            order = db.query(WorkOrder).filter(WorkOrder.id == int(order_id)).first()
            if order is not None and order.car is not None:
                prefill = {'plate': order.car.license_plate, 'size': _car_size(order.car, order)}
        return {'buttons': quick_buttons.visible(db, mode), 'cars': cars, 'prefill': prefill}
    finally:
        db.close()


def quick_fire(body):
    """«Отправить»: задача в разделе кнопки + Telegram тем, кто отмечен у раздела."""
    from services import quick_buttons, tariff
    body = body or {}
    db = _db()
    try:
        if not tariff.allowed(db, 'tasks'):
            raise ApiError(f'Задач нет в вашем тарифе. {tariff.lock_text(db, "tasks")}')
        try:
            task, people, section = quick_buttons.fire(
                db, str(body.get('id') or ''), {k: body.get(k) for k in quick_buttons.ASK},
                direction=body.get('mode') if body.get('mode') in (directions.TIRE, directions.WASH) else 'tire')
        except quick_buttons.QuickError as e:
            db.rollback()
            raise ApiError(str(e))
        tail = (f'в Telegram — {people} получател{"ю" if people == 1 else "ям"}' if people
                else 'в Telegram никому: отметьте получателей — Настройки → Telegram → «Что кому отправлять»')
        return {'ok': True, 'task_id': task.id, 'message': f'«{task.title}» — в календаре, раздел «{section}»; {tail}'}
    finally:
        db.close()


def phone_code():
    """QR для телефона, который снимает машины (как PhoneCodeDialog в ui/arrival_dialog.py)."""
    from services.sync_service import SyncService
    db = _db()
    try:
        sync = SyncService(db)
        if not sync.is_enabled():
            raise ApiError('Наряд по фото работает через сервер. Включите обмен в «Настройки» → «Связь с приложением».')
        try:
            answer = sync.master_link()
        except Exception as e:
            raise ApiError(f'Не удалось получить код: {e}')
        return {'matrix': _qr(answer['url']), 'minutes': answer.get('minutes', 15)}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Создание наряда (ui/orders_tab.py: select_plate, create_new_order)
# ---------------------------------------------------------------------------

def plates(text=''):
    from webui.calendar_api import plates as _plates
    return _plates(text)


def _client_status(db, client, plate):
    """Строка под клиентом: новый или постоянный, другие машины — как show_client."""
    from services.client_service import ClientService
    if client is None:
        return 'Новый клиент — будет добавлен в базу', False
    summary = ClientService(db).get_client_summary(client.id)
    plates = [c.license_plate for c in summary['cars']]
    other = [p for p in plates if p != plate]
    text = f"Постоянный клиент · визитов: {summary['visits']}"
    from services import client_discount
    discount = client_discount.text(client_discount.state(db, client))
    if discount:
        text += f' · {discount}'
    if other:
        text += f"\nДругие машины: {', '.join(other)}"
    if plate not in plates:
        text += f'\nМашина {plate} будет закреплена за этим клиентом'
    return text, True


def _client_json(db, client, plate):
    text, known = _client_status(db, client, plate)
    return {'id': client.id if client is not None else None,
            'name': (client.name or '') if client is not None else '',
            'phone': format_phone(client.phone) if client is not None and client.phone else '',
            'status': text, 'known': known}


def _need_clients():
    from services import tariff
    db = _db()
    try:
        if not tariff.allowed(db, 'clients'):
            raise ApiError(f"Клиенты — {tariff.lock_text(db, 'clients')}")
    finally:
        db.close()


def post_choices(db, direction, booked=None):
    """Посты: свободен, до скольки занят, когда там запись."""
    from services.live_queue_service import LiveQueueService
    from services.wash_timing import timing_for
    from webui.api import _when
    timing = timing_for(db, direction)
    queue = LiveQueueService(db)
    if direction == directions.TIRE and not queue.enabled():
        return [], None
    if not timing.total():
        return [], None
    now = as_naive(get_moscow_time())
    rows = []
    for n in timing.working(now.date()):
        waiting = timing.queue(n, now)
        if waiting:
            rows.append({'post': n, 'free': False, 'text': 'до ' + _when(timing.free_at(n, now), now.date())})
            continue
        text = 'свободен'
        if direction == directions.TIRE:
            ahead = [r for r in queue.reserved(n, now) if booked is None or r[2].id != booked.id]
            if ahead:
                text = f'до записи {ahead[0][0]:%H:%M}'
        rows.append({'post': n, 'free': True, 'text': text})
    best = None
    if direction == directions.TIRE:
        own = queue.booking_post(booked) if booked is not None and (booked.direction or 'tire') == direction else None
        free = [r['post'] for r in rows if r['free']]
        best = own if own in free else queue.first_free_post()
    if best is None:
        best = next((r['post'] for r in rows if r['free']), None)
    if best is None and rows:
        # Все заняты — тот, что освободится раньше
        best = min((r['post'] for r in rows), key=lambda n: timing.free_at(n, now))
    return rows, best


def create_form(plate, arrival_id=None):
    """Окно «Детали наряда»: что спросить и что уже известно о машине."""
    from services.order_service import OrderService
    db = _db()
    try:
        _need_shift(db)
        license = normalize_plate(plate or '')
        if not license:
            raise ApiError('Введите номер автомобиля')
        service = OrderService(db)
        enabled = directions.enabled(db)
        car = service.get_car_by_license_plate(license)
        last = service.get_last_order_for_car(license)
        # Подсказка — как select_plate: данные машины, иначе последнего
        # наряда; владелец — закреплённый за машиной. Владельца нет —
        # подсказки нет
        prefill = None
        if car is not None and car.vehicle_type and car.wheel_diameter:
            prefill = {'diameter': car.wheel_diameter, 'vehicle_type': car.vehicle_type}
        elif last is not None:
            prefill = {'diameter': last.wheel_diameter, 'vehicle_type': last.vehicle_type}
        owner = None
        if prefill is not None:
            owner = car.client if car is not None else None
            if owner is None and last is not None:
                owner = last.client
            if owner is None:
                prefill = None
        arrival = _PENDING.get(int(arrival_id)) if str(arrival_id or '').isdigit() else None
        people = []
        if directions.tire_assign(db) and directions.TIRE in enabled:
            found, on_shift = _people(db, directions.TIRE)
            people = [{'id': p.id, 'name': p.title} for p in found[:8]]
        wheels = {True: 'assembled', False: 'tires'}.get(car.wheels_assembled if car is not None else None, '')
        chosen = [d for d in (arrival or {}).get('directions') or [] if d in enabled]
        from services import tariff
        from services import car_catalog
        clients_on = tariff.allowed(db, 'clients')
        from services import vehicle_classes
        common = vehicle_classes.is_common(db)
        vehicle = vehicle_classes.pair(db, (prefill or {}).get('vehicle_type') or 'car', None,
                                       car.wash_class if car is not None else None)[0]
        # Куда ставим (03.12.2026): посты обоих направлений, свободный — уже выбран
        posts = {}
        for d in enabled:
            rows, best = post_choices(db, d) if d in (directions.TIRE, directions.WASH) else ([], None)
            if rows:
                posts[d] = {'rows': rows, 'best': best}
        return {'plate': license, 'clients': clients_on, 'posts': posts,
                'directions': [{'key': d, 'title': directions.TITLES[d]} for d in enabled],
                'chosen': chosen, 'people': people,
                # Общие классы (03.12.2026): спрашиваем один раз — на оба направления
                'common_class': common,
                'wash_classes': vehicle_classes.options(db, directions.WASH)
                if directions.WASH in enabled and not common else [],
                'wash_class': vehicle_classes.wash_class(db, car.wash_class if car is not None else None) or '',
                'diameters': DIAMETERS, 'diameter': (prefill or {}).get('diameter') or '',
                'vehicles': vehicle_classes.options(db), 'vehicle_type': vehicle,
                'wheels_options': WHEELS, 'wheels': wheels,
                'brand': (car.brand or '') if car is not None else '',
                'model': (car.model or '') if car is not None else '',
                'brands': service.car_brands(),
                'brands_ru': car_catalog.ru_labels(),
                'client': _client_json(db, owner, license) if owner is not None else _client_json(db, None, license),
                'arrival': {'id': arrival['id'], 'photo': bool(arrival.get('photo'))} if arrival else None}
    finally:
        db.close()


def client_lookup(phone, plate):
    _need_clients()
    """Ввели телефон — сразу проверяем, знаем ли клиента (как lookup_by_phone)."""
    from services.client_service import ClientService
    db = _db()
    try:
        plate = normalize_plate(plate or '')
        phone = (phone or '').strip()
        found = ClientService(db).find_by_phone(phone) if phone else None
        return _client_json(db, found, plate)
    finally:
        db.close()


def client_search(text, plate):
    _need_clients()
    """«Найти клиента»: по телефону, имени или номеру любой его машины."""
    from services.client_service import ClientService
    from models import Client
    db = _db()
    try:
        text = (text or '').strip()
        if not text:
            return {'rows': [], 'state': 'Введите телефон, имя или номер машины'}
        service = ClientService(db)
        found = service.search(text)
        rows = [{'id': c.id, 'name': c.name or 'без имени', 'phone': format_phone(c.phone) if c.phone else '—',
                 'plates': ', '.join(car.license_plate for car in service.get_client_cars(c.id)) or '—'}
                for c in found]
        return {'rows': rows, 'state': f'Найдено: {len(rows)}' if rows else f'По запросу «{text}» никого не нашлось'}
    finally:
        db.close()


def client_pick(client_id, plate):
    _need_clients()
    from models import Client
    db = _db()
    try:
        client = db.query(Client).filter(Client.id == _int(client_id, 'Клиент')).first()
        if client is None:
            raise ApiError('Клиент не найден')
        return _client_json(db, client, normalize_plate(plate or ''))
    finally:
        db.close()


def set_car(order_id, body):
    """Марка и модель машины из открытого наряда (02.12.2026)."""
    from services.order_service import OrderService
    from webui.api import _order_json, _order
    db = _db()
    try:
        order = _order(db, _int(order_id, 'Наряд'))
        if order.car is None:
            raise ApiError('У наряда нет машины')
        try:
            OrderService.set_car_title(order.car, body.get('brand'), body.get('model'))
        except ValueError as e:
            raise ApiError(str(e))
        db.commit()
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def car_models(brand):
    from services import car_catalog
    db = _db()
    try:
        models = car_catalog.models(db, brand or '')
        return {'models': models, 'ru': car_catalog.model_labels(brand or '', models)}
    finally:
        db.close()


def car_brands():
    from services.order_service import OrderService
    db = _db()
    try:
        from services import car_catalog
        return {'brands': OrderService(db).car_brands(), 'ru': car_catalog.ru_labels()}
    finally:
        db.close()


def set_client(order_id, body):
    """«+ Клиент» / «Сменить клиента» в открытом наряде (02.12.2026)."""
    _need_clients()
    from services.order_service import OrderService
    from webui.api import _order_json, _order
    db = _db()
    try:
        cid = body.get('client_id')
        cid = int(cid) if str(cid or '').isdigit() else None
        try:
            order = OrderService(db).set_client(_int(order_id, 'Наряд'), client_id=cid,
                                                name=body.get('name'), phone=body.get('phone'))
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def create(body):
    """«Создать наряд» — те же проверки и шаги, что в create_new_order старого экрана."""
    from models import Client
    from services.order_service import OrderService
    from services.live_queue_service import LiveQueueService
    db = _db()
    try:
        _need_shift(db)
        license = normalize_plate(body.get('plate') or '')
        if not license:
            raise ApiError('Введите номер автомобиля')
        enabled = directions.enabled(db)
        chosen = [d for d in (body.get('directions') or []) if d in enabled]
        if len(enabled) == 1 and not body.get('directions'):
            chosen = list(enabled)
        if not chosen:
            raise ApiError('Отметьте, на что приехал: шиномонтаж или мойка')
        from services import vehicle_classes
        vehicle_type = body.get('vehicle_type') if body.get('vehicle_type') in vehicle_classes.keys(db) else 'car'
        wash_class = body.get('wash_class') if body.get('wash_class') in vehicle_classes.keys(db, directions.WASH) else None
        if vehicle_classes.is_common(db) and wash_class is None and vehicle_type == body.get('vehicle_type'):
            wash_class = vehicle_type
        if directions.WASH in chosen and not wash_class:
            raise ApiError('Для мойки выберите класс машины')
        diameter = body.get('diameter') if body.get('diameter') in DIAMETERS else ''
        if directions.TIRE in chosen and not diameter:
            raise ApiError('Заполните диаметр колеса')
        performers = []
        if directions.tire_assign(db) and directions.TIRE in enabled:
            found, _on_shift = _people(db, directions.TIRE)
            allowed = {p.id for p in found[:8]}
            performers = [int(p) for p in body.get('performers') or [] if str(p).isdigit() and int(p) in allowed]
            if allowed and directions.TIRE in chosen and not performers:
                raise ApiError('Отметьте, кто будет делать шиномонтаж')
        # Марку добавили — она обязательна, модель нет (02.12.2026)
        if 'car_brand' in body and not str(body.get('car_brand') or '').strip():
            raise ApiError('Впишите марку машины или уберите «Марку и модель»')
        wheels = {'assembled': True, 'tires': False}.get(body.get('wheels'))
        name = (body.get('client_name') or '').strip() or None
        phone = (body.get('client_phone') or '').strip() or None
        client_id = body.get('client_id')
        client_id = int(client_id) if str(client_id or '').isdigit() else None
        # «Старт» (01.12.2026): наряд обезличен — без клиента и его истории
        from services import tariff
        from services import car_catalog
        if not tariff.allowed(db, 'clients'):
            name = phone = client_id = None
        # Правили телефон после выбора клиента — выбранный мог перестать подходить
        if client_id is not None and phone:
            current = db.query(Client).filter(Client.id == client_id).first()
            if current is None or normalize_phone(current.phone) != normalize_phone(phone):
                client_id = None
        service = OrderService(db)
        try:
            order = service.create_order(license, diameter, vehicle_type, client_name=name, client_phone=phone,
                                         client_id=client_id, wheels_assembled=wheels, directions=chosen,
                                         wash_class=wash_class,
                                         create_client=tariff.allowed(db, 'clients'),
                                         car_brand=body.get('car_brand') if 'car_brand' in body else None,
                                         car_model=body.get('car_model'))
            if performers:
                service.set_order_masters(order.id, performers)
            # Машина встаёт на пост: без номера поста программа считала бы
            # его свободным и позвала бы туда очередь
            queue = LiveQueueService(db)
            if queue.enabled() and directions.TIRE in chosen:
                if 'start' not in body:
                    order.post_number = queue.first_free_post()
                if wheels is not None:
                    order.package_minutes = queue.package_minutes(wheels)
                db.commit()
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(str(e))
        arrival = _PENDING.pop(int(body['arrival_id']), None) if str(body.get('arrival_id') or '').isdigit() else None
        if arrival is not None:
            from services.arrival_service import ArrivalService
            ArrivalService(db).attach(order, arrival.get('photo'))
            _arrival_done(arrival['id'], order.id)
        # С чего начинаем и на каком посту (03.12.2026). Приехал и на то и на
        # другое — второй пост займём, когда машину переведут
        begin = body.get('start') if body.get('start') in chosen else chosen[0]
        result = {'id': order.id, 'direction': begin}
        if 'start' in body and begin != directions.WASH and order.wash_post_number:
            order.wash_post_number = None
            db.commit()
        if body.get('start') in chosen and str(body.get('post') or '').isdigit():
            from webui import api
            try:
                api.set_post(order.id, begin, body['post'])
            except ApiError as e:
                result['message'] = f'Наряд создан. {e}'
        return result
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Машина с телефона (ui/main_window.py → orders_tab.open_arrival)
# ---------------------------------------------------------------------------

_PENDING = {}      # id → машина с телефона, которую цех ещё не разобрал
_SEEN = set()      # уже показанные: второй раз окно не открываем
_LOCK = threading.Lock()


def _arrival_done(arrival_id, order_id=None):
    """Сказать серверу, что машина разобрана, — в фоне: связь бывает медленной."""
    def worker():
        from services.arrival_service import ArrivalService
        db = _db()
        try:
            ArrivalService(db).done(arrival_id, order_id)
        finally:
            db.close()
    threading.Thread(target=worker, daemon=True).start()


def waiting_car():
    """Машина с телефона, которую ещё не открывали: о ней говорит любой раздел."""
    from services import phone_desk
    for key, plate in sorted(phone_desk.waiting().items()):
        if key not in _SEEN:
            return {'id': key, 'plate': plate}
    return None


def arrivals():
    """Новые машины с телефона — страница спрашивает, как только о них узнали."""
    from services import phone_desk
    from services.sync_service import SyncService
    from services.arrival_service import ArrivalService
    from services.shift_service import ShiftService
    db = _db()
    try:
        try:
            if not SyncService(db).is_enabled() or ShiftService(db).get_current_shift() is None:
                return {'arrivals': []}
            found = ArrivalService(db).pending()
            phone_desk.set_waiting(found)
        except Exception as e:
            db.rollback()
            log.warning(f'Машины с телефона не получены: {e}')
            return {'arrivals': []}
        with _LOCK:
            fresh = []
            for item in found:
                _PENDING.setdefault(item['id'], item)
                if item['id'] not in _SEEN:
                    fresh.append({'id': item['id'], 'plate': item.get('plate') or ''})
        return {'arrivals': fresh}
    finally:
        db.close()


def arrival_open(arrival_id):
    """
    Показали машину: записан на сегодня — наряд сразу по записи (как
    _open_booked_arrival), иначе страница откроет окно создания.
    """
    arrival_id = _int(arrival_id)
    with _LOCK:
        _SEEN.add(arrival_id)
        arrival = _PENDING.get(arrival_id)
    if arrival is None:
        raise ApiError('Машина с телефона уже разобрана')
    order_id = _booked_arrival(arrival)
    if order_id:
        _PENDING.pop(arrival_id, None)
    return {'order_id': order_id, 'plate': normalize_plate(arrival.get('plate') or '')}


def _booked_arrival(arrival):
    """Номер есть в сегодняшней записи шиномонтажа — «приехал» и наряд по записи."""
    from models import Appointment
    from services.booking_gateway import get_booking
    from services.live_queue_service import LiveQueueService
    from services.arrival_service import ArrivalService
    plate = normalize_plate(arrival.get('plate') or '')
    if not plate:
        return None
    db = _db()
    try:
        if not directions.TIRE in directions.enabled(db):
            return None
        from services.shift_service import ShiftService
        if ShiftService(db).get_current_shift() is None:
            return None
        today = get_moscow_time().date()
        booked = None
        for row in db.query(Appointment).filter(Appointment.status == Appointment.STATUS_SCHEDULED).all():
            when = as_naive(row.scheduled_at)
            if (when is not None and when.date() == today and (row.direction or 'tire') == 'tire'
                    and normalize_plate(row.license_plate or '') == plate):
                booked = row
                break
        if booked is None:
            return None
        queue = LiveQueueService(db)
        if not queue.booking_diameter(booked):
            return None
        try:
            booking = get_booking(db)
            booking.mark_arrived(booking.key_of(booked))
            order = queue.open_booking_order(booked)
        except Exception as e:
            db.rollback()
            log.warning(f'Машина с телефона по записи не открылась: {e}')
            return None
        ArrivalService(db).attach(order, arrival.get('photo'))
        _arrival_done(arrival['id'], order.id)
        return order.id
    finally:
        db.close()


def arrival_photo(arrival_id):
    """Снимок машины с телефона — только свой файл arrival_<номер>.jpg."""
    from services.arrival_service import covers_dir
    from webui.calendar_api import _thumb
    arrival = _PENDING.get(_int(arrival_id))
    if arrival is None:
        raise ApiError('Снимка нет')
    path = os.path.join(covers_dir(), f"arrival_{int(arrival['id'])}.jpg")
    src = _thumb(path, 640, 480) if os.path.isfile(path) else None
    if not src:
        raise ApiError('Снимка нет')
    return {'src': src}


def arrival_dismiss(arrival_id):
    """Закрыли окно, не создав наряд, — машина снимается."""
    arrival_id = _int(arrival_id)
    with _LOCK:
        _SEEN.add(arrival_id)
        arrival = _PENDING.pop(arrival_id, None)
    if arrival is not None:
        _arrival_done(arrival_id, None)
    return {'ok': True}


# ---------------------------------------------------------------------------
# Наряд: обложка, рекомендации, скидка на диски, автосохранение
# ---------------------------------------------------------------------------

def cover(order_id):
    """Обложка наряда крупно — только файл обложки этого наряда."""
    from services.arrival_service import cover_file
    from webui.calendar_api import _thumb
    db = _db()
    try:
        order = _order(db, order_id)
        path = cover_file(order, db)
        src = _thumb(path, 1600, 1200) if path else None
        if not src:
            raise ApiError('Снимка нет')
        return {'src': src, 'title': f'Наряд №{order.id} · {order.car.license_plate if order.car else ""}'}
    finally:
        db.close()


def recommendations(order_id, text):
    """Рекомендации для клиента — сохраняются, когда ушли из поля (как focus_out)."""
    db = _db()
    try:
        order = _order(db, order_id)
        text = str(text or '').strip()[:2000]
        if text == (order.recommendations or ''):
            return {'ok': True}
        if not _shift_on(db):
            raise ApiError(SHIFT_CLOSED)
        order.recommendations = text or None
        try:
            db.commit()
        except Exception as e:
            db.rollback()
            log.error(f'Ошибка сохранения рекомендаций: {e}')
            raise ApiError('Рекомендации не сохранились')
        return {'ok': True, 'message': 'Рекомендации сохранены'}
    finally:
        db.close()


def _shift_on(db):
    from services.shift_service import ShiftService
    return ShiftService(db).get_current_shift() is not None


def rim_discount(order_id, percent):
    """Скидка на диски — только правка литого диска, только шиномонтаж."""
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        if directions.TIRE not in directions.parse(order.directions):
            raise ApiError('Скидка на диски — у шиномонтажа')
        percent = _int(percent, 'Скидка')
        from services import discount_limits
        try:
            discount_limits.check(percent, *discount_limits.limits(db))
        except ValueError as e:
            raise ApiError(str(e))
        OrderService(db).update_rim_discount(order.id, percent)
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def autosave(order_id):
    """
    Отложенное сохранение состава (как schedule_autosave): время очереди не
    занижается, если забыли «Сохранить». Отсчёт на посту не запускает;
    смена закрыта — молча ничего.
    """
    from services.order_service import OrderService
    db = _db()
    try:
        order = _order(db, order_id)
        if order.status != 'paid' and _shift_on(db):
            try:
                OrderService(db).save_order_composition(order.id)
            except Exception as e:
                db.rollback()
                log.error(f'Автосохранение наряда не удалось: {e}')
            db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Кто делал, администратор наряда
# ---------------------------------------------------------------------------

def item_who(order_id, item_id, ids):
    """
    «Кто делал» у строки (как choose_item_employee): продал — один человек,
    мойку и шиномонтаж с выбором мастеров делят выбранные; пусто — как в наряде.
    """
    from models import WorkOrderItem, Employee
    from services.order_service import OrderService
    db = _db()
    try:
        order = _open_order(db, order_id)
        item = db.query(WorkOrderItem).filter(WorkOrderItem.id == _int(item_id, 'Строка'),
                                              WorkOrderItem.work_order_id == order.id).first()
        if item is None:
            raise ApiError('Строка не найдена')
        if getattr(item, 'partner_task_uid', None):
            raise ApiError('У работы партнёра — свои статусы, в её карточке')
        known = {e.id for e in db.query(Employee).all()}
        ids = [int(i) for i in ids or [] if str(i).isdigit() and int(i) in known]
        direction = item.direction or 'tire'
        service = OrderService(db)
        if direction == directions.SHOP:
            if not directions.shop_pay_on(db):
                raise ApiError('Процент с продаж выключен — продавца не выбирают')
            if len(ids) != 1:
                raise ApiError('Выберите, кто продал')
            service.set_item_employee(item.id, ids[0])
        elif direction == directions.WASH or directions.tire_assign(db):
            service.set_item_executors(item.id, ids)
        else:
            raise ApiError('Шиномонтаж делят мастера наряда')
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


def admins():
    from services.salary_service import SalaryService
    db = _db()
    try:
        return {'people': [{'id': a.id, 'name': a.title} for a in SalaryService(db).admins_on_shift()]}
    finally:
        db.close()


def set_admin(order_id, direction, employee_id):
    """Двое администраторов и больше — чей наряд (как choose_order_admin)."""
    from services.order_service import OrderService
    from services.salary_service import SalaryService
    db = _db()
    try:
        order = _open_order(db, order_id)
        if direction not in (directions.TIRE, directions.WASH, directions.SHOP):
            raise ApiError('Непонятное направление')
        people = {a.id for a in SalaryService(db).admins_on_shift()}
        if not people:
            raise ApiError('Администраторов на смене нет')
        who = _int(employee_id, 'Администратор')
        if who not in people:
            raise ApiError('Этот сотрудник — не администратор на смене')
        OrderService(db).set_order_admin(order.id, direction, who)
        db.refresh(order)
        return _order_json(db, order)
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Товар из магазина (как ShopPicker в ui/shop_tab.py)
# ---------------------------------------------------------------------------

def shop_add(order_id, card_id, quantity, seller_id=None):
    from models.stock import StockItem
    from services.order_service import OrderService
    from services.stock_service import StockError
    db = _db()
    try:
        order = _open_order(db, order_id)
        if not directions.shop_on(db):
            raise ApiError('Магазин выключен — включите его в Настройках')
        card = db.query(StockItem).filter(StockItem.id == _int(card_id, 'Товар')).first()
        if card is None or card.is_active is False or card.direction != directions.SHOP:
            raise ApiError('Выберите товар в списке')
        seller = None
        if directions.shop_pay_on(db):
            found, _on = _people(db)
            seller = _int(seller_id, 'Кто продал') if str(seller_id or '').isdigit() else None
            if seller not in {p.id for p in found}:
                raise ApiError('Выберите, кто продал')
        qty = max(1, min(999, _int(quantity or 1, 'Сколько')))
        try:
            OrderService(db).add_service_to_order(order.id, card.service_id, employee_id=seller, quantity=qty)
        except (StockError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        db.refresh(order)
        result = _order_json(db, order)
        result['message'] = f'Добавлено: {card.name} × {qty}'
        return result
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Меню «Ещё»: готово клиенту, фото мастеров, удалить
# ---------------------------------------------------------------------------

def tell_ready(order_id):
    """«Сообщить, что готово» — в Телеграм или браузер; не вышло — позвонить (как tell_ready)."""
    from services.sync_service import SyncService
    db = _db()
    try:
        order = _order(db, order_id)
        if order.client is None:
            raise ApiError('В наряде нет клиента')
        try:
            ok, how = SyncService(db).tell_ready(order)
        except Exception as e:
            ok, how = False, str(e)
        if not ok:
            phone = format_phone(order.client.phone) if order.client.phone else '—'
            text = f'{how}: {phone}' if 'позвоните' in str(how).lower() else f'{how}. Позвоните клиенту: {phone}'
            return {'ok': False, 'message': text}
        where = {'telegram': 'в Телеграм', 'webpush': 'уведомлением в браузере'}.get(how, '')
        order.client_told_at = get_moscow_time()
        db.commit()
        db.refresh(order)
        result = _order_json(db, order)
        result.update(ok=True, message=f'Клиенту сообщили {where}, что машина готова'.replace('  ', ' '))
        return result
    finally:
        db.close()


def photos(order_id):
    """Фото от мастеров: что прислали и куда ушло (как PhotoDialog.load)."""
    from services.sync_service import SyncService
    db = _db()
    try:
        order = _order(db, order_id)
        sync = SyncService(db)
        if not sync.is_enabled():
            return {'enabled': False, 'rows': [], 'state': 'Обмен с сервером не настроен'}
        try:
            found = sync.order_photos(order.id)
        except Exception as e:
            return {'enabled': True, 'rows': [], 'state': f'Не удалось получить список: {e}'}
        rows = []
        for item in found or []:
            if item.get('sent_at'):
                where = {'telegram': 'в Телеграм', 'webpush': 'в браузер'}.get(item.get('channel'), 'да')
            else:
                where = item.get('error') or 'не отправлено'
            comment = item.get('comment') or ''
            if item.get('media') == 'video':
                comment = 'Видео' + (f' · {comment}' if comment else '')
            rows.append({'when': (item.get('created_at') or '')[11:16], 'who': item.get('author') or '—',
                         'comment': comment, 'where': where})
        return {'enabled': True, 'rows': rows,
                'state': f'Снимков и видео: {len(rows)}' if rows else 'По этому наряду фотографий пока нет'}
    finally:
        db.close()


def delete(order_id):
    """«Удалить наряд» — только черновик, с подтверждением на странице (как delete_order)."""
    from services.order_service import OrderService
    db = _db()
    try:
        order = _order(db, order_id)
        _need_shift(db)
        if order.status != 'draft':
            raise ApiError('Нельзя удалить наряд в работе или оплаченный. Можно удалять только черновики.')
        from services.tire_storage_service import lying
        kits = lying(db, [i.storage_id for i in order.items])
        if kits:
            raise ApiError(f'По этому наряду на хранении лежит комплект №{kits[0].id}. Сначала выдайте его: '
                           '«Ещё» → «Выдать с хранения»')
        try:
            ok, message = OrderService(db).hard_delete_unpaid_order(order.id)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось удалить наряд: {e}')
        if not ok:
            raise ApiError(message)
        return {'ok': True, 'message': message}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Оплата: проверки до окна, просмотр чека, QR для отзыва (ui/order_screen/payment.py)
# ---------------------------------------------------------------------------

def pay_check(order_id):
    """
    Что проверял старый «Пробить» до окна оплаты — в том же порядке; fix —
    что открыть, чтобы поправить.
    """
    from services.order_service import OrderService
    from services.salary_service import SalaryService
    db = _db()
    try:
        order = _order(db, order_id)
        if order.status == 'paid':
            raise ApiError('Наряд уже оплачен')
        if not _shift_on(db):
            raise ApiError('Смена закрыта. Откройте смену: наряд проводится в той смене, в которой закрыли машину.')
        salary = SalaryService(db)
        problem, fix = None, None
        if not order.employee_ids and salary._work_of(order.id):
            problem, fix = 'В наряде нет мастеров — отметьте, кто делал шиномонтаж, и нажмите «Пробить» ещё раз', 'tire'
        elif salary.unassigned_wash(order.id):
            problem = 'Выберите, кто делал: ' + ', '.join(salary.unassigned_wash(order.id))
            fix = 'wash'
        elif salary.unpriced_partners(order.id):
            problem = ('Нет цены партнёра: ' + ', '.join(salary.unpriced_partners(order.id))
                       + '. Согласуйте цену с партнёром и впишите её в работе (щелчок по строке).')
        elif salary.missing_admins(order.id):
            problem = ('Администраторов на смене несколько — выберите, чей наряд: '
                       + ', '.join(salary.missing_admins(order.id)).lower() + ' («Админ ▾» в блоке)')
        elif salary.unsold_shop(order.id):
            problem = 'Выберите, кто продал: ' + ', '.join(salary.unsold_shop(order.id)) + ' («Продал» в блоке магазина)'
        total = OrderService(db).calculate_total(order.id)
        deposit = None
        if order.counterparty_uid:
            from services.deposit_service import DepositService, money
            try:
                party = DepositService(db).party(order.counterparty_uid)
                have = DepositService(db).balance(party.uid)
                deposit = {'name': party.name, 'balance': have, 'balance_text': money(have)}
            except Exception:
                deposit = None
        from services import payment_methods as pm
        methods = [{'id': m['id'], 'name': m['name'], 'kind': m['kind'], 'fee_pct': m['fee_pct'],
                    'fee_rub': m['fee_rub'], 'ask_ref': m['ask_ref'], 'default': m['default']}
                   for m in pm.for_payment(db, (order.directions or 'tire').split(',')[0])]
        return {'methods': methods, 'deposit': deposit, 'ok': problem is None, 'problem': problem, 'fix': fix,
                'total': round(total, 2),
                'review': bool(order.client_id) and _review_on(db),
                'review_qr': _review_on(db), 'plate': order.car.license_plate if order.car else '—'}
    finally:
        db.close()


def receipt_preview(order_id):
    """«Просмотр» — чек A4 открывается на этом компьютере (в тестах — только файл)."""
    from services.order_service import OrderService
    from services.print_service import PrintService
    db = _db()
    try:
        order = _order(db, order_id)
        service = OrderService(db)
        try:
            path = PrintService().generate_receipt(order, service.get_order_items(order.id),
                                                   service.calculate_total(order.id))
        except Exception as e:
            raise ApiError(f'Чек не сформировался: {e}')
        if os.environ.get('TIRE_NO_PRINT') != '1':
            try:
                os.startfile(path)
            except Exception as e:
                raise ApiError(f'Чек сохранён, но не открылся: {e}')
        return {'ok': True, 'message': 'Чек открыт для просмотра'}
    finally:
        db.close()


REVIEW_URL_KEY = 'review_page_url'


def _review_on(db):
    """Отзывы — в тарифе вместе с кабинетом клиента (30.11.2026)."""
    from services import tariff
    return tariff.allowed(db, 'cabinet')


def review_qr():
    """
    QR для отзыва — показать клиенту (как ui/review_qr.py): адрес страницы
    у сервера; нет связи — по прошлому адресу.
    """
    from services.settings_service import SettingsService
    from services.sync_service import SyncService
    from services.company_service import get_company
    db = _db()
    try:
        settings = SettingsService(db)
        from services import tariff
        if not tariff.allowed(db, 'cabinet'):
            raise ApiError(f'QR для отзыва нет в вашем тарифе. {tariff.lock_text(db, "cabinet")}')
        try:
            answer = SyncService(db)._call('GET', '/sync/review-link')
            if answer.get('closed'):
                raise ApiError(answer['closed'])
            url = answer.get('url')
            if url:
                settings.set(REVIEW_URL_KEY, url)
            has_links = bool(answer.get('has_links'))
        except ApiError:
            raise
        except Exception:
            url = settings.get(REVIEW_URL_KEY)
            has_links = bool(url)
        if not url:
            raise ApiError('Нет связи с сервером, а адреса страницы отзыва программа ещё не знает. '
                           'Проверьте обмен (Настройки → «Связь»).')
        if not has_links:
            raise ApiError('Ссылки на отзывы не вписаны: дашборд → «Оформление» → «Ссылки на отзывы».')
        name = get_company(db).name or ''
        return {'matrix': _qr(url), 'title': f'Спасибо, что заехали{" в «" + name + "»" if name else ""}!'}
    finally:
        db.close()
