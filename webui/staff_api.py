"""
Раздел «Сотрудники» в новом виде. Раскладка и действия — как в старом
экране (ui/employees_tab.py и его окна):

  · смена: открыть (посты + сколько наличных в кассе) и закрыть (с
    обязательным пересчётом кассы, как CountDialog в ui/cash_tab.py),
    сводка в Telegram и копия базы — как раньше;
  · кто на смене: «Начать смену» / «Закончить смену» по номеру, зарплата
    за текущую смену с разбором по нарядам, посты мойки на день
    (окно «Закрыть пост…»);
  · новый сотрудник: номер, имя, категория, администратор с процентом;
  · список: имя, категория, ставка, ПИН для телефона, партнёры — правки
    по админскому PIN там же, где и в старом экране; «мастера видят свой
    заработок»;
  · зарплата за период по сменам, выдача (аванс — отдельным «да»),
    история выплат и отмена, ведомость за период в файл;
  · категории мастеров (ui/employee_roles_editor.py — в старом окне это
    Настройки → «Категории мастеров»).

Считают и проверяют services (EmployeeService, ShiftService, CashService,
PayoutService, EmployeeRoleService, WashTiming); здесь только данные для
JSON и тексты для человека. Что жило только в Tk-файле (подпись ставки,
группировка зарплаты по сменам, список услуг категории) — повторено здесь
минимально, с пометкой, откуда взято.
"""
import os
import threading
from datetime import datetime, timedelta

from models import Employee
from utils import as_naive, get_moscow_time
from webui.api import ApiError, _db

# Главное окно может поставить сюда «сотрудники/смена поменялись» (как в booking_api)
on_changed = None

# Выгруженные ведомости: номер → путь (открыть — отдельным действием, как в «Отчётах»)
_exports = {}
_exports_lock = threading.Lock()


def _changed(what='staff'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _int(value, what='Номер'):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        raise ApiError(f'{what} — числом')


def _money(value):
    from services.cash_service import money
    return money(value or 0)


def _run(fn):
    """Своя сессия на запрос; ValueError сервисов — текстом для человека."""
    db = _db()
    try:
        try:
            return fn(db)
        except ApiError:
            db.rollback()
            raise
        except ValueError as e:     # CashError, PayoutError — тоже здесь или ниже
            db.rollback()
            raise ApiError(str(e))
    finally:
        db.close()


def _employee(db, employee_id):
    employee = db.query(Employee).filter(Employee.id == _int(employee_id, 'Номер сотрудника')).first()
    if employee is None:
        raise ApiError('Сотрудник не найден')
    return employee


def _duration(start, end=None):
    seconds = max(0, ((as_naive(end) if end else as_naive(get_moscow_time())) - as_naive(start)).total_seconds())
    return f'{int(seconds // 3600)}ч {int(seconds % 3600 // 60)}м'


def _nudge(reason):
    try:
        from services import sync_nudge
        sync_nudge.request(reason)
    except Exception:
        pass


def _verify(db, pin):
    from services.auth_service import AuthService
    if not str(pin or '').strip():
        raise ApiError('Введите админский PIN-код')
    return AuthService(db).verify_pin(str(pin))


# ---------------------------------------------------------------------------
# Экран целиком: смена, кто на смене, список, категории для нового
# ---------------------------------------------------------------------------

def _percent_text(db, emp, roles):
    """Ставка в списке — как EmployeesTab._percent_text (ui/employees_tab.py)."""
    from services import directions
    from services.employee_role_service import works_in
    parts = []
    if directions.tire_on(db) and works_in(emp, directions.TIRE):
        parts.append(f'{emp.salary_percent:.1f}')
    if directions.wash_on(db) and works_in(emp, directions.WASH):
        parts.append(f'мойка {emp.wash_percent or 0:.1f}')
    text = ' / '.join(parts)
    if directions.shop_on(db) and directions.shop_pay_on(db) and emp.shop_percent:
        text += f' / магазин {emp.shop_percent:.1f}'
    if roles.is_admin(emp):
        admin = emp.admin_percent or 0
        text += f' / админ {admin:.1f} со всего' if admin else ' / админ: ставка не задана'
    return text


def _places(db):
    """Куда заводим человека: направления, оба сразу, администратор."""
    from services import directions
    enabled = directions.enabled(db)
    rows = [{'key': d, 'title': directions.title(db, d)} for d in enabled]
    if len(enabled) > 1:
        rows.append({'key': 'both', 'title': 'И там, и там'})
    return rows


def _place_of(db, emp, roles):
    """Где человек в списке. Выключенное направление не показываем."""
    from services import directions
    if roles.is_admin(emp):
        return 'admin'
    enabled = directions.enabled(db)
    if len(enabled) < 2:
        return enabled[0]
    return emp.place or 'both'


def _need_payouts(db):
    from services import tariff
    if not tariff.allowed(db, 'payouts'):
        raise ApiError(f"Выдача зарплаты и ведомость — {tariff.lock_text(db, 'payouts')}")


def _payouts_on(db):
    from services import tariff
    return tariff.allowed(db, 'payouts')


def _salary_on(db):
    from services import tariff
    return tariff.allowed(db, 'salary')


def _posts_lines(db):
    """Сколько постов работает сейчас: «постов: 2» или по направлениям."""
    from services import directions
    from services.wash_timing import lanes
    rows = lanes(db)
    if len(rows) == 1 and not (directions.tire_on(db) and directions.wash_on(db)):
        return [f'постов: {len(rows[0].working())}']
    return [f'{t.TITLE.lower()} — постов: {len(t.working())}' for t in rows]


def _shift_status(db, shift):
    if shift is None:
        return {'open': False, 'text': 'Смена не открыта'}
    start = as_naive(shift.start_time)
    posts = ''.join(f' · {t}' for t in _posts_lines(db))
    return {'open': True, 'id': shift.id,
            'text': f'Смена открыта: {start:%d.%m.%Y %H:%M} (работает {_duration(start)}){posts}'}


def overview():
    from services import EmployeeService, directions
    from services.employee_role_service import EmployeeRoleService
    from services.settings_service import SettingsService
    from services.shift_service import ShiftService

    def build(db):
        service = EmployeeService(db)
        roles = EmployeeRoleService(db)
        try:
            role_rows = roles.offered()
        except Exception:
            db.rollback()
            role_rows = []
        people = []
        for emp in service.get_all_employees():
            people.append({'id': emp.id, 'name': emp.name or '', 'title': emp.title,
                           'place': _place_of(db, emp, roles),
                           'role': roles.role_title(emp), 'percent': _percent_text(db, emp, roles),
                           'phone': ('ПИН есть' if emp.phone_pin_hash else '—')
                                    + (' · партнёры' if emp.can_partners else '')
                                    + (' · наряды' if emp.can_orders else '')
                                    + (' · календарь' if emp.calendar_access else ''),
                           'calendar': int(emp.calendar_access or 0),
                           'created': as_naive(emp.created_at).strftime('%d.%m.%Y') if emp.created_at else ''})
        on_shift = []
        for ws in service.get_active_shifts():
            emp = db.query(Employee).filter(Employee.id == ws.employee_id).first()
            on_shift.append({'id': ws.employee_id, 'title': emp.title if emp else f'№{ws.employee_id}',
                             'since': as_naive(ws.start_time).strftime('%H:%M') if ws.start_time else ''})
        people.sort(key=lambda p: ['tire', 'wash', 'both', 'admin'].index(p['place']))
        where = ' и '.join({'tire': 'шиномонтажа', 'wash': 'мойки'}[d] for d in directions.enabled(db))
        today = as_naive(get_moscow_time()).date()
        return {'shift': _shift_status(db, ShiftService(db).get_current_shift()),
                'on_shift': on_shift, 'employees': people,
                'roles': [{'id': r.id, 'title': r.title, 'is_admin': bool(r.is_admin), 'place': r.place} for r in role_rows],
                'places': _places(db) + [{'key': 'admin', 'title': 'Администратор'}],
                'admin_hint': f'с {where}, сверху — мастерам не меньше',
                'salary_visible': SettingsService(db).get('master_salary_visible', '0') == '1',
                # Зарплата — с «Бизнеса» (01.12.2026)
                'salary_on': _salary_on(db),
                'payouts_on': _payouts_on(db),
                'removed': len(service.removed_employees()),
                'period': {'from': (today - timedelta(days=30)).isoformat(), 'to': today.isoformat()}}
    return _run(build)


# ---------------------------------------------------------------------------
# Новый сотрудник и правки
# ---------------------------------------------------------------------------

def register(body):
    from services import EmployeeService

    def run(db):
        emp_id = _int(body.get('id'), 'Номер сотрудника')
        admin_percent = None
        place = body.get('place') or None
        if body.get('admin') or place == 'admin':
            text = str(body.get('admin_percent') or '').strip().replace(',', '.')
            if not text:
                raise ApiError('Укажите процент от выручки')
            try:
                admin_percent = float(text)
            except ValueError:
                raise ApiError('Процент от выручки — числом, например 5')
        role_id = None
        if admin_percent is None and body.get('role_id') not in (None, ''):
            role_id = _int(body.get('role_id'), 'Категория')
        EmployeeService(db).register_employee(emp_id, body.get('name') or '', role_id=role_id,
                                              admin_percent=admin_percent, place=place)
        _changed()
        return {'ok': True, 'message': f'Сотрудник {emp_id} зарегистрирован' + (
            f' — администратор, {admin_percent:g}% от выручки' if admin_percent is not None else '')}
    return _run(run)


def set_name(employee_id, name):
    from services import EmployeeService

    def run(db):
        emp = EmployeeService(db).set_name(_int(employee_id), name or '')
        _changed()
        return {'ok': True, 'message': f'Имя сохранено: {emp.title}'}
    return _run(run)


def phone_pin(employee_id, value, admin_pin):
    from services import EmployeeService

    def run(db):
        emp = _employee(db, employee_id)
        if not str(admin_pin or '').strip():
            raise ApiError('Введите админский PIN-код')
        EmployeeService(db).set_phone_pin(emp.id, value or '', str(admin_pin))
        _changed()
        done = 'ПИН задан' if str(value or '').strip() else 'ПИН снят'
        return {'ok': True, 'message': f'{done}: {emp.title}. На телефоне заработает после ближайшего обмена — через минуту-две.'}
    return _run(run)


def role_form(employee_id):
    """Окно «Категория»: категории с пояснением, с чего не начисляется."""
    from services.employee_role_service import EmployeeRoleService

    def build(db):
        emp = _employee(db, employee_id)
        options = []
        service = EmployeeRoleService(db)
        rows = service.offered()
        # Категория выключенного направления видна тому, у кого она уже стоит
        own = service.role_of(emp)
        if own is not None and own not in rows:
            rows.append(own)
        for role in sorted(rows, key=lambda r: (bool(r.is_admin), r.place == 'wash', r.id)):
            excluded = sorted(role.excluded)
            note = f'не начисляется: {", ".join(excluded)}' if excluded else 'начисляется со всех услуг'
            if role.place == 'wash':
                note = 'процент с мойки'
            elif role.is_admin:
                note = 'свой процент с выручки'
            if role.can_work_alone is False:
                note += '; один на смене не стоит'
            options.append({'id': role.id, 'title': role.title, 'note': note, 'place': role.place, 'is_admin': bool(role.is_admin)})
        places = _places(db)
        return {'id': emp.id, 'title': f'Категория: {emp.title}', 'current': emp.role_id, 'roles': options,
                'places': places if len(places) > 1 else [], 'place': emp.place or 'both'}
    return _run(build)


def set_role(employee_id, role_id, pin, place=None):
    from services import EmployeeService

    def run(db):
        emp = _employee(db, employee_id)
        if not str(pin or '').strip():
            raise ApiError('Введите админский PIN-код')
        role = None if role_id in (None, '') else _int(role_id, 'Категория')
        EmployeeService(db).update_role(emp.id, role, str(pin), place or None)
        _changed()
        return {'ok': True, 'message': f'Категория сохранена: {emp.title}'}
    return _run(run)


def set_active(employee_id, active, pin):
    """Убрать сотрудника или вернуть (владелец 29.11.2026: «просто можно убирать»)."""
    from services import EmployeeService, PayoutService

    def run(db):
        emp = _employee(db, employee_id)
        if not str(pin or '').strip():
            raise ApiError('Введите админский PIN-код')
        EmployeeService(db).set_active(emp.id, bool(active), str(pin))
        _changed()
        if active:
            return {'ok': True, 'message': f'{emp.title} снова в списке'}
        owed = PayoutService(db).summary(emp.id)['balance']
        tail = f' · к выдаче {owed:.0f} ₽ — выдать можно в «Выдать зарплату…»' if owed >= 0.01 else ''
        return {'ok': True, 'message': f'{emp.title} убран из списка{tail}'}
    return _run(run)


def removed_list():
    from services import EmployeeService, PayoutService

    def build(db):
        payouts = PayoutService(db)
        return {'people': [{'id': e.id, 'title': e.title,
                            'owed': round(float(payouts.summary(e.id)['balance']), 2)}
                           for e in EmployeeService(db).removed_employees()]}
    return _run(build)


def owed_before_remove(employee_id):
    """Сколько ещё должны — сказать в вопросе «Убрать?»."""
    from services import PayoutService

    def build(db):
        emp = _employee(db, employee_id)
        return {'title': emp.title, 'owed': round(float(PayoutService(db).summary(emp.id)['balance']), 2)}
    return _run(build)


def _rate_choices(db, emp):
    """Какие ставки бывают — как change_salary_percent в старом экране."""
    from services import directions
    from services.employee_role_service import EmployeeRoleService
    current = {'tire': emp.salary_percent, 'wash': emp.wash_percent, 'admin': emp.admin_percent,
               'shop': emp.shop_percent}
    from services.employee_role_service import works_in
    choices = [(d, directions.TITLES[d]) for d in directions.enabled(db) if works_in(emp, d)]
    if EmployeeRoleService(db).is_admin(emp):
        choices.append(('admin', 'Администратор: % от выручки'))
    if directions.shop_on(db) and directions.shop_pay_on(db):
        choices.append(('shop', 'Магазин: с продаж'))
    if not choices:      # мойщик, а мойку выключили — показываем, что есть
        choices = [(d, directions.TITLES[d]) for d in directions.enabled(db)]
    return [{'key': k, 'title': t, 'value': f'{current[k] or 0:g}'} for k, t in choices]


def rate_form(employee_id):
    def build(db):
        emp = _employee(db, employee_id)
        return {'id': emp.id, 'title': f'Ставка: {emp.title}', 'choices': _rate_choices(db, emp)}
    return _run(build)


def set_rate(employee_id, direction, percent, pin):
    from services import EmployeeService

    def run(db):
        emp = _employee(db, employee_id)
        keys = [c['key'] for c in _rate_choices(db, emp)]
        direction_ = direction or keys[0]
        if direction_ not in keys:
            raise ApiError('Какую ставку меняем?')
        if not str(pin or '').strip():
            raise ApiError('Введите админский PIN-код')
        text = str(percent if percent is not None else '').strip().replace(',', '.')
        if not text:
            raise ApiError('Введите новый процент')
        try:
            value = float(text)
        except ValueError:
            raise ApiError('Процент — числом, например 40')
        EmployeeService(db).update_salary_percent(emp.id, value, str(pin), direction_)
        _changed()
        return {'ok': True, 'message': f'Ставка обновлена на {value:g}%'}
    return _run(run)


def partners_info(employee_id):
    def build(db):
        emp = _employee(db, employee_id)
        on = not bool(emp.can_partners)
        question = (f'{emp.title}: согласовывать работы с партнёрами? В кабинете на телефоне появится вкладка '
                    '«Партнёры»: переписка с партнёром, его цена, «готово», цена клиенту.' if on
                    else f'{emp.title}: больше не согласовывает с партнёрами?')
        return {'id': emp.id, 'on': on, 'question': question,
                'ok_text': 'Согласовывает' if on else 'Не согласовывает'}
    return _run(build)


def set_partners(employee_id, on):
    """Как toggle_partners в старом экране: без PIN, флаг и обмен."""
    def run(db):
        emp = _employee(db, employee_id)
        emp.can_partners = bool(on)
        db.commit()
        _nudge('кто согласует с партнёрами')
        _changed()
        return {'ok': True, 'message': f'{emp.title}: ' + ('согласует с партнёрами' if on else 'не согласует с партнёрами')}
    return _run(run)


def orders_info(employee_id):
    """Право «Наряды с телефона» (решение владельца 03.12.2026, docs/phone_orders.md)."""
    def build(db):
        emp = _employee(db, employee_id)
        on = not bool(emp.can_orders)
        if not on:
            question = f'{emp.title}: больше не создаёт и не ведёт наряды с телефона?'
        else:
            question = (f'{emp.title}: наряды с телефона? Сможет создать наряд, поставить машину на пост, добавить '
                        'услуги, написать клиенту и согласовать с ним работу. Оплата остаётся на компьютере.')
            if not emp.phone_pin_hash:
                question += ' Чтобы войти в телефоне, нужен ещё ПИН: кнопка «ПИН для телефона».'
        return {'id': emp.id, 'on': on, 'question': question, 'ok_text': 'Включить' if on else 'Выключить'}
    return _run(build)


def set_calendar(employee_id, access):
    """
    «Календарь в телефоне» — каждому своё (решения владельца 03.12.2026):
    видит, записывает машины, ставит задачи. Сумма прав webui/phone_calendar.py.
    """
    def run(db):
        from services import tariff
        emp = _employee(db, employee_id)
        value = _int(access, 'Календарь в телефоне')
        if not 0 <= value <= 7:
            raise ApiError('Отметьте, что можно в календаре')
        # Записывать и не видеть нельзя
        value = value | 1 if value else 0
        if value and not tariff.allowed(db, 'master'):
            raise ApiError(tariff.lock_text(db, 'master'))
        emp.calendar_access = value
        db.commit()
        _nudge('календарь в телефоне')
        _changed()
        text = ', '.join(['видит'] + ['записывает машины'] * bool(value & 2) + ['ставит задачи'] * bool(value & 4)) \
            if value else 'выключен'
        tail = '' if emp.phone_pin_hash or not value else '. Чтобы войти в телефоне, нужен ещё ПИН'
        return {'ok': True, 'message': f'{emp.title}: календарь в телефоне — {text}{tail}'}
    return _run(run)


def set_orders(employee_id, on):
    def run(db):
        from services import tariff
        emp = _employee(db, employee_id)
        if on and not tariff.allowed(db, 'master'):
            raise ApiError(tariff.lock_text(db, 'master'))
        emp.can_orders = bool(on)
        db.commit()
        _nudge('наряды с телефона')
        _changed()
        return {'ok': True, 'message': f'{emp.title}: наряды с телефона ' + ('включены' if on else 'выключены')}
    return _run(run)


def salary_visible(on, pin):
    """«Мастера видят свой заработок в телефоне» — по админскому PIN."""
    from services.settings_service import SettingsService

    def run(db):
        if not _verify(db, pin):
            raise ApiError('Неверный PIN-код')
        SettingsService(db).set('master_salary_visible', '1' if on else '0')
        _nudge('заработок мастеров в телефоне')
        return {'ok': True, 'on': bool(on),
                'message': 'Мастера видят свой заработок в телефоне' if on else 'Мастера не видят свой заработок в телефоне'}
    return _run(run)


# ---------------------------------------------------------------------------
# Кто на смене
# ---------------------------------------------------------------------------

def _need_shift(db):
    from services.shift_service import ShiftService
    if ShiftService(db).get_current_shift() is None:
        raise ApiError('Сначала откройте смену')


def start_work(employee_id):
    from services import EmployeeService

    def run(db):
        _need_shift(db)
        emp_id = _int(employee_id, 'Номер сотрудника')
        EmployeeService(db).start_shift(emp_id)
        _changed()
        return {'ok': True, 'message': f'Смена начата для сотрудника {emp_id}'}
    return _run(run)


def end_work(employee_id):
    from services import EmployeeService

    def run(db):
        _need_shift(db)
        emp_id = _int(employee_id, 'Номер сотрудника')
        EmployeeService(db).end_shift(emp_id)
        _changed()
        return {'ok': True, 'message': f'Смена закончена для сотрудника {emp_id}'}
    return _run(run)


def _salary_people(details):
    """Начисления по людям с разбором по нарядам — как в окнах старого экрана."""
    rows = []
    for _emp_id, data in details.items():
        employee = data['employee']
        orders = data.get('orders') or []
        rows.append({'title': employee.title if employee else f'№{_emp_id}', 'count': len(orders),
                     'salary': _money(data['salary']),
                     'orders': [{'id': o['order_id'], 'plate': o['license_plate'] or '—', 'amount': _money(o['amount']),
                                 'skipped': ', '.join(o.get('skipped') or [])} for o in orders]})
    return rows


def shift_salary():
    """«Зарплата за смену»: кто сколько заработал в открытой смене."""
    from services.shift_service import ShiftService

    def build(db):
        service = ShiftService(db)
        shift = service.get_current_shift()
        if shift is None:
            raise ApiError('Нет открытой смены')
        details = service.get_shift_salary_details(shift.id)
        start = as_naive(shift.start_time)
        from services.settings_service import SettingsService
        return {'sound': SettingsService(db).get('salary_sound', '1') != '0',
                'info': f'Смена: {start:%d.%m.%Y %H:%M} · работает {_duration(start)}',
                'people': _salary_people(details),
                'total': f'Всего начислено: {_money(sum(d["salary"] for d in details.values()))}'}
    return _run(build)


# ---------------------------------------------------------------------------
# Открыть и закрыть смену (касса — как ask_start и CountDialog в ui/cash_tab.py)
# ---------------------------------------------------------------------------

def open_form():
    from services.cash_service import CashService
    from services.shift_service import ShiftService, asks_posts
    from services.wash_timing import lanes

    def build(db):
        if ShiftService(db).get_current_shift() is not None:
            raise ApiError('Уже есть открытая смена. Закройте текущую смену перед открытием новой.')
        suggested = CashService(db).suggested_start()
        # Посты спрашиваем у шиномонтажа и у мойки (03.12.2026) — или не спрашиваем вовсе
        ask = [{'key': t.DIRECTION, 'title': t.TITLE, 'count': max(1, len(t.working())), 'posts': _shift_posts(t)}
               for t in lanes(db) if asks_posts(db, t.DIRECTION)]
        return {'posts': ask,
                'cash': f'{suggested:.0f}' if suggested is not None else '',
                'hint': f'При закрытии прошлой смены было {_money(suggested)}.' if suggested is not None else None}
    return _run(build)


def _shift_posts(timing):
    """Посты в окне «Открытие смены»: что включено и часы — как в настройках."""
    today = as_naive(get_moscow_time()).date()
    closed, for_good = timing.blocks(today), timing.blocked_for_good()
    rows = []
    for post in range(1, timing.configured() + 1):
        opens, closes = timing.hours(post)
        rows.append({'post': post, 'on': post not in for_good, 'opens': opens, 'closes': closes,
                     'note': closed.get(post) if post in for_good else None})
    return rows


def _asked_posts(timing, given):
    """Ответ окна: число постов или [{post, on, opens, closes}] → {пост: [с, до]}."""
    if not isinstance(given, list):
        count = _int(given, f'{timing.TITLE}: число постов')
        if not 1 <= count <= 20:
            raise ApiError(f'{timing.TITLE}: постов — от 1 до 20')
        return count
    picked = {}
    for row in given:
        if not isinstance(row, dict) or not row.get('on'):
            continue
        post = _int(row.get('post'), 'Пост')
        if not 1 <= post <= timing.configured():
            raise ApiError(f'{timing.TITLE}: поста {post} нет')
        try:
            picked[post] = timing.clean_hours(post, row.get('opens'), row.get('closes'))
        except ValueError as e:
            raise ApiError(f'{timing.TITLE}. {e}')
    if not picked:
        raise ApiError(f'{timing.TITLE}: отметьте хотя бы один пост')
    return picked


def open_shift(posts, cash):
    """posts — {'tire': [{post, on, opens, closes}]} или число; чего не спрашивали — как в настройках."""
    from services.cash_service import parse_amount
    from services.shift_service import ShiftService, asks_posts
    from services.wash_timing import lanes

    def run(db):
        asked = {}
        given = posts if isinstance(posts, dict) else {'tire': posts}
        for timing in lanes(db):
            if given.get(timing.DIRECTION) is not None and asks_posts(db, timing.DIRECTION):
                asked[timing.DIRECTION] = _asked_posts(timing, given[timing.DIRECTION])
        if str(cash if cash is not None else '').strip() == '':
            raise ApiError('Сколько наличных сейчас в кассе? Пересчитайте и впишите')
        amount = parse_amount(cash)
        try:
            shift = ShiftService(db).open_shift(open_posts=asked.get('tire'), cash_start=amount,
                                                wash_posts=asked.get('wash'))
        except ValueError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось открыть смену: {e}')
        _changed()
        lines = [f'Время: {as_naive(shift.start_time):%d.%m.%Y %H:%M}']
        lines += [t[:1].upper() + t[1:] for t in _posts_lines(db)]
        lines.append(f'В кассе: {_money(amount)}')
        return {'ok': True, 'message': f'Смена №{shift.id} открыта', 'lines': lines}
    return _run(run)


def close_form():
    """Перед закрытием: вопрос (с неоплаченными нарядами) и сколько должно быть в кассе."""
    from services.cash_service import CashService
    from services.shift_service import ShiftService

    def build(db):
        shift = ShiftService(db).get_current_shift()
        if shift is None:
            raise ApiError('Нет открытой смены')
        question = 'Закрыть текущую смену?'
        try:
            from services.order_service import OrderService
            unpaid = len(OrderService(db).unpaid_orders())
        except Exception:
            db.rollback()
            unpaid = 0
        if unpaid:
            question += (f' Неоплаченных нарядов: {unpaid}. Они останутся открытыми '
                         'и попадут в ту смену, в которой их пробьют.')
        expected = CashService(db).expected(shift)
        return {'id': shift.id, 'question': question, 'unpaid': unpaid,
                'expected': round(expected, 2), 'expected_text': _money(expected)}
    return _run(build)


def close_shift(counted, reason):
    """
    Пересчёт кассы и закрытие смены — одним действием, как в старом окне:
    без пересчёта смену не закрыть; не сошлось — нужна причина.
    """
    from services.cash_service import CashService
    from services.shift_service import ShiftService

    def run(db):
        service = ShiftService(db)
        shift = service.get_current_shift()
        if shift is None:
            raise ApiError('Нет открытой смены')
        if str(counted if counted is not None else '').strip() == '':
            raise ApiError('Введите, сколько наличных пересчитали')
        diff = CashService(db).count(shift, counted, reason)
        try:
            result = service.close_shift(shift.id)
        except ValueError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось закрыть смену: {e}')
        # Сводка владельцу в Telegram (в фоне) и копия базы — как в старом экране
        try:
            from services.shift_report_service import ShiftReportService
            db.refresh(shift)
            ShiftReportService(db).send_summary(shift)
        except Exception as e:
            from logger import log
            log.error(f'Сводку по смене отправить не удалось: {e}')
        try:
            from config import get_db_file_path
            from services import cloud_backup
            cloud_backup.upload_in_background(get_db_file_path(), force=True)
        except Exception as e:
            from logger import log
            log.error(f'Копия базы на сервер не запущена: {e}')
        _changed()
        closed = result['shift']
        hours = result['duration_hours']
        cash_text = f'Пересчитали: {_money(closed.cash_counted)}' + (
            ' · сошлось' if not diff else f' · {"недостача" if diff < 0 else "излишек"} {_money(abs(diff))}')
        return {'ok': True,
                'period': (f'{as_naive(closed.start_time):%d.%m.%Y %H:%M} — {as_naive(closed.end_time):%d.%m.%Y %H:%M}'
                           f' ({int(hours)}ч {int((hours - int(hours)) * 60)}м)'),
                'cash': cash_text, 'cash_tone': 'ok' if not diff else ('bad' if diff < 0 else 'warn'),
                'people': _salary_people(result['employees']),
                'total': f'Всего начислено: {_money(result["total_salary"])}'}
    return _run(run)


# ---------------------------------------------------------------------------
# Зарплата за период, выдача, история, ведомость
# ---------------------------------------------------------------------------

def _date(value, what):
    try:
        return datetime.strptime(str(value or '').strip(), '%Y-%m-%d')
    except ValueError:
        raise ApiError(f'«{what}»: дата — как 01.03.2026')


def _period(date_from, date_to):
    since, until = _date(date_from, 'С'), _date(date_to, 'По')
    if since > until:
        raise ApiError('«С» позже, чем «По» — поменяйте даты местами')
    return since, until + timedelta(days=1) - timedelta(seconds=1)


def salary(employee_id, date_from, date_to):
    """
    «Показать зарплату»: по рабочим дням. День — смена, где оплатили наряд
    (решение владельца 27.10.2026). Группировка — как show_salary в
    ui/employees_tab.py: этой логики в сервисе нет, повторяем её здесь.
    """
    from models import Shift
    from services import EmployeeService

    def build(db):
        if employee_id in (None, ''):
            raise ApiError('Выберите сотрудника')
        emp = _employee(db, employee_id)
        since, until = _period(date_from, date_to)
        opened, days = {}, {}
        for trans in EmployeeService(db).get_salary_report(emp.id, since, until):
            order = trans.work_order
            shift_id = getattr(order, 'shift_id', None)
            if shift_id is not None and shift_id not in opened:
                shift = db.query(Shift).get(shift_id)
                opened[shift_id] = (as_naive(shift.start_time).date()
                                    if shift is not None and shift.start_time else None)
            key = (opened.get(shift_id) if shift_id is not None else None) \
                or as_naive(getattr(order, 'paid_at', None) or trans.transaction_date).date()
            days[key] = days.get(key, 0) + trans.amount
        rows = [{'day': key.strftime('%d.%m.%Y'), 'amount': round(days[key], 2)} for key in sorted(days)]
        return {'title': emp.title, 'rows': rows, 'total': round(sum(days.values()), 2)}
    return _run(build)


def payout_list():
    from services import PayoutService

    def build(db):
        # Убранным, кому ещё должны, тоже можно выдать (решение 29.11.2026)
        rows = [r for r in PayoutService(db).everyone(only_active=False)
                if r['employee'].is_active or abs(r['balance']) >= 0.01]
        if not rows:
            raise ApiError('Нет ни одного сотрудника')
        return {'rows': [{'id': r['employee_id'], 'title': r['title'], 'accrued': _money(r['accrued']),
                          'paid': _money(r['paid']), 'balance': _money(r['balance']),
                          'left': f'{r["balance"]:.0f}' if r['balance'] > 0 else '',
                          'negative': r['balance'] < 0} for r in rows]}
    return _run(build)


def pay(body):
    """«Выдать»: больше остатка — аванс, только после отдельного «да»."""
    from services import PayoutService, PayoutError

    def run(db):
        _need_payouts(db)
        if body.get('employee_id') in (None, ''):
            raise ApiError('Выберите сотрудника')
        emp = _employee(db, body.get('employee_id'))
        amount = str(body.get('amount') if body.get('amount') is not None else '').replace(' ', '').replace(',', '.')
        try:
            PayoutService(db).pay(emp.id, amount, body.get('method') or 'cash', pin=str(body.get('pin') or ''),
                                  comment=body.get('comment') or '', allow_advance=bool(body.get('advance')))
        except PayoutError as e:
            db.rollback()
            if 'аванс' in str(e).lower() and not body.get('advance'):
                return {'ok': False, 'advance': True, 'question': f'{e}. Выдать?'}
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'message': f'Зарплата выдана: {emp.title}'}
    return _run(run)


def payout_history():
    """Последние выдачи — чтобы найти и отменить ошибочную."""
    from models import METHOD_TITLES
    from services import PayoutService

    def build(db):
        rows = []
        for row in PayoutService(db).history(limit=100):
            emp = db.query(Employee).filter(Employee.id == row.employee_id).first()
            rows.append({'id': row.id, 'when': as_naive(row.paid_at).strftime('%d.%m.%Y %H:%M'),
                         'who': emp.title if emp else f'№{row.employee_id}', 'amount': _money(row.amount),
                         'method': METHOD_TITLES.get(row.method, row.method),
                         'source': 'дашборд' if row.source == 'dashboard' else 'цех',
                         'question': (f'Отменить выдачу {row.amount:.0f} руб. ({emp.title if emp else row.employee_id})? '
                                      'Запись будет удалена, остаток вернётся.')})
        return {'rows': rows}
    return _run(build)


def cancel_payout(payout_id, pin):
    from services import PayoutService, PayoutError

    def run(db):
        if not str(pin or '').strip():
            raise ApiError('Введите админский PIN-код')
        try:
            PayoutService(db).cancel(_int(payout_id, 'Выплата'), str(pin))
        except PayoutError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'message': 'Выплата отменена, остаток вернулся'}
    return _run(run)


def statement(date_from, date_to):
    """«Ведомость за период»: начислено, выдано, остаток — в файл (как в старом экране)."""
    from services import PayoutService, export_rows

    def run(db):
        _need_payouts(db)
        since, until = _period(date_from, date_to)
        rows = PayoutService(db).statement(since, until.replace(hour=23, minute=59, second=59))
        if not rows:
            raise ApiError('За этот период ни начислений, ни выплат')
        table = [[r['title'], r['accrued'], r['cash'], r['card'], r['paid'], r['balance']] for r in rows]
        table.append(['ИТОГО'] + [sum(r[k] for r in rows) for k in ('accrued', 'cash', 'card', 'paid', 'balance')])
        title = f'Ведомость по зарплате с {since:%d.%m.%Y} по {until:%d.%m.%Y}'
        try:
            path = export_rows('vedomost', ['Сотрудник', 'Начислено', 'Выдано наличными', 'Выдано на карту',
                                            'Выдано всего', 'Остаток к выдаче'], table, title=title, db=db)
        except Exception as e:
            raise ApiError(f'Не удалось сохранить: {e}')
        with _exports_lock:
            number = len(_exports) + 1
            _exports[number] = path
        return {'ok': True, 'id': number, 'path': path, 'file': os.path.basename(path)}
    return _run(run)


def open_statement(number):
    from services.export_service import open_file
    with _exports_lock:
        path = _exports.get(int(number))
    if path is None:
        raise ApiError('Файл не найден — сохраните ведомость ещё раз')
    if not open_file(path):
        raise ApiError(f'Не получилось открыть файл: {path}')
    return {'ok': True}


# ---------------------------------------------------------------------------
# Посты на сегодня: закрыть (заболел, ремонт) и открыть — шиномонтаж и мойка
# ---------------------------------------------------------------------------

def posts_today():
    from services.wash_timing import lanes, BLOCK_REASONS

    def build(db):
        now = as_naive(get_moscow_time())
        day = now.date()
        groups = []
        for timing in lanes(db):
            closed, for_good = timing.blocks(day), timing.blocked_for_good()
            rows = []
            for post in range(1, timing.total() + 1):
                until = 'пока не откроете' if post in for_good else 'до конца дня'
                queue = timing.queue(post, now)
                if queue:
                    due = timing.due(queue[0])
                    plate = queue[0].car.license_plate if queue[0].car else ''
                    text, tone = f'{plate} · ' + (f'до {timing.when_text(due, day)}' if due else 'готовится'), 'work'
                    if post in closed:
                        text += f' · потом закрыт {until} ({closed[post]})'
                elif post in closed:
                    text, tone = f'закрыт {until} · {closed[post]}', 'muted'
                else:
                    opens, closes = timing.hours(post, day)
                    text, tone = f'свободен · работает {opens}–{closes}', 'free'
                rows.append({'post': post, 'text': text, 'tone': tone, 'busy': bool(queue), 'blocked': post in closed})
            groups.append({'key': timing.DIRECTION, 'title': timing.TITLE, 'posts': rows})
        return {'title': f'Посты — сегодня, {day:%d.%m}', 'groups': groups, 'reasons': list(BLOCK_REASONS)}
    return _run(build)


def _post_timing(db, direction, post):
    from services.wash_timing import lanes
    timing = next((t for t in lanes(db) if t.DIRECTION == direction), None)
    number = _int(post, 'Пост')
    if timing is None or not 1 <= number <= timing.total():
        raise ApiError(f'Поста {number} нет')
    return timing, number


def _post_changed(db, text):
    from services import sync_nudge
    try:
        from services.audit_service import AuditService
        AuditService(db).log('posts.block', text)
    except Exception:
        db.rollback()
    # Окна записи у клиентов считаются по работающим постам
    sync_nudge.request('посты на сегодня')
    _changed('posts')


def post_block(direction, post, reason, always):
    def run(db):
        timing, number = _post_timing(db, direction, post)
        timing.block(number, as_naive(get_moscow_time()).date(), reason, always=bool(always))
        until = 'пока не откроете' if always else 'до конца дня'
        _post_changed(db, f'{timing.TITLE}, пост {number}: закрыт {until} ({reason})')
        return {'ok': True, 'message': f'{timing.TITLE}: пост {number} закрыт {until}'}
    return _run(run)


def post_unblock(direction, post):
    def run(db):
        timing, number = _post_timing(db, direction, post)
        timing.unblock(number, as_naive(get_moscow_time()).date())
        _post_changed(db, f'{timing.TITLE}, пост {number}: открыт')
        return {'ok': True, 'message': f'{timing.TITLE}: пост {number} открыт'}
    return _run(run)


# ---------------------------------------------------------------------------
# Категории мастеров (ui/employee_roles_editor.py): с каких услуг не начислять
# ---------------------------------------------------------------------------

def _role(db, role_id):
    from services.employee_role_service import EmployeeRoleService
    role = EmployeeRoleService(db).get(_int(role_id, 'Категория'))
    if role is None:
        raise ApiError('Категория не найдена')
    return role


def _role_groups(db, service, role):
    """Какие услуги показать галочками; одна группа — без заголовка."""
    groups = service.service_groups(role)
    return [(None, groups[0][1])] if len(groups) == 1 else groups


def roles():
    from services.employee_role_service import EmployeeRoleService

    def build(db):
        rows = EmployeeRoleService(db).offered()
        return {'roles': [{'id': r.id, 'title': r.title, 'excluded': len(r.excluded)} for r in rows]}
    return _run(build)


def role_card(role_id):
    from services import directions
    from services.employee_role_service import EmployeeRoleService

    def build(db):
        service = EmployeeRoleService(db)
        role = _role(db, role_id)
        excluded = role.excluded
        groups = _role_groups(db, service, role)
        notes = []
        if not groups:
            notes.append('Мойщикам — только процент мойки, исключать нечего.')
        if role.is_admin:
            notes.append('Товары наряда (вентили, грузики, химия): при базе «от выручки» процент идёт и с них, '
                         'при «минус расходники» — нет.'
                         + (' Магазин — по правилам в «Мастерах и зарплате».' if directions.shop_on(db) else ''))
        gone = sorted(excluded - set(service.service_names()))
        if gone:
            notes.append('Нет в прайсе, но исключены: ' + ', '.join(gone))
        return {'id': role.id, 'title': role.title, 'can_work_alone': role.can_work_alone is not False,
                'is_admin': bool(role.is_admin), 'employees': service.count_employees(role.id),
                'places': _places(db) if len(directions.enabled(db)) > 1 and not role.is_admin else [],
                'place': role.place or 'both',
                'groups': [{'title': t, 'names': [{'name': n, 'off': n in excluded} for n in names]}
                           for t, names in groups],
                'notes': notes}
    return _run(build)


def role_add(title):
    from services.employee_role_service import EmployeeRoleService

    def run(db):
        role = EmployeeRoleService(db).add(title or '')
        _changed()
        return {'ok': True, 'id': role.id, 'message': f'Категория «{role.title}» добавлена'}
    return _run(run)


def role_update(role_id, body):
    """Правки категории сохраняются сразу — как в старом редакторе."""
    from services.employee_role_service import EmployeeRoleService

    def run(db):
        service = EmployeeRoleService(db)
        role = _role(db, role_id)
        if 'title' in body:
            service.rename(role.id, body.get('title') or '')
        if 'can_work_alone' in body:
            service.set_can_work_alone(role.id, bool(body.get('can_work_alone')))
        if 'place' in body:
            service.set_place(role.id, body.get('place'))
        if 'is_admin' in body:
            service.set_admin(role.id, bool(body.get('is_admin')))
        if 'excluded' in body:
            names = body.get('excluded') or []
            if not isinstance(names, list):
                raise ApiError('Непонятный список услуг')
            shown = {n for _t, group in _role_groups(db, service, role) for n in group}
            # Исключённое, чего в окне не видно (мойка у мастерской категории,
            # снятые с прайса), не теряем
            keep = role.excluded - shown
            service.set_excluded(role.id, {str(n) for n in names if str(n) in shown} | keep)
        _changed()
        return {'ok': True}
    return _run(run)


def role_delete(role_id):
    from services.employee_role_service import EmployeeRoleService

    def run(db):
        role = _role(db, role_id)
        title = role.title
        EmployeeRoleService(db).delete(role.id)
        _changed()
        return {'ok': True, 'message': f'Категория «{title}» удалена'}
    return _run(run)


ROUTES = [
    ('GET', ('api', 'people'), lambda p, b, q: overview()),
    ('POST', ('api', 'people'), lambda p, b, q: register(b)),
    ('POST', ('api', 'people', '{id}', 'name'), lambda p, b, q: set_name(p[2], b.get('name'))),
    ('GET', ('api', 'people', 'removed'), lambda p, b, q: removed_list()),
    ('GET', ('api', 'people', '{id}', 'owed'), lambda p, b, q: owed_before_remove(p[2])),
    ('POST', ('api', 'people', '{id}', 'remove'), lambda p, b, q: set_active(p[2], False, b.get('pin'))),
    ('POST', ('api', 'people', '{id}', 'restore'), lambda p, b, q: set_active(p[2], True, b.get('pin'))),
    ('POST', ('api', 'people', '{id}', 'phone-pin'), lambda p, b, q: phone_pin(p[2], b.get('phone_pin'), b.get('pin'))),
    ('GET', ('api', 'people', '{id}', 'role'), lambda p, b, q: role_form(p[2])),
    ('POST', ('api', 'people', '{id}', 'role'), lambda p, b, q: set_role(p[2], b.get('role_id'), b.get('pin'),
                                                                          b.get('place'))),
    ('GET', ('api', 'people', '{id}', 'rate'), lambda p, b, q: rate_form(p[2])),
    ('POST', ('api', 'people', '{id}', 'rate'), lambda p, b, q: set_rate(
        p[2], b.get('direction'), b.get('percent'), b.get('pin'))),
    ('POST', ('api', 'people', '{id}', 'calendar'), lambda p, b, q: set_calendar(p[2], b.get('access'))),
    ('GET', ('api', 'people', '{id}', 'orders'), lambda p, b, q: orders_info(p[2])),
    ('POST', ('api', 'people', '{id}', 'orders'), lambda p, b, q: set_orders(p[2], b.get('on'))),
    ('GET', ('api', 'people', '{id}', 'partners'), lambda p, b, q: partners_info(p[2])),
    ('POST', ('api', 'people', '{id}', 'partners'), lambda p, b, q: set_partners(p[2], b.get('on'))),
    ('POST', ('api', 'people', 'salary-visible'), lambda p, b, q: salary_visible(b.get('on'), b.get('pin'))),
    ('POST', ('api', 'people', 'work', 'start'), lambda p, b, q: start_work(b.get('id'))),
    ('POST', ('api', 'people', 'work', 'end'), lambda p, b, q: end_work(b.get('id'))),
    ('GET', ('api', 'people', 'shift', 'salary'), lambda p, b, q: shift_salary()),
    ('GET', ('api', 'people', 'shift', 'open'), lambda p, b, q: open_form()),
    ('POST', ('api', 'people', 'shift', 'open'), lambda p, b, q: open_shift(b.get('posts'), b.get('cash'))),
    ('GET', ('api', 'people', 'shift', 'close'), lambda p, b, q: close_form()),
    ('POST', ('api', 'people', 'shift', 'close'), lambda p, b, q: close_shift(b.get('counted'), b.get('reason'))),
    ('GET', ('api', 'people', '{id}', 'salary'), lambda p, b, q: salary(p[2], q.get('from'), q.get('to'))),
    ('GET', ('api', 'people', 'payout'), lambda p, b, q: payout_list()),
    ('POST', ('api', 'people', 'payout'), lambda p, b, q: pay(b)),
    ('GET', ('api', 'people', 'payouts'), lambda p, b, q: payout_history()),
    ('POST', ('api', 'people', 'payouts', '{id}', 'cancel'), lambda p, b, q: cancel_payout(p[3], b.get('pin'))),
    ('POST', ('api', 'people', 'statement'), lambda p, b, q: statement(b.get('from'), b.get('to'))),
    ('POST', ('api', 'people', 'statement', '{id}', 'open'), lambda p, b, q: open_statement(p[3])),
    ('GET', ('api', 'people', 'posts'), lambda p, b, q: posts_today()),
    ('POST', ('api', 'people', 'posts', '{id}', 'block'), lambda p, b, q: post_block(
        b.get('direction'), p[3], b.get('reason'), b.get('always'))),
    ('POST', ('api', 'people', 'posts', '{id}', 'unblock'), lambda p, b, q: post_unblock(b.get('direction'), p[3])),
    ('GET', ('api', 'people', 'roles'), lambda p, b, q: roles()),
    ('POST', ('api', 'people', 'roles'), lambda p, b, q: role_add(b.get('title'))),
    ('GET', ('api', 'people', 'roles', '{id}'), lambda p, b, q: role_card(p[3])),
    ('PATCH', ('api', 'people', 'roles', '{id}'), lambda p, b, q: role_update(p[3], b)),
    ('DELETE', ('api', 'people', 'roles', '{id}'), lambda p, b, q: role_delete(p[3])),
]
PAGES = {'/staff': 'staff.html'}
NAV = {'Сотрудники': '/staff'}
