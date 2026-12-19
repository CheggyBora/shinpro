"""
Раздел «Хранение шин» в новом виде: приём на хранение с оплатой (наряд,
чек, акт приёма, наклейка, «отвезти на склад»), список комплектов с умным
поиском, сроки (на исходе / вышел), выдача с актом, заказ со склада,
«Надо отвезти на склад» → «Отвезли», «Едут со склада» → «Приехало».

Проверяют и записывают services (TireStorageService, OrderService,
CalendarService, LabelService, PrintService, telegram_outbox). Акты приёма
и выдачи — services/storage_acts.py: тот же документ, что печатал старый
экран (старые экраны убраны 18.12.2026).
"""
import os
from datetime import timedelta

from models import TireStorage
from utils import as_naive, format_phone, get_moscow_time, normalize_plate
from webui.api import ApiError, _db

STORAGE_TYPES = ['Шины', 'Шины с дисками']
WHEEL_TYPES = ['Литые', 'Штампованные']
DIAMETERS = [f'R{n}' for n in range(13, 25)]
METHODS = {'cash': 'Наличные', 'card': 'Безналичный расчёт'}
EXPIRING_DAYS = 30     # «Истекает хранение» — как кнопка старого экрана
WARN_DAYS = 14         # жёлтым в списке, если до конца срока столько или меньше

# Главное окно ставит сюда «хранение поменялось» (как в booking_api)
on_changed = None


def _changed(what='storage'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _rub(value):
    return f'{int(float(value or 0)):,}'.replace(',', ' ') + ' ₽'


def _price(db, storage):
    from services.tire_storage_service import TireStorageService
    return TireStorageService(db).price_of(storage)


def _sum(value):
    """Вписанная сумма хранения; пусто — None, берём прайс."""
    from utils import money_round
    text = str(value if value is not None else '').replace(' ', '').replace('\xa0', '').replace('₽', '').replace(',', '.')
    if not text:
        return None
    try:
        price = float(text)
    except ValueError:
        raise ApiError('Сумма — числом')
    if not 0 <= price < 10_000_000:
        raise ApiError('Сумма хранения — от нуля')
    return money_round(price)


def _dt(moment, fmt='%d.%m.%Y %H:%M'):
    return as_naive(moment).strftime(fmt) if moment else '—'


def _set(db, storage_id):
    from services.tire_storage_service import TireStorageService
    try:
        storage = TireStorageService(db).get_storage_by_id(int(storage_id))
    except (TypeError, ValueError):
        storage = None
    if storage is None:
        raise ApiError('Комплект не найден')
    return storage


def _who(storage):
    return ' · '.join(x for x in (storage.client_name,
                                  format_phone(storage.client_phone) if storage.client_phone else '') if x)


def _no_print():
    return os.environ.get('TIRE_NO_PRINT') == '1'


def _print(path):
    """На принтер; не вышло — открыть файл (как старый экран). True — ушло на печать."""
    import platform
    from logger import log
    if _no_print():
        return False
    if platform.system() == 'Windows':
        try:
            os.startfile(os.path.abspath(path), 'print')
            return True
        except Exception as e:
            log.error(f'Хранение: автопечать не сработала ({path}): {e}')
        try:
            os.startfile(os.path.abspath(path))
        except Exception as e:
            log.error(f'Хранение: не удалось открыть {path}: {e}')
        return False
    try:
        import subprocess
        subprocess.run(['lp', path], check=True)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Строки списка — как _fill_tree старого экрана
# ---------------------------------------------------------------------------

def _status(storage):
    if storage.status != 'stored':
        return 'Выдан'
    if storage.delivery_state == 'ordered':
        return ('Едет к ' + as_naive(storage.delivery_for).strftime('%d.%m')) if storage.delivery_for \
            else 'Едет со склада'
    if storage.delivery_state == 'arrived':
        return 'Привезли'
    if storage.warehouse_state == 'to_send':
        return 'Отвезти на склад'
    return 'На хранении'


def _tone(storage, now):
    """Выдан — серым; срок вышел — красным; на исходе (≤ 14 дней) — жёлтым."""
    if storage.status == 'released':
        return 'released'
    if storage.expires_at:
        left = (as_naive(storage.expires_at) - now).days
        if left < 0:
            return 'overdue'
        if left <= WARN_DAYS:
            return 'expiring'
    return ''


def _row(storage, now, price):
    from services.calendar_service import storage_title
    from services import tire_sizes
    return {'id': storage.id, 'plate': storage.car_number, 'type': storage.storage_type,
            'diameter': tire_sizes.label(storage) or storage.diameter, 'brand': storage.brand or '—', 'price': _rub(price),
            'accepted': _dt(storage.accepted_date), 'until': _dt(storage.expires_at, '%d.%m.%Y'),
            'status': _status(storage), 'released': _dt(storage.released_date) if storage.released_date else '—',
            'tone': _tone(storage, now), 'stored': storage.status == 'stored',
            'title': storage_title(storage), 'who': _who(storage)}


def _counts(service):
    return {'transit': len(service.in_transit()), 'to_warehouse': len(service.to_warehouse())}


def sets(query='', expiring=False):
    """Все комплекты или найденные «что помню»; expiring — у кого срок на исходе или вышел."""
    from services import directions
    from services.label_service import LabelService
    from services.tire_storage_service import TireStorageService
    db = _db()
    try:
        service = TireStorageService(db)
        query = (query or '').strip()
        try:
            if expiring:
                rows = service.expiring(days=EXPIRING_DAYS)
                query = ''
            else:
                rows = service.search(query)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось найти: {e}')
        now = as_naive(get_moscow_time())
        prices = service.prices_of(rows)
        result = [_row(r, now, prices[r.id]) for r in rows]
        if expiring:
            status = (f'Срок кончается в ближайшие {EXPIRING_DAYS} дней или уже вышел: {len(result)}' if result
                      else f'В ближайшие {EXPIRING_DAYS} дней срок ни у кого не кончается')
        elif query:
            status = f'Найдено: {len(result)}' if result else f'По запросу «{query}» ничего не нашлось'
        else:
            stored = sum(1 for r in rows if r.status == 'stored')
            status = f'На хранении: {stored} · всего: {len(result)}' if result else 'Комплектов пока нет'
        enabled = [d for d in directions.enabled(db) if d in (directions.TIRE, directions.WASH)]
        return {'sets': result, 'query': query, 'expiring': bool(expiring), 'status': status,
                'found': bool(result), 'counts': _counts(service), 'enabled': enabled,
                'label_enabled': LabelService(db).is_enabled(), 'photo_on': _photo_on(db)}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Приём на хранение
# ---------------------------------------------------------------------------

def form(order_id=None):
    """Списки для формы, цены по диаметрам, «отвезти» по умолчанию — завтра; из наряда — заполнено."""
    from services.label_service import LabelService
    from services.tire_storage_service import TireStorageService
    from services import vehicle_classes
    db = _db()
    try:
        service = TireStorageService(db)
        result = {'storage_types': STORAGE_TYPES, 'wheel_types': WHEEL_TYPES, 'diameters': DIAMETERS,
                  'vehicle_types': vehicle_classes.options(db),
                  'prices': {d: int(service.calculate_price(d)) for d in DIAMETERS},
                  'warehouse_day': (as_naive(get_moscow_time()) + timedelta(days=1)).date().isoformat(),
                  'label_enabled': LabelService(db).is_enabled(), 'prefill': None}
        if order_id:
            result['prefill'] = _from_order(db, order_id)
        return result
    finally:
        db.close()


def _class_of(db, vehicle, wash):
    """Действующий класс машины: прежний или убранный — в ближайший (03.12.2026)."""
    from services import vehicle_classes
    return vehicle_classes.pair(db, vehicle, None, wash)[0]


def _from_order(db, order_id):
    """Как prefill_accept старого экрана: номер, клиент, телефон, транспорт, диаметр."""
    from services import OrderService
    order = OrderService(db).get_order_by_id(int(order_id))
    if order is None or order.car is None:
        raise ApiError(f'Наряд №{order_id} не найден')
    client = order.client
    return {'order_id': order.id, 'plate': order.car.license_plate,
            # Наряд ещё не пробит — хранение строкой в него, платят вместе (04.12.2026)
            'open': order.status != 'paid' and 'tire' in (order.directions or 'tire').split(','),
            'name': (client.name or '') if client else '',
            'phone': format_phone(client.phone) if client and client.phone else '',
            'client_id': client.id if client else None,
            'vehicle': _class_of(db, order.vehicle_type, order.wash_class),
            'diameter': order.wheel_diameter if order.wheel_diameter in DIAMETERS else None,
            **_remembered(db, order.car.license_plate, order.car)}


def _remembered(db, plate, car=None):
    """
    Что помним о машине для приёмки (02.12.2026): размер шин, тип хранения,
    диски — с прошлого комплекта или из машины; и прошлые комплекты списком.
    """
    from services import tire_sizes
    rows = db.query(TireStorage).filter(TireStorage.car_number == plate)         .order_by(TireStorage.accepted_date.desc()).limit(10).all()
    last = rows[0] if rows else None
    sizes = tire_sizes.load(car.tire_sizes) if car is not None else []
    if not sizes and last is not None:
        sizes = tire_sizes.load(last.sizes)
    history = [{'id': r.id, 'when': _dt(r.accepted_date, '%d.%m.%Y'),
                'size': tire_sizes.label(r) or '—', 'type': r.storage_type,
                'brand': r.brand or '', 'stored': r.status == 'stored'} for r in rows]
    return {'sizes': [{'size': x['size'], 'qty': x.get('qty') or '', 'brand': x.get('brand') or ''}
                      for x in sizes],
            'storage_type': last.storage_type if last is not None else None,
            'wheel_type': last.wheel_type if last is not None else None,
            'history': history}


def lookup(plate):
    """
    Вписали номер — что о машине уже известно (02.12.2026): владелец,
    телефон, транспорт, размер шин и прошлые комплекты.
    Ничего не нашли — found: False, форма остаётся как есть.
    """
    from models import Car
    plate = normalize_plate(plate or '')
    if len(plate) < 4:
        return {'found': False}
    db = _db()
    try:
        car = db.query(Car).filter(Car.license_plate == plate).first()
        last = db.query(TireStorage).filter(TireStorage.car_number == plate)             .order_by(TireStorage.accepted_date.desc()).first()
        if car is None and last is None:
            return {'found': False, 'plate': plate}
        client = car.client if car is not None else None
        name = (client.name if client else None) or (last.client_name if last else None) or ''
        phone = (client.phone if client else None) or (last.client_phone if last else None) or ''
        vehicle = (car.vehicle_type if car is not None else None) or (last.vehicle_type if last else None)
        result = {'found': True, 'plate': plate, 'client_id': client.id if client else None,
                  'name': name, 'phone': format_phone(phone) if phone else '',
                  'vehicle': _class_of(db, vehicle, car.wash_class if car is not None else None) if vehicle else None,
                  'car_title': car.title if car is not None else '',
                  'diameter': car.wheel_diameter if car is not None and car.wheel_diameter in DIAMETERS else None}
        result.update(_remembered(db, plate, car))
        return result
    finally:
        db.close()


def from_order(order_id):
    db = _db()
    try:
        return _from_order(db, order_id)
    finally:
        db.close()


def _clean(body):
    """Поля формы → значения как в старом экране; ошибки — понятным текстом."""
    from services.calendar_service import TaskError, parse_day
    plate = normalize_plate(body.get('plate') or '')
    if not plate:
        raise ApiError('Введите номер автомобиля')
    storage_type = body.get('storage_type') or 'Шины'
    if storage_type not in STORAGE_TYPES:
        raise ApiError('Тип хранения: выберите из списка')
    from services import tire_sizes
    # Размер строками (02.12.2026); старый вид формы — один диаметр
    if body.get('sizes'):
        try:
            sizes = tire_sizes.clean(body.get('sizes'))
        except ValueError as e:
            raise ApiError(str(e))
        diameter = tire_sizes.max_diameter(sizes)
    else:
        sizes = None
        diameter = body.get('diameter') or 'R16'
    if diameter not in DIAMETERS:
        raise ApiError('Диаметр: выберите из списка')
    wheel_type = None
    if storage_type == 'Шины с дисками':
        wheel_type = body.get('wheel_type') or 'Литые'
        if wheel_type not in WHEEL_TYPES:
            raise ApiError('Тип дисков: выберите из списка')
    warehouse_text = str(body.get('warehouse_day') or '').strip()
    try:
        warehouse_day = parse_day(warehouse_text) if warehouse_text else None
    except TaskError as e:
        raise ApiError(str(e))
    try:
        client_id = int(body['client_id']) if body.get('client_id') else None
    except (TypeError, ValueError):
        client_id = None
    text = lambda key, size: str(body.get(key) or '').strip()[:size]
    brand = text('brand', 100) or (tire_sizes.brands(sizes) or '')[:100] if sizes else text('brand', 100)
    return {'plate': plate, 'storage_type': storage_type,
            'diameter': diameter, 'sizes': sizes, 'wheel_type': wheel_type, 'brand': brand,
            'damage': text('damage', 500), 'wear': text('wear', 100), 'comments': text('comments', 1000),
            'name': text('name', 200), 'phone': text('phone', 50), 'client_id': client_id,
            # Класс проверит создание наряда (vehicle_classes.pair)
            'vehicle': str(body.get('vehicle') or 'car')[:20],
            'price': _sum(body.get('price')), 'warehouse_day': warehouse_day}


def check_accept(body):
    """Перед окном оплаты: номер есть, дата понятна; сумма к оплате."""
    from services.tire_storage_service import TireStorageService
    data = _clean(body or {})
    db = _db()
    try:
        from services import tire_sizes
        price = TireStorageService(db).calculate_price(data['diameter'])
        if data['price'] is not None:
            price = data['price']
        return {'ok': True, 'plate': data['plate'], 'price': int(price), 'price_text': _rub(price),
                'size': tire_sizes.text(data['sizes']) if data['sizes'] else data['diameter'],
                'methods': [[k, v] for k, v in METHODS.items()]}
    finally:
        db.close()


def accept(body):
    """
    «Оплатить»: наряд для статистики (без клиента-заглушки), комплект,
    услуга «Хранение шин» по цене размера, оплата без зарплаты, чек,
    «отвезти на склад» — как accept_storage_with_payment старого экрана.
    """
    from models import Service, WorkOrderItem
    from services import OrderService
    from services.print_service import PrintService
    from services.tire_storage_service import TireStorageService
    from logger import log
    body = body or {}
    method = body.get('method')
    into = body.get('order_id')
    if method not in METHODS and not into:
        raise ApiError('Выберите способ оплаты')
    data = _clean(body)
    db = _db()
    try:
        target = None
        if into:
            # Из открытого наряда: комплект — на склад, цена — строкой в наряд,
            # платят за всё вместе по «Пробить» (решение владельца 04.12.2026)
            from webui.api import _open_order
            target = _open_order(db, into)
            if target.car is None or target.car.license_plate != data['plate']:
                raise ApiError(f'В наряде №{target.id} другая машина. Верните её номер или примите шины '
                               'в разделе «Хранение шин» — без наряда')
        service = TireStorageService(db)
        # Сумму можно выбрать свою (19.12.2026), прайс — чтобы «Контроль» увидел разницу
        list_price = service.calculate_price(data['diameter'])
        price = list_price if data['price'] is None else data['price']
        # Услугу ищем до того, как что-то записали: без неё приёмка не
        # проходит (старый экран отказывал уже после записи комплекта)
        storage_service = db.query(Service).filter(Service.name == 'Хранение шин').first()
        if storage_service is None:
            raise ApiError("Услуга «Хранение шин» не найдена в прайсе. Обратитесь к администратору.")
        try:
            orders = OrderService(db)
            # create_client=False: хранение — не клиент, служебных записей не заводим
            work_order = target or orders.create_order(
                license_plate=data['plate'], wheel_diameter=data['diameter'], vehicle_type=data['vehicle'],
                client_id=data['client_id'], create_client=False)
            storage = service.accept_storage(
                data['plate'], None, data['storage_type'], data['diameter'], data['brand'],
                data['damage'], data['wear'], data['comments'], data['wheel_type'],
                client_id=data['client_id'], client_name=data['name'], client_phone=data['phone'],
                vehicle_type=data['vehicle'], sizes=data['sizes'])
            # Размер запоминаем за машиной — в следующий раз подставится сам
            if data['sizes']:
                from services import tire_sizes
                car = work_order.car
                if car is not None:
                    car.tire_sizes = tire_sizes.dump(data['sizes'])
                    if not car.wheel_diameter:
                        car.wheel_diameter = data['diameter']
            storage.work_order_id = work_order.id
            storage.price = price
            # Зарплаты с хранения нет; общая скидка наряда его не трогает
            db.add(WorkOrderItem(work_order_id=work_order.id, service_id=storage_service.id,
                                 quantity=1, price=price, list_price=list_price or None,
                                 discount_percent=0, no_salary=True,
                                 discount_manual=target is not None,
                                 storage_id=storage.id if target is not None else None))
            if target is None:
                work_order.paid_at = get_moscow_time()
                work_order.payment_method = method
                work_order.total_amount = price
                work_order.status = 'paid'
            db.commit()
            db.refresh(work_order)
            db.refresh(storage)
        except ApiError:
            raise
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            log.error(f'Хранение: приёмка не прошла: {e}')
            raise ApiError(f'Не удалось принять: {e}')
        try:
            if target is None:
                PrintService().generate_receipt(work_order, orders.get_order_items(work_order.id), price)
        except Exception as e:
            log.error(f'Хранение: чек оплаты не собран: {e}')
        # Отвезти на склад — не вышло, приёмка всё равно состоялась
        warehouse = None
        if data['warehouse_day'] is not None:
            try:
                _to_warehouse(db, storage, data['warehouse_day'])
                warehouse = data['warehouse_day'].strftime('%d.%m')
            except Exception as e:
                db.rollback()
                log.error(f'Хранение: «отвезти на склад» не поставлено: {e}')
        _changed()
        return {'ok': True, 'id': storage.id, 'order_id': work_order.id, 'price_text': _rub(price),
                'method_title': METHODS.get(method), 'in_order': target is not None, 'warehouse': warehouse,
                'message': f'Комплект №{storage.id} принят на хранение'}
    finally:
        db.close()


def extend_form(storage_id):
    """Окно «Продлить хранение»: сейчас до какого, цена размера за срок хранения."""
    from services.tire_storage_service import TireStorageService
    db = _db()
    try:
        storage = _set(db, storage_id)
        if storage.status != 'stored':
            raise ApiError('Этот комплект уже выдан')
        service = TireStorageService(db)
        months = service.storage_months() or 6
        return {'id': storage.id, 'plate': storage.car_number, 'who': _who(storage),
                'until': _dt(storage.expires_at, '%d.%m.%Y') if storage.expires_at else 'не задан',
                'months': months, 'price': float(service.calculate_price(storage.diameter) or 0),
                'price_months': months}
    finally:
        db.close()


def extend(storage_id, body):
    """
    «Продлить хранение» (владелец 29.11.2026). Новый срок — от текущего
    (или от сегодня, если уже вышел) на N месяцев либо своя дата. С оплатой —
    оплаченный наряд «Хранение шин» без зарплаты, как при приёме.
    """
    from datetime import datetime as _datetime
    from models import Service, WorkOrderItem
    from services import OrderService
    from services.print_service import PrintService
    from services.tire_storage_service import TireStorageService
    from logger import log
    body = body or {}
    db = _db()
    try:
        storage = _set(db, storage_id)
        if storage.status != 'stored':
            raise ApiError('Этот комплект уже выдан')
        now = as_naive(get_moscow_time())
        base = max(as_naive(storage.expires_at), now) if storage.expires_at else now
        if body.get('until'):
            try:
                until = _datetime.strptime(str(body['until']), '%Y-%m-%d').replace(hour=base.hour, minute=base.minute)
            except ValueError:
                raise ApiError('Дата — как 28.05.2027')
            if until.date() <= now.date():
                raise ApiError('Новый срок — позже сегодняшнего дня')
        else:
            try:
                months = int(body.get('months') or 0)
            except (TypeError, ValueError):
                months = 0
            if not 1 <= months <= 24:
                raise ApiError('На сколько месяцев продлить — от 1 до 24')
            until = base + timedelta(days=30 * months)
        paid = bool(body.get('paid'))
        order = None
        if paid:
            method = body.get('method')
            if method not in METHODS:
                raise ApiError('Выберите способ оплаты')
            try:
                amount = round(float(str(body.get('amount') or '').replace(' ', '').replace(',', '.')), 2)
            except ValueError:
                raise ApiError('Сумма — числом')
            if amount <= 0:
                raise ApiError('Сумма должна быть больше нуля')
            item_service = db.query(Service).filter(Service.name == 'Хранение шин').first()
            if item_service is None:
                raise ApiError("Услуга «Хранение шин» не найдена в прайсе. Обратитесь к администратору.")
        try:
            if paid:
                orders = OrderService(db)
                order = orders.create_order(license_plate=storage.car_number, wheel_diameter=storage.diameter,
                                            vehicle_type=getattr(storage, 'vehicle_type', None) or 'car',
                                            client_id=storage.client_id, create_client=False)
                db.add(WorkOrderItem(work_order_id=order.id, service_id=item_service.id,
                                     quantity=1, price=amount, discount_percent=0))
                db.flush()
                # Оплата без начисления зарплаты — как приёмка на хранение
                order.paid_at = get_moscow_time()
                order.payment_method = method
                order.total_amount = amount
                order.status = 'paid'
                db.commit()
            TireStorageService(db).set_deadline(storage.id, until)
        except ApiError:
            raise
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            log.error(f'Хранение: продление не прошло: {e}')
            raise ApiError(f'Не удалось продлить: {e}')
        if order is not None:
            try:
                PrintService().generate_receipt(order, OrderService(db).get_order_items(order.id), amount)
            except Exception as e:
                log.error(f'Хранение: чек продления не собран: {e}')
        try:
            from services import sync_nudge
            sync_nudge.request('продлили хранение')
        except Exception:
            pass
        _changed()
        tail = f' · оплачено {_rub(amount)}, наряд №{order.id}' if order is not None else ''
        return {'ok': True, 'until': until.strftime('%d.%m.%Y'), 'order_id': order.id if order else None,
                'message': f'Комплект №{storage.id}: хранение до {until:%d.%m.%Y}{tail}'}
    finally:
        db.close()


def _to_warehouse(db, storage, day):
    from services import telegram_outbox
    from services.calendar_service import CalendarService, storage_title
    CalendarService(db).storage_to_warehouse(storage, day, created_by='Цех')
    who = _who(storage)
    telegram_outbox.queue(db, 'storage', f'<b>Отвезти на склад</b>\n{day:%d.%m} · №{storage.id} — '
                                         f'{storage_title(storage)}\n{storage.car_number}'
                          + (f' · {who}' if who else ''))


def _photo_on(db):
    from services.settings_service import SettingsService
    from services import tariff
    return SettingsService(db).get('storage_photo_enabled', '0') == '1' and tariff.allowed(db, 'master')


def _thumb(data, size=900):
    """Снимок с сервера — картинкой для страницы (уменьшенной: телефон снимает крупно)."""
    import base64
    import io
    try:
        from PIL import Image
        image = Image.open(io.BytesIO(data))
        image.thumbnail((size, size))
        out = io.BytesIO()
        image.convert('RGB').save(out, 'JPEG', quality=82)
        data = out.getvalue()
    except Exception:
        pass
    return 'data:image/jpeg;base64,' + base64.b64encode(data).decode('ascii')


def photos(storage_id):
    """«Фото при сдаче»: что мастера сняли на телефоне (кабинет мастера → «Хранение»)."""
    from services.sync_service import SyncService
    db = _db()
    try:
        storage = _set(db, storage_id)
        head = {'id': storage.id, 'plate': storage.car_number}
        sync = SyncService(db)
        if not sync.is_enabled():
            return dict(head, rows=[], state='Обмен с сервером не настроен — фото с телефонов сюда не доходят')
        try:
            found = sync.storage_photos(storage.id)
        except Exception as e:
            return dict(head, rows=[], state=f'Не удалось получить фото: {e}')
        rows = []
        for item in (found or {}).get('photos') or []:
            try:
                src = _thumb(sync.storage_photo_file(item['id']))
            except Exception:
                src = None
            when = item.get('created_at') or ''
            rows.append({'id': item['id'], 'wheel': item.get('wheel_title') or 'Ещё фото',
                         'mark': item.get('mark') or '', 'comment': item.get('comment') or '',
                         'who': item.get('author') or '—',
                         'when': f'{when[8:10]}.{when[5:7]} {when[11:16]}' if len(when) >= 16 else '',
                         'src': src})
        if rows:
            state = f'Снимков: {len(rows)}'
        elif not _photo_on(db):
            state = 'Фото колёс выключено: «Настройки» → «Хранение шин» → «Фото колёс при сдаче»'
        else:
            state = 'Этот комплект ещё не снимали. Мастер снимает его в кабинете на телефоне, вкладка «Хранение».'
        return dict(head, rows=rows, state=state)
    finally:
        db.close()


def details(storage_id):
    """Коротко о комплекте — для окон «Документы», «Заказать со склада», «Выдать»."""
    from services.calendar_service import storage_title
    from services.label_service import LabelService
    db = _db()
    try:
        storage = _set(db, storage_id)
        order = storage.work_order
        price = _price(db, storage)
        return {'id': storage.id, 'plate': storage.car_number, 'title': storage_title(storage),
                'who': _who(storage), 'price_text': _rub(price), 'stored': storage.status == 'stored',
                # Сумму меняют, пока наряд не пробит
                'price': price, 'price_edit': order is None or order.status != 'paid',
                'accepted': _dt(storage.accepted_date),
                'released': _dt(storage.released_date) if storage.released_date else None,
                'order_id': storage.work_order_id,
                'method_title': (METHODS.get(order.payment_method, order.payment_title)
                                 if order and order.status == 'paid' else None),
                # В непробитом наряде: платят вместе с ним
                'unpaid': order is not None and order.status != 'paid',
                'call_day': (as_naive(get_moscow_time()) + timedelta(days=1)).date().isoformat(),
                'call_time': '10:00', 'call_why': 'Запись на перекидку',
                'label_enabled': LabelService(db).is_enabled()}
    finally:
        db.close()


def set_price(storage_id, value):
    """«Изменить сумму» комплекта — и в его строке непробитого наряда (19.12.2026)."""
    from services.tire_storage_service import TireStorageService
    price = _sum(value)
    if price is None:
        raise ApiError('Впишите сумму хранения')
    db = _db()
    try:
        storage = _set(db, storage_id)
        try:
            TireStorageService(db).set_price(storage, price)
        except ValueError as e:
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'price': price, 'price_text': _rub(price), 'message': f'Комплект №{storage.id}: хранение — {_rub(price)}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Документы: акт приёма + чек, акт выдачи, наклейка
# ---------------------------------------------------------------------------

def _acts():
    # Акты хранения — services/storage_acts (те же, что печатал старый экран)
    from services import storage_acts
    return storage_acts


def print_accept(storage_id):
    """«Печать документов» после приёмки: чек оплаты (1 экз.) и акт приёма (2 экз.)."""
    from services import OrderService
    from services.print_service import PrintService
    db = _db()
    try:
        storage = _set(db, storage_id)
        files = []
        try:
            order = storage.work_order
            if order is not None and order.status == 'paid':
                files.append(PrintService().generate_receipt(
                    order, OrderService(db).get_order_items(order.id), float(order.total_amount or 0)))
            _acts().print_receipt(storage, _price(db, storage), copies=2)
            files.append(f'receipts/storage_{storage.id}.pdf')
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось собрать документы: {e}. Что успело — в папке receipts')
        printed = [_print(path) for path in files]
        what = 'чек и акт приёма' if len(files) > 1 else 'акт приёма'
        if all(printed) and printed:
            message = f'Комплект №{storage.id}: {what} (2 экз.) — на печать'
        else:
            message = f'Комплект №{storage.id}: {what} — в папке receipts'
        return {'ok': True, 'printed': all(printed) and bool(printed), 'files': files, 'message': message}
    finally:
        db.close()


def release(storage_id):
    """«Выдать комплект»: выдан, акт выдачи собран (печать — отдельной кнопкой, как в старом)."""
    from services.tire_storage_service import TireStorageService
    db = _db()
    try:
        storage = _set(db, storage_id)
        if storage.status == 'released':
            raise ApiError('Этот комплект уже был выдан')
        try:
            storage = TireStorageService(db).release_storage(storage.id)
        except ValueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось выдать: {e}')
        _changed()
        path = f'receipts/release_{storage.id}.pdf'
        try:
            os.makedirs('receipts', exist_ok=True)
            _acts().print_release_receipt(storage, _price(db, storage), copies=2)
        except Exception as e:
            return {'ok': True, 'id': storage.id, 'act': False,
                    'message': f'Комплект №{storage.id} выдан, но акт не собран: {e}'}
        return {'ok': True, 'id': storage.id, 'act': True, 'path': path,
                'message': f'Комплект №{storage.id} выдан'}
    finally:
        db.close()


def print_release(storage_id):
    db = _db()
    try:
        storage = _set(db, storage_id)
        if storage.status != 'released' or storage.released_date is None:
            raise ApiError('Комплект ещё не выдан — акта выдачи нет')
        path = f'receipts/release_{storage.id}.pdf'
        try:
            _acts().print_release_receipt(storage, _price(db, storage), copies=2)
        except Exception as e:
            raise ApiError(f'Не удалось собрать акт: {e}')
        printed = _print(path)
        return {'ok': True, 'printed': printed, 'path': path,
                'message': f'Комплект №{storage.id}: акт выдачи (2 экз.) ' +
                           ('отправлен на печать' if printed else f'сохранён: {path}')}
    finally:
        db.close()


def reprint(storage_id, what):
    """
    Распечатать ещё раз (решение владельца 02.12.2026): акт приёма, чек
    оплаты хранения или акт выдачи — для любого комплекта из списка.
    """
    from services import OrderService
    from services.print_service import PrintService
    db = _db()
    try:
        storage = _set(db, storage_id)
        try:
            if what == 'accept':
                _acts().print_receipt(storage, _price(db, storage), copies=2)
                path, title = f'receipts/storage_{storage.id}.pdf', 'акт приёма (2 экз.)'
            elif what == 'release':
                if storage.status != 'released' or storage.released_date is None:
                    raise ApiError('Комплект ещё не выдан — акта выдачи нет')
                _acts().print_release_receipt(storage, _price(db, storage), copies=2)
                path, title = f'receipts/release_{storage.id}.pdf', 'акт выдачи (2 экз.)'
            elif what == 'receipt':
                order = storage.work_order
                if order is None:
                    raise ApiError('У этого комплекта нет наряда оплаты — чек не собрать')
                if order.status != 'paid':
                    raise ApiError(f'Наряд №{order.id} ещё не пробит — чек будет после оплаты')
                path = PrintService().generate_receipt(
                    order, OrderService(db).get_order_items(order.id), float(order.total_amount or 0))
                title = 'чек оплаты'
            else:
                raise ApiError('Что печатать: акт приёма, чек или акт выдачи')
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось собрать документ: {e}')
        printed = _print(path)
        return {'ok': True, 'printed': printed, 'path': path,
                'message': f'Комплект №{storage.id}: {title} ' +
                           ('отправлен на печать' if printed else f'сохранён: {path}')}
    finally:
        db.close()


def label(storage_id):
    """Наклейка на комплект — когда печать наклеек включена в настройках."""
    from services import ClientService
    from services.label_service import LabelService
    db = _db()
    try:
        storage = _set(db, storage_id)
        service = LabelService(db)
        if not service.is_enabled():
            return {'off': 'Печать наклеек выключена. Включите её в настройках: Прайс-лист → Настройки → Печать.'}
        try:
            client = ClientService(db).find_by_plate(storage.car_number)
            path = service.generate_storage_label(storage, client=client)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось собрать наклейку: {e}')
        if _no_print():
            return {'ok': True, 'printed': False, 'path': path, 'message': f'Наклейка сохранена: {path}'}
        if service.print_file(path):
            return {'ok': True, 'printed': True, 'path': path, 'message': 'Наклейка отправлена на печать'}
        return {'ok': True, 'printed': False, 'path': path,
                'message': f'Не удалось отправить на печать. Файл сохранён: {path}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Склад: заказать, «Надо отвезти», «Едут со склада»
# ---------------------------------------------------------------------------

def call(storage_id, day, time, why):
    """«Заказать со склада»: к дню и часу; складу — сообщение в Telegram."""
    from services import telegram_outbox
    from services.calendar_service import CalendarService, TaskError, clean_time, parse_day, storage_title
    db = _db()
    try:
        storage = _set(db, storage_id)
        if storage.status != 'stored':
            raise ApiError('Этот комплект уже выдан')
        try:
            if not str(day or '').strip():
                raise TaskError('Укажите, к какому дню нужен комплект')
            day = parse_day(day)
            time = clean_time(time)
            why = (why or '').strip()[:200] or None
            CalendarService(db).storage_from_warehouse(storage, day, time, why, created_by='Цех')
        except TaskError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось заказать: {e}')
        who = _who(storage)
        text = (f'<b>Привезти со склада</b>\nк {day:%d.%m}' + (f' в {time}' if time else '') +
                f'\n№{storage.id} — {storage_title(storage)}\n{storage.car_number}' +
                (f' · {who}' if who else '') + (f'\nЗачем: {why}' if why else ''))
        telegram_outbox.queue(db, 'storage', text)
        _changed()
        return {'ok': True, 'message': 'Заказано: комплект в «Едут со склада», складу ушло сообщение в Telegram'}
    finally:
        db.close()


def _mode(mode):
    return 'to_warehouse' if mode == 'to_warehouse' else 'transit'


def transit(mode):
    """Список окна: что надо отвезти на склад (к дню) или что едет со склада (к дате)."""
    from services.calendar_service import storage_title
    from services.tire_storage_service import TireStorageService
    db = _db()
    try:
        mode = _mode(mode)
        service = TireStorageService(db)
        sending = mode == 'to_warehouse'
        now = as_naive(get_moscow_time())
        rows = []
        for row in (service.to_warehouse() if sending else service.in_transit()):
            moment = as_naive(row.warehouse_due if sending else row.delivery_for)
            # Телефон не переносим посреди номера
            phone = format_phone(row.client_phone).replace(' ', '\u00a0') if row.client_phone else ''
            rows.append({'id': row.id, 'when': moment.strftime('%d.%m %H:%M').replace(' 00:00', '') if moment else '—',
                         'late': moment is not None and moment < now, 'plate': row.car_number,
                         'title': storage_title(row),
                         'who': ' · '.join(x for x in (row.client_name, phone) if x) or '—'})
        return {'mode': mode, 'rows': rows, 'counts': _counts(service)}
    finally:
        db.close()


def transit_done(mode, ids):
    """«Отвезли» или «Приехало» по отмеченным; клиенту про «приехало» напишет сервер при обмене."""
    from services.tire_storage_service import TireStorageService
    db = _db()
    try:
        mode = _mode(mode)
        try:
            ids = [int(i) for i in ids or []]
        except (TypeError, ValueError):
            ids = []
        if not ids:
            raise ApiError('Выберите комплект в списке')
        service = TireStorageService(db)
        done = 0
        for storage_id in ids:
            row = db.query(TireStorage).filter(TireStorage.id == storage_id).first()
            if row is None:
                raise ApiError(f'Комплект №{storage_id} не найден')
            try:
                if mode == 'to_warehouse':
                    service.mark_sent(row)
                else:
                    service.mark_arrived(row, by='Цех')
            except ValueError as e:
                db.rollback()
                if done:
                    _changed()
                raise ApiError(f'№{storage_id}: {e}')
            done += 1
        _changed()
        if mode == 'to_warehouse':
            message = 'Отмечено: отвезли на склад' if done == 1 else f'Отмечено: отвезли на склад — {done}'
        else:
            message = 'Отмечено: приехало. Клиенту придёт сообщение, что колёса на месте'
        return {'ok': True, 'done': done, 'message': message}
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'storage', '{id}', 'extend'), lambda p, b, q: extend_form(p[2])),
    ('POST', ('api', 'storage', '{id}', 'extend'), lambda p, b, q: extend(p[2], b)),
    ('GET', ('api', 'storage'), lambda p, b, q: sets(q.get('q', ''), q.get('expiring') == '1')),
    ('GET', ('api', 'storage', 'form'), lambda p, b, q: form(q.get('order'))),
    ('GET', ('api', 'storage', 'order', '{id}'), lambda p, b, q: from_order(p[3])),
    ('GET', ('api', 'storage', 'lookup'), lambda p, b, q: lookup(q.get('plate', ''))),
    ('POST', ('api', 'storage', 'check'), lambda p, b, q: check_accept(b)),
    ('POST', ('api', 'storage', 'accept'), lambda p, b, q: accept(b)),
    ('GET', ('api', 'storage', 'transit'), lambda p, b, q: transit(q.get('mode'))),
    ('POST', ('api', 'storage', 'transit'), lambda p, b, q: transit_done(b.get('mode'), b.get('ids'))),
    ('GET', ('api', 'storage', '{id}'), lambda p, b, q: details(p[2])),
    ('POST', ('api', 'storage', '{id}', 'price'), lambda p, b, q: set_price(p[2], (b or {}).get('price'))),
    ('GET', ('api', 'storage', '{id}', 'photos'), lambda p, b, q: photos(p[2])),
    ('POST', ('api', 'storage', '{id}', 'documents'), lambda p, b, q: print_accept(p[2])),
    ('POST', ('api', 'storage', '{id}', 'release'), lambda p, b, q: release(p[2])),
    ('POST', ('api', 'storage', '{id}', 'release-act'), lambda p, b, q: print_release(p[2])),
    ('POST', ('api', 'storage', '{id}', 'label'), lambda p, b, q: label(p[2])),
    ('POST', ('api', 'storage', '{id}', 'reprint'), lambda p, b, q: reprint(p[2], (b or {}).get('what'))),
    ('POST', ('api', 'storage', '{id}', 'call'), lambda p, b, q: call(
        p[2], b.get('day'), b.get('time'), b.get('why'))),
]
PAGES = {'/storage': 'storage.html'}
NAV = {'Хранение шин': '/storage'}
