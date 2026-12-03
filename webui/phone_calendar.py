"""
Календарь в телефоне сотрудника (решение владельца 03.12.2026): записи и
задачи дня. Права у каждого свои («Сотрудники» → «Календарь в телефоне»),
складываются: 1 — видит, 2 — записывает машины, 4 — задачи. Команды — как у нарядов
(webui/phone_api.py): выполняет их программа в цеху.
"""
from datetime import datetime, time as dtime, timedelta

from config import SessionLocal
from services import directions
from utils import as_naive, get_moscow_time
from webui import booking_api, calendar_api
from webui.api import ApiError

VIEW, BOOK, TASKS = 1, 2, 4


def _enabled(db):
    return [d for d in directions.enabled(db) if d in (directions.TIRE, directions.WASH)]


def cal_day(args):
    """День: записи по времени и задачи (сегодня — с просроченными)."""
    day = booking_api._day(args.get('day'))
    db = SessionLocal()
    try:
        now = as_naive(get_moscow_time())
        dirs = _enabled(db)
        bookings, offline = [], False
        for direction in dirs:
            booking = booking_api._gateway(db, direction)
            try:
                state = booking.load_day(day)
            except Exception:
                db.rollback()
                state = {'placed': [], 'online': False}
            offline = offline or (booking.is_remote and not state.get('online', True))
            for row, column in state.get('placed', []):
                card = booking_api._card(booking, row, column)
                bookings.append({k: card[k] for k in ('key', 'plate', 'begin', 'phone', 'info', 'status', 'status_title')}
                                | {'direction': direction,
                                   'dir_title': directions.TITLES[direction] if len(dirs) > 1 else ''})
        bookings.sort(key=lambda b: b['begin'])
        wash = calendar_api._wash(db)
        rows = calendar_api._day_list(calendar_api._service(db), day, None, None, now, wash)['rows']
        tasks = [{k: r[k] for k in ('id', 'body', 'time', 'cat_title', 'color', 'sub', 'done', 'late', 'note',
                                    'plate', 'partner')} for r in rows]
        title = booking_api._title(day, now.date())
        if day == now.date():
            title = 'Сегодня, ' + title.split(', ', 1)[1].split(' · ')[0]
        return {'day': day.isoformat(), 'title': title[:1].upper() + title[1:],
                'today': day == now.date(), 'prev': (day - timedelta(days=1)).isoformat(),
                'next': (day + timedelta(days=1)).isoformat(), 'bookings': bookings, 'tasks': tasks,
                'offline': offline, 'can_book': bool(args['_access'] & BOOK), 'can_task': bool(args['_access'] & TASKS)}
    finally:
        db.close()


def _clock(text, fallback):
    try:
        hours, minutes = str(text).split(':')
        return int(hours) * 60 + int(minutes)
    except ValueError:
        return fallback


def cal_form(args):
    """Записать машину: свободное время дня, классы мойки. Задача — её разделы."""
    from services import vehicle_classes
    from services.settings_service import SettingsService
    day = booking_api._day(args.get('day'))
    db = SessionLocal()
    try:
        dirs = _enabled(db)
        direction = args.get('direction') if args.get('direction') in dirs else dirs[0]
        result = {'day': day.isoformat(), 'direction': direction,
                  'directions': [[d, directions.TITLES[d]] for d in dirs],
                  'categories': {d: [[c['key'], c['title']] for c in calendar_api._category_rows(d)] for d in dirs}}
        if args.get('kind') == 'task':
            return result
        booking = booking_api._gateway(db, direction)
        settings = SettingsService(db)
        wash = direction == directions.WASH
        prefix = 'wash_booking' if wash else 'booking'
        opens = _clock(settings.get(f'{prefix}_opens_at'), 9 * 60)
        closes = _clock(settings.get(f'{prefix}_closes_at'), 21 * 60)
        # Шиномонтаж — строго на целый час (02.12.2026), у мойки свой шаг
        step = max(5, settings.get_int('wash_booking_slot_step', 30)) if wash else 60
        length = booking_api._duration(db, booking, args.get('wheels') or 'unknown')
        state = booking.load_day(day)
        taken = []
        for row, _column in state.get('placed', []):
            begin = as_naive(row.scheduled_at)
            taken.append((begin, begin + timedelta(minutes=row.duration_minutes or 30)))
        now = as_naive(get_moscow_time())
        slots = []
        for minute in range(opens, closes, step):
            at = datetime.combine(day, dtime.min) + timedelta(minutes=minute)
            if at < now:
                continue
            busy = sum(1 for a, b in taken if a < at + timedelta(minutes=length) and b > at)
            if busy < int(state.get('posts') or 1):
                slots.append(at.strftime('%H:%M'))
        result.update(slots=slots, wash_classes=vehicle_classes.options(db, directions.WASH) if wash else [])
        return result
    finally:
        db.close()


def cal_car(args):
    """Номер вписали — клиент и колёса подтягиваются."""
    return booking_api.lookup(args.get('plate'), args.get('direction'))


def cal_book(args):
    return {'message': booking_api.save(args.get('direction'), args)['message']}


def cal_task(args):
    if not str(args.get('title') or '').strip():
        raise ApiError('Впишите, что сделать')
    return {'message': calendar_api.save({**args, 'kind': 'task'}, who=args.get('_who'))['message']}


def cal_done(args):
    return {'message': calendar_api.set_done(args.get('id'), args.get('done'), who=args.get('_who'))['message']}


# Что нужно: любое из этих прав
OPS = {'cal_day': (cal_day, VIEW), 'cal_form': (cal_form, BOOK | TASKS), 'cal_car': (cal_car, BOOK),
       'cal_book': (cal_book, BOOK), 'cal_task': (cal_task, TASKS), 'cal_done': (cal_done, TASKS)}
