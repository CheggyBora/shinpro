"""
Новый вид, раздел «Запись» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране:

  · лента дня: записи по постам, посты под запись на дни вперёд;
  · запись клиента: клиент по номеру, занятое время — отказ, ошибки — текстом;
  · подробности, «Изменить», «Не приехал»;
  · «Приехал»: шиномонтаж — вопрос про наряд; мойка — сразу наряд мойки;
  · график мойки с ключами записей; живая очередь: добавить, «Ушёл».
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_booking')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service
from services import EmployeeService, directions
from services.live_queue_service import LiveQueueService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.wash_timing import TireTiming, WashTiming

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
SettingsService(db).set('wash_posts', '2')
SettingsService(db).set('order_base_minutes', '10')
db.add(Service(name='Шиномонтаж R16', vehicle_type='car', price_r16=2000, duration_minutes=40))
db.add(Service(name='Вентиль', vehicle_type='all', flat_price=150, is_goods=True))
body = db.query(Service).filter_by(name='Мойка кузова, 2 фазы', direction='wash').first()
body.minutes_sedan, body.price_sedan = 40, 900
db.commit()
ShiftService(db).open_shift(open_posts=2, cash_start=1000)
EmployeeService(db).register_employee(1, name='Иван')
EmployeeService(db).start_shift(1)
LiveQueueService(db).set_mode('on')
for post in (1, 2):
    TireTiming(db).set_hours(post, '08:00', '22:00')
    WashTiming(db).set_hours(post, '08:00', '22:00')
MOUNT = db.query(Service).filter_by(name='Шиномонтаж R16').first().id
BODY = body.id
db.close()

from webui import server
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]


def call(method, path, body=None, key=token):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')



today = _NOON.date().isoformat()

print('=== Лента дня ===')
code, day = call('GET', '/api/booking/day?direction=tire&day=' + today)
check('день открылся, сегодня, 1 пост', code == 200 and day['today'] and day['posts'] == 1
      and day['columns'] == ['Пост 1'], str(day)[:300])
page = urllib.request.urlopen(base + '/booking').read().decode('utf-8')
check('страница «Запись» отдаётся', '<title>Запись' in page)
code, res = call('GET', '/api/booking/day?direction=tire&day=2026-02-30')
check('кривая дата — понятная ошибка', code == 400 and 'Дата' in res['error'], str(res))

print('\n=== Запись клиента ===')
form = {'direction': 'tire', 'date': today, 'time': '10:00', 'plate': 'а111аа77', 'name': 'Анна',
        'phone': '+7 999 111-22-33', 'wheels': 'assembled'}
code, res = call('POST', '/api/booking', form)
check('записали на 10:00', code == 200 and '10:00' in res['message'], str(res))
code, res = call('POST', '/api/booking', dict(form, plate='в222вв77', time='10:15'))
check('то же время при одном посте — отказ понятным текстом',
      code == 400 and 'Выберите другое время' in res['error'], str(res))
code, found = call('GET', '/api/booking/lookup?plate=' + urllib.parse.quote('а111аа77'))
check('по номеру подтянулся клиент', found.get('plate') == 'А111АА77' and found.get('name') == 'Анна', str(found))
code, res = call('POST', '/api/booking', dict(form, time='25:00'))
check('время 25:00 — понятная ошибка', code == 400 and 'непонятно' in res['error'], str(res))
code, res = call('POST', '/api/booking', {'direction': 'tire', 'date': today, 'time': '11:00'})
check('без номера и телефона — нельзя', code == 400 and 'номер' in res['error'], str(res))
code, res = call('GET', '/api/booking/duration?direction=tire&wheels=assembled')
check('сколько заложить — минуты', code == 200 and res['minutes'] > 0, str(res))

print('\n=== Посты под запись ===')
code, res = call('POST', '/api/booking/posts', {'direction': 'tire', 'day': today, 'days': 7, 'posts': 2})
check('2 поста на неделю', code == 200 and 'на 7 дн.' in res['message'], str(res))
code, res = call('POST', '/api/booking', dict(form, plate='в222вв77', time='10:15', name='Пётр'))
check('теперь 10:15 свободно — второй пост', code == 200, str(res))
code, day = call('GET', '/api/booking/day?direction=tire&day=' + today)
check('на ленте две записи, два поста', day['posts'] == 2 and len(day['cards']) == 2
      and sorted(c['column'] for c in day['cards']) == [0, 1], str(day['cards']))
code, res = call('POST', '/api/booking/posts', {'direction': 'tire', 'day': today, 'days': 1, 'posts': 9})
check('9 постов — нельзя', code == 400, str(res))

print('\n=== Подробности и действия ===')
anna = next(c for c in day['cards'] if c['plate'] == 'А111АА77')
code, det = call('GET', f"/api/booking/{anna['key']}?direction=tire")
check('подробности: когда, клиент, колёса', code == 200 and det['scheduled']
      and ['Колёса', 'колёса в сборе'] in det['rows'], str(det))
code, res = call('PATCH', f"/api/booking/{anna['key']}", dict(det['form'], direction='tire', time='16:00'))
check('«Изменить»: перенесли на 16:00', code == 200 and res['message'] == 'Запись изменена', str(res))
petr = next(c for c in day['cards'] if c['plate'] == 'В222ВВ77')
code, res = call('POST', f"/api/booking/{petr['key']}/noshow", {'direction': 'tire'})
check('«Не приехал»', code == 200, str(res))
code, det = call('GET', f"/api/booking/{petr['key']}?direction=tire")
check('после «Не приехал» действий нет', not det['scheduled'], str(det))
code, res = call('GET', '/api/booking/99999?direction=tire')
check('чужой номер записи — «не найдена»', code == 400 and 'не найдена' in res['error'], str(res))

print('\n=== Приехал ===')
code, res = call('POST', f"/api/booking/{anna['key']}/arrived", {'direction': 'tire'})
check('пост свободен — отмечено, спрашиваем про наряд', code == 200 and res.get('ask_order')
      and res['plate'] == 'А111АА77', str(res))
code, order = call('POST', '/api/order', {'plate': res['plate'], 'direction': 'tire', 'diameter': 'R16'})
check('наряд по приехавшему открыт', code == 200 and order.get('id'), str(order))

print('\n=== Мойка ===')
wash_form = {'direction': 'wash', 'date': today, 'time': '15:00', 'plate': 'к555кк77', 'name': 'Вера'}
code, res = call('POST', '/api/booking', wash_form)
check('мойка без класса — просим класс', code == 400 and 'класс' in res['error'], str(res))
code, res = call('POST', '/api/booking', dict(wash_form, wash_class='jeep'))
check('записали на мойку', code == 200, str(res))
code, day = call('GET', '/api/booking/day?direction=wash&day=' + today)
cards = [c for p in day['graph']['posts'] for c in p['cards'] if c['booking_key']]
check('мойка — график постов, запись с ключом', len(cards) == 1
      and cards[0]['caption'].startswith('15:00 К555КК77'), str(cards))
code, res = call('POST', f"/api/booking/{cards[0]['booking_key']}/arrived", {'direction': 'wash'})
check('«Приехал» на мойку — наряд мойки', code == 200 and res.get('order_id'), str(res))
code, order = call('GET', f"/api/order/{res['order_id']}")
check('наряд мойки: класс — джип', order['directions'] == ['wash'] and order['blocks'][0]['note'] == 'Джип',
      str(order.get('blocks')))

print('\n=== Живая очередь ===')
code, q = call('GET', '/api/queue')
check('очередь включена, посты видны', code == 200 and q['enabled'] and len(q['posts']) == 2, str(q)[:300])
code, res = call('POST', '/api/queue/add', {'plate': 'р555рр77', 'phone': '', 'diameter': 'R15', 'wheels': 'tires'})
check('добавили в очередь', code == 200, str(res))
code, q = call('GET', '/api/queue')
row = next((r for r in q['rows'] if r['plate'] == 'Р555РР77'), None)
check('в очереди: номер, R15, только шины', row is not None and row['r'] == 'R15'
      and row['wheels'] == 'только шины', str(q['rows']))
code, res = call('POST', '/api/queue/add', {'plate': '', 'phone': '', 'diameter': '', 'wheels': ''})
check('без номера — понятная ошибка', code == 400 and res.get('error'), str(res))
code, res = call('POST', f"/api/queue/{row['id']}/leave", {})
code, q = call('GET', '/api/queue')
check('«Ушёл» — убран', all(r['plate'] != 'Р555РР77' for r in q['rows']), str(q['rows']))

server.stop()
finish()
