"""
Раздел «Клиенты» в новом виде: список и поиск клиентов, карточка клиента
(данные, группа, машины, рекомендации, визиты) и подвкладка «История
нарядов» (поиск «что помню», подробности, возврат по услугам, гарантия,
перепечатка чека, удаление).

Действия — те же, что в старом экране (ui/clients_tab.py, ui/client_card.py,
ui/client_group_badge.py, ui/history_tab.py): проверки делают services,
здесь только данные для JSON и тексты ошибок для человека.
"""
import os

from models import Car, Client, WorkOrder, WorkOrderItem
from services import ClientService
from utils import as_naive, format_phone, normalize_plate
from webui.api import ApiError, _db

WHEELS = {True: 'В сборе (на дисках)', False: 'Без дисков (только шины)', None: 'Не выяснено'}
WHEEL_KEYS = {'assembled': True, 'tires': False, 'unknown': None}
DIAMETERS = [f'R{n}' for n in range(13, 25)]
PER_PAGE = 30


def _rub(value):
    """2 000 ₽, 1 234,50 ₽ — копейки только когда они есть."""
    text = f'{float(value or 0):,.2f}'.replace(',', ' ')
    text = text[:-3] if text.endswith('.00') else text.replace('.', ',')
    return text + ' ₽'


def _money(value):
    return round(float(value or 0), 2)


def _dt(moment, fmt='%d.%m.%Y %H:%M'):
    return as_naive(moment).strftime(fmt) if moment else '—'


def _client(db, client_id):
    client = db.query(Client).filter(Client.id == int(client_id)).first()
    if client is None:
        raise ApiError('Клиент не найден')
    return client


# ---------------------------------------------------------------------------
# Список клиентов
# ---------------------------------------------------------------------------

def clients(query=''):
    """Найти (умный поиск ClientService.search) или показать всех — как «Показать всех»."""
    from services import directions
    db = _db()
    try:
        service = ClientService(db)
        query = (query or '').strip()
        try:
            if query:
                rows = service.search(query, limit=200)
                empty = f'По запросу «{query}» никого не нашлось'
            else:
                rows = db.query(Client).order_by(Client.name).limit(500).all()
                empty = 'Клиентов пока нет'
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось выполнить поиск: {e}')
        result = []
        for client in rows:
            summary = service.get_client_summary(client.id)
            result.append({'id': client.id, 'name': client.name or 'без имени',
                           'phone': format_phone(client.phone) if client.phone else '—',
                           'plates': ', '.join(car.license_plate for car in summary['cars']) or '—',
                           'visits': summary['visits'], 'total': _rub(summary['total_spent'])})
        enabled = [d for d in directions.enabled(db) if d in (directions.TIRE, directions.WASH)]
        return {'clients': result, 'query': query, 'enabled': enabled,
                'status': f'Найдено: {len(result)}' if result else empty, 'found': bool(result)}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Карточка клиента
# ---------------------------------------------------------------------------

def _discount(db, client):
    """Строка карточки: «Скидка 7%, до 8% — ещё 1 600 ₽ · оплачено 23 400 ₽»."""
    from services import client_discount
    info = client_discount.state(db, client)
    text = client_discount.text(info)
    if text and info['on']:
        text += f" · оплачено {client_discount.rub(info['paid'])}"
    return text[:1].upper() + text[1:]


def card(client_id):
    from services import OrderService
    from services.client_group_service import ClientGroupService
    db = _db()
    try:
        client = _client(db, client_id)
        service = ClientService(db)
        summary = service.get_client_summary(client.id)
        last = summary['last_visit'].strftime('%d.%m.%Y') if summary['last_visit'] else '—'
        try:
            group = ClientGroupService(db).group_of(client.id)
        except Exception:
            db.rollback()
            group = None
        from services import vehicle_classes

        def car_class(car):
            return vehicle_classes.pair(db, car.vehicle_type, None, car.wash_class)[0]

        cars = [{'plate': car.license_plate,
                 'type': car_class(car),
                 'type_title': vehicle_classes.title(db, car_class(car)) if car.vehicle_type else '—',
                 'diameter': car.wheel_diameter or '',
                 'wheels': {True: 'assembled', False: 'tires'}.get(car.wheels_assembled, 'unknown'),
                 'wheels_title': WHEELS.get(car.wheels_assembled, WHEELS[None])}
                for car in summary['cars']]
        recommendations = [{'date': _dt(r['date'], '%d.%m.%Y'), 'plate': r['license_plate'], 'text': r['text']}
                           for r in service.get_client_recommendations(client.id)]
        orders = OrderService(db)
        visits = []
        for order in service.get_client_orders(client.id):
            if order.status != 'paid':
                continue
            visits.append({'id': order.id, 'date': _dt(order.paid_at),
                           'plate': order.car.license_plate if order.car else '—',
                           'count': sum(i.quantity or 0 for i in orders.get_order_items(order.id)),
                           'total': _rub(order.total_amount),
                           # Вернуть можно прямо отсюда, пока есть что (04.12.2026)
                           'refunded': _rub(order.refunded_amount) if order.refunded_amount else None,
                           'can_refund': round((order.total_amount or 0) - (order.refunded_amount or 0), 2) > 0})
        return {'id': client.id, 'name': client.name or '',
                'phone': format_phone(client.phone) if client.phone else '',
                'phone2': format_phone(client.phone2) if getattr(client, 'phone2', None) else '',
                'group': group.code if group is not None else None,
                'summary': f"Визитов: {summary['visits']}  ·  На сумму: {_rub(summary['total_spent'])}"
                           f"  ·  Последний визит: {last}",
                'discount': _discount(db, client),
                'cars': cars, 'recommendations': recommendations, 'visits': visits,
                'types': vehicle_classes.options(db), 'diameters': DIAMETERS}
    finally:
        db.close()


def save_client(client_id, name, phone, phone2=None):
    db = _db()
    try:
        _client(db, client_id)
        try:
            ClientService(db).update_client(int(client_id), name=name or '', phone=phone or '',
                                            phone2=phone2)
        except ValueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        return {'ok': True, 'message': 'Данные клиента сохранены'}
    finally:
        db.close()


def groups(client_id):
    """Окошко группы: только коды (что они значат — в Настройках, на экране не пишем)."""
    from services.client_group_service import ClientGroupService
    db = _db()
    try:
        _client(db, client_id)
        service = ClientGroupService(db)
        try:
            rows = service.groups()
            current = service.group_of(int(client_id))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось открыть: {e}')
        return {'groups': [{'id': g.id, 'code': g.code} for g in rows],
                'current': current.id if current is not None else None}
    finally:
        db.close()


def set_group(client_id, group_id):
    from services.client_group_service import ClientGroupService
    db = _db()
    try:
        try:
            group_id = int(group_id) if group_id is not None else None
        except (TypeError, ValueError):
            raise ApiError('Такой группы нет')
        try:
            ClientGroupService(db).set_group(int(client_id), group_id)
        except ValueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        return {'ok': True}
    finally:
        db.close()


def _own_car(db, client_id, plate):
    """Машина из списка этого клиента (кнопки карточки работают с выбранной строкой)."""
    if not (plate or '').strip():
        raise ApiError('Выберите автомобиль в списке')
    car = ClientService(db).get_car(plate)
    if car is None:
        raise ApiError(f'Автомобиль {plate} не найден')
    if car.client_id != int(client_id):
        raise ApiError(f'Автомобиль {car.license_plate} не закреплён за этим клиентом')
    return car


def add_car(client_id, plate, confirmed=False):
    """
    «Добавить машину». Номер закреплён за другим клиентом — сначала
    спрашиваем «переписать?», как старый экран.
    """
    db = _db()
    try:
        _client(db, client_id)
        normalized = normalize_plate(plate or '')
        if not normalized:
            raise ApiError('Номер не распознан')
        service = ClientService(db)
        existing = service.get_car(normalized)
        if existing and existing.client_id and existing.client_id != int(client_id) and not confirmed:
            owner = existing.client
            return {'ask': f"{normalized} закреплён за клиентом «{(owner.name if owner else None) or 'без имени'}». "
                           f"Переписать на текущего клиента?", 'plate': normalized}
        try:
            service.attach_car(normalized, int(client_id))
        except ValueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось добавить: {e}')
        return {'ok': True, 'plate': normalized}
    finally:
        db.close()


def update_car(client_id, body):
    db = _db()
    try:
        car = _own_car(db, client_id, body.get('plate'))
        vehicle = body.get('vehicle_type')
        wheels = body.get('wheels')
        from services import vehicle_classes
        keys = vehicle_classes.keys(db)
        if wheels not in WHEEL_KEYS:
            raise ApiError('Колёса: выберите из списка')
        diameter = body.get('diameter') or None
        if diameter is not None and diameter not in DIAMETERS:
            raise ApiError('Диаметр: выберите из списка')
        try:
            car = ClientService(db).update_car(
                car.license_plate, vehicle_type=vehicle if vehicle in keys else vehicle_classes.tire_class(db, vehicle),
                wheel_diameter=diameter, wheels_assembled=WHEEL_KEYS[wheels],
                new_plate=body.get('new_plate') or '')
            # Общие классы: класс машины один — и для мойки тоже
            if vehicle_classes.is_common(db) and car.wash_class != car.vehicle_type:
                car.wash_class = car.vehicle_type
                db.commit()
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        return {'ok': True, 'plate': car.license_plate, 'message': f'{car.license_plate}: сохранено'}
    finally:
        db.close()


def detach_car(client_id, plate):
    db = _db()
    try:
        car = _own_car(db, client_id, plate)
        try:
            ClientService(db).detach_car(car.license_plate)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось открепить: {e}')
        return {'ok': True, 'message': f'{car.license_plate} откреплён'}
    finally:
        db.close()


def delete_car(client_id, plate, confirmed=False):
    """Удалить машину совсем — только если по ней не было нарядов."""
    db = _db()
    try:
        car = _own_car(db, client_id, plate)
        service = ClientService(db)
        count = service.count_car_orders(car.license_plate)
        if count:
            return {'blocked': f'По автомобилю {car.license_plate} есть наряды ({count}). Удаление стёрло бы '
                               f'историю обслуживания. Если машина больше не принадлежит клиенту — открепите её.'}
        if not confirmed:
            return {'ask': f'Удалить {car.license_plate} из базы? Нарядов по нему не было.'}
        try:
            service.delete_car(car.license_plate)
        except ValueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось удалить: {e}')
        return {'ok': True, 'message': f'{car.license_plate} удалён'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# История нарядов
# ---------------------------------------------------------------------------

def _services_text(count):
    word = 'услуга' if count == 1 else 'услуг' if count > 4 or count == 0 else 'услуги'
    return f'{count} {word}'


def _found(db, text):
    """
    Поиск «что помню» (решение владельца 08.11.2026): кусок номера, цифры
    телефона, имя клиента или номер наряда — совпадения складываются.
    """
    from services import search_service
    found = search_service.find(db, text)
    client_ids = set(found['client_ids'])
    car_ids = set(found['car_ids'])
    service = ClientService(db)
    # Машины найденных клиентов — их наряды бывают и без клиента
    for client_id in client_ids:
        car_ids.update(c.id for c in service.get_client_cars(client_id))
    order_ids = set()
    if found['number'] is not None and db.query(WorkOrder).filter(WorkOrder.id == found['number']).first():
        order_ids.add(found['number'])
    # Хранение (16.12.2026): имя и телефон, вписанные в комплект, — его наряды
    from models import TireStorage
    query = search_service.Query(text)
    sets = [st.id for st in db.query(TireStorage).all()
            if query.score(texts=[st.client_name], phones=[st.client_phone])]
    if sets:
        order_ids.update(st.work_order_id for st in db.query(TireStorage).filter(
            TireStorage.id.in_(sets), TireStorage.work_order_id.isnot(None)))
        order_ids.update(i.work_order_id for i in db.query(WorkOrderItem).filter(WorkOrderItem.storage_id.in_(sets)))
    return sorted(car_ids), sorted(client_ids), sorted(order_ids)


def _day_arg(value, what):
    from datetime import datetime
    value = (value or '').strip()
    if not value:
        return None
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except ValueError:
        raise ApiError(f'{what}: непонятная дата')


def history(query='', page=1, car='', day_from='', day_to=''):
    """
    История: поиск «что помню», машина (все наряды машины, 16.12.2026) и
    дни. День — рабочий, по смене, как в отчётах (владелец 27.10.2026).
    """
    from datetime import timedelta
    from sqlalchemy import or_
    from sqlalchemy.orm import joinedload
    from models import TireStorage
    from services import workday
    first, last = _day_arg(day_from, 'С'), _day_arg(day_to, 'По')
    if first and last and first > last:
        first, last = last, first
    db = _db()
    try:
        today = workday.work_day(db)
        days = {'today': today.isoformat(), 'yesterday': (today - timedelta(days=1)).isoformat()}
        car = normalize_plate(car or '')
        query = (query or '').strip()
        try:
            page = max(1, int(page or 1))
        except (TypeError, ValueError):
            page = 1
        filter_text = None
        car_ids = client_ids = order_ids = None
        try:
            if query:
                car_ids, client_ids, order_ids = _found(db, query)
                if not car_ids and not client_ids and not order_ids:
                    return {'nothing': f'По запросу «{query}» ничего не найдено. Ищите по части номера машины, '
                                       f'последним цифрам телефона, имени клиента или номеру наряда.'}
                parts = []
                if car_ids:
                    plates = [c.license_plate for c in db.query(Car).filter(Car.id.in_(car_ids))
                              .order_by(Car.license_plate).limit(6).all()]
                    more = len(car_ids) - len(plates)
                    parts.append('машины: ' + ', '.join(plates) + (f' и ещё {more}' if more > 0 else ''))
                if client_ids:
                    parts.append(f'клиентов: {len(client_ids)}')
                if order_ids:
                    parts.append('наряд №' + ', №'.join(str(i) for i in order_ids))
                filter_text = f'«{query}» — ' + '; '.join(parts)

            # Наряды хранения — тоже здесь (владелец 16.12.2026: в поиске
            # должно быть видно, какие есть хранения)
            rows = db.query(WorkOrder).options(joinedload(WorkOrder.items))
            conditions = []
            if car_ids:
                conditions.append(WorkOrder.car_id.in_(car_ids))
            if client_ids:
                conditions.append(WorkOrder.client_id.in_(client_ids))
            if order_ids:
                conditions.append(WorkOrder.id.in_(order_ids))
            if conditions:
                rows = rows.filter(or_(*conditions))
            if car:
                same = [c.id for c in db.query(Car).all() if normalize_plate(c.license_plate) == car]
                rows = rows.filter(WorkOrder.car_id.in_(same or [0]))
            if first or last:
                rows = rows.filter(workday.orders_filter(db, first or last, last or first))
            rows = rows.filter(WorkOrder.status == 'paid')
            total = rows.count()
            pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
            page = min(page, pages)
            orders = rows.order_by(WorkOrder.paid_at.desc()).offset((page - 1) * PER_PAGE).limit(PER_PAGE).all()
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось загрузить историю нарядов: {e}')

        result = []
        stored = {}
        for st in db.query(TireStorage).filter(TireStorage.work_order_id.in_([o.id for o in orders] or [0])).all():
            stored.setdefault(st.work_order_id, []).append(st)
        for order in orders:
            items = db.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order.id).all()
            count = sum(item.quantity or 0 for item in items)
            refunded = float(order.refunded_amount or 0)
            paid = float(order.total_amount or 0)
            # Пометка: удалён, возвращён целиком/частично, гарантийный
            if order.is_deleted:
                icon, state, hint = '×', 'deleted', 'Удалён'
            elif refunded >= paid > 0:
                icon, state, hint = '↩', 'refunded', 'Возвращён'
            elif refunded > 0:
                icon, state, hint = '~', 'refunded', 'Возвращён частично'
            elif order.is_warranty:
                icon, state, hint = 'Г', 'warranty', 'Гарантийная переделка'
            else:
                icon, state, hint = '', '', ''
            amount = _rub(paid)
            if refunded > 0:
                amount = f'{_rub(paid - refunded)} (возврат {_rub(refunded)})'
            # Хранение: свой наряд оплаты или строка в обычном наряде
            sets = {st.id: st for st in stored.get(order.id, [])}
            for item in items:
                if getattr(item, 'storage_id', None) and item.storage_id not in sets:
                    st = db.query(TireStorage).filter(TireStorage.id == item.storage_id).first()
                    if st is not None:
                        sets[st.id] = st
            storage = ', '.join(f'№{st.id}' + (' выдан' if st.status != 'stored' else '')
                                for st in sorted(sets.values(), key=lambda s: s.id))
            # Наряд хранения без клиента — имя и телефон из комплекта
            client, phones = _who(order.client), _phones(order.client)
            if order.client is None:
                for st in sets.values():
                    if st.client_name or st.client_phone:
                        client = st.client_name or 'без имени'
                        phones = format_phone(st.client_phone) if st.client_phone else ''
                        break
            result.append({'id': order.id, 'icon': icon, 'state': state, 'hint': hint,
                           'created': _dt(order.created_at), 'paid': _dt(order.paid_at),
                           'plate': order.car.license_plate if order.car else '—',
                           'client': client, 'phones': phones,
                           'storage': ('Хранение ' + storage) if storage else '',
                           'services': _services_text(count), 'amount': amount,
                           'payment': order.payment_title, 'warranty': bool(order.is_warranty)})
        picked = []
        if car:
            picked.append(f'машина {car}')
        if first or last:
            a, b = first or last, last or first
            picked.append(a.strftime('%d.%m.%Y') if a == b else f'{a.strftime("%d.%m.%Y")} — {b.strftime("%d.%m.%Y")}')
        if picked:
            filter_text = '; '.join(([filter_text] if filter_text else []) + picked)
        return {'orders': result, 'total': total, 'page': page, 'pages': pages, 'query': query,
                'filter': filter_text, 'car': car, 'days': days,
                'day_from': first.isoformat() if first else '', 'day_to': last.isoformat() if last else '',
                'info': f'Найдено нарядов: {total}' if filter_text else f'Всего нарядов: {total}'}
    finally:
        db.close()


def _who(client):
    if client is None:
        return '—'
    return client.name or 'без имени'


def _phones(client):
    """Телефоны клиента строкой: основной и второй (11.12.2026)."""
    if client is None:
        return ''
    phones = [format_phone(p) for p in (client.phone, getattr(client, 'phone2', None)) if p]
    return ', '.join(phones)


def _any_order(db, order_id):
    from services import OrderService
    order = OrderService(db).get_order_by_id(int(order_id), include_deleted=True)
    if order is None:
        raise ApiError(f'Наряд №{order_id} не найден')
    return order


def order_details(order_id):
    from services import OrderService
    from services.wheel_service import item_title
    from utils import span_text
    db = _db()
    try:
        order = _any_order(db, order_id)
        rows = [('Создан', _dt(order.created_at))]
        spent = span_text(order.created_at, order.paid_at)
        rows.append(('Пробит', _dt(order.paid_at) + (f'  ·  от создания {spent}' if spent else '')))
        rows.append(('Автомобиль', order.car.license_plate if order.car else '—'))
        if order.client:
            who = order.client.name or ''
            if order.client.client_number:
                who += f' (#{order.client.client_number})'
            rows.append(('Клиент', who or 'без имени'))
            if _phones(order.client):
                rows.append(('Телефон', _phones(order.client)))
        rows.append(('Диаметр', order.wheel_diameter or '—'))
        from services import client_discount
        service = OrderService(db)
        items = []
        for item in db.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order.id).all():
            total = (item.price or 0) * (item.quantity or 0) * (1 - (item.discount_percent or 0) / 100)
            items.append({'name': item_title(item), 'refunded': bool(getattr(item, 'refunded', False)),
                          'quantity': item.quantity, 'discount': item.discount_percent or 0,
                          'price': _rub(item.price), 'total': _rub(total)})
        foot = [('Общая скидка', f'{order.general_discount or 0}%'),
                ('Скидка клиента', f'{client_discount.of_order(order)}%'),
                ('Способ оплаты', order.payment_title if order.status == 'paid' else '—')]
        refunded = float(order.refunded_amount or 0)
        if refunded > 0:
            kind = 'Сторно' if order.refund_type == service.REVERSAL else 'Возврат'
            foot.append((kind, f'{_rub(refunded)} · {order.refund_reason or "причина не указана"}'))
        if order.is_warranty and order.warranty_of_id:
            foot.append(('Гарантия', f'переделка по наряду №{order.warranty_of_id}'
                         + (f' · {order.warranty_reason}' if order.warranty_reason else '')))
        if order.is_deleted:
            foot.append(('Удалён', order.deleted_reason or 'причина не указана'))
        # Переходы из наряда (16.12.2026): клиент, все наряды машины, хранение
        from models import TireStorage
        sets = {st.id: st for st in db.query(TireStorage).filter(TireStorage.work_order_id == order.id)}
        for item in db.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order.id,
                                                   WorkOrderItem.storage_id.isnot(None)):
            st = db.query(TireStorage).filter(TireStorage.id == item.storage_id).first()
            if st is not None:
                sets[st.id] = st
        storage = [{'id': st.id, 'stored': st.status == 'stored', 'title': f'Хранение №{st.id}'
                    + (f' · {st.diameter}' if st.diameter else '') + (' · выдан' if st.status != 'stored' else ' · лежит')}
                   for st in sorted(sets.values(), key=lambda s: s.id)]
        # Наряд хранения без клиента — клиент из комплекта
        client_id = order.client_id if order.client else None
        if order.client is None:
            for st in sorted(sets.values(), key=lambda s: s.id):
                known = db.query(Client).filter(Client.id == st.client_id).first() if st.client_id else None
                if known is not None:
                    client_id = known.id
                name = (known.name if known is not None else None) or st.client_name
                phone = _phones(known) if known is not None else (format_phone(st.client_phone) if st.client_phone else '')
                if name or phone:
                    rows.insert(3, ('Клиент', name or 'без имени'))
                    if phone:
                        rows.insert(4, ('Телефон', phone))
                    break
        return {'id': order.id, 'rows': [list(r) for r in rows], 'items': items,
                'client_id': client_id,
                'plate': order.car.license_plate if order.car else '', 'storage': storage,
                'foot': [list(r) for r in foot], 'total': _rub(order.total_amount),
                # Оплаченный — только возврат, удалить нельзя (решение 26.10.2026)
                'can_delete': order.status != 'paid' and not order.is_deleted}
    finally:
        db.close()


def refund_form(order_id):
    """Что можно вернуть: строки галочками, сумма, раздельная оплата."""
    from services import OrderService
    db = _db()
    try:
        order = _any_order(db, order_id)
        service = OrderService(db)
        paid = float(order.total_amount or 0)
        already = float(order.refunded_amount or 0)
        available = round(paid - already, 2)
        if available <= 0:
            raise ApiError(f'По наряду №{order.id} уже возвращена вся сумма')
        left = {line.id: money for line, money in service.refund_lines(order)}
        lines = []
        for item in sorted(order.items, key=lambda i: i.id):
            name = item.service.name if item.service else f'Позиция №{item.id}'
            if (item.quantity or 1) > 1:
                name += f' × {item.quantity}'
            money = left.get(item.id)
            lines.append({'id': item.id, 'name': name, 'money': money, 'money_text': _rub(money or 0),
                          'refunded': money is None})
        result = {'id': order.id, 'plate': order.car.license_plate if order.car else '—',
                  'paid': _money(paid), 'already': _money(already), 'available': available,
                  'paid_text': _rub(paid), 'already_text': _rub(already) if already else None,
                  'lines': lines, 'mixed': order.payment_method == 'mixed'}
        if order.payment_method == 'deposit':
            to_deposit = service.refund_to_deposit(order, available)
            result['split'] = (f'Платили: {order.payment_title}. Возврат сначала уходит обратно на депозит '
                               f'заказчика (до {_rub(to_deposit)}), остальное — тем, чем доплачивали.')
        if result['mixed']:
            cash_left, card_left = service.refund_split(order)
            result.update(cash_left=cash_left, card_left=card_left,
                          split=f'Платили раздельно: {order.payment_title}. Наличными можно вернуть до '
                                f'{_rub(cash_left)}, на карту — до {_rub(card_left)}.')
        return result
    finally:
        db.close()


def refund(order_id, items, reason, kind, cash=None):
    """Провести возврат или сторно — OrderService.refund_order, по отмеченным строкам."""
    from services import OrderService
    db = _db()
    try:
        order = _any_order(db, order_id)
        try:
            ids = [int(i) for i in items or []]
        except (TypeError, ValueError):
            raise ApiError('Отметьте услуги, которые возвращаете')
        if not ids:
            raise ApiError('Отметьте услуги, которые возвращаете')
        cash_value = None
        if order.payment_method == 'mixed':
            try:
                cash_value = float(str(cash if cash is not None else '').replace(',', '.') or 0)
            except ValueError:
                raise ApiError('Наличные — числом')
        reason = (reason or '').strip()
        if not reason:
            raise ApiError('Укажите причину возврата')
        refund_type = OrderService.REVERSAL if kind == 'reversal' else OrderService.REFUND
        ok, message = OrderService(db).refund_order(order.id, items=ids, reason=reason,
                                                    refund_type=refund_type, cash=cash_value)
        if not ok:
            raise ApiError(message)
        return {'ok': True, 'message': message}
    finally:
        db.close()


def warranty(order_id, reason=None, check=False):
    """
    Гарантийная переделка: новый наряд на ту же машину с теми же услугами
    по 0 ₽ (решение владельца 26.10.2026). check — только проверить смену
    (старый экран спрашивал причину уже после неё).
    """
    from services import OrderService
    from services.shift_service import ShiftService
    db = _db()
    try:
        order = _any_order(db, order_id)
        if ShiftService(db).get_current_shift() is None:
            raise ApiError('Смена закрыта: откройте смену — переделка это новый наряд')
        if check:
            return {'ok': True, 'id': order.id}
        try:
            new = OrderService(db).create_warranty(order.id, reason=reason or '')
        except ValueError as e:
            db.rollback()
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось создать наряд: {e}')
        return {'ok': True, 'order_id': new.id, 'message': f'Создан наряд №{new.id} — переделка по гарантии'}
    finally:
        db.close()


def reprint(order_id):
    """Чек заново по данным наряда: на печать, а нет принтера — открыть (как старый экран)."""
    import platform
    from services import OrderService, PrintService
    from logger import log
    db = _db()
    try:
        order = _any_order(db, order_id)
        try:
            items = OrderService(db).get_order_items(order.id)
            path = PrintService().generate_receipt(order, items, float(order.total_amount or 0))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось собрать чек: {e}')
        if os.environ.get('TIRE_NO_PRINT') == '1':
            return {'ok': True, 'printed': False, 'path': path,
                    'message': f'Чек по наряду №{order.id} сохранён: {path}'}
        printed = False
        if platform.system() == 'Windows':
            try:
                os.startfile(path, 'print')
                printed = True
            except Exception as e:
                log.error(f'Не удалось отправить на печать: {e}')
        if not printed:
            try:
                os.startfile(path)
            except Exception as e:
                log.error(f'Не удалось открыть чек: {e}')
        return {'ok': True, 'printed': printed, 'path': path,
                'message': f'Чек по наряду №{order.id} ' + ('отправлен на печать' if printed else f'сохранён: {path}')}
    finally:
        db.close()


def delete_order(order_id, reason='', confirmed=False):
    """
    «Удалить наряд». Оплаченный не удаляется — сервис отвечает «оформите
    возврат»; неоплаченный — сначала вопрос с причиной, как старый экран.
    """
    from services import OrderService
    db = _db()
    try:
        order = _any_order(db, order_id)
        if order.status != 'paid' and not order.is_deleted and not confirmed:
            return {'ask': True, 'id': order.id}
        ok, message = OrderService(db).delete_work_order(order.id, (reason or '').strip())
        if not ok:
            raise ApiError(message)
        return {'ok': True, 'message': message}
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'clients'), lambda p, b, q: clients(q.get('q', ''))),
    ('GET', ('api', 'clients', '{id}'), lambda p, b, q: card(p[2])),
    ('PATCH', ('api', 'clients', '{id}'), lambda p, b, q: save_client(
        p[2], b.get('name'), b.get('phone'), b.get('phone2'))),
    ('GET', ('api', 'clients', '{id}', 'groups'), lambda p, b, q: groups(p[2])),
    ('POST', ('api', 'clients', '{id}', 'group'), lambda p, b, q: set_group(p[2], b.get('group_id'))),
    ('POST', ('api', 'clients', '{id}', 'cars'), lambda p, b, q: add_car(
        p[2], b.get('plate'), bool(b.get('confirmed')))),
    ('PATCH', ('api', 'clients', '{id}', 'cars'), lambda p, b, q: update_car(p[2], b)),
    ('POST', ('api', 'clients', '{id}', 'cars', 'detach'), lambda p, b, q: detach_car(p[2], b.get('plate'))),
    ('POST', ('api', 'clients', '{id}', 'cars', 'delete'), lambda p, b, q: delete_car(
        p[2], b.get('plate'), bool(b.get('confirmed')))),

    ('GET', ('api', 'history'), lambda p, b, q: history(q.get('q', ''), q.get('page', 1), q.get('car', ''),
                                                       q.get('from', ''), q.get('to', ''))),
    ('GET', ('api', 'history', '{id}'), lambda p, b, q: order_details(p[2])),
    ('GET', ('api', 'history', '{id}', 'refund'), lambda p, b, q: refund_form(p[2])),
    ('POST', ('api', 'history', '{id}', 'refund'), lambda p, b, q: refund(
        p[2], b.get('items'), b.get('reason'), b.get('kind'), b.get('cash'))),
    ('POST', ('api', 'history', '{id}', 'warranty'), lambda p, b, q: warranty(
        p[2], b.get('reason'), bool(b.get('check')))),
    ('POST', ('api', 'history', '{id}', 'receipt'), lambda p, b, q: reprint(p[2])),
    ('POST', ('api', 'history', '{id}', 'delete'), lambda p, b, q: delete_order(
        p[2], b.get('reason'), bool(b.get('confirmed')))),
]
PAGES = {'/clients': 'clients.html'}
NAV = {'Клиенты': '/clients'}
