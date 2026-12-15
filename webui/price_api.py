"""
Раздел «Прайс» в новом виде. Действия и проверки — те же, что в старом
экране (ui/price_list_tab.py, ui/price_dialogs.py, ui/wash_prices.py):

  · вход по PIN-коду администратора, смена PIN, журнал действий;
  · цены шиномонтажа по диаметрам (легковой, джип, категория С) и цены
    хранения шин — правят в таблице и сохраняют кнопкой «Сохранить
    изменения»; у позиции с одной ценой цена сохраняется сразу;
  · «+ Услуга», «+ Товар», переименовать, скрыть, «Скрытые» → «Вернуть»;
  · «Свойства позиций» — одна строка на позицию для всех типов машин;
  · прайс мойки (только когда мойка включена): цена и минуты по классу
    машины, цвет на графике постов, товары мойки, цена в наряде.

Добавление, переименование, скрытие и свойства делает
services/price_list_service.py, товар со складом — StockService; правки
цен, хранения и мойки — те же записи в базу, что делал старый экран.
"""
import secrets
import threading

from models import Service, Settings
from services import directions
from webui.api import ApiError, _db

# ----------------------------------------------------------------------
# Вход по PIN (как экран входа старого прайс-листа)
# ----------------------------------------------------------------------

NEED_PIN = 'Введите PIN-код администратора'
_keys = []
_keys_lock = threading.Lock()
MAX_KEYS = 50


def _check(key):
    with _keys_lock:
        if not key or not any(secrets.compare_digest(str(key), k) for k in _keys):
            raise ApiError(NEED_PIN)


def login(pin):
    from services import AuthService, AuditService
    db = _db()
    try:
        if not AuthService(db).verify_pin(str(pin or '')):
            AuditService(db).log(AuditService.PIN_FAILED, 'Неверный PIN при входе в прайс-лист')
            raise ApiError('Неверный PIN-код — доступ запрещён')
        key = secrets.token_urlsafe(18)
        with _keys_lock:
            _keys.append(key)
            del _keys[:-MAX_KEYS]
        return {'key': key}
    finally:
        db.close()


def change_pin(key, old, new, repeat):
    from services import AuthService, AuditService
    _check(key)
    if (new or '') != (repeat or ''):
        raise ApiError('Новый PIN-код и повтор не совпадают')
    db = _db()
    try:
        try:
            AuthService(db).change_pin(old or '', new or '')
        except ValueError as e:
            raise ApiError(str(e))
        AuditService(db).log(AuditService.PIN_CHANGED, 'PIN-код изменён')
        return {'message': 'PIN-код изменён'}
    finally:
        db.close()


def state(key):
    """Что показать: включена ли мойка, стоит ли PIN по умолчанию, сколько скрытых."""
    from services import AuthService
    from services.price_list_service import PriceListService, radii_of
    from services.stock_service import StockService
    from services.service_kind import MAIN_PREFIXES
    from services import vehicle_classes
    _check(key)
    db = _db()
    try:
        try:
            default_pin = AuthService(db).is_default_pin()
        except Exception:
            db.rollback()
            default_pin = False
        return {'enabled': [d for d in directions.enabled(db) if d in (directions.TIRE, directions.WASH)],
                'wash': directions.wash_on(db), 'default_pin': default_pin,
                'hidden': len(PriceListService(db).hidden()), 'stock': StockService(db).enabled(),
                # Классы машин — свои у точки (03.12.2026): вкладки прайса шиномонтажа
                'classes': [{'key': c['key'], 'title': c['title'], 'radii': list(radii_of(c['key'], db))}
                            for c in vehicle_classes.classes(db)],
                # «+ Услуга» сам ставит «допродажа», если название не похоже на основную
                'main_prefixes': list(MAIN_PREFIXES)}
    finally:
        db.close()


def audit(key, query=''):
    """Журнал действий: последние 500 записей, свежие сверху."""
    from services import AuditService
    from services import search_service
    _check(key)
    db = _db()
    try:
        entries = AuditService(db).get_recent(limit=500)
        rows = [{'when': e.created_at.strftime('%d.%m.%Y %H:%M') if e.created_at else '',
                 'title': AuditService.title(e.action), 'text': e.description or ''} for e in entries]
        if query:
            rows = search_service.filter_rows(rows, query, lambda r: dict(texts=[r['title'], r['text'], r['when']]))
        return {'rows': rows, 'total': len(entries)}
    finally:
        db.close()


# ----------------------------------------------------------------------
# Шиномонтаж: цены по диаметрам и хранение
# ----------------------------------------------------------------------

STORAGE_SIZES = [
    ('storage_price_r13', 'R13', 4000), ('storage_price_r14', 'R14', 4000),
    ('storage_price_r15', 'R15', 4000), ('storage_price_r16', 'R16', 5000),
    ('storage_price_r17', 'R17', 5000), ('storage_price_r18', 'R18', 5000),
    ('storage_price_r19', 'R19', 6000), ('storage_price_r20', 'R20', 6000),
    ('storage_price_r21', 'R21', 8000), ('storage_price_r22', 'R22', 8000),
    ('storage_price_r23', 'R23', 8000), ('storage_price_r24', 'R24', 8000),
]


def _vehicle(db, vehicle):
    from services import vehicle_classes
    keys = vehicle_classes.keys(db)
    if not vehicle:
        return keys[0]
    if vehicle not in keys:
        raise ApiError('Такого класса машин нет — обновите страницу')
    return vehicle


def _float(value, what):
    text = str(value if value is not None else '').strip().replace(',', '.').replace(' ', '')
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        raise ApiError(f'{what} — числом')
    if number < 0:
        raise ApiError(f'{what} не может быть меньше нуля')
    return number


def _tire_services(db, vehicle):
    """Позиции для типа машин — как load_services старого экрана."""
    from services.service_layout import arrange, build_columns, places
    from services.tire_storage_service import SERVICE_NAME
    # Хранение — отдельным блоком сверху, в общем списке его нет (04.12.2026)
    rows = db.query(Service).filter(
        Service.name != SERVICE_NAME,
        (Service.vehicle_type == vehicle) | (Service.vehicle_type == 'all'),
        Service.is_active.isnot(False),
        Service.direction != 'wash').order_by(Service.id).all()
    # Своя строка для типа машин важнее общей
    found = {}
    for row in rows:
        current = found.get(row.name)
        if current is None or (current.vehicle_type == 'all' and row.vehicle_type != 'all'):
            found[row.name] = row
    if places(db, directions.TIRE):
        return arrange(db, directions.TIRE, list(found.values()))
    order = [name for column in build_columns(db, sorted(found)) for name in column]
    return [found[name] for name in order]


def tire(key, vehicle=None, query=''):
    from services.price_list_service import PriceListService, radii_of
    from services import search_service
    _check(key)
    db = _db()
    try:
        vehicle = _vehicle(db, vehicle)
        radii = list(radii_of(vehicle, db))
        services = _tire_services(db, vehicle)
        total = len(services)
        if query:
            services = search_service.filter_rows(services, query, lambda s: dict(texts=[s.name]))
        rows = []
        for s in services:
            row = {'id': s.id, 'name': s.name, 'flat': s.flat_price is not None,
                   'goods': bool(s.is_goods), 'editable': bool(s.editable_price)}
            if s.flat_price is not None:
                row['price'] = round(float(s.flat_price), 2)
            else:
                row['prices'] = {str(r): round(float(getattr(s, f'price_r{r}') or 0), 2) for r in radii}
            rows.append(row)
        storage = []
        for setting_key, label, default in STORAGE_SIZES:
            setting = db.query(Settings).filter(Settings.key == setting_key).first()
            try:
                value = float(setting.value) if setting else default
            except (TypeError, ValueError):
                value = default
            storage.append({'key': setting_key, 'label': label, 'value': int(value)})
        return {'vehicle': vehicle, 'radii': radii, 'rows': rows, 'total': total, 'storage': storage,
                'hidden': len(PriceListService(db).hidden())}
    finally:
        db.close()


def save_tire(key, vehicle, rows, storage):
    """«Сохранить изменения»: правленые цены по диаметрам и цены хранения."""
    from services import AuditService
    from services.price_list_service import radii_of
    _check(key)
    rows = rows if isinstance(rows, dict) else {}
    storage = storage if isinstance(storage, dict) else {}
    db = _db()
    try:
        allowed = set(radii_of(_vehicle(db, vehicle), db))
        # Сначала всё проверяем: кривое число — ничего не сохраняем
        storage_values = {}
        for setting_key, label, _default in STORAGE_SIZES:
            if setting_key in storage:
                value = _float(storage[setting_key], f'Цена хранения {label}')
                if value is None:
                    raise ApiError(f'Неверное значение цены хранения {label}')
                storage_values[setting_key] = value
        row_values = {}
        for service_id, prices in rows.items():
            if not str(service_id).isdigit() or not isinstance(prices, dict):
                raise ApiError('Непонятный запрос')
            values = {}
            for radius, value in prices.items():
                radius = int(str(radius).lstrip('Rr') or 0)
                if radius not in allowed:
                    continue
                number = _float(value, f'Цена R{radius}')
                values[radius] = int(number or 0)
            row_values[int(service_id)] = values

        changes = []
        storage_changes = 0
        for setting_key, new_price in storage_values.items():
            setting = db.query(Settings).filter(Settings.key == setting_key).first()
            if setting:
                try:
                    old = float(setting.value)
                except (TypeError, ValueError):
                    old = None
                if old != new_price:
                    storage_changes += 1
                    size = setting_key.replace('storage_price_', '').upper()
                    changes.append(f'Хранение {size}: {old or 0:.0f} -> {new_price:.0f}')
                setting.value = str(int(new_price))
            else:
                storage_changes += 1
                db.add(Settings(key=setting_key, value=str(int(new_price))))
        if storage_changes:
            from services.tire_storage_service import TireStorageService
            db.flush()
            TireStorageService(db).sync_service_prices()

        price_fields = [f'price_r{n}' for n in range(13, 25)]
        for service_id, values in row_values.items():
            service = db.query(Service).filter(Service.id == service_id).first()
            if service is None:
                continue
            old_prices = {f: getattr(service, f) for f in price_fields}
            for radius, value in values.items():
                setattr(service, f'price_r{radius}', value)
            moved = [f"{f.replace('price_', '').upper()}: {old_prices[f] or 0:.0f} -> {getattr(service, f) or 0:.0f}"
                     for f in price_fields if old_prices[f] != getattr(service, f)]
            if moved:
                changes.append(f'«{service.name}» — {", ".join(moved)}')

        total = len(row_values) + storage_changes
        if total == 0:
            db.rollback()
            return {'saved': 0, 'message': 'Нет изменений для сохранения'}
        try:
            db.commit()
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить изменения: {e}')
        log_ = AuditService(db)
        for line in changes:
            log_.log(AuditService.PRICE_CHANGE, line, entity_type='service', commit=False)
        if changes:
            db.commit()
        return {'saved': total, 'message': f'Сохранено изменений: {total}'}
    finally:
        db.close()


def set_flat(key, service_id, price):
    """Позиция с одной ценой — правится сразу, без «Сохранить изменения»."""
    from services import AuditService
    _check(key)
    value = _float(price, 'Цена')
    if value is None:
        raise ApiError('Впишите цену')
    db = _db()
    try:
        service = db.query(Service).filter(Service.id == int(service_id)).first()
        if service is None:
            raise ApiError('Позиция не найдена')
        if round(value, 2) == service.flat_price:
            return {'message': 'Цена не изменилась'}
        old = service.flat_price or 0
        service.flat_price = round(value, 2) if value > 0 else None
        try:
            db.commit()
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        AuditService(db).log(AuditService.PRICE_CHANGE, f'«{service.name}» — цена: {old:.0f} -> {value:.0f}',
                             entity_type='service', entity_id=service.id)
        return {'message': 'Цена сохранена' if value > 0 else 'Цена теперь по диаметрам'}
    finally:
        db.close()


# ----------------------------------------------------------------------
# + Услуга, + Товар, скрытые, переименовать, скрыть
# ----------------------------------------------------------------------

def _log(db, text):
    from services.audit_service import AuditService
    try:
        AuditService(db).log(AuditService.PRICE_CHANGE, text, entity_type='service')
    except Exception:
        db.rollback()


def _direction(db, value):
    """Мойку можно выбрать, только когда она включена (как в старом окне)."""
    if value == directions.WASH:
        if not directions.wash_on(db):
            raise ApiError('Мойка выключена')
        return directions.WASH
    return directions.TIRE


def add_service(key, body):
    from services.price_list_service import PriceListService, PriceError, FLAT, BY_RADIUS, EDITABLE
    from services import vehicle_classes
    _check(key)
    db = _db()
    try:
        direction = _direction(db, body.get('direction'))
        mode = body.get('mode') or BY_RADIUS
        if mode not in (FLAT, BY_RADIUS, EDITABLE):
            raise ApiError('Цена — по радиусам, одна или в наряде')
        if direction == directions.WASH:
            mode = EDITABLE if body.get('wash_editable') else FLAT
        table = {}
        for kind in vehicle_classes.keys(db):
            given = (body.get('prices') or {}).get(kind) or {}
            table[kind] = {int(r): _float(v, f'Цена R{r}') for r, v in given.items() if str(r).isdigit()}
        minutes = _float(body.get('minutes'), 'Время')
        cost = _float(body.get('cost'), 'Расходник')
        try:
            rows = PriceListService(db).add_service(
                body.get('name'), direction=direction, mode=mode, prices=table,
                flat_price=_float(body.get('flat_price'), 'Цена'), is_extra=bool(body.get('is_extra')),
                consumable_cost=cost or 0, minutes=int(minutes or 0))
        except PriceError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось добавить: {e}')
        _log(db, f'Добавлена услуга «{rows[0].name}»')
        return {'name': rows[0].name, 'direction': direction, 'message': f'Добавлена услуга «{rows[0].name}»'}
    finally:
        db.close()


def add_goods(key, body):
    from services.price_list_service import PriceListService, PriceError
    from services.stock_service import StockError
    _check(key)
    db = _db()
    try:
        direction = _direction(db, body.get('direction'))
        try:
            row = PriceListService(db).add_goods(body.get('name'), body.get('price'), body.get('purchase'),
                                                 direction=direction)
        except (PriceError, StockError) as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось добавить: {e}')
        _log(db, f'Добавлен товар «{row.name}», {row.flat_price:.0f} ₽')
        return {'name': row.name, 'direction': direction, 'message': f'Добавлен товар «{row.name}»'}
    finally:
        db.close()


def hidden(key):
    from services.price_list_service import PriceListService
    _check(key)
    db = _db()
    try:
        return {'names': PriceListService(db).hidden()}
    finally:
        db.close()


def restore(key, name):
    from services.price_list_service import PriceListService
    _check(key)
    db = _db()
    try:
        if not PriceListService(db).restore(name or ''):
            raise ApiError('Такой скрытой позиции нет')
        _log(db, f'«{name}» возвращена в прайс')
        return {'message': f'«{name}» снова в прайсе'}
    finally:
        db.close()


def rename(key, name, new_name):
    from services.price_list_service import PriceListService, PriceError
    _check(key)
    new_name = (new_name or '').strip()
    if not name or new_name == name:
        return {'name': name, 'message': 'Название не изменилось'}
    db = _db()
    try:
        try:
            PriceListService(db).rename(name, new_name)
        except PriceError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось: {e}')
        _log(db, f'«{name}» переименована в «{new_name}»')
        return {'name': new_name, 'message': f'Теперь «{new_name}»'}
    finally:
        db.close()


def hide(key, name):
    from services.price_list_service import PriceListService
    _check(key)
    db = _db()
    try:
        try:
            count = PriceListService(db).hide(name or '')
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось: {e}')
        if not count:
            raise ApiError('Позиция не найдена')
        _log(db, f'«{name}» скрыта из прайса')
        return {'message': f'«{name}» скрыта — вернуть можно в «Скрытых»'}
    finally:
        db.close()


def delete(key, name):
    """Удалить позицию шиномонтажа насовсем — и видимую, и скрытую (services/catalog.py)."""
    from services import catalog
    _check(key)
    db = _db()
    try:
        rows = [r for r in db.query(Service).filter(Service.name == (name or ''),
                                                    Service.direction == directions.TIRE,
                                                    Service.is_deleted.isnot(True),
                                                    Service.is_partner.isnot(True),
                                                    Service.is_custom.isnot(True)).all()]
        if not rows:
            raise ApiError('Позиция не найдена')
        try:
            _erased, kept = catalog.delete_services(db, rows)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось удалить: {e}')
        _log(db, f'«{name}» удалена из прайса')
        return {'message': catalog.message(name, kept)}
    finally:
        db.close()


# ----------------------------------------------------------------------
# Свойства позиций (как PropertiesDialog: одна строка на позицию)
# ----------------------------------------------------------------------

DIFFERENT = 'разное'
# Колонка → (поле, заголовок, вопрос, целое ли, верхний предел)
NUMBERS = {
    'price': ('flat_price', 'Единая цена', 'Цена при любом диаметре, ₽. 0 — цена из таблицы по диаметрам', False, None),
    'cost': ('cost', 'Расходник', 'Материалы на одну работу, ₽. У товара — закупка', False, None),
    'minutes': ('duration_minutes', 'Время выполнения', 'Сколько минут занимает услуга', True, None),
    'discount': ('max_discount_percent', 'Максимальная скидка', 'Наибольшая скидка, %. 100 — без ограничений', True, 100),
}
TOGGLES = {'extra': 'is_extra', 'goods': 'is_goods', 'editable': 'editable_price', 'pay': 'no_salary',
           'line': 'report_line'}


def _cost(row):
    return (row.purchase_price if row.is_goods else row.consumable_cost) or 0


def _show(field, value):
    if field == 'flat_price':
        return 'по диаметру' if value is None else f'{value:.0f}'
    if field == 'max_discount_percent':
        return 'без огр.' if value is None or value >= 100 else f'{value}'
    return f'{value or 0:.0f}'


def _paid_to(db, row):
    """Кому идёт зарплата с позиции: с товаров — только при базе «от выручки»."""
    masters = not row.is_goods or directions.salary_base(db, row.direction or 'tire') == 'revenue'
    admin = not row.is_goods or directions.admin_salary_base(db) == 'revenue'
    return 'да' if masters and admin else 'админу' if admin else 'мастерам' if masters else 'нет'


def _value(row, field):
    if field == 'cost':
        return _cost(row)
    if field == 'max_discount_percent':
        return 100 if row.max_discount_percent is None else row.max_discount_percent
    if field == 'duration_minutes':
        return row.duration_minutes or 0
    return getattr(row, field)


def _class_title(db, row, anyone='Любой'):
    from services import vehicle_classes
    return anyone if row.vehicle_type == 'all' else vehicle_classes.title(db, row.vehicle_type)


def _same(rows, show):
    shown = {show(row) for row in rows}
    return shown.pop() if len(shown) == 1 else DIFFERENT


def props(key, query=''):
    from services.price_list_service import PriceListService
    from services import search_service
    _check(key)
    db = _db()
    try:
        wash = directions.wash_on(db)
        result = []
        price_list = PriceListService(db)
        for direction, name, rows in price_list.groups():
            if direction == directions.WASH and not wash:
                continue
            rows = price_list.shown(rows)
            if not rows:
                continue
            item = {'direction': direction, 'name': name,
                    'title': f'{name} (мойка)' if direction == directions.WASH else name,
                    'machines': ' · '.join(_class_title(db, r, 'любые') for r in rows),
                    'extra': _same(rows, lambda r: 'допродажа' if r.is_extra else 'основная'),
                    'goods': _same(rows, lambda r: 'товар' if r.is_goods else 'работа'),
                    'editable': _same(rows, lambda r: 'да' if r.editable_price else '—'),
                    'pay': _same(rows, lambda r: 'нет' if r.no_salary else _paid_to(db, r)),
                    'line': _same(rows, lambda r: 'отдельно' if r.report_line else '—'),
                    'each': [{'id': r.id, 'title': _class_title(db, r)} for r in rows]}
            for column, (field, *_rest) in NUMBERS.items():
                item[column] = _same(rows, lambda r, f=field: _show(f, _value(r, f)))
                for entry, r in zip(item['each'], rows):
                    value = _value(r, field)
                    entry[column] = None if value is None else round(float(value), 2)
            result.append(item)
        total = len(result)
        if query:
            result = search_service.filter_rows(result, query, lambda r: dict(texts=[r['title']]))
        return {'rows': result, 'total': total,
                'numbers': {c: {'title': t, 'prompt': p, 'whole': w, 'max': m}
                            for c, (_f, t, p, w, m) in NUMBERS.items()}}
    finally:
        db.close()


def _group_rows(db, direction, name):
    from services.price_list_service import PriceListService
    if direction == directions.WASH and not directions.wash_on(db):
        raise ApiError('Мойка выключена')
    rows = PriceListService(db).rows(name or '', directions.WASH if direction == directions.WASH else directions.TIRE)
    if not rows:
        raise ApiError('Позиция не найдена')
    return rows


def props_toggle(key, direction, name, column, value=None):
    """Вид, тип, цена в наряде. «разное» — value из вопроса (True/False)."""
    from services.price_list_service import PriceListService, RADII
    _check(key)
    field = TOGGLES.get(column)
    if field is None:
        raise ApiError('Непонятное свойство')
    db = _db()
    try:
        rows = _group_rows(db, direction, name)
        service = PriceListService(db)
        if field == 'no_salary' and not any(r.no_salary or _paid_to(db, r) != 'нет' for r in rows):
            raise ApiError('Это товар: зарплата с него и так не идёт')
        values = {bool(getattr(r, field)) for r in service.shown(rows) or rows}
        if len(values) == 1:
            new = not values.pop()
        elif value is None:
            return {'ask': True}
        else:
            new = bool(value)
        try:
            changed = service.set_values(rows, field, new)
            # Переделали услугу в товар, а единой цены нет — берём наибольшую
            # из цен по диаметрам: молча ноль — однажды продать вентиль бесплатно
            if field == 'is_goods' and new:
                for row in rows:
                    if row.flat_price is None:
                        prices = [getattr(row, f'price_r{n}') or 0 for n in RADII]
                        row.flat_price = max(prices) if prices else 0.0
                db.commit()
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        if changed:
            word = {'is_extra': 'допродажа' if new else 'основная',
                    'is_goods': 'товар' if new else 'работа',
                    'editable_price': 'цена в наряде' if new else 'цена из прайса',
                    'no_salary': 'зарплата не начисляется' if new else 'зарплата начисляется',
                    'report_line': 'в сводке смены отдельной строкой' if new else 'в сводке смены в своём направлении'}[field]
            _log(db, f'«{rows[0].name}» — {word}')
        return {'ok': True}
    finally:
        db.close()


def _convert(column, value):
    field, _title, _prompt, whole, _maximum = NUMBERS[column]
    if field == 'flat_price':
        value = round(float(value), 2)
        # Ноль — «цены нет», а не «бесплатно»: иначе вернуться к ценам
        # по диаметрам было бы нечем
        return value if value > 0 else None
    return int(value) if whole else round(float(value), 2)


def props_set(key, direction, name, column, value=None, values=None):
    """Число свойства: одно на все типы машин или своё у каждого ({id: число})."""
    from services.price_list_service import PriceListService
    _check(key)
    if column not in NUMBERS:
        raise ApiError('Непонятное свойство')
    from services.tire_storage_service import SERVICE_NAME
    if column == 'price' and name == SERVICE_NAME:
        raise ApiError('Цена хранения — в блоке «Цены на хранение шин»')
    field, title, _prompt, _whole, maximum = NUMBERS[column]

    def number(raw):
        got = _float(raw, title) or 0
        if maximum is not None and got > maximum:
            raise ApiError(f'{title} — не больше {maximum}')
        return _convert(column, got)

    db = _db()
    try:
        rows = _group_rows(db, direction, name)
        if isinstance(values, dict):
            ids = {r.id for r in rows}
            target = {int(k): number(v) for k, v in values.items() if str(k).isdigit() and int(k) in ids}
        else:
            target = number(value)
        try:
            changed = PriceListService(db).set_values(rows, field, target)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        visible = {r.id for r in PriceListService(db).shown(rows)}
        changed = [c for c in changed if c[0].id in visible]
        for row, old, new in changed:
            who = '' if row.vehicle_type == 'all' else f' ({_class_title(db, row)})'
            _log(db, f'«{row.name}»{who} — {title.lower()}: {_show(field, old)} -> {_show(field, new)}')
        return {'changed': len(changed)}
    finally:
        db.close()


# ----------------------------------------------------------------------
# Прайс мойки (ui/wash_prices.py)
# ----------------------------------------------------------------------

def _wash_db():
    db = _db()
    if not directions.wash_on(db):
        db.close()
        raise ApiError('Мойка выключена — её прайса нет')
    return db


def _wash_service(db, service_id):
    service = db.query(Service).filter(Service.id == int(service_id), Service.direction == directions.WASH,
                                       Service.is_active.isnot(False)).first()
    if service is None:
        raise ApiError('Позиция мойки не найдена')
    return service


def _stock_item(db, service):
    from models.stock import StockItem
    return db.query(StockItem).filter(StockItem.service_id == service.id,
                                      StockItem.is_active.isnot(False)).first()


def wash(key, query=''):
    from services.wash_timing import PALETTE, service_color
    from services import search_service
    _check(key)
    db = _wash_db()
    try:
        from services import vehicle_classes
        classes = vehicle_classes.classes(db, directions.WASH)
        services = db.query(Service).filter(
            Service.direction == directions.WASH,
            Service.is_active.isnot(False)).order_by(Service.is_goods, Service.name).all()
        from services.service_layout import arrange
        services = arrange(db, directions.WASH, services)
        total = len(services)
        if query:
            services = search_service.filter_rows(services, query, lambda s: dict(texts=[s.name]))
        rows = []
        for s in services:
            row = {'id': s.id, 'name': s.name, 'goods': bool(s.is_goods), 'editable': bool(s.editable_price),
                   'group': s.group_name or ''}
            if s.is_goods:
                row['price'] = round(float(s.flat_price or 0), 2)
                row['purchase'] = round(float(s.purchase_price or 0), 2)
            else:
                row['color'] = service_color(s)
                row['classes'] = {c['key']: {'price': round(s.wash_price(c['key']), 2),
                                             'minutes': s.wash_minutes(c['key'])} for c in classes}
            rows.append(row)
        hidden_count = db.query(Service).filter(Service.direction == directions.WASH,
                                                Service.is_active.is_(False), Service.is_deleted.isnot(True),
                                                Service.is_partner.isnot(True),
                                                Service.is_custom.isnot(True)).count()
        return {'rows': rows, 'total': total, 'palette': list(PALETTE), 'hidden': hidden_count,
                'classes': [{'key': c['key'], 'title': c['title']} for c in classes]}
    finally:
        db.close()


def wash_save(key, service_id, prices, minutes, color):
    """Окно услуги мойки (ServiceEditor): цена и минуты по классу, цвет."""
    from services.wash_timing import PALETTE, service_color
    _check(key)
    prices = prices if isinstance(prices, dict) else {}
    minutes = minutes if isinstance(minutes, dict) else {}
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        if service.is_goods:
            raise ApiError('У товара цена одна — откройте товар')
        values = {}
        from services import vehicle_classes
        titles = dict(vehicle_classes.options(db, directions.WASH))
        for wash_class in titles:
            title = titles[wash_class].lower()
            try:
                price = float(str(prices.get(wash_class, '') or 0).replace(',', '.').replace(' ', '') or 0)
                mins = int(str(minutes.get(wash_class, '') or 0).strip() or 0)
            except ValueError:
                raise ApiError(f'{title}: цена — числом, время — целым числом минут')
            if price < 0 or not 0 <= mins <= 24 * 60 * 7:
                raise ApiError(f'{title}: цена не меньше 0, время — от 0 до недели')
            values[wash_class] = (price, mins)
        if color is not None and color not in PALETTE:
            raise ApiError('Цвет — из предложенных')
        chosen = color or service_color(service)
        changes = []
        for wash_class, (price, mins) in values.items():
            title = titles[wash_class]
            old_price, old_minutes = service.wash_price(wash_class), service.wash_minutes(wash_class)
            if round(old_price, 2) != round(price, 2):
                changes.append(f'{title}: {old_price:.0f} → {price:.0f} ₽')
            if old_minutes != mins:
                changes.append(f'{title}: {old_minutes} → {mins} мин')
            service.set_wash(wash_class, price, mins)
        if chosen != service_color(service) or service.color is None:
            if service.color is not None:
                changes.append('цвет')
            service.color = chosen
        db.commit()
        if changes:
            _log(db, f'Мойка «{service.name}»: ' + '; '.join(changes))
        return {'message': 'Сохранено' if changes else 'Ничего не изменилось'}
    finally:
        db.close()


def wash_add(key, name, editable):
    _check(key)
    name = (name or '').strip()
    if not name:
        raise ApiError('Впишите название')
    db = _wash_db()
    try:
        if db.query(Service).filter(Service.name == name, Service.direction == directions.WASH,
                                    Service.is_active.isnot(False)).first():
            raise ApiError('Такая услуга уже есть')
        editable = bool(editable)
        row = Service(name=name, vehicle_type='all', direction=directions.WASH,
                      editable_price=editable, is_active=True)
        db.add(row)
        db.commit()
        _log(db, f'Мойка: добавлена услуга «{name}»' + (' (цена в наряде)' if editable else ''))
        return {'id': row.id, 'message': f'Добавлена услуга «{name}»'}
    finally:
        db.close()


def _goods_values(name, price, purchase):
    name = (name or '').strip()
    if not name:
        raise ApiError('Впишите название')
    price = _float(price, 'Цена')
    if price is None:
        raise ApiError('Впишите цену')
    text = str(purchase if purchase is not None else '').strip().replace(',', '.')
    try:
        purchase = float(text) if text else None
    except ValueError:
        raise ApiError('Закупка — числом или пусто')
    return name, price, purchase


def wash_add_goods(key, name, price, purchase):
    from services.stock_service import StockService, StockError
    _check(key)
    name, price, purchase = _goods_values(name, price, purchase)
    db = _wash_db()
    try:
        if db.query(Service).filter(Service.name == name, Service.direction == directions.WASH,
                                    Service.is_active.isnot(False)).first():
            raise ApiError('Такая позиция уже есть')
        stock = StockService(db)
        try:
            if stock.enabled():
                from models.stock import GOODS
                stock.save_item(None, direction=directions.WASH, kind=GOODS, name=name,
                                price=price, purchase_price=purchase, unit='шт')
            else:
                db.add(Service(name=name, vehicle_type='all', direction=directions.WASH,
                               is_goods=True, flat_price=price, purchase_price=purchase or 0.0,
                               is_active=True))
                db.commit()
        except StockError as e:
            db.rollback()
            raise ApiError(str(e))
        _log(db, f'Мойка: добавлен товар «{name}», {price:.0f} ₽')
        return {'message': f'Добавлен товар «{name}»'}
    finally:
        db.close()


def wash_edit_goods(key, service_id, name, price, purchase):
    from services.stock_service import StockService, StockError
    _check(key)
    name, price, purchase = _goods_values(name, price, purchase)
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        if not service.is_goods:
            raise ApiError('Это услуга, а не товар')
        old = service.flat_price or 0
        item = _stock_item(db, service)
        try:
            if item is not None:
                StockService(db).save_item(item, name=name, price=price,
                                           purchase_price=purchase if purchase is not None else '')
            else:
                service.name, service.flat_price = name, price
                service.purchase_price = purchase or 0.0
                db.commit()
        except StockError as e:
            db.rollback()
            raise ApiError(str(e))
        _log(db, f'Мойка, товар «{name}»: {old:.0f} → {price:.0f} ₽')
        return {'message': 'Сохранено'}
    finally:
        db.close()


def wash_rename(key, service_id, name):
    _check(key)
    name = (name or '').strip()
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        if not name or name == service.name:
            return {'message': 'Название не изменилось'}
        old = service.name
        service.name = name
        item = _stock_item(db, service)
        if item is not None:
            item.name = name
        from services.package_service import PackageService
        PackageService(db).rename_service(directions.WASH, old, name)
        db.commit()
        _log(db, f'Мойка: «{old}» → «{name}»')
        return {'message': f'Теперь «{name}»'}
    finally:
        db.close()


def wash_group(key, service_id, group):
    """Группа услуги: «Мойка», «Детейлинг» — в прайсе и в наряде (01.12.2026)."""
    _check(key)
    group = ' '.join((group or '').split())[:60]
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        service.group_name = group or None
        db.commit()
        _log(db, f'Мойка: «{service.name}» — группа «{group or "без группы"}»')
        return {'message': f'«{service.name}»: группа «{group}»' if group else f'«{service.name}»: без группы'}
    finally:
        db.close()


def wash_editable(key, service_id):
    """Плавающая цена вкл/выкл: в наряде цену такой услуги можно вписать свою."""
    _check(key)
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        if service.is_goods:
            raise ApiError('У товара цена одна — откройте товар двойным щелчком')
        turn_on = not service.editable_price
        service.editable_price = turn_on
        db.commit()
        _log(db, f'Мойка «{service.name}»: цена ' + ('в наряде' if turn_on else 'по прайсу'))
        return {'editable': turn_on,
                'message': 'Цену вписывают в наряде' if turn_on else 'Цена снова по классу из прайса'}
    finally:
        db.close()


def wash_hide(key, service_id):
    _check(key)
    db = _wash_db()
    try:
        service = _wash_service(db, service_id)
        # Не удаляем: по ней могут быть закрытые наряды
        service.is_active = False
        item = _stock_item(db, service)
        if item is not None:
            item.is_active = False
        db.commit()
        _log(db, f'Мойка: убрана услуга «{service.name}»')
        return {'message': f'«{service.name}» убрана из прайса'}
    finally:
        db.close()


def wash_hidden(key):
    """Скрытые услуги и товары мойки — чтобы вернуть, а не заводить заново (владелец 29.11.2026)."""
    _check(key)
    db = _wash_db()
    try:
        rows = db.query(Service).filter(Service.direction == directions.WASH, Service.is_active.is_(False),
                                        Service.is_deleted.isnot(True),
                                        Service.is_partner.isnot(True),
                                        Service.is_custom.isnot(True)).order_by(Service.name).all()
        return {'rows': [{'id': s.id, 'name': s.name, 'goods': bool(s.is_goods)} for s in rows]}
    finally:
        db.close()


def wash_restore(key, service_id):
    """Вернуть скрытую в прайс мойки; товар — вместе со складской позицией."""
    from models.stock import StockItem
    _check(key)
    db = _wash_db()
    try:
        try:
            sid = int(service_id)
        except (TypeError, ValueError):
            raise ApiError('Позиция не найдена')
        service = db.query(Service).filter(Service.id == sid, Service.direction == directions.WASH).first()
        if service is None or service.is_active is not False or service.is_deleted:
            raise ApiError('Такой скрытой позиции нет')
        clash = db.query(Service).filter(Service.direction == directions.WASH, Service.is_active.isnot(False),
                                         Service.name == service.name).first()
        if clash is not None:
            raise ApiError(f'В прайсе уже есть «{service.name}» — сначала переименуйте ту')
        service.is_active = True
        # Скрывали товар — пряталась и позиция склада; возвращаем её же
        item = db.query(StockItem).filter(StockItem.service_id == service.id).order_by(StockItem.id.desc()).first()
        if item is not None:
            item.is_active = True
        db.commit()
        _log(db, f'Мойка: возвращена «{service.name}»')
        return {'id': service.id, 'message': f'«{service.name}» снова в прайсе мойки'}
    finally:
        db.close()


def wash_delete(key, service_id):
    """Удалить услугу или товар мойки насовсем — видимую или скрытую."""
    from services import catalog
    _check(key)
    db = _wash_db()
    try:
        try:
            sid = int(service_id)
        except (TypeError, ValueError):
            raise ApiError('Позиция мойки не найдена')
        service = db.query(Service).filter(Service.id == sid, Service.direction == directions.WASH,
                                           Service.is_deleted.isnot(True)).first()
        if service is None:
            raise ApiError('Позиция мойки не найдена')
        name = service.name
        try:
            _erased, kept = catalog.delete_services(db, [service])
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось удалить: {e}')
        _log(db, f'Мойка: удалена «{name}»')
        return {'message': catalog.message(name, kept)}
    finally:
        db.close()


# ----------------------------------------------------------------------

# ----------------------------------------------------------------------
# Комплексы (владелец 16.12.2026): одна кнопка — несколько строк наряда
# ----------------------------------------------------------------------

def _package_json(service, row):
    return {'id': row.id, 'name': row.name, 'parts': row.parts, 'hidden': not row.is_active,
            'diameters': row.diameter_list, 'classes': row.class_list,
            'missing': [p['name'] for p in row.parts if p['name'] not in set(service.names_for(row.direction))]}


def packages(key, direction):
    from services.package_service import PackageService, DIAMETERS
    _check(key)
    db = _db()
    try:
        lane = _direction(db, direction)
        service = PackageService(db)
        return {'direction': lane,
                'packages': [_package_json(service, r) for r in service.all(lane)],
                'hidden': [_package_json(service, r) for r in service.all(lane, hidden=True)],
                'names': service.names_for(lane),
                'diameters': list(DIAMETERS) if lane == directions.TIRE else [],
                'classes': [{'key': c['key'], 'title': c['title']} for c in service.class_options(lane)]}
    finally:
        db.close()


def _package_run(key, work):
    _check(key)
    db = _db()
    try:
        try:
            return work(db)
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
    finally:
        db.close()


def package_add(key, direction, name):
    from services.package_service import PackageService

    def work(db):
        row = PackageService(db).add(_direction(db, direction), name)
        _log(db, f'Комплекс добавлен: «{row.name}»')
        return {'id': row.id, 'message': f'Комплекс «{row.name}» добавлен — выберите услуги'}
    return _package_run(key, work)


def package_save(key, package_id, body):
    """Название, состав, диаметры, классы — что пришло, то и меняем."""
    from services.package_service import PackageService

    def work(db):
        service = PackageService(db)
        row = service.get(package_id)
        before = row.name
        if 'name' in body:
            service.rename(row.id, body.get('name'))
        if 'parts' in body:
            if not isinstance(body.get('parts'), list):
                raise ValueError('Непонятный состав')
            service.set_parts(row.id, body.get('parts'))
        if 'diameters' in body:
            service.set_diameters(row.id, body.get('diameters') or [])
        if 'classes' in body:
            service.set_classes(row.id, body.get('classes') or [])
        db.refresh(row)
        _log(db, f'Комплекс «{before}»' + (f' → «{row.name}»' if row.name != before else '')
             + f': {service.parts_text(row) or "пусто"}')
        return {'package': _package_json(service, row), 'message': 'Сохранено'}
    return _package_run(key, work)


def package_hide(key, package_id, hidden):
    from services.package_service import PackageService

    def work(db):
        row = PackageService(db).hide(package_id, bool(hidden))
        _log(db, f'Комплекс «{row.name}» ' + ('скрыт' if hidden else 'возвращён'))
        return {'message': f'«{row.name}» ' + ('скрыт: кнопки в наряде нет' if hidden else 'снова в наряде')}
    return _package_run(key, work)


def package_delete(key, package_id):
    from services.package_service import PackageService

    def work(db):
        name = PackageService(db).delete(package_id)
        _log(db, f'Комплекс удалён: «{name}»')
        return {'message': f'Комплекс «{name}» удалён'}
    return _package_run(key, work)


def _q(q, name='q'):
    return q.get(name, '')


ROUTES = [
    ('GET', ('api', 'price', 'packages'), lambda p, b, q: packages(q.get('key'), q.get('direction'))),
    ('POST', ('api', 'price', 'packages'), lambda p, b, q: package_add(b.get('key'), b.get('direction'), b.get('name'))),
    ('POST', ('api', 'price', 'packages', '{id}'), lambda p, b, q: package_save(b.get('key'), p[3], b)),
    ('POST', ('api', 'price', 'packages', '{id}', 'hide'), lambda p, b, q: package_hide(b.get('key'), p[3], b.get('hidden', True))),
    ('POST', ('api', 'price', 'packages', '{id}', 'delete'), lambda p, b, q: package_delete(b.get('key'), p[3])),
    ('POST', ('api', 'price', 'delete'), lambda p, b, q: delete(b.get('key'), b.get('name'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'delete'), lambda p, b, q: wash_delete(b.get('key'), p[3])),
    ('GET', ('api', 'price', 'wash', 'hidden'), lambda p, b, q: wash_hidden(q.get('key'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'restore'), lambda p, b, q: wash_restore(b.get('key'), p[3])),
    ('POST', ('api', 'price', 'login'), lambda p, b, q: login(b.get('pin'))),
    ('POST', ('api', 'price', 'pin'), lambda p, b, q: change_pin(b.get('key'), b.get('old'), b.get('new'), b.get('repeat'))),
    ('GET', ('api', 'price', 'state'), lambda p, b, q: state(q.get('key'))),
    ('GET', ('api', 'price', 'audit'), lambda p, b, q: audit(q.get('key'), _q(q))),
    ('GET', ('api', 'price', 'tire'), lambda p, b, q: tire(q.get('key'), q.get('vehicle'), _q(q))),
    ('POST', ('api', 'price', 'tire', 'save'), lambda p, b, q: save_tire(
        b.get('key'), b.get('vehicle'), b.get('rows'), b.get('storage'))),
    ('POST', ('api', 'price', 'flat', '{id}'), lambda p, b, q: set_flat(b.get('key'), p[3], b.get('price'))),
    ('POST', ('api', 'price', 'service'), lambda p, b, q: add_service(b.get('key'), b)),
    ('POST', ('api', 'price', 'goods'), lambda p, b, q: add_goods(b.get('key'), b)),
    ('GET', ('api', 'price', 'hidden'), lambda p, b, q: hidden(q.get('key'))),
    ('POST', ('api', 'price', 'restore'), lambda p, b, q: restore(b.get('key'), b.get('name'))),
    ('POST', ('api', 'price', 'rename'), lambda p, b, q: rename(b.get('key'), b.get('name'), b.get('new_name'))),
    ('POST', ('api', 'price', 'hide'), lambda p, b, q: hide(b.get('key'), b.get('name'))),
    ('GET', ('api', 'price', 'props'), lambda p, b, q: props(q.get('key'), _q(q))),
    ('POST', ('api', 'price', 'props', 'toggle'), lambda p, b, q: props_toggle(
        b.get('key'), b.get('direction'), b.get('name'), b.get('column'), b.get('value'))),
    ('POST', ('api', 'price', 'props', 'set'), lambda p, b, q: props_set(
        b.get('key'), b.get('direction'), b.get('name'), b.get('column'), b.get('value'), b.get('values'))),
    ('GET', ('api', 'price', 'wash'), lambda p, b, q: wash(q.get('key'), _q(q))),
    ('POST', ('api', 'price', 'wash', 'service'), lambda p, b, q: wash_add(b.get('key'), b.get('name'), b.get('editable'))),
    ('POST', ('api', 'price', 'wash', 'goods'), lambda p, b, q: wash_add_goods(
        b.get('key'), b.get('name'), b.get('price'), b.get('purchase'))),
    ('POST', ('api', 'price', 'wash', '{id}'), lambda p, b, q: wash_save(
        b.get('key'), p[3], b.get('prices'), b.get('minutes'), b.get('color'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'goods'), lambda p, b, q: wash_edit_goods(
        b.get('key'), p[3], b.get('name'), b.get('price'), b.get('purchase'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'rename'), lambda p, b, q: wash_rename(b.get('key'), p[3], b.get('name'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'group'), lambda p, b, q: wash_group(b.get('key'), p[3], b.get('group'))),
    ('POST', ('api', 'price', 'wash', '{id}', 'editable'), lambda p, b, q: wash_editable(b.get('key'), p[3])),
    ('POST', ('api', 'price', 'wash', '{id}', 'hide'), lambda p, b, q: wash_hide(b.get('key'), p[3])),
]
PAGES = {'/price': 'price.html'}
NAV = {'Прайс': '/price'}
