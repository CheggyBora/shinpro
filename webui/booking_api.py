"""
Раздел «Запись» в новом виде: лента дня, посты под запись, запись клиента,
подробности и живая очередь. Действия — те же, что в старом экране
(ui/appointments_tab.py, ui/appointment_dialogs.py, ui/live_queue_panel.py):
проверки и обмен с сервером делают services, здесь только данные для JSON.
"""
from datetime import datetime, timedelta

from models import Appointment
from services import directions
from utils import get_moscow_time, as_naive, format_phone, normalize_plate
from webui.api import ApiError, _db

WEEKDAYS = ['понедельник', 'вторник', 'среда', 'четверг', 'пятница', 'суббота', 'воскресенье']
MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа',
          'сентября', 'октября', 'ноября', 'декабря']
WHEELS = {True: 'колёса в сборе', False: 'только шины', None: 'не выяснили'}
MAX_SCOPE_DAYS = 90

# Главное окно ставит сюда «что-то поменялось» (обмен с сервером, старый экран)
on_changed = None


def _changed(what):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _gateway(db, direction):
    from services.booking_gateway import get_booking
    booking = get_booking(db)
    # Направление — своё у каждого запроса: общий переключатель старого
    # экрана (booking_gateway.CURRENT_DIRECTION) не трогаем
    booking.direction = 'wash' if direction == 'wash' else 'tire'
    return booking


def _day(text):
    if not text:
        return as_naive(get_moscow_time()).date()
    try:
        return datetime.strptime(text, '%Y-%m-%d').date()
    except ValueError:
        raise ApiError('Дата — как 2026-11-28')


def _title(day, today):
    title = f'{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month - 1]}'
    return title + (' · сегодня' if day == today else '')


def _plural_posts(count):
    if 11 <= count % 100 <= 14:
        return 'постов'
    return {1: 'пост', 2: 'поста', 3: 'поста', 4: 'поста'}.get(count % 10, 'постов')


def _card(booking, appointment, column):
    moment = as_naive(appointment.scheduled_at)
    minutes = int(appointment.duration_minutes or 30)
    return {'key': str(booking.key_of(appointment)), 'plate': appointment.license_plate or 'без номера',
            'begin': moment.strftime('%H:%M'), 'top': moment.hour * 60 + moment.minute,
            'minutes': minutes, 'column': int(column or 0), 'status': appointment.status,
            'status_title': appointment.status_title,
            # Столбцами в ленте: номер | телефон | остальное (решение владельца 02.12.2026)
            'phone': format_phone(appointment.client_phone) if getattr(appointment, 'client_phone', None) else '',
            'info': _card_info(appointment)}


def _card_info(appointment):
    """Остальное о записи одной строкой: имя, диаметр, колёса, что сказал клиент."""
    # Запись может прийти с сервера (обмен) — полей у неё бывает меньше
    get = lambda name: getattr(appointment, name, None)  # noqa: E731
    parts = [get('client_name'), get('wheel_diameter')]
    if get('wheels_assembled') is not None and (get('direction') or 'tire') != 'wash':
        parts.append(WHEELS.get(get('wheels_assembled'), ''))
    parts += [get('services_note'), get('comment')]
    return ' · '.join(str(p).strip() for p in parts if p and str(p).strip())


def day(direction='tire', day_text=None):
    """Лента дня: посты колонками, время сверху вниз (как в старом экране)."""
    from services.booking_gateway import MIN_POSTS, MAX_POSTS
    from services.appointment_service import hourly_booking
    db = _db()
    try:
        today = as_naive(get_moscow_time()).date()
        the_day = _day(day_text)
        booking = _gateway(db, direction)
        try:
            state = booking.load_day(the_day)
        except Exception as e:
            db.rollback()
            state = {'placed': [], 'posts': 1, 'online': False, 'fetched_at': None, 'reason': str(e)}
        posts = int(state.get('posts') or 1)
        placed = state.get('placed', [])
        hourly = hourly_booking(db)
        overflow = any(int(column or 0) >= posts for _, column in placed)
        word = 'Место' if hourly else 'Пост'
        columns = [f'{word} {n}' for n in range(1, posts + 1)]
        if overflow:
            columns.append('Сверх нормы' if hourly else 'Сверх постов')
        now = as_naive(get_moscow_time())
        fetched = state.get('fetched_at')
        result = {
            'day': the_day.isoformat(), 'title': _title(the_day, today), 'today': the_day == today,
            'direction': booking.direction, 'posts': posts, 'columns': columns, 'hourly': hourly,
            'min_posts': MIN_POSTS, 'max_posts': MAX_POSTS,
            'online': bool(state.get('online', True)) or not booking.is_remote,
            'remote': booking.is_remote,
            'fetched': as_naive(fetched).strftime('%H:%M') if fetched else None,
            'now': now.hour * 60 + now.minute if the_day == today else None,
            'cards': [_card(booking, a, column) for a, column in placed],
            'queue': _queue_tab_visible(db, booking.direction),
        }
        if booking.direction == 'wash':
            # Мойка — график постов с часами (согласован 27.11.2026)
            from webui.api import timeline
            result['graph'] = timeline(the_day.isoformat(), lane='wash',
                                       appointments=[(a, column) for a, column in placed], db=db,
                                       key_of=booking.key_of)
            result['wash_posts'] = directions.wash_booking_posts(db)
        return result
    finally:
        db.close()


def _queue_tab_visible(db, direction):
    from services.live_queue_service import LiveQueueService
    return direction != 'wash' and not LiveQueueService(db).no_posts()


def set_posts(direction, day_text, days, posts):
    """Посты под запись на день или на несколько дней вперёд."""
    from services.booking_gateway import MIN_POSTS, MAX_POSTS
    db = _db()
    try:
        start = _day(day_text)
        try:
            days = max(1, min(MAX_SCOPE_DAYS, int(days)))
            posts = int(posts)
        except (TypeError, ValueError):
            raise ApiError('Число постов и дней — цифрами')
        if not MIN_POSTS <= posts <= MAX_POSTS:
            raise ApiError(f'Постов — от {MIN_POSTS} до {MAX_POSTS}')
        booking = _gateway(db, direction)
        _online(booking, db, start)
        try:
            booking.set_posts_for_days(start, days, posts)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить: {e}')
        last = start + timedelta(days=days - 1)
        where = (f"на {start:%d.%m}" if days == 1
                 else f"на {days} дн.: с {start:%d.%m} по {last:%d.%m}")
        _changed('booking')
        from services.appointment_service import hourly_booking
        if hourly_booking(db):
            cars = 'машин' if 11 <= posts % 100 <= 14 else {1: 'машина', 2: 'машины', 3: 'машины', 4: 'машины'}.get(posts % 10, 'машин')
            return {'ok': True, 'message': f'Готово: {posts} {cars} в час {where}'}
        return {'ok': True, 'message': f'Готово: {posts} {_plural_posts(posts)} {where}'}
    finally:
        db.close()


def _online(booking, db, day):
    """Записи на сервере, а связи нет — записать и отменить нельзя."""
    if not booking.is_remote:
        return
    try:
        state = booking.load_day(day)
    except Exception:
        state = {'online': False}
    if not state.get('online', True):
        raise ApiError('Нет связи с сервером: записать, отменить или отметить приезд можно, '
                       'когда интернет вернётся')


def lookup(plate, direction='tire'):
    """Номер машины → клиент, телефон, колёса, класс (форма записи подтягивает сама)."""
    from services import ClientService
    db = _db()
    try:
        plate = normalize_plate(plate or '')
        if not plate:
            return {'plate': '', 'text': ''}
        car = ClientService(db).get_car(plate)
        if car is None:
            return {'plate': plate, 'text': 'Такой машины ещё нет — заведём вместе с записью'}
        client = car.client
        result = {'plate': plate, 'found': True,
                  'wheels': {True: 'assembled', False: 'tires'}.get(car.wheels_assembled),
                  'wash_class': car.wash_class or None}
        if client is None:
            result['text'] = 'Машина есть, владелец не указан'
        else:
            result.update(name=client.name or '', phone=format_phone(client.phone) if client.phone else '')
            result['text'] = 'Клиент: ' + ', '.join(x for x in (client.name or 'без имени', result['phone']) if x)
        return result
    finally:
        db.close()


def duration(direction, wheels):
    db = _db()
    try:
        return {'minutes': _duration(db, _gateway(db, direction), wheels)}
    finally:
        db.close()


def _duration(db, booking, wheels):
    if booking.direction == 'wash':
        from services.booking_gateway import wash_duration
        return wash_duration(db)
    return booking.duration_for_wheels({'assembled': True, 'tires': False}.get(wheels))


def _scheduled(date_text, time_text):
    the_day = _day(date_text)
    try:
        hours, minutes = [int(part) for part in (time_text or '').strip().split(':')]
        if not (0 <= hours <= 23 and 0 <= minutes <= 59):
            raise ValueError
    except ValueError:
        raise ApiError(f'Время «{time_text}» непонятно, нужно как 14:30')
    return datetime(the_day.year, the_day.month, the_day.day, hours, minutes)


def save(direction, body, key=None):
    """Записать клиента или поправить запись (форма старого экрана)."""
    from services import ClientService
    from services.booking_api import SlotTaken
    db = _db()
    try:
        booking = _gateway(db, direction)
        existing = booking.get(_key(booking, key)) if key else None
        if key and existing is None:
            raise ApiError('Запись не найдена')
        if existing is not None:
            booking.direction = existing.direction or 'tire'
        scheduled_at = _scheduled(body.get('date'), body.get('time'))
        _online(booking, db, scheduled_at.date())
        plate = normalize_plate(body.get('plate') or '')
        name = (body.get('name') or '').strip()
        phone = (body.get('phone') or '').strip()
        if not plate and not phone and not name:
            raise ApiError('Нужен хотя бы номер машины или телефон')
        wheels = {'assembled': True, 'tires': False}.get(body.get('wheels'))
        wash_class = None
        if booking.direction == 'wash':
            wash_class = body.get('wash_class')
            if wash_class not in directions.WASH_CLASSES:
                raise ApiError('Выберите класс машины для мойки')
            wheels = None
        minutes = _duration(db, booking, body.get('wheels'))
        exclude = existing.id if existing is not None else None
        free, busy, posts = booking.check_capacity(scheduled_at, minutes, exclude_id=exclude)
        if not free:
            raise ApiError(f"На {scheduled_at:%d.%m %H:%M} уже записано {busy} при {posts} постах. "
                           f"Выберите другое время.")
        clients = ClientService(db)
        try:
            if existing is None:
                booking.create(scheduled_at=scheduled_at, duration_minutes=minutes, client_name=name,
                               client_phone=phone, license_plate=plate, wheels_assembled=wheels,
                               direction=booking.direction, wash_class=wash_class)
                if wash_class and plate:
                    car = clients.get_car(plate)
                    if car is not None and not car.wash_class:
                        car.wash_class = wash_class
                        db.commit()
            else:
                booking.update(booking.key_of(existing), scheduled_at=scheduled_at,
                               duration_minutes=minutes, client_name=name or None,
                               client_phone=phone or None, license_plate=plate or None)
                if plate:
                    car = clients.get_car(plate)
                    if car is not None and wheels is not None and car.wheels_assembled is None:
                        car.wheels_assembled = wheels
                        db.commit()
        except SlotTaken as e:
            db.rollback()
            raise ApiError(str(e))
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось сохранить запись: {e}')
        _changed('booking')
        return {'ok': True, 'day': scheduled_at.date().isoformat(),
                'message': f"Записали на {scheduled_at:%d.%m %H:%M}" if existing is None else 'Запись изменена'}
    finally:
        db.close()


def _key(booking, key):
    """Ключ записи — число: номер в своей базе или на сервере (booking.key_of)."""
    if key is None:
        return None
    try:
        return int(key)
    except (TypeError, ValueError):
        raise ApiError('Запись не найдена')


def details(key, direction='tire'):
    from services import ClientService
    db = _db()
    try:
        booking = _gateway(db, direction)
        appointment = booking.get(_key(booking, key))
        if appointment is None:
            raise ApiError('Запись не найдена')
        moment = as_naive(appointment.scheduled_at)
        end = moment + timedelta(minutes=appointment.duration_minutes or 0)
        rows = [('Когда', f"{moment:%d.%m.%Y}, {moment:%H:%M}–{end:%H:%M}"),
                ('Клиент', appointment.client_name or '—'),
                ('Телефон', format_phone(appointment.client_phone) if appointment.client_phone else '—')]
        car = ClientService(db).get_car(appointment.license_plate) if appointment.license_plate else None
        if (appointment.direction or 'tire') == 'wash':
            known = appointment.wash_class or (car.wash_class if car is not None else None)
            rows.append(('Класс', directions.class_title(known) if known else 'не выяснили'))
        else:
            rows.append(('Колёса', WHEELS[car.wheels_assembled if car is not None else None]))
        rows += [('Состояние', appointment.status_title), ('Откуда', appointment.source_title)]
        if appointment.comment:
            rows.append(('Комментарий', appointment.comment))
        known_class = appointment.wash_class or (car.wash_class if car is not None else None)
        return {'key': str(key), 'plate': appointment.license_plate or 'без номера',
                'direction': appointment.direction or 'tire', 'rows': [list(r) for r in rows],
                'scheduled': appointment.status == Appointment.STATUS_SCHEDULED,
                'form': {'date': moment.date().isoformat(), 'time': moment.strftime('%H:%M'),
                         'plate': appointment.license_plate or '', 'name': appointment.client_name or '',
                         'phone': format_phone(appointment.client_phone) if appointment.client_phone else '',
                         'wheels': {True: 'assembled', False: 'tires'}.get(
                             car.wheels_assembled if car is not None else None, 'unknown'),
                         'wash_class': known_class}}
    finally:
        db.close()


def _scheduled_row(db, booking, key):
    appointment = booking.get(_key(booking, key))
    if appointment is None:
        raise ApiError('Запись не найдена')
    booking.direction = appointment.direction or 'tire'
    return appointment


def arrived(key, direction='tire'):
    """
    «Приехал». Мойка — сразу наряд мойки. Шиномонтаж: свободного поста нет —
    «на месте», позовём первым; есть — отметка и наряд по записи.
    """
    from services.live_queue_service import LiveQueueService
    from webui.api import _shift_open
    db = _db()
    try:
        booking = _gateway(db, direction)
        appointment = _scheduled_row(db, booking, key)
        _online(booking, db, as_naive(appointment.scheduled_at).date())
        plate = appointment.license_plate
        if booking.direction == 'wash':
            try:
                booking.mark_arrived(booking.key_of(appointment))
            except Exception as e:
                db.rollback()
                raise ApiError(f'Не удалось отметить приезд: {e}')
            _changed('booking')
            if not plate:
                return {'ok': True, 'message': 'Отмечено: приехал'}
            if not _shift_open(db):
                return {'ok': True, 'message': 'Отмечено. Наряд — когда откроете смену'}
            from services.order_service import OrderService
            try:
                order = OrderService(db).create_order(
                    plate, '', None, client_name=appointment.client_name,
                    client_phone=appointment.client_phone, directions=['wash'],
                    wash_class=appointment.wash_class)
            except Exception as e:
                db.rollback()
                raise ApiError(f'Отмечено, но наряд мойки не открылся: {e}')
            return {'ok': True, 'order_id': order.id, 'message': f'{plate}: наряд мойки открыт'}
        queue = LiveQueueService(db)
        if queue.enabled() and queue.first_free_post() is None:
            appointment.on_site = True
            db.commit()
            if booking.is_remote and appointment.server_id:
                try:
                    booking.update(appointment.server_id, on_site=True)
                except Exception:
                    from services.booking_api import BookingApi
                    BookingApi(db).remember(appointment, on_site=True)
            _changed('queue')
            return {'ok': True, 'message': f"{plate or 'Клиент'} отмечен «на месте». Свободных постов нет — "
                                           f"он первый на ближайший пост, программа позовёт его сама."}
        try:
            booking.mark_arrived(booking.key_of(appointment))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось отметить приезд: {e}')
        _changed('booking')
        return {'ok': True, 'ask_order': bool(plate), 'plate': plate,
                'has_diameter': bool(queue.booking_diameter(appointment)),
                'message': 'Отмечено: приехал'}
    finally:
        db.close()


def order_from_booking(key, direction='tire'):
    """Наряд по записи (пост, клиент, диаметр и пакет услуг — как из живой очереди)."""
    from services.live_queue_service import LiveQueueService, QueueError
    from webui.api import _need_shift
    db = _db()
    try:
        _need_shift(db)
        booking = _gateway(db, direction)
        appointment = booking.get(_key(booking, key))
        if appointment is None:
            raise ApiError('Запись не найдена')
        queue = LiveQueueService(db)
        if not queue.booking_diameter(appointment):
            raise ApiError('В записи нет диаметра')
        try:
            order = queue.open_booking_order(appointment)
        except QueueError as e:
            raise ApiError(str(e))
        except Exception as e:
            db.rollback()
            raise ApiError(f'Наряд не открылся: {e}')
        _changed('queue')
        return {'ok': True, 'order_id': order.id}
    finally:
        db.close()


def _status_action(key, direction, action, done_text):
    db = _db()
    try:
        booking = _gateway(db, direction)
        appointment = _scheduled_row(db, booking, key)
        _online(booking, db, as_naive(appointment.scheduled_at).date())
        try:
            getattr(booking, action)(booking.key_of(appointment))
        except Exception as e:
            db.rollback()
            raise ApiError(str(e))
        _changed('booking')
        return {'ok': True, 'message': done_text}
    finally:
        db.close()


def no_show(key, direction='tire'):
    return _status_action(key, direction, 'mark_no_show', 'Отмечено: не приехал')


def cancel(key, direction='tire'):
    return _status_action(key, direction, 'cancel', 'Запись отменена')


# ---------------------------------------------------------------------------
# Живая очередь
# ---------------------------------------------------------------------------

def queue():
    from models.live_queue import CALLED
    from services.live_queue_service import LiveQueueService
    db = _db()
    try:
        service = LiveQueueService(db)
        if not service.enabled():
            return {'enabled': False}
        try:
            if service.expire_calls():
                _changed('queue')
            posts = service.posts()
            plan = {p['post']: p for p in service.suggestion()}
            entries = service.line()
            bookings = [a for a in service._today_bookings()
                        if a.status == 'scheduled' and (a.on_site or a.called_post)]
            bookings.sort(key=lambda a: (not a.called_post, as_naive(a.scheduled_at)))
            etas = service.estimates()
        except Exception as e:
            db.rollback()
            raise ApiError(f'Очередь не прочиталась: {e}')
        boxes = []
        for state in posts:
            line, tone, call = '', 'muted', None
            if state['state'] == 'busy':
                order = state['order']
                plate = order.car.license_plate if order.car else '—'
                line, tone = f"{plate} · до ≈ {state['free_at']:%H:%M}", 'work'
            elif state['state'] == 'called':
                who = state['entry'] or state.get('booking')
                line = ('едет (запись) ' if state.get('booking') else 'едет ') + (who.license_plate or '—')
                tone = 'late'
            else:
                suggestion = plan.get(state['post'])
                tone = 'free'
                if suggestion and suggestion.get('booking') is not None:
                    line = f"свободен → запись {suggestion['booking'].license_plate}"
                    call = {'kind': 'b', 'id': suggestion['booking'].id, 'post': state['post']}
                elif suggestion and suggestion['entry'] is not None:
                    line = f"свободен → {suggestion['entry'].license_plate}"
                    call = {'kind': 'q', 'id': suggestion['entry'].id, 'post': state['post']}
                elif suggestion and suggestion['hold_for'] is not None:
                    line, tone = f"держим под запись {suggestion['hold_for']:%H:%M}", 'wait'
                else:
                    line = 'свободен'
            boxes.append({'post': state['post'], 'line': line, 'tone': tone, 'call': call})
        now = as_naive(get_moscow_time())
        rows = []
        wheels = {True: 'в сборе', False: 'только шины', None: '—'}
        for booking in bookings:
            rows.append({'kind': 'b', 'id': booking.id, 'number': 'запись', 'plate': booking.license_plate or '—',
                         'phone': format_phone(booking.client_phone) if booking.client_phone else '—',
                         'r': booking.wheel_diameter or '—', 'wheels': wheels.get(booking.wheels_assembled, '—'),
                         'wait': '', 'eta': '', 'src': f"запись {as_naive(booking.scheduled_at):%H:%M}",
                         'state': (f"позван на пост {booking.called_post}" if booking.called_post
                                   else 'на месте, ждёт пост'), 'called': bool(booking.called_post)})
        place = 0
        for entry in entries:
            waited = int((now - as_naive(entry.joined_at)).total_seconds() // 60)
            called = entry.status == CALLED
            if called:
                number, state = '→', f'позван на пост {entry.post_number}'
            else:
                place += 1
                number, state = str(place), 'ждёт' if not entry.misses else 'ждёт (пропустил вызов)'
            eta = etas.get(entry.id)
            rows.append({'kind': 'q', 'id': entry.id, 'number': number, 'plate': entry.license_plate,
                         'phone': format_phone(entry.phone) if entry.phone else '—',
                         'r': entry.wheel_diameter or '—', 'wheels': wheels.get(entry.wheels_assembled, '—'),
                         'wait': f'{waited} мин', 'eta': eta.strftime('%H:%M') if eta and not called else '',
                         'src': 'по QR' if entry.source == 'qr' else 'в цеху', 'state': state, 'called': called})
        waiting = sum(1 for e in entries if e.status != CALLED)
        return {'enabled': True, 'posts': boxes, 'rows': rows,
                'free': [s['post'] for s in posts if s['state'] == 'free'],
                'state': f'ждут {waiting}' if waiting else 'очереди нет'}
    finally:
        db.close()


def _queue_run(action):
    from services.live_queue_service import LiveQueueService, QueueError
    db = _db()
    try:
        service = LiveQueueService(db)
        try:
            result = action(db, service)
        except QueueError as e:
            raise ApiError(str(e))
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не вышло: {e}')
        _changed('queue')
        return result
    finally:
        db.close()


def _booking_row(db, booking_id):
    row = db.query(Appointment).filter(Appointment.id == int(booking_id)).first()
    if row is None:
        raise ApiError('Запись не найдена')
    return row


def queue_call(kind, item_id, post):
    try:
        post = int(post)
    except (TypeError, ValueError):
        raise ApiError('Выберите пост')

    def run(db, service):
        if kind == 'b':
            problem = service.call_booking(_booking_row(db, item_id), post)
            if problem:
                return {'ok': True, 'message': f'Позвали на пост {post}, но сообщение не ушло: {problem}. '
                                               f'Скажите голосом.', 'warn': True}
            return {'ok': True, 'message': f'Позвали на пост {post}'}
        service.call(int(item_id), post)
        return {'ok': True, 'message': f'Позвали на пост {post}'}
    return _queue_run(run)


def queue_open(kind, item_id):
    from webui.api import _need_shift

    def run(db, service):
        _need_shift(db)
        if kind == 'b':
            appointment = _booking_row(db, item_id)
            order = service.open_booking_order(appointment)
            try:
                from services.booking_gateway import get_booking
                gateway = get_booking(db)
                gateway.mark_arrived(gateway.key_of(appointment))
            except Exception:
                pass   # отметка уйдёт при обмене; наряд уже открыт
        else:
            order = service.open_order(int(item_id))
        return {'ok': True, 'order_id': order.id}
    return _queue_run(run)


def queue_missed(item_id):
    return _queue_run(lambda db, s: (s.missed(int(item_id)), {'ok': True, 'message': 'Отправлен в конец очереди'})[1])


def queue_leave(item_id):
    return _queue_run(lambda db, s: (s.leave(int(item_id)), {'ok': True, 'message': 'Убран из очереди'})[1])


def queue_add(plate, phone, diameter, wheels):
    flag = {'assembled': True, 'tires': False}.get(wheels)
    return _queue_run(lambda db, s: (s.add(plate or '', phone or None, diameter or None, flag, source='shop'),
                                     {'ok': True, 'message': 'Добавлен в очередь'})[1])


def queue_diameters():
    from services.live_queue_service import DIAMETERS
    return list(DIAMETERS)


def queue_qr(reissue=False):
    """Табличка с QR у въезда — печать (или открыть, если принтера нет)."""
    import os
    from services.queue_poster_service import QueuePosterService, PosterError
    db = _db()
    try:
        poster = QueuePosterService(db)
        try:
            path = poster.make(poster.url(reissue=bool(reissue)))
        except PosterError as e:
            raise ApiError(str(e))
        try:
            os.startfile(path, 'print')
            return {'ok': True, 'message': 'Табличка ушла на печать'}
        except Exception:
            try:
                os.startfile(path)
            except Exception:
                pass
            return {'ok': True, 'message': f'Табличка сохранена: {path}'}
    finally:
        db.close()
