"""
Посты при открытии смены (решение владельца 03.12.2026): спрашиваем и
шиномонтаж, и мойку; вопрос можно выключить — тогда работают все посты из
настроек; любой пост закрывают из цеха — на день или пока не откроют.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('shift_posts')

import json
from datetime import timedelta

from config import init_db, SessionLocal
from models import Appointment, Shift, WorkOrder
from services import directions
from services.appointment_service import AppointmentService
from services.live_queue_service import LiveQueueService, QueueError
from services.order_service import OrderService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.sync_service import SyncService
from services.wash_posts import WashPosts
from services.wash_timing import TireTiming, WashTiming
from utils import get_moscow_time, as_naive
from webui import settings_api, staff_api

init_db()
db = SessionLocal()
settings = SettingsService(db)
settings.ensure_defaults()
directions.set_enabled(db, True, True)
for key, value in (('default_posts', '3'), ('wash_posts', '2'), ('tire_posts_enabled', '1'), ('booking_posts', '3'),
                   ('wash_booking_posts', '2')):
    settings.set(key, value)
today = as_naive(get_moscow_time()).date()
tire, wash, queue = TireTiming(db), WashTiming(db), LiveQueueService(db)


def close():
    db.expire_all()
    ShiftService(db).close_shift(ShiftService(db).get_current_shift().id)


def refused(what, text, fn):
    try:
        fn()
        check(what, False)
    except Exception as e:
        check(what, text in str(e), str(e))


print('=== Спрашиваем и то и другое ===')
form = staff_api.open_form()
check('в окне — шиномонтаж и мойка', [(p['key'], p['count']) for p in form['posts']] == [('tire', 3), ('wash', 2)], str(form))
refused('мойки больше, чем есть, — нельзя', 'от 1 до 2', lambda: staff_api.open_shift({'tire': '2', 'wash': '5'}, '0'))
db.expire_all()
check('смена при отказе не открылась', ShiftService(db).get_current_shift() is None)
res = staff_api.open_shift({'tire': '2', 'wash': '1'}, '1000')
db.expire_all()
check('итог — по обоим', 'Шиномонтаж — постов: 2' in res['lines'] and 'Мойка — постов: 1' in res['lines'], str(res['lines']))
check('лишние посты закрыты', tire.working() == [1, 2] and wash.working() == [1] and queue.posts_total() == 3)
check('в шапке — столько же', 'шиномонтаж — постов: 2' in staff_api.overview()['shift']['text'], staff_api.overview()['shift']['text'])
refused('на закрытый пост машину не поставить', 'закрыт', lambda: (lambda o: queue.set_order_post(o.id, 3))(
    OrderService(db).create_order('А100АА77', 'R16', 'car', create_client=False)))

print('\n=== Закрыть пост из цеха ===')
staff_api.post_block('tire', 1, 'заболел', False)
staff_api.post_block('tire', 3, 'ремонт', True)
db.expire_all()
check('работает один', tire.working() == [2] and queue.first_free_post() == 2)
check('сервер и дашборд видят один пост', SyncService(db)._collect_queue()['open_posts'] == 1)
limits = json.loads(SyncService(db)._collect_settings()['posts_limits'])
check('клиентам меньше окон: сегодня и дальше', limits == {'tire': {today.isoformat(): 1, '*': 2},
                                                           'wash': {today.isoformat(): 1}}, str(limits))
check('приёмщику — тоже', AppointmentService(db).posts_for(today) == 1
      and AppointmentService(db).posts_for(today + timedelta(days=1)) == 2
      and AppointmentService(db).posts_for(today, 'wash') == 1)
a = Appointment(scheduled_at=as_naive(get_moscow_time()), duration_minutes=60, license_plate='В200ВВ77',
                status='scheduled', direction='tire', post_column=0)
db.add(a)
db.commit()
check('запись с закрытого поста — на работающий', queue.booking_post(a) == 2, str(queue.booking_post(a)))
db.delete(a)
db.commit()
rows = staff_api.posts_today()['groups'][0]['posts']
check('в окне «Посты» видно, до каких пор', [r['text'] for r in rows][0::2] ==
      ['закрыт до конца дня · заболел', 'закрыт пока не откроете · ремонт'], str(rows))
staff_api.post_unblock('tire', 1)
db.expire_all()
check('открыли обратно', tire.working() == [1, 2])
close()

print('\n=== Не спрашивать ===')
settings.set('shift_ask_posts', '0')
settings.set('shift_ask_wash_posts', '0')
check('в окне только касса', staff_api.open_form()['posts'] == [])
for timing in (tire, wash):
    for n in timing.blocks(today):
        if n not in timing.blocked_for_good():
            timing.unblock(n, today)
staff_api.open_shift({}, '1000')
db.expire_all()
check('работают все из настроек, кроме ремонта', tire.working() == [1, 2] and wash.working() == [1, 2])
check('смена помнит, сколько работало', ShiftService(db).get_current_shift().open_posts == 2)
staff_api.post_unblock('tire', 3)
settings.set('default_posts', '4')
db.expire_all()
check('поменяли настройку — сразу столько', tire.working() == [1, 2, 3, 4])

close()

print('\n=== Какие именно посты и до скольки (03.12.2026) ===')
settings.set('shift_ask_posts', '1')
settings.set('shift_ask_wash_posts', '0')
settings.set('default_posts', '3')
form = staff_api.open_form()
check('мойку не спрашиваем — своя настройка', [p['key'] for p in form['posts']] == ['tire'], str(form))
rows = form['posts'][0]['posts']
check('часы подставлены из настроек', len(rows) == 3 and all(
    (r['opens'], r['closes']) == tire.hours(r['post']) and r['on'] for r in rows), str(rows))


def pick(hours):
    return {'tire': [{'post': n, 'on': n in hours, 'opens': hours.get(n, ('', ''))[0], 'closes': hours.get(n, ('', ''))[1]}
                     for n in (1, 2, 3)]}


refused('ни одного поста — нельзя', 'хотя бы один', lambda: staff_api.open_shift(pick({}), '0'))
refused('часы наоборот — нельзя', 'раньше', lambda: staff_api.open_shift(pick({2: ('20:00', '10:00')}), '0'))
db.expire_all()
check('смена не открылась', ShiftService(db).get_current_shift() is None)
res = staff_api.open_shift(pick({2: ('11:00', '19:30'), 3: tire.hours(3)}), '1000')
db.expire_all()
check('работают именно 2 и 3', tire.working() == [2, 3] and ShiftService(db).get_current_shift().open_posts == 2, str(res))
check('часы — только на сегодня', tire.hours(2, today) == ('11:00', '19:30') and tire.hours(2) != ('11:00', '19:30')
      and tire.hours(2, today + timedelta(days=1)) == tire.hours(2))
check('время на посту считается по ним', tire.window(2, today)[1].strftime('%H:%M') == '19:30')
tire.set_hours(2, '09:30', '20:30')
check('поменяли постоянные — сразу и сегодня', tire.hours(2, today) == ('09:30', '20:30'))

print('\n=== Смена за полночь ===')
shift = ShiftService(db).get_current_shift()
shift.start_time = get_moscow_time() - timedelta(days=1)
db.commit()
wash.block(2, today, 'заболел')
check('закрыт до конца смены, а не до полуночи', wash.is_blocked(2) and wash.blocks(today - timedelta(days=1)) == {2: 'заболел'})
close()
check('новая смена — пост снова работает', not wash.is_blocked(2))

print('\n=== Без постов шиномонтажа и без мойки ===')
settings.set('shift_ask_wash_posts', '1')
settings.set('tire_posts_enabled', '0')
check('посты выключены — спрашиваем только мойку', [p['key'] for p in staff_api.open_form()['posts']] == ['wash'])
directions.set_enabled(db, True, False)
check('и мойки нет — только касса', staff_api.open_form()['posts'] == [])
staff_api.open_shift({}, '0')
db.expire_all()
check('смена открыта', ShiftService(db).get_current_shift() is not None)
key = settings_api.login('0000')['key']
check('и в настройках про посты ничего', 'posts' not in settings_api.state(key)['visible']['shift'])
db.close()
finish()
