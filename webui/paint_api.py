"""
Раздел «Покраска» в новом виде: калькулятор покраски дисков (размер,
сколько колёс, дополнения — счёт складывается на ходу), машина с
подсказкой номера, «Готово к», «Скопировать счёт», «Оформить покраску»
(задача в календаре и сообщение в Telegram), «Через партнёра…» (работа у
партнёра с ценой с калькулятора) и окно «Изменить цены».

Действия — те же, что в старом экране (ui/paint_tab.py): считает
PaintService.quote, задачу ставит CalendarService.paint_job, сообщение
кладёт telegram_outbox.queue, работу у партнёра заводит
PartnerService.create_job. Здесь только данные для JSON и тексты для
человека. Окно работы у партнёра берёт данные у раздела «Касса»
(webui/cash_api.py) — там такое же окно; своё оформление нужно только
затем, что здесь оно приходит уже заполненным с калькулятора.
"""
from datetime import timedelta

from utils import format_phone, get_moscow_time, normalize_plate, as_naive
from webui.api import ApiError, _db

WHEELS = (1, 2, 3, 4, 5)          # «Сколько колёс» — как в старом экране
DEFAULT_DIAMETER = 17
READY_DAYS = 5                    # «Готово к» — через пять дней

# Главное окно может поставить сюда «покраска поменялась» (как в booking_api)
on_changed = None


def _changed(what='paint'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _rub(value):
    return f'{int(float(value or 0)):,}'.replace(',', ' ') + ' ₽'


def _int(value, what):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _price(value):
    """Цена из поля: «3500», «3 500», «3500,50». Как askfloat(minvalue=0) в старом окне."""
    text = str(value if value is not None else '').replace(' ', '').replace(' ', '').replace(',', '.')
    if not text:
        raise ApiError('Впишите цену')
    try:
        price = float(text)
    except ValueError:
        raise ApiError('Цена — числом, например 3500')
    if price < 0:
        raise ApiError('Цена не может быть меньше нуля')
    return price


def _service(db):
    from services.paint_service import PaintService
    return PaintService(db)


def _option_row(option):
    return {'id': option.id, 'name': option.name, 'note': option.note or '',
            'price': _rub(option.price), 'per_wheel': bool(option.per_wheel),
            'how': 'за колесо' if option.per_wheel else 'за заказ'}


# ---------------------------------------------------------------------------
# Калькулятор
# ---------------------------------------------------------------------------

def form():
    """Что нужно экрану: размеры, колёса, дополнения, «Готово к» по умолчанию."""
    db = _db()
    try:
        service = _service(db)
        sizes = [row['diameter'] for row in service.sizes()]
        ready = as_naive(get_moscow_time()).date() + timedelta(days=READY_DAYS)
        return {'sizes': sizes,
                'diameter': DEFAULT_DIAMETER if DEFAULT_DIAMETER in sizes else sizes[0],
                'wheels': [[n, '4 (комплект)' if n == 4 else str(n)] for n in WHEELS],
                'wheels_default': 4,
                'options': [_option_row(o) for o in service.options()],
                'ready': ready.isoformat()}
    finally:
        db.close()


def _quote(service, diameter, wheels, option_ids):
    sizes = [row['diameter'] for row in service.sizes()]
    diameter = _int(diameter, 'Размер диска')
    if diameter not in sizes:
        raise ApiError('Выберите размер диска')
    wheels = _int(wheels, 'Сколько колёс')
    if wheels not in WHEELS:
        raise ApiError('Сколько колёс — от 1 до 5')
    ids = [_int(one, 'Дополнение') for one in (option_ids or [])]
    return service.quote(diameter, wheels, ids)


def _title(line):
    return line['name'] + (f" × {line['quantity']}" if line['quantity'] > 1 else '')


def bill_text(quote):
    """Счёт строками — в переписку с клиентом (PaintTab.bill_text)."""
    lines = ['Покраска дисков']
    lines += [f"{_title(line)} — {int(line['total'])} ₽" for line in quote['lines']]
    lines.append(f"Итого: {int(quote['total'])} ₽")
    return '\n'.join(lines)


def _ids(text):
    return [part for part in str(text or '').split(',') if part.strip()]


def quote(diameter, wheels, option_ids):
    """Счёт по выбранному: строки и итог. Считает PaintService — как в старом экране."""
    db = _db()
    try:
        result = _quote(_service(db), diameter, wheels, option_ids)
        return {'lines': [{'title': _title(line), 'total': _rub(line['total'])} for line in result['lines']],
                'total': _rub(result['total']), 'sum': f"{result['total']:g}", 'text': bill_text(result),
                'extras': [line['name'] for line in result['lines'][1:]],
                'name': f"Покраска дисков R{result['diameter']} × {result['wheels']}"}
    finally:
        db.close()


def plates(text=''):
    """Подсказка номера — та же, что в календаре и нарядах."""
    from webui.calendar_api import plates as calendar_plates
    return calendar_plates(text)


def car(plate):
    """Выбрали машину: владелец и размер дисков, если он известен (PaintTab.pick_car)."""
    from webui.calendar_api import _owner_of, _owner_text
    db = _db()
    try:
        plate = normalize_plate(plate or '')
        if not plate:
            return {'plate': '', 'owner': '', 'name': '', 'phone': '', 'diameter': None}
        found_car, owner = _owner_of(db, plate)
        diameter = None
        if found_car is not None and found_car.wheel_diameter:
            try:
                wanted = int(str(found_car.wheel_diameter).upper().lstrip('R'))
            except ValueError:
                wanted = None
            if wanted and any(row['diameter'] == wanted for row in _service(db).sizes()):
                diameter = wanted
        return {'plate': plate, 'owner': _owner_text(owner) or 'новая машина',
                'name': (owner.name or '') if owner else '', 'phone': (owner.phone or '') if owner else '',
                'diameter': diameter}
    finally:
        db.close()


def place_order(body):
    """
    «Оформить покраску»: задача «Покраска» к дате готовности с суммой и
    сообщение в Telegram тому, кто красит (PaintTab.place_order).
    """
    from services import telegram_outbox
    from services.calendar_service import CalendarService, TaskError, parse_day
    plate = normalize_plate(body.get('plate') or '')
    if not plate:
        raise ApiError('Впишите номер машины')
    db = _db()
    try:
        result = _quote(_service(db), body.get('diameter'), body.get('wheels'), body.get('options'))
        if not result['lines']:
            raise ApiError('Выберите размер диска')
        try:
            ready = parse_day(body.get('ready'))
        except TaskError as e:
            raise ApiError(str(e))
        from webui.calendar_api import _owner_of
        _car, owner = _owner_of(db, plate)
        diameter = f"R{result['diameter']}"
        wheels = result['wheels']
        extras = [line['name'] for line in result['lines'][1:]]
        details = ', '.join(extras) if extras else None
        name = owner.name if owner else None
        phone = owner.phone if owner else None
        try:
            CalendarService(db).paint_job(plate, ready, diameter, wheels, result['total'], details=details,
                                          client_name=name, client_phone=phone, created_by='Цех')
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось оформить: {e}')
        who = ' · '.join(x for x in (name, format_phone(phone) if phone else '') if x)
        total = f"{int(result['total']):,}".replace(',', ' ')
        text = (f"<b>Покраска дисков</b>\n{plate}" + (f" · {who}" if who else '') +
                f"\n{diameter} × {wheels}" + (f" · {details}" if details else '') +
                f"\nСумма: {total} ₽ · готово к {ready:%d.%m}")
        telegram_outbox.queue(db, 'paint', text)
        _changed()
        return {'ok': True, 'message': 'Оформлено: задача в календаре, сообщение отправлено в Telegram'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Цены на покраску (PaintTab.open_prices)
# ---------------------------------------------------------------------------

def prices():
    db = _db()
    try:
        service = _service(db)
        return {'sizes': [{'diameter': row['diameter'], 'price': f"{int(row['price'])}"} for row in service.sizes()],
                'options': [dict(_option_row(o), price=f'{int(o.price or 0)}', active=bool(o.is_active))
                            for o in service.options(only_active=False)]}
    finally:
        db.close()


def set_base(diameter, price):
    db = _db()
    try:
        service = _service(db)
        size = _int(diameter, 'Размер')
        if size not in [row['diameter'] for row in service.sizes()]:
            raise ApiError('Такого размера нет')
        value = _price(price)
        service.set_base_price(size, value)
        _changed()
        return {'ok': True, 'price': f'{int(value)}', 'message': f'R{size}: {_rub(value)} за колесо'}
    finally:
        db.close()


def save_option(option_id, body):
    """Цена, «за колесо / за заказ», «показывать» — по одному, как щелчками в старом окне."""
    db = _db()
    try:
        service = _service(db)
        option = service.option(_int(option_id, 'Дополнение'))
        if option is None:
            raise ApiError('Дополнение не найдено')
        fields = {}
        if 'price' in body:
            fields['price'] = _price(body.get('price'))
        if 'per_wheel' in body:
            fields['per_wheel'] = bool(body.get('per_wheel'))
        if 'active' in body:
            fields['is_active'] = bool(body.get('active'))
        if not fields:
            raise ApiError('Нечего сохранять')
        row = service.save_option(option.id, **fields)
        _changed()
        if 'price' in fields:
            message = f'«{row.name}»: {_rub(row.price)}'
        elif 'per_wheel' in fields:
            message = f'«{row.name}»: ' + ('за колесо' if row.per_wheel else 'за заказ')
        else:
            message = f'«{row.name}»: ' + ('показывается' if row.is_active else 'скрыто из калькулятора')
        return {'ok': True, 'price': f'{int(row.price or 0)}', 'message': message}
    finally:
        db.close()


def add_option(body):
    """«+ Дополнение» (владелец 29.11.2026): название, цена, за колесо или за заказ, пояснение."""
    body = body or {}
    name = str(body.get('name') or '').strip()
    if not name:
        raise ApiError('Впишите, что за дополнение')
    if len(name) > 100:
        raise ApiError('Название — до 100 знаков')
    db = _db()
    try:
        service = _service(db)
        if any(o.name.strip().lower() == name.lower() for o in service.options(only_active=False)):
            raise ApiError(f'«{name}» уже есть в списке')
        price = _price(body.get('price'))
        last = max([o.position or 0 for o in service.options(only_active=False)] or [0])
        row = service.save_option(None, name=name, price=price, per_wheel=bool(body.get('per_wheel', True)),
                                  note=str(body.get('note') or '').strip()[:200] or None,
                                  is_active=True, position=last + 1)
        _changed()
        return {'ok': True, 'id': row.id, 'message': f'Добавлено: «{row.name}» — {_rub(row.price)}'}
    finally:
        db.close()


def remove_option(option_id):
    """«Удалить» дополнение насовсем (в старых счетах оно остаётся текстом)."""
    db = _db()
    try:
        service = _service(db)
        option = service.option(_int(option_id, 'Дополнение'))
        if option is None:
            raise ApiError('Дополнение не найдено')
        name = option.name
        service.remove_option(option.id)
        _changed()
        return {'ok': True, 'message': f'Удалено: «{name}»'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Через партнёра (ui/partner_ui.py: JobDialog с ценой с калькулятора)
# ---------------------------------------------------------------------------

def partner_form():
    """Партнёры, виды, кто оформил, правила зарплаты — те же, что в окне «Кассы»."""
    from webui.cash_api import job_form
    return job_form()


def partner_offerings(party_uid):
    from webui.cash_api import offerings
    return offerings(party_uid)


def create_partner_job(body):
    """
    «Оформить» в окне «Работа у партнёра»: как в «Кассе», но с пометкой —
    дополнениями с калькулятора (JobDialog(note=...) в старом экране).
    """
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    from services.partner_service import PartnerService, PartnerError
    from webui.cash_api import _people
    db = _db()
    try:
        people = {p.id: p for p in _people(db)}
        creator = None
        if body.get('creator_id') not in (None, ''):
            creator = people.get(_int(body.get('creator_id'), 'Кто оформил'))
        text = lambda key: (str(body.get(key) or '')).strip() or None
        try:
            party = CalendarService(db).counterparty(body.get('party')) if body.get('party') else None
            if party is None or party.deleted:
                raise PartnerError('Выберите партнёра')
            salary = body.get('salary') or {}
            rule = {'salary_to': salary.get('to') or ps.SAL_NONE, 'salary_mode': salary.get('mode'),
                    'salary_value': str(salary.get('value') or '').strip() or None,
                    'salary_people': [_int(p, 'Сотрудник') for p in (salary.get('people') or [])]}
            if rule['salary_to'] == ps.SAL_CREATOR and creator is None:
                raise PartnerError('Выберите, кто оформил: ему начисляется')
            task = PartnerService(db).create_job(
                party.uid, body.get('name') or '', body.get('our') or '', text('theirs'),
                kind=body.get('kind') or ps.KIND_PAINT, salary=rule,
                creator_id=creator.id if creator else None, needs_client=bool(body.get('needs_client')),
                note=text('note'), created_by=creator.title if creator else None,
                plate=normalize_plate(text('plate') or '') or None,
                client_name=text('client'), client_phone=text('phone'))
        except (PartnerError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'id': task.id, 'num': ps.number_of(task), 'order_id': task.order_id,
                'message': f'Оформлено: работа у партнёра, наряд №{task.order_id}. '
                           f'Дальше — цена партнёра и «да» клиента в карточке работы.'}
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'paint'), lambda p, b, q: form()),
    ('GET', ('api', 'paint', 'quote'), lambda p, b, q: quote(q.get('d'), q.get('w'), _ids(q.get('o')))),
    ('GET', ('api', 'paint', 'plates'), lambda p, b, q: plates(q.get('q', ''))),
    ('GET', ('api', 'paint', 'car'), lambda p, b, q: car(q.get('plate'))),
    ('POST', ('api', 'paint', 'order'), lambda p, b, q: place_order(b)),
    ('GET', ('api', 'paint', 'prices'), lambda p, b, q: prices()),
    ('POST', ('api', 'paint', 'prices', 'base'), lambda p, b, q: set_base(b.get('diameter'), b.get('price'))),
    ('POST', ('api', 'paint', 'options', '{id}'), lambda p, b, q: save_option(p[3], b)),
    ('POST', ('api', 'paint', 'options'), lambda p, b, q: add_option(b)),
    ('DELETE', ('api', 'paint', 'options', '{id}'), lambda p, b, q: remove_option(p[3])),
    ('GET', ('api', 'paint', 'partner', 'form'), lambda p, b, q: partner_form()),
    ('GET', ('api', 'paint', 'partner', 'offerings'), lambda p, b, q: partner_offerings(q.get('party'))),
    ('POST', ('api', 'paint', 'partner', 'job'), lambda p, b, q: create_partner_job(b)),
]
PAGES = {'/paint': 'paint.html'}
NAV = {'Покраска': '/paint'}
