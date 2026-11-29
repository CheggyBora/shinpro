"""
Новый вид «Наряды» (стиль «Е», решение владельца 28.11.2026): внутренний
сервер и его действия — на тех же services, что и старый экран.

  · без ключа — ни данных, ни действий; чужой путь к файлам не отдаётся;
  · доска: посты шиномонтажа и мойки, машина на посту;
  · наряд: создать, добавить услугу, количество, минуты, скидка;
  · «Сохранить» — отсчёт на посту, «Готово», «Вернуть в работу»;
  · выбор поста с прогнозом, перевод на мойку;
  · «Пробить» — оплачен, ошибки — понятным текстом.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui')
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


print('=== Защита ===')
check('без ключа — нет доступа', call('GET', '/api/board', key='')[0] == 403)
check('с чужим ключом — нет доступа', call('GET', '/api/board', key='x' * 30)[0] == 403)
with urllib.request.urlopen(base + '/orders') as res:
    page = res.read().decode('utf-8')
check('страница отдаётся', '<title>Наряды' in page)
with urllib.request.urlopen(base + '/timeline') as res:
    check('график постов отдаётся', '<title>График постов' in res.read().decode('utf-8'))
try:
    urllib.request.urlopen(base + '/..%2F..%2Fconfig.py')
    outside = True
except urllib.error.HTTPError as e:
    outside = e.code != 404
check('файлы программы снаружи не отдаются', not outside)

print('\n=== Новый наряд ===')
code, created = call('POST', '/api/order', {'plate': 'х500хх77', 'direction': 'tire', 'diameter': 'R16'})
check('создан', code == 200 and created.get('id'), str(created))
oid = created['id']
code, order = call('POST', f'/api/order/{oid}/items', {'service_id': MOUNT})
check('услуга добавлена, номер большими буквами', code == 200 and order['plate'] == 'Х500ХХ77'
      and [i['name'] for i in order['items']] == ['Шиномонтаж R16'], str(order.get('items')))
check('встал на пост 1 шиномонтажа', order['blocks'][0]['post'] == 1, str(order['blocks']))
line = order['items'][0]
code, order = call('PATCH', f"/api/order/{oid}/items/{line['id']}", {'quantity': 2})
check('количество 2 — 4 000 ₽', order['total'] == 4000, str(order['total']))
code, order = call('PATCH', f"/api/order/{oid}/items/{line['id']}", {'quantity': 0})
check('количество 0 — понятная ошибка', code == 400 and 'от 1' in order['error'], str(order))
code, order = call('PATCH', f"/api/order/{oid}/items/{line['id']}", {'minutes': 30})
check('минуты строки поменяли: на всю строку 30', code == 200 and order['items'][0]['minutes'] == 30, str(order['items'][0]))
code, order = call('POST', f'/api/order/{oid}/discount', {'percent': 10})
check('скидка 10% — 3 600 ₽', order['total'] == 3600, str(order['total']))
code, services = call('GET', f'/api/order/{oid}/services?direction=tire&q=' + urllib.parse.quote('шиномантаж'))
check('поиск услуги с опечаткой', any(s['name'] == 'Шиномонтаж R16' for s in services['services']), str(services))
code, buttons = call('GET', f'/api/services?direction=tire&order={oid}')
mount_button = next((b for b in buttons['services'] if b['id'] == MOUNT), None)
check('кнопка слева: цена по диаметру наряда и минуты', mount_button and mount_button['price'] == 2000
      and mount_button['minutes'], str(mount_button))
code, buttons = call('GET', '/api/services?direction=wash&q=' + urllib.parse.quote('кузов'))
check('кнопки мойки без наряда, с поиском', code == 200 and any(b['id'] == BODY for b in buttons['services'])
      and all(b['id'] != MOUNT for b in buttons['services']), str(buttons))
code, tabs = call('GET', '/api/orders')
check('вкладка наряда сверху', any(t['id'] == oid and t['plate'] == 'Х500ХХ77' for t in tabs['orders']), str(tabs))

print('\n=== Сохранить, Готово ===')
code, order = call('POST', f'/api/order/{oid}/save')
check('без мастеров отсчёт не пошёл — сказано', 'мастера' in order.get('message', ''), order.get('message'))
code, staff = call('GET', '/api/staff?direction=tire')
check('на смене — Иван', [p['name'] for p in staff['people']] == ['Иван'])
code, order = call('POST', f'/api/order/{oid}/workers', {'direction': 'tire', 'ids': [1]})
code, order = call('POST', f'/api/order/{oid}/save')
timing = order['blocks'][0]['timing']
check('«Сохранить» — отсчёт пошёл', timing['state'] == 'work' and 'отсчёт пошёл' in order['message'],
      f"{timing} {order.get('message')}")
code, board = call('GET', '/api/board')
first = next(c for c in board['columns'] if c['lane'] == 'tire' and c['post'] == 1)
check('на доске — машина на шиномонтаже 1', first['cards'][0]['plate'] == 'Х500ХХ77', str(first))
code, posts = call('GET', f'/api/order/{oid}/posts?direction=tire')
check('посты с прогнозом', len(posts['posts']) == 2 and posts['posts'][0]['current'], str(posts))
code, graph = call('GET', '/api/timeline')
row = next(p for p in graph['posts'] if p['lane'] == 'tire' and p['title'].endswith(' 1'))
card = row['cards'][0] if row['cards'] else {}
check('график: машина на шиномонтаже 1, на своём отрезке', card.get('order_id') == oid
      and 0 <= card['left'] < 1 and card['width'] > 0 and graph['hours'], str(row))
check('график: линия «сейчас» на сегодня', graph['today'] and graph['now'] is not None)
code, other = call('GET', '/api/timeline?day=2026-13-01')
check('график: кривая дата — понятная ошибка', code == 400 and 'Дата' in other['error'], str(other))

print('\n=== На мойку ===')
code, order = call('POST', f'/api/order/{oid}/move', {'source': 'tire', 'target': 'wash', 'wash_class': 'sedan'})
blocks = {b['direction']: b for b in order['blocks']}
check('шиномонтаж «Готово», мойка добавилась на пост', blocks['tire']['timing']['state'] == 'done'
      and blocks['wash']['post'] is not None, str(order['blocks']))
code, order = call('POST', f'/api/order/{oid}/reopen', {'direction': 'tire'})
check('«Вернуть в работу»', next(b for b in order['blocks'] if b['direction'] == 'tire')['timing']['state'] == 'work')

print('\n=== Пробить ===')
code, paid = call('POST', f'/api/order/{oid}/pay', {'method': 'cash', 'expected_total': 1})
check('сумма другая — не пробили, сказано', code == 400 and 'Сумма изменилась' in paid['error'], str(paid))
code, order = call('POST', f'/api/order/{oid}/items', {'service_id': BODY})
# На смене один человек — мойка сама записана на него
check('мойка добавилась: 3 600 + 900 − 10%', order['total'] == 4410, str(order.get('total')))
code, paid = call('POST', f'/api/order/{oid}/pay', {'method': 'card', 'expected_total': order['total']})
check('пробили картой', code == 200 and paid['ok'], str(paid))
code, order = call('GET', f'/api/order/{oid}')
check('наряд оплачен', order['paid'])
code, tabs = call('GET', '/api/orders')
check('оплаченный ушёл из вкладок', all(t['id'] != oid for t in tabs['orders']), str(tabs))
code, again = call('POST', f'/api/order/{oid}/items', {'service_id': MOUNT})
check('в оплаченный не добавить', code == 400 and 'оплачен' in again['error'])

server.stop()
finish()
