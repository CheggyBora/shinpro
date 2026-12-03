"""
Раздел «Календарь» в новом виде. Раскладка и действия — как в старом
экране (ui/calendar_tab.py, окно ui/task_dialog.py, поле номера
ui/plate_picker.py, «всё по машине» ui/car_info.py, разделы задач
ui/task_sections_editor.py):

  · месяц (справа — список выбранного дня), неделя и день по часам
    (день — тремя колонками: вчера, выбранный шире, завтра); записи без
    времени — полосой сверху; просроченные — в список сегодняшнего дня;
  · фильтры: направление (когда включена мойка) и разделы с «Комментариями»
    — запоминаются той же настройкой, что в старом окне;
  · задача и комментарий: создать, поправить, «Сделано» / «Вернуть в
    работу», перенести (+1 час, завтра, через неделю), удалить;
    новая задача — в Telegram тем, кого отметили в «Уведомить»;
  · работа у партнёра открывается своей карточкой (раздел «Касса»);
  · редактор разделов задач (как в «Настройки» → «Календарь»).

Считают и проверяют services (CalendarService, task_sections). Здесь —
данные для JSON и то немногое, что в старом виде жило только в окне Tk
(раскладка по часам, фильтр, поля окна задачи); такие места помечены.
"""
import base64
import io
import re
from datetime import date, timedelta

from logger import log
from models import calendar as cal
from models.calendar import CalendarTask, KIND_NOTE, KIND_TASK, KINDS, WORK
from utils import get_moscow_time, as_naive, normalize_plate, format_phone
from webui.api import ApiError, _db

# Главное окно может поставить сюда «календарь поменялся» (как в booking_api)
on_changed = None

# Те же настройки, что у старого экрана: выбор общий для обоих видов
FILTER_KEY = 'calendar_filter'
DIRECTION_KEY = 'calendar_direction'
DIRECTION_TITLES = {'all': 'Все', 'tire': 'Шиномонтаж', 'wash': 'Мойка'}
NOTE = KIND_NOTE
# Кто ставит и отмечает задачи из цеха (ui/task_dialog.py: WHO)
WHO = 'Цех'
SOURCE_TITLES = {'shop': 'цех', 'dashboard': 'дашборд', 'auto': 'программа', 'cabinet': 'кабинет клиента'}
KIND_TITLES = {KIND_TASK: 'Задача', KIND_NOTE: 'Комментарий'}
WEEKDAYS = ['пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс']
WEEKDAYS_FULL = ['Понедельник', 'Вторник', 'Среда', 'Четверг', 'Пятница', 'Суббота', 'Воскресенье']
MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа',
          'сентября', 'октября', 'ноября', 'декабря']
MONTHS_NOM = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август',
              'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь']
VIEWS = ('month', 'week', 'day')
# В клетке месяца — столько записей, остальное «ещё N»
MONTH_CELL_ITEMS = 3
# Задача без «до» на сетке — полчаса
DEFAULT_MINUTES = 30
WHERE = {('tire',): 'Шиномонтаж', ('wash',): 'Мойка', ('tire', 'wash'): 'Шиномонтаж и мойка'}
_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')


def _changed(what='calendar'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _now():
    return as_naive(get_moscow_time())


def _service(db):
    from services.calendar_service import CalendarService
    from services import task_sections
    # Разделы — из настроек: тот же список, что видит старое окно
    task_sections.refresh(db)
    return CalendarService(db)


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def _wash(db):
    from services import directions
    return directions.wash_on(db)


def _int(value, what='Номер'):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _day(value, fallback):
    from services.calendar_service import parse_day, TaskError
    if value in (None, ''):
        return fallback
    try:
        return parse_day(value)
    except TaskError as e:
        raise ApiError(str(e))


def _rub(value):
    return f'{value:,.0f} ₽'.replace(',', ' ')


def day_title(day):
    return f'{WEEKDAYS_FULL[day.weekday()]}, {day.day} {MONTHS[day.month - 1]}'


def _minutes(text):
    hours, minutes = (int(p) for p in text.split(':'))
    return hours * 60 + minutes


def _hour(text, fallback):
    try:
        return int(str(text).split(':')[0])
    except (TypeError, ValueError):
        return fallback


def time_text(task):
    """«11:00–12:30», «14:00» или пусто (ui/task_dialog.py)."""
    if not task.due_time:
        return ''
    return task.due_time + (f'–{task.end_time}' if task.end_time else '')


def _colors(key):
    fg, bg = cal.CATEGORY_COLORS.get(key) or cal.CATEGORY_COLORS.get(WORK) or ('#1d4ed8', '#dbeafe')
    if not (_COLOR.match(fg or '') and _COLOR.match(bg or '')):
        fg, bg = '#1d4ed8', '#dbeafe'
    return fg, bg


# ---------------------------------------------------------------------------
# Фильтры — как в старом экране (ui/calendar_tab.py: они жили только там)
# ---------------------------------------------------------------------------

def _direction(db):
    """Фильтр направления: all / tire / wash. Мойка выключена — строки нет, значит «Все»."""
    if not _wash(db):
        return 'all'
    found = _settings(db).get(DIRECTION_KEY, 'all') or 'all'
    return found if found in DIRECTION_TITLES else 'all'


def shown_categories(db, direction):
    """Разделы, которые сейчас можно выбрать: по фильтру направления."""
    if direction == 'all':
        found = cal.categories_of('tire') + [c for c in cal.categories_of('wash')
                                             if c not in cal.categories_of('tire')]
        return found if _wash(db) else cal.categories_of('tire')
    return cal.categories_of(direction)


def filter_keys(db, direction):
    return shown_categories(db, direction) + [NOTE]


def _filters(db, direction):
    raw = _settings(db).get(FILTER_KEY, '') or ''
    keys = filter_keys(db, direction)
    return {c for c in raw.split(',') if c in keys}


def _save_filters(db, direction, filters):
    _settings(db).set(FILTER_KEY, ','.join(c for c in filter_keys(db, direction) if c in filters))


def set_filter(direction=None, toggle=None):
    """Направление или щелчок по разделу — как toggle_filter в старом экране."""
    db = _db()
    try:
        _service(db)
        if direction is not None:
            if direction not in DIRECTION_TITLES:
                raise ApiError('Непонятное направление')
            if direction != 'all' and not _wash(db):
                raise ApiError('Мойка выключена')
            _settings(db).set(DIRECTION_KEY, direction)
        if toggle is not None:
            current = _direction(db)
            keys = filter_keys(db, current)
            filters = _filters(db, current)
            if toggle == 'all':
                filters = set()
            elif toggle not in keys:
                raise ApiError('Такого раздела нет')
            elif not filters:
                filters = {toggle}
            elif toggle in filters:
                filters.discard(toggle)
            else:
                filters.add(toggle)
            if filters == set(keys):
                filters = set()
            _save_filters(db, current, filters)
        return {'ok': True}
    finally:
        db.close()


def _filter_chips(db, direction, filters):
    chips = []
    for key in filter_keys(db, direction) + ['all']:
        on = (not filters) if key == 'all' else (not filters or key in filters)
        if key == 'all':
            chips.append({'key': key, 'title': 'Все', 'on': on})
        elif key == NOTE:
            chips.append({'key': key, 'title': 'Комментарии', 'on': on, 'note': True})
        else:
            fg, bg = _colors(key)
            chips.append({'key': key, 'title': cal.CATEGORY_TITLES.get(key, key), 'on': on,
                          'color': fg, 'background': bg})
    return chips


# ---------------------------------------------------------------------------
# Запись календаря для показа
# ---------------------------------------------------------------------------

def _party_name(service, uid, cache):
    if not uid:
        return None
    if uid not in cache:
        party = service.counterparty(uid)
        cache[uid] = party.name if party is not None else None
    return cache[uid]


def _item(service, task, now, wash, cache, day=None, overdue=False):
    """Всё, что нужно клетке месяца, строке списка, сетке и подсказке."""
    note = task.kind == KIND_NOTE
    today = now.date()
    late = not note and not task.done_at and task.due_date < today
    done = bool(task.done_at)
    state = None if note else service.state(task, now)
    tone = 'note' if note else 'done' if done else 'late' if late else 'cat'
    fg, bg = _colors(task.category)
    party = None if note else _party_name(service, task.counterparty_uid, cache)
    cat_title = cal.CATEGORY_TITLES.get(task.category, task.category)
    body = (task.note or task.title) if note else task.title
    sub = []
    if not note:
        if party:
            sub.append(party)
        if task.client_name and task.license_plate:
            sub.append(task.client_name)
        if task.note:
            sub.append(task.note.splitlines()[0][:90])
        if task.amount:
            sub.append(_rub(task.amount))
        if done:
            sub.append(f'сделано · {task.done_by or ""} {as_naive(task.done_at):%H:%M}'.replace('  ', ' '))
    # Подсказка при наведении: полный текст без открытия окна
    tip = [body, time_text(task) or 'без времени', 'комментарий' if note else cat_title]
    if not note:
        if task.license_plate:
            tip.append(task.license_plate + (f' · {task.client_name}' if task.client_name else ''))
        if party:
            tip.append(party)
        if task.note:
            tip.append(task.note[:300])
        if task.amount:
            tip.append(_rub(task.amount))
        if done:
            tip.append(f'сделано · {task.done_by or ""}')
    when = time_text(task) or ('' if note else '—')
    if overdue and day is not None and task.due_date != day:
        when = f'{task.due_date:%d.%m}'
    short = ('✎ ' + task.title) if note else ((f'{task.due_time} ' if task.due_time else '') + task.title)
    direction = task.direction or 'tire'
    return {'id': task.id, 'kind': task.kind or KIND_TASK, 'note': note, 'title': task.title, 'body': body,
            'short': short, 'time': time_text(task), 'when': when, 'date': task.due_date.isoformat(),
            'due_time': task.due_time, 'end_time': task.end_time,
            'category': task.category, 'cat_title': cat_title, 'color': fg, 'background': bg,
            'tone': tone, 'late': late, 'overdue': bool(overdue), 'done': done,
            'soon': state == 'soon', 'past': state == 'overdue' and not late,
            'plate': task.license_plate, 'sub': ' · '.join(sub), 'tip': '\n'.join(t for t in tip if t),
            'direction': direction, 'dir_title': DIRECTION_TITLES[direction] if wash else None,
            'partner': bool(getattr(task, 'partner_kind', None))}


def _day_list(service, day, categories, direction, now, wash):
    """Список дня справа в месяце: сегодня — ещё и просроченные прошлых дней."""
    cache = {}
    rows = []
    if day == now.date():
        rows += [(t, True) for t in service.overdue(day, categories, direction)]
    late = lambda t: t.kind != KIND_NOTE and not t.done_at and t.due_date < now.date()
    rows += [(t, late(t)) for t in service.day(day, categories, direction)]
    return {'day': day.isoformat(), 'title': day_title(day),
            'rows': [_item(service, t, now, wash, cache, day=day, overdue=o) for t, o in rows]}


def _hours(db, tasks):
    """Сетка — по часам работы точки, но так, чтобы влезли все записи."""
    settings = _settings(db)
    # Сетка — по времени работы точки (02.12.2026), а не по часам записи
    start = _hour(settings.get('tire_work_opens_at') or '09:00', 9)
    end = _hour(settings.get('tire_work_closes_at') or '21:00', 21)
    if end <= start:
        start, end = 9, 21
    for task in tasks:
        if task.due_time:
            start = min(start, _minutes(task.due_time) // 60)
            last = _minutes(task.end_time) if task.end_time else _minutes(task.due_time) + DEFAULT_MINUTES
            end = max(end, -(-last // 60))
    return start, min(end, 24)


def lanes(tasks):
    """
    Записи, идущие одновременно, — рядом, а не друг на друге (как _lanes
    в старом экране). [(запись, дорожка, сколько дорожек в её группе)].
    """
    items = sorted(tasks, key=lambda t: _minutes(t.due_time))
    result, group, ends, group_end = [], [], [], -1

    def flush():
        count = max((lane for _t, lane in group), default=-1) + 1
        result.extend((task, lane, count) for task, lane in group)

    for task in items:
        start = _minutes(task.due_time)
        end = _minutes(task.end_time) if task.end_time else start + DEFAULT_MINUTES
        if group and start >= group_end:
            flush()
            group, ends = [], []
        lane = next((n for n, last in enumerate(ends) if last <= start), len(ends))
        if lane == len(ends):
            ends.append(end)
        else:
            ends[lane] = end
        group.append((task, lane))
        group_end = max(group_end, end) if group[:-1] else end
    if group:
        flush()
    return result


def _grid(db, service, view, selected, days, found, now, wash):
    """Неделя и день: колонки, полоса «без времени», записи по часам."""
    cache = {}
    today = now.date()
    columns = []
    for day in days:
        main = view == 'day' and day == selected
        columns.append({'date': day.isoformat(), 'head': day_title(day) if main else f'{WEEKDAYS[day.weekday()]} {day.day}',
                        'main': main, 'today': day == today, 'weight': 2 if main else 1,
                        'side': (None if view != 'day' or main else 'prev' if day < selected else 'next'),
                        'loose': [], 'timed': []})
    timed_all = []
    for column, day in zip(columns, days):
        for task in found.get(day, []):
            if not task.due_time or task.due_date != day:
                item = _item(service, task, now, wash, cache, day=day, overdue=task.due_date != day)
                if task.due_date != day:
                    item['short'] = f'{task.due_date:%d.%m} {item["short"]}'
                column['loose'].append(item)
        timed = [t for t in found.get(day, []) if t.due_time and t.due_date == day]
        timed_all += timed
        for task, lane, count in lanes(timed):
            item = _item(service, task, now, wash, cache, day=day)
            start = _minutes(task.due_time)
            item.update(start=start, end=_minutes(task.end_time) if task.end_time else start + DEFAULT_MINUTES,
                        lane=lane, lanes=count)
            column['timed'].append(item)
    first, last = _hours(db, timed_all)
    result = {'columns': columns, 'hours': [first, last]}
    if today in days:
        result['now'] = now.hour * 60 + now.minute
    return result


def calendar(view='month', day=None):
    """Всё для экрана: заголовок, фильтры, сетка выбранного вида."""
    from services import directions
    db = _db()
    try:
        service = _service(db)
        now = _now()
        today = now.date()
        view = view if view in VIEWS else 'month'
        selected = _day(day, today)
        wash = _wash(db)
        direction = _direction(db)
        filters = _filters(db, direction)
        categories = filters or None
        query = None if direction == 'all' else direction
        result = {'view': view, 'day': selected.isoformat(), 'today': today.isoformat(), 'wash': wash,
                  'enabled': [d for d in directions.enabled(db) if d in ('tire', 'wash')],
                  'direction': direction,
                  'directions': [{'key': k, 'title': DIRECTION_TITLES[k], 'on': k == direction}
                                 for k in ('all', 'tire', 'wash')] if wash else [],
                  'filters': _filter_chips(db, direction, filters),
                  # «Календарь (N)» в старом меню — то же число
                  'overdue': service.overdue_count(now)}
        if view == 'month':
            first = selected.replace(day=1)
            result['title'] = f'{MONTHS_NOM[first.month - 1]} {first.year}'
            start = first - timedelta(days=first.weekday())
            next_month = (first + timedelta(days=32)).replace(day=1)
            weeks = ((next_month - start).days + 6) // 7
            found = service.days(start, weeks * 7, categories, query)
            cache = {}
            cells = []
            for n in range(weeks * 7):
                cell_day = start + timedelta(days=n)
                rows = found.get(cell_day, [])
                cells.append({'date': cell_day.isoformat(), 'day': cell_day.day,
                              'other': cell_day.month != first.month, 'today': cell_day == today,
                              'items': [_item(service, t, now, wash, cache) for t in rows[:MONTH_CELL_ITEMS]],
                              'more': max(0, len(rows) - MONTH_CELL_ITEMS)})
            result['month'] = {'weekdays': WEEKDAYS, 'cells': cells}
            result['side'] = _day_list(service, selected, categories, query, now, wash)
        elif view == 'week':
            start = selected - timedelta(days=selected.weekday())
            end = start + timedelta(days=6)
            result['title'] = (f'{start.day}–{end.day} {MONTHS[end.month - 1]}' if start.month == end.month
                               else f'{start.day} {MONTHS[start.month - 1]} – {end.day} {MONTHS[end.month - 1]}')
            found = service.days(start, 7, categories, query)
            result['grid'] = _grid(db, service, view, selected, list(found), found, now, wash)
        else:
            # День — тремя колонками: вчера, выбранный (шире) и завтра
            result['title'] = day_title(selected)
            found = service.days(selected - timedelta(days=1), 3, categories, query)
            if selected == today:
                # Просроченные прошлых дней — в полосу «без времени»
                found[selected] = service.overdue(selected, categories, query) + found[selected]
            result['grid'] = _grid(db, service, view, selected, list(found), found, now, wash)
        return result
    finally:
        db.close()


def day_list(day=None):
    """Щелчок по дню в месяце: только список справа, сетку не трогаем."""
    db = _db()
    try:
        service = _service(db)
        now = _now()
        direction = _direction(db)
        filters = _filters(db, direction)
        return _day_list(service, _day(day, now.date()), filters or None,
                         None if direction == 'all' else direction, now, _wash(db))
    finally:
        db.close()


def shift_day(view, day, step):
    """‹ › — на месяц, неделю или день, смотря что открыто."""
    now = _now()
    selected = _day(day, now.date())
    step = 1 if _int(step, 'Шаг') > 0 else -1
    if view == 'month':
        first = selected.replace(day=1)
        month = first.month - 1 + step
        target = date(first.year + month // 12, month % 12 + 1, 1)
        today = now.date()
        selected = today if (today.year, today.month) == (target.year, target.month) else target
    elif view == 'week':
        selected += timedelta(days=7 * step)
    else:
        selected += timedelta(days=step)
    return {'day': selected.isoformat()}


# ---------------------------------------------------------------------------
# Окно задачи (ui/task_dialog.py)
# ---------------------------------------------------------------------------

def _people(db):
    """Все, кому бот может написать: нажавшие «Старт» и люди из «Доступа»."""
    from services.telegram_service import TelegramService
    telegram = TelegramService(db)
    people = [r for r in telegram.get_recipients() if r.chat_id]
    known = {r.chat_id for r in people}
    people += [r for r in telegram.staff_recipients('task') if r.chat_id not in known]
    return people


def _category_rows(direction, keep=None):
    keys = list(cal.categories_of(direction))
    # У старой задачи раздел могли скрыть — показываем его, чтобы правка не сбросила раздел
    if keep and keep not in keys and keep in cal.known_categories(direction):
        keys.append(keep)
    rows = []
    for key in keys:
        fg, bg = _colors(key)
        rows.append({'key': key, 'title': cal.CATEGORY_TITLES.get(key, key), 'color': fg, 'background': bg,
                     'hidden': key not in cal.categories_of(direction)})
    return rows


def _form(db, service, task=None):
    from services import directions as _directions
    wash = _directions.wash_on(db) or (task is not None and task.direction == 'wash')
    dirs = ['tire', 'wash'] if wash else ['tire']
    keep = task.category if task is not None else None
    people = _people(db)
    result = {'wash': wash,
              'directions': [{'key': d, 'title': _directions.TITLES[d]} for d in dirs],
              'categories': {d: _category_rows(d, keep) for d in dirs},
              'parties': {d: [{'uid': c.uid, 'name': c.name, 'telegram': c.telegram or ''}
                              for c in service.counterparties(d)
                              # Заказчику задачу не отдают; выбранный раньше остаётся
                              if c.is_executor is not False or (task is not None and c.uid == task.counterparty_uid)]
                          for d in dirs},
              'people': [{'chat': p.chat_id, 'title': p.title + (f'  @{p.username}' if p.username else ''),
                          'username': p.username or ''} for p in people]}
    if task is None:
        # Кого отметить по разделу — как настроено в «Настройки» → «Telegram»
        keys = {r['key'] for rows in result['categories'].values() for r in rows}
        result['notify_defaults'] = {k: service.notify_defaults(k) for k in keys}
    return result


def _owner_of(db, plate):
    """Владелец машины: из самой машины, иначе из последнего наряда (ui/plate_picker.py)."""
    from services.order_service import OrderService
    orders = OrderService(db)
    car = orders.get_car_by_license_plate(plate)
    owner = car.client if car is not None else None
    if owner is None:
        last = orders.get_last_order_for_car(plate)
        owner = last.client if last is not None else None
    return car, owner


def _owner_text(owner):
    if owner is None:
        return ''
    parts = [owner.name or 'без имени']
    if owner.phone:
        parts.append(format_phone(owner.phone))
    return ' · '.join(parts)


def new_form():
    db = _db()
    try:
        return _form(db, _service(db))
    finally:
        db.close()


def _task_or_error(service, task_id):
    from services.calendar_service import TaskError
    try:
        return service.get(_int(task_id, 'Задача'))
    except TaskError as e:
        raise ApiError(str(e))


def task(task_id):
    """Окно существующей записи: поля, кто поставил, можно ли отметить."""
    db = _db()
    try:
        service = _service(db)
        row = _task_or_error(service, task_id)
        if row.partner_kind:
            return {'id': row.id, 'partner': True}
        result = _form(db, service, row)
        who = SOURCE_TITLES.get(row.source, row.source or '')
        info = f'создал: {row.created_by or who}' + (
            f' · {who}' if row.created_by and who and who.lower() != row.created_by.lower() else '')
        if row.done_at:
            info += f' · сделано: {row.done_by or ""} {as_naive(row.done_at):%d.%m %H:%M}'
        car, owner = _owner_of(db, row.license_plate) if row.license_plate else (None, None)
        result['task'] = {'id': row.id, 'kind': row.kind or KIND_TASK, 'direction': row.direction or 'tire',
                          'due_date': row.due_date.isoformat(), 'due_time': row.due_time or '',
                          'end_time': row.end_time or '', 'category': row.category, 'title': row.title or '',
                          'note': row.note or '', 'plate': row.license_plate or '',
                          'owner': _owner_text(owner), 'party': row.counterparty_uid or '',
                          'amount': f'{row.amount:g}' if row.amount else '',
                          'comment': (row.note or row.title or '') if row.kind == KIND_NOTE else '',
                          'done': bool(row.done_at), 'info': info}
        return result
    finally:
        db.close()


def _fields(db, service, body, kind, direction, row):
    """Поля для сервиса — как TaskDialog.fields в старом окне."""
    from services.calendar_service import TaskError
    times = dict(due_date=body.get('due_date'), due_time=body.get('due_time'),
                 end_time=body.get('end_time'), kind=kind)
    category = body.get('category') or WORK
    if kind == KIND_NOTE:
        text = str(body.get('comment') or '').strip()
        first = text.split('\n', 1)[0][:200]
        # Короткий однострочный — только заголовок; длинный — целиком в note
        return dict(times, title=first, note=text if text != first else None, category=category)
    amount = str(body.get('amount') or '').strip().replace(' ', '').replace(',', '.')
    try:
        amount = float(amount) if amount else None
    except ValueError:
        raise TaskError('Сумма — числом, например 18700')
    uid = body.get('party') or None
    party = next((c for c in service.counterparties(direction) if c.uid == uid), None)
    plate = normalize_plate(body.get('plate') or '') or None
    client_name = client_phone = None
    if plate:
        # Номер выбрали — владелец из базы; не нашли — что было у задачи
        _car, owner = _owner_of(db, plate)
        if owner is not None:
            client_name, client_phone = owner.name, owner.phone
        elif row is not None and row.license_plate == plate:
            client_name, client_phone = row.client_name, row.client_phone
    return dict(times, category=category, title=body.get('title') or '',
                note=str(body.get('note') or '').strip() or None, license_plate=plate,
                client_name=client_name, client_phone=client_phone,
                counterparty_uid=party.uid if party else None, amount=amount)


def save(body, task_id=None, who=None):
    """«Сохранить» в окне задачи: новая или правка; новая задача — в Telegram."""
    from services import directions as _directions
    from services.calendar_service import TaskError
    db = _db()
    try:
        service = _service(db)
        row = _task_or_error(service, task_id) if task_id is not None else None
        if row is not None and row.partner_kind:
            raise ApiError('Это работа у партнёра — она правится в своей карточке')
        kind = body.get('kind') if body.get('kind') in KINDS else KIND_TASK
        title = KIND_TITLES[kind]
        if row is not None:
            direction = row.direction or 'tire'
        elif _directions.wash_on(db):
            direction = body.get('direction') if body.get('direction') in ('tire', 'wash') else None
        else:
            direction = 'tire'
        if not direction:
            raise ApiError('Выберите, шиномонтаж это или мойка')
        # Новая задача (или комментарий, который сделали задачей) — в Telegram
        announce = kind == KIND_TASK and (row is None or row.kind == KIND_NOTE)
        try:
            fields = _fields(db, service, body, kind, direction, row)
            if row is None:
                row = service.create(created_by=who or WHO, direction=direction, **fields)
            else:
                service.update(row, **fields)
        except TaskError as e:
            db.rollback()
            raise ApiError(str(e))
        if announce:
            # Отмеченные в «Уведомить»; окна не было (людей нет или задачу
            # сделали из комментария) — по разделу, как настроено
            chats = body.get('notify')
            if isinstance(chats, list):
                known = {p.chat_id for p in _people(db)}
                chats = [str(c) for c in chats if str(c) in known]
            else:
                chats = None
            try:
                service.announce(row, chats=chats, personal=body.get('personal', True) is not False)
            except Exception as e:
                db.rollback()
                log.error(f'Задача не встала в очередь Telegram: {e}')
        _changed()
        return {'ok': True, 'id': row.id, 'message': f'{title} сохранена' if kind == KIND_TASK
                else 'Комментарий сохранён'}
    finally:
        db.close()


def _run(task_id, work, message):
    db = _db()
    try:
        service = _service(db)
        row = _task_or_error(service, task_id)
        try:
            work(service, row)
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'{message}: {e}')
        _changed()
        return row
    finally:
        db.close()


def set_done(task_id, done=None, who=None):
    """Галочка «сделано» — в списке дня и в окне задачи."""
    state = {}

    def work(service, row):
        if row.kind == KIND_NOTE:
            raise ApiError('Комментарий не отмечают — это просто запись на день')
        value = (not row.done_at) if done is None else bool(done)
        service.set_done(row, value, by=who or WHO)
        state['done'] = value
    _run(task_id, work, 'Не удалось отметить')
    return {'ok': True, 'done': state['done'], 'message': 'Сделано' if state['done'] else 'Вернули в работу'}


def move(task_id, hours=0, days=0):
    """Перенести: +1 час, завтра, через неделю (дату — в окне и «Сохранить»)."""
    hours, days = _int(hours or 0, 'Часы'), _int(days or 0, 'Дни')
    if not hours and not days or abs(hours) > 24 or abs(days) > 60:
        raise ApiError('Непонятно, на сколько перенести')
    result = {}

    def work(service, row):
        service.move(row, days=days, hours=hours)
        result['text'] = f'{row.due_date:%d.%m}' + (f' {time_text(row)}' if row.due_time else '')
    _run(task_id, work, 'Не удалось перенести')
    return {'ok': True, 'message': f'Перенесли на {result["text"]}'}


def delete(task_id):
    result = {}

    def work(service, row):
        if row.partner_kind:
            raise ApiError('Это работа у партнёра — её закрывают в карточке работы')
        result['what'] = 'Комментарий удалён' if row.kind == KIND_NOTE else 'Задача удалена'
        service.delete(row)
    _run(task_id, work, 'Не удалось удалить')
    return {'ok': True, 'message': result['what']}


# ---------------------------------------------------------------------------
# Номер машины и «всё по машине» (ui/plate_picker.py, ui/car_info.py)
# ---------------------------------------------------------------------------

def plates(text=''):
    from services import search_service
    from services.order_service import OrderService
    db = _db()
    try:
        if not normalize_plate(text or ''):
            return {'plates': []}
        found = search_service.plate_suggestions(db, OrderService(db).get_all_license_plates(), text, limit=30)
        return {'plates': found}
    finally:
        db.close()


def owner(plate):
    db = _db()
    try:
        plate = normalize_plate(plate or '')
        if not plate:
            return {'plate': '', 'owner': ''}
        _car, found = _owner_of(db, plate)
        return {'plate': plate, 'owner': _owner_text(found)}
    finally:
        db.close()


def _thumb(path, width, height):
    """Снимок для страницы: JPEG, вписанный в размер, строкой data:."""
    try:
        from PIL import Image
        with Image.open(path) as image:
            image = image.convert('RGB')
            image.thumbnail((width, height))
            out = io.BytesIO()
            image.save(out, 'JPEG', quality=82)
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')
    except Exception as e:
        log.warning(f'Снимок {path} не открылся: {e}')
        return None


def car(plate):
    """Всё по машине на одном экране: владелец, хранение, задачи, наряды."""
    from models import TireStorage, WorkOrder
    from services.arrival_service import ArrivalService, cover_file
    from services.calendar_service import storage_title
    db = _db()
    try:
        plate = normalize_plate(plate or '')
        if not plate:
            raise ApiError('Впишите номер машины')
        service = _service(db)
        found_car, found_owner = _owner_of(db, plate)
        result = {'plate': plate, 'facts': '', 'photo': None, 'photo_when': None, 'photo_order': None,
                  'owner': None, 'storage': [], 'tasks': [], 'orders': [],
                  'client_id': found_owner.id if found_owner is not None else None}
        if found_car is not None:
            from services import vehicle_classes
            facts = [vehicle_classes.title(db, found_car.vehicle_type) if found_car.vehicle_type else '',
                     found_car.wheel_diameter or '']
            if getattr(found_car, 'wheels_assembled', None) is not None:
                facts.append('колёса в сборе' if found_car.wheels_assembled else 'только шины')
            result['facts'] = ' · '.join(f for f in facts if f)
            shot_order, shot = ArrivalService(db).latest_for_car(found_car.id)
            if shot:
                result['photo'] = _thumb(shot, 560, 420)
                when = as_naive(shot_order.created_at)
                result['photo_when'] = f'Последнее фото — {when:%d.%m.%Y}' if when else 'Последнее фото'
                result['photo_order'] = shot_order.id
        if found_owner is not None:
            result['owner'] = [['Имя', found_owner.name or 'без имени'],
                               ['Телефон', format_phone(found_owner.phone) if found_owner.phone else '—'],
                               ['Водительское', found_owner.driver_license or '—']]
        for row in db.query(TireStorage).filter(TireStorage.car_number == plate).order_by(
                TireStorage.status.desc(), TireStorage.accepted_date.desc()).limit(8).all():
            accepted = as_naive(row.accepted_date)
            if row.status == 'stored':
                when = f'с {accepted:%d.%m.%Y}' if accepted else ''
                if row.expires_at:
                    when += f' · до {as_naive(row.expires_at):%d.%m.%Y}'
                result['storage'].append({'left': f'№{row.id}', 'text': f'{storage_title(row)} · {when}', 'muted': False})
            else:
                released = as_naive(row.released_date)
                result['storage'].append({'left': f'№{row.id}', 'muted': True,
                                          'text': f'{storage_title(row)} · выдан {released:%d.%m.%Y}'
                                          if released else storage_title(row)})
        for row in db.query(CalendarTask).filter(CalendarTask.license_plate == plate, CalendarTask.deleted.is_(False)).order_by(
                CalendarTask.due_date.desc()).limit(12).all():
            text = f'{service.title_of(row.category)} · {row.title}'
            if row.amount:
                text += f' · {_rub(row.amount)}'
            result['tasks'].append({'left': f'{row.due_date:%d.%m.%y}', 'muted': bool(row.done_at), 'id': row.id,
                                    'text': text + (' — сделано' if row.done_at else '')})
        if found_car is not None:
            for order in db.query(WorkOrder).filter(WorkOrder.car_id == found_car.id, WorkOrder.is_deleted.isnot(True)).order_by(
                    WorkOrder.created_at.desc()).limit(30).all():
                names = ', '.join(sorted({item.service.name for item in order.items if getattr(item, 'service', None)}))
                when = as_naive(order.created_at)
                total = f' · {_rub(order.total_amount)}' if order.total_amount else ''
                state = '' if order.status == 'paid' else ' · не оплачен'
                cover = cover_file(order, db)
                result['orders'].append({'left': f'{when:%d.%m.%y}' if when else '', 'id': order.id,
                                         'text': f'№{order.id} · {names or "без услуг"}{total}{state}',
                                         'thumb': _thumb(cover, 80, 60) if cover else None})
        return result
    finally:
        db.close()


def photo(order_id):
    """Снимок наряда крупно — щелчок по обложке."""
    from models import WorkOrder
    from services.arrival_service import cover_file
    db = _db()
    try:
        order = db.query(WorkOrder).filter(WorkOrder.id == _int(order_id, 'Наряд')).first()
        path = cover_file(order, db) if order is not None else None
        src = _thumb(path, 1600, 1200) if path else None
        if not src:
            raise ApiError('Снимка нет')
        return {'src': src}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Разделы задач (ui/task_sections_editor.py)
# ---------------------------------------------------------------------------

def sections():
    from services import task_sections
    db = _db()
    try:
        rows = []
        for row in task_sections.load(db):
            fg, bg = row['colors']
            state = 'скрыт' if row['hidden'] else 'есть'
            if row['builtin']:
                state += ' · встроенный'
            rows.append({'key': row['key'], 'title': row['title'], 'where': WHERE.get(tuple(row['directions']), ''),
                         'state': state, 'hidden': row['hidden'], 'builtin': row['builtin'],
                         'color': fg, 'background': bg})
        return {'rows': rows, 'wash': _wash(db), 'where': list(WHERE.values())}
    finally:
        db.close()


def _section_run(work):
    from services import task_sections
    db = _db()
    try:
        try:
            result = work(db, task_sections)
        except task_sections.SectionError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return result
    finally:
        db.close()


def section_add(title, where=None):
    def work(db, ts):
        directions = ['tire']
        if _wash(db):
            directions = next((list(k) for k, v in WHERE.items() if v == where), ['tire'])
        row = ts.add(db, title, directions)
        return {'ok': True, 'key': row['key'], 'message': f'Раздел «{row["title"]}» добавлен'}
    return _section_run(work)


def section_rename(key, title):
    def work(db, ts):
        ts.rename(db, key, title)
        return {'ok': True, 'message': 'Раздел переименован'}
    return _section_run(work)


def section_color(key):
    def work(db, ts):
        row = next((r for r in ts.load(db) if r['key'] == key), None)
        if row is None:
            raise ts.SectionError('Такого раздела нет')
        if row['builtin']:
            raise ts.SectionError('Цвет меняется только у своих разделов: у встроенных '
                                  'он одинаковый в цеху и в дашборде.')
        ts.set_color(db, key, row.get('color', 0) + 1)
        return {'ok': True, 'message': 'Цвет поменяли'}
    return _section_run(work)


def section_hidden(key):
    def work(db, ts):
        row = next((r for r in ts.load(db) if r['key'] == key), None)
        if row is None:
            raise ts.SectionError('Такого раздела нет')
        ts.set_hidden(db, key, not row['hidden'])
        return {'ok': True, 'message': 'Раздел скрыт' if not row['hidden'] else 'Раздел снова в новых задачах'}
    return _section_run(work)


ROUTES = [
    ('GET', ('api', 'calendar'), lambda p, b, q: calendar(q.get('view', 'month'), q.get('day'))),
    ('GET', ('api', 'calendar', 'day'), lambda p, b, q: day_list(q.get('day'))),
    ('GET', ('api', 'calendar', 'shift'), lambda p, b, q: shift_day(q.get('view'), q.get('day'), q.get('step'))),
    ('POST', ('api', 'calendar', 'filter'), lambda p, b, q: set_filter(b.get('direction'), b.get('toggle'))),
    ('GET', ('api', 'calendar', 'form'), lambda p, b, q: new_form()),
    ('POST', ('api', 'calendar', 'task'), lambda p, b, q: save(b)),
    ('GET', ('api', 'calendar', 'task', '{id}'), lambda p, b, q: task(p[3])),
    ('PATCH', ('api', 'calendar', 'task', '{id}'), lambda p, b, q: save(b, p[3])),
    ('POST', ('api', 'calendar', 'task', '{id}', 'done'), lambda p, b, q: set_done(p[3], b.get('done'))),
    ('POST', ('api', 'calendar', 'task', '{id}', 'move'), lambda p, b, q: move(p[3], b.get('hours'), b.get('days'))),
    ('POST', ('api', 'calendar', 'task', '{id}', 'delete'), lambda p, b, q: delete(p[3])),
    ('GET', ('api', 'calendar', 'plates'), lambda p, b, q: plates(q.get('q', ''))),
    ('GET', ('api', 'calendar', 'owner'), lambda p, b, q: owner(q.get('plate'))),
    ('GET', ('api', 'calendar', 'car'), lambda p, b, q: car(q.get('plate'))),
    ('GET', ('api', 'calendar', 'photo', '{id}'), lambda p, b, q: photo(p[3])),
    ('GET', ('api', 'calendar', 'sections'), lambda p, b, q: sections()),
    ('POST', ('api', 'calendar', 'sections'), lambda p, b, q: section_add(b.get('title'), b.get('where'))),
    ('POST', ('api', 'calendar', 'sections', 'rename'), lambda p, b, q: section_rename(b.get('key'), b.get('title'))),
    ('POST', ('api', 'calendar', 'sections', 'color'), lambda p, b, q: section_color(b.get('key'))),
    ('POST', ('api', 'calendar', 'sections', 'hidden'), lambda p, b, q: section_hidden(b.get('key'))),
]
PAGES = {'/calendar': 'calendar.html'}
NAV = {'Календарь': '/calendar'}
