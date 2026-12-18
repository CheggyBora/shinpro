"""
«Наряды» в новом виде — всё, что было в старом экране (владелец 29.11.2026:
старый вид больше не нужен, программа открывается сразу в новом):

  · создание наряда: проверки старого окна, клиент по телефону и поиску,
    подсказка по известной машине, пост в очереди;
  · лента задач на сегодня, задачи по машине и «Сделано»;
  · обложка (только своя), гарантия, клиент с группой, рекомендации;
  · колёса у ремонта, скидка на строку и на диски, кто делал строку;
  · товар из магазина, работа у партнёра в этот наряд;
  · меню «Ещё»: готово клиенту, фото мастеров, хранение, удалить;
  · проверки перед оплатой, просмотр чека, отзыв, автосохранение;
  · машина с телефона и QR — без обмена понятный ответ.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_orders_full')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, WorkOrder, TireStorage
from services import EmployeeService, OrderService, directions
from services.calendar_service import CalendarService
from services.live_queue_service import LiveQueueService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.wheel_service import WheelSettings

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
directions.set_shop_on(db, True)
SettingsService(db).set('order_base_minutes', '10')
WheelSettings(db).set_enabled(True)
db.add(Service(name='Шиномонтаж R16', vehicle_type='car', price_r16=2000, duration_minutes=40))
db.add(Service(name='Ремонт жгутом', vehicle_type='car', flat_price=500, duration_minutes=10))
db.add(Service(name='Правка литого диска', vehicle_type='car', flat_price=1000, max_discount_percent=20))
db.commit()
ShiftService(db).open_shift(open_posts=2, cash_start=1000)
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
staff.register_employee(2, name='Пётр')
staff.register_employee(3, name='Олег')   # не на смене
staff.start_shift(1)
staff.start_shift(2)
LiveQueueService(db).set_mode('on')
CalendarService(db).create('Шины приехали', _NOON.date(), due_time='15:00', license_plate='А111АА77')
CalendarService(db).create('Позвонить поставщику', _NOON.date(), due_time='09:00')
MOUNT = db.query(Service).filter_by(name='Шиномонтаж R16').first().id
PATCH = db.query(Service).filter_by(name='Ремонт жгутом').first().id
RIM = db.query(Service).filter_by(name='Правка литого диска').first().id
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


q = urllib.parse.quote

print('=== Защита ===')
check('новые действия без ключа — нет доступа', call('GET', '/api/orders/top', key='')[0] == 403
      and call('POST', '/api/orders/create', {'plate': 'А1'}, key='')[0] == 403)
with urllib.request.urlopen(base + '/orders') as res:
    page = res.read().decode('utf-8')
check('на странице — QR, лента задач, подсказки номера', 'id="qrBtn"' in page and 'id="strip"' in page
      and 'id="plateList"' in page)

print('\n=== Верх экрана ===')
code, top = call('GET', '/api/orders/top?mode=tire')
texts = [t['text'] for t in top.get('tasks', [])]
check('лента задач на сегодня: обе задачи, с номером машины', code == 200 and len(texts) == 2
      and any('А111АА77' in t for t in texts), str(top))
check('«09:00» прошло — просрочено (красная)', any(t['state'] == 'overdue' for t in top['tasks']), str(top['tasks']))
check('посты есть — «График постов» виден; фото выключено — QR нет', top['board'] and not top['qr'], str(top))

print('\n=== Новый наряд ===')
code, form = call('GET', '/api/orders/form?plate=' + q('а111аа77'))
check('окно создания: номер большими, клиент новый, диаметры до R24', code == 200 and form['plate'] == 'А111АА77'
      and not form['client']['known'] and 'R24' in form['diameters'] and len(form['directions']) == 2, str(form)[:300])
check('мойка включена — исполнителей шиномонтажа отмечают (на смене первыми)',
      [p['id'] for p in form['people']][:2] == [1, 2], str(form['people']))
code, res = call('POST', '/api/orders/create', {'plate': 'А111АА77', 'directions': []})
check('без направления — нельзя', code == 400 and 'на что приехал' in res['error'], str(res))
code, res = call('POST', '/api/orders/create', {'plate': 'А111АА77', 'directions': ['wash']})
check('мойка без класса — нельзя', code == 400 and 'класс' in res['error'], str(res))
code, res = call('POST', '/api/orders/create', {'plate': 'А111АА77', 'directions': ['tire']})
check('шиномонтаж без диаметра — нельзя', code == 400 and 'диаметр' in res['error'], str(res))
code, res = call('POST', '/api/orders/create', {'plate': 'А111АА77', 'directions': ['tire'], 'diameter': 'R16'})
check('без исполнителей — нельзя', code == 400 and 'кто будет делать' in res['error'], str(res))
code, res = call('POST', '/api/orders/create', {'plate': 'А111АА77', 'directions': ['tire'], 'diameter': 'R16',
                                                'performers': [1], 'wheels': 'assembled', 'vehicle_type': 'car',
                                                'client_name': 'Сергей', 'client_phone': '+7 900 111-22-33'})
check('создан с клиентом', code == 200 and res.get('id'), str(res))
OID = res['id']
code, order = call('GET', f'/api/order/{OID}')
check('клиент, мастер, пост очереди', order['client']['name'] == 'Сергей' and '900' in order['client']['phone']
      and order['blocks'][0]['workers'][0]['id'] == 1 and order['blocks'][0]['post'] == 1, str(order['client']))
check('задача по этой машине — в наряде', any('Шины приехали' in t['text'] for t in order['tasks']), str(order['tasks']))
code, form = call('GET', '/api/orders/form?plate=' + q('А111АА77'))
check('известная машина: диаметр и владелец подставлены', form['diameter'] == 'R16' and form['client']['known']
      and form['client']['name'] == 'Сергей' and form['wheels'] == 'assembled', str(form['client']))
code, found = call('GET', '/api/orders/client?phone=' + q('89001112233') + '&plate=' + q('В222ВВ77'))
check('телефон знаком — постоянный клиент, машина будет закреплена', found['known']
      and 'В222ВВ77 будет закреплена' in found['status'], str(found))
code, found = call('GET', '/api/orders/clients?q=' + q('серг'))
check('поиск клиента по имени', any(r['name'] == 'Сергей' and 'А111АА77' in r['plates'] for r in found['rows']), str(found))
code, plates = call('GET', '/api/orders/plates?q=' + q('а111'))
check('подсказки номера', 'А111АА77' in plates['plates'], str(plates))

print('\n=== Колёса, скидки, кто делал ===')
code, buttons = call('GET', f'/api/services?direction=tire&order={OID}')
patch_button = next(b for b in buttons['services'] if b['id'] == PATCH)
check('у ремонта жгутом спрашивают колесо', patch_button['wheels'], str(patch_button))
code, order = call('POST', f'/api/order/{OID}/items', {'service_id': PATCH, 'wheels': ['ПЛ', 'ЗП']})
line = next(i for i in order['items'] if i['service_name'] == 'Ремонт жгутом')
check('два колеса — две штуки, в названии колёса', line['quantity'] == 2 and '(ПЛ, ЗП)' in line['name'], str(line))
code, bad = call('POST', f'/api/order/{OID}/items', {'service_id': PATCH, 'wheels': ['XX']})
check('непонятное колесо — ошибка', code == 400, str(bad))
code, order = call('PATCH', f"/api/order/{OID}/items/{line['id']}", {'wheels': ['ПЛ']})
line = next(i for i in order['items'] if i['id'] == line['id'])
check('переотметили колесо — одна штука', line['quantity'] == 1 and '(ПЛ)' in line['name'], str(line))
code, order = call('POST', f'/api/order/{OID}/items', {'service_id': RIM})
rim = next(i for i in order['items'] if i['service_name'] == 'Правка литого диска')
code, res = call('PATCH', f"/api/order/{OID}/items/{rim['id']}", {'discount': 30})
check('скидка больше максимума услуги — нельзя', code == 400 and '20' in res['error'], str(res))
code, order = call('POST', f'/api/order/{OID}/rim', {'percent': 10})
rim = next(i for i in order['items'] if i['id'] == rim['id'])
check('скидка на диски 10% — только правке', rim['discount'] == 10 and order['show_rim']
      and next(i for i in order['items'] if i['id'] == line['id'])['discount'] < 10, f"{rim} {order['show_rim']} {line}")
from services import discount_limits
discount_limits.save(db, 'max', '12')
code, res = call('PATCH', f"/api/order/{OID}/items/{rim['id']}", {'discount': 15})
check('больше предела точки — нельзя на строку', code == 400 and 'до 12%' in res['error'], str(res))
for what in ('discount', 'rim'):
    code, res = call('POST', f'/api/order/{OID}/{what}', {'percent': 15})
    check(f'больше предела точки — нельзя: {what}', code == 400 and 'до 12%' in res['error'], str(res))
discount_limits.save(db, 'max', '100')
code, order = call('PATCH', f"/api/order/{OID}/items/{rim['id']}", {'discount': 15})
rim = next(i for i in order['items'] if i['id'] == rim['id'])
check('скидка на строку руками — со звёздочкой', rim['discount'] == 15 and rim['discount_manual'], str(rim))
check('мойка включена — у шиномонтажа колонка «Кто делал»', order['blocks'][0]['columns']['who'] == 'Кто делал'
      and line['who'] == 'как в наряде' and line['who_edit'] == 'many', str(line))
code, order = call('POST', f"/api/order/{OID}/items/{line['id']}/who", {'ids': [2]})
line = next(i for i in order['items'] if i['id'] == line['id'])
check('строку делал другой — Пётр', line['who'] == 'Пётр' and line['who_ids'] == [2], str(line))
code, people = call('GET', '/api/staff')
check('выбор людей: на смене — первыми, остальные помечены', [p['on_shift'] for p in people['people']] == [True, True, False],
      str(people))
check('время не сохранено — видно, автосохранение запланировано', order['unsaved'].startswith('не сохранено')
      and order['autosave_minutes'], f"{order['unsaved']} {order['autosave_minutes']}")
code, order = call('POST', f'/api/order/{OID}/autosave')
check('автосохранение — «не сохранено» ушло', code == 200 and order['unsaved'] == '' and 'мин' in order['time_text'],
      f"{order['unsaved']} {order['time_text']}")

print('\n=== Рекомендации, задачи, хранение ===')
code, res = call('POST', f'/api/order/{OID}/recommendations', {'text': '  Заменить вентили  '})
code, order = call('GET', f'/api/order/{OID}')
check('рекомендации сохранены', order['recommendations'] == 'Заменить вентили', order['recommendations'])
task = next(t for t in order['tasks'] if 'Шины приехали' in t['text'])
code, res = call('POST', f"/api/orders/tasks/{task['id']}/done")
code, order = call('GET', f'/api/order/{OID}')
check('«Сделано» — задача ушла из наряда', code == 200 and not order['tasks'], str(order['tasks']))
check('хранения нет — пунктов «Выдать» нет', order['stored'] == [])
db = SessionLocal()
db.add(TireStorage(car_number='А111АА77', status='stored', storage_type='Шины с дисками', diameter='R16', price=4000,
                   client_name='Сергей', client_phone='+79001112233'))
db.commit()
db.close()
code, order = call('GET', f'/api/order/{OID}')
check('комплект на хранении — «Выдать» и «Заказать со склада»', len(order['stored']) == 1
      and order['stored'][0]['title'].startswith('№'), str(order['stored']))

print('\n=== Обложка, гарантия, группа ===')
code, res = call('GET', f'/api/order/{OID}/cover')
check('обложки нет — понятно', code == 400 and 'Снимка нет' in res['error'], str(res))
from PIL import Image
from services.arrival_service import covers_dir
Image.new('RGB', (320, 240), (40, 90, 160)).save(os.path.join(covers_dir(), f'order_{OID}.jpg'))
db = SessionLocal()
row = db.get(WorkOrder, OID)
row.cover_path = f'order_{OID}.jpg'
directions.set_photo_on(db, 'tire', True)
db.commit()
db.close()
code, order = call('GET', f'/api/order/{OID}')
check('обложка в шапке и на вкладке', (order['cover'] or '').startswith('data:image/jpeg')
      and any(t['thumb'] for t in call('GET', '/api/orders')[1]['orders']), str(order['cover'])[:40])
code, res = call('GET', f'/api/order/{OID}/cover')
check('обложка крупно', code == 200 and res['src'].startswith('data:image/jpeg'))
db = SessionLocal()
row = db.get(WorkOrder, OID)
row.cover_path = '../../config.py'
db.commit()
db.close()
code, res = call('GET', f'/api/order/{OID}/cover')
check('чужой путь вместо обложки — не отдаётся', code == 400, str(res)[:80])
db = SessionLocal()
db.get(WorkOrder, OID).cover_path = f'order_{OID}.jpg'
db.commit()
db.close()
code, top = call('GET', '/api/orders/top?mode=tire')
check('наряд по фото включён — QR виден', top['qr'])
code, res = call('GET', '/api/orders/phone-code')
check('QR без обмена — понятный ответ', code == 400 and 'обмен' in res['error'], str(res))
code, res = call('GET', '/api/orders/arrivals')
check('машин с телефона без обмена нет', code == 200 and res['arrivals'] == [], str(res))
code, res = call('POST', '/api/orders/arrivals/5/open')
check('неизвестная машина с телефона — понятно', code == 400, str(res))

print('\n=== Машина с телефона ===')
# Обмен в тесте выключен — машину «приносим» сами, как её принёс бы обмен
from webui import orders_api
shot = os.path.join(covers_dir(), 'arrival_77.jpg')
Image.new('RGB', (320, 240), (160, 60, 60)).save(shot)
orders_api._PENDING[77] = {'id': 77, 'plate': 'м777мм77', 'directions': ['tire'], 'photo': shot}
code, res = call('GET', '/api/orders/arrivals/77/photo')
check('снимок машины с телефона', code == 200 and res['src'].startswith('data:image/jpeg'))
code, res = call('POST', '/api/orders/arrivals/77/open')
check('не записан — окно создания с номером', code == 200 and res['order_id'] is None and res['plate'] == 'М777ММ77', str(res))
code, form = call('GET', '/api/orders/form?plate=' + q('М777ММ77') + '&arrival=77')
check('окно создания: с телефона, направление с телефона', form['arrival'] == {'id': 77, 'photo': True}
      and form['chosen'] == ['tire'], str(form.get('arrival')))
code, res = call('POST', '/api/orders/create', {'plate': 'М777ММ77', 'directions': ['tire'], 'diameter': 'R15',
                                                'performers': [1], 'arrival_id': 77})
code, order = call('GET', f"/api/order/{res['id']}")
check('создали — снимок стал обложкой, машина разобрана', (order['cover'] or '').startswith('data:image')
      and 77 not in orders_api._PENDING and not os.path.exists(shot), str(order.get('cover'))[:40])
orders_api._PENDING[78] = {'id': 78, 'plate': 'Н888НН77', 'directions': [], 'photo': None}
code, res = call('POST', '/api/orders/arrivals/78/dismiss')
check('закрыли окно — машина снимается', code == 200 and 78 not in orders_api._PENDING)
db = SessionLocal()
from services.appointment_service import AppointmentService
AppointmentService(db).create(_NOON.replace(hour=15), 60, license_plate='А111АА77', create_client=False)
db.close()
orders_api._PENDING[79] = {'id': 79, 'plate': 'А111АА77', 'directions': ['tire'], 'photo': None}
code, res = call('POST', '/api/orders/arrivals/79/open')
check('записан на сегодня — наряд сразу по записи', code == 200 and res['order_id'], str(res))
code, booked = call('GET', f"/api/order/{res['order_id']}")
check('наряд по записи — та же машина', booked.get('plate') == 'А111АА77', str(booked.get('plate')))
call('POST', f"/api/order/{res['order_id']}/delete")

print('\n=== Магазин и партнёр в наряде ===')
code, card = call('POST', '/api/shop/card', {'name': 'Вентиль хром', 'price': '250'})
check('карточка товара заведена', code == 200, str(card))
code, shop = call('GET', '/api/shop?q=' + q('вентиль'))
card_id = shop['cards'][0]['id']
code, order = call('POST', f'/api/order/{OID}/shop', {'card_id': card_id, 'quantity': 2})
blocks = [b['direction'] for b in order.get('blocks', [])]
check('товар из магазина — своим блоком', code == 200 and 'shop' in blocks
      and any(i['block'] == 'shop' and i['quantity'] == 2 for i in order['items']), str(order)[:200])
db = SessionLocal()
weld = CalendarService(db).save_counterparty(name='Сварка Плюс', kind='сварка')
WELD = weld.uid
db.close()
code, res = call('POST', '/api/cash/partners/job', {'party': WELD, 'name': 'Сварка диска', 'our': '3500',
                                                    'order_id': OID})
check('работа у партнёра — в этот наряд', code == 200, str(res))
code, order = call('GET', f'/api/order/{OID}')
partner = next((i for i in order['items'] if i['block'] == 'partner'), None)
check('блок «Работы у партнёров»: строка со статусом и карточкой', partner and partner['job_id'] and partner['who']
      and any(b['direction'] == 'partner' for b in order['blocks']), str(partner))
code, res = call('DELETE', f"/api/order/{OID}/items/{partner['id']}")
check('строку партнёра не удалить — в карточке', code == 400 and 'карточке' in res['error'], str(res))

print('\n=== Ещё ▾ ===')
code, res = call('POST', f'/api/order/{OID}/ready')
check('«Сообщить, что готово» без обмена — позвонить, с телефоном', code == 200 and not res['ok']
      and 'позвоните' in res['message'].lower() and '900' in res['message'], str(res))
code, res = call('GET', f'/api/order/{OID}/photos')
check('фото мастеров без обмена — сказано', code == 200 and not res['enabled'] and 'не настроен' in res['state'], str(res))
code, draft = call('POST', '/api/orders/create', {'plate': 'Е555ЕЕ77', 'directions': ['wash'], 'wash_class': 'sedan'})
DRAFT = draft['id']
code, res = call('POST', f'/api/order/{DRAFT}/delete')
check('черновик удалён', code == 200 and res['ok'], str(res))
check('удалённого нет', call('GET', f'/api/order/{DRAFT}')[0] == 400)

print('\n=== Пробить ===')
code, other = call('POST', '/api/orders/create', {'plate': 'К777КК77', 'directions': ['tire'], 'diameter': 'R16',
                                                  'performers': [1]})
db = SessionLocal()
o = db.get(WorkOrder, other['id'])
o.employee_ids = None
db.commit()
db.close()
call('POST', f"/api/order/{other['id']}/items", {'service_id': MOUNT})
code, res = call('GET', f"/api/order/{other['id']}/pay")
check('без мастеров — до окна оплаты сказано, что поправить', code == 200 and not res['ok'] and res['fix'] == 'tire'
      and 'мастеров' in res['problem'], str(res))
code, res = call('POST', f"/api/order/{other['id']}/delete")
check('наряд с услугами не в работе — черновик, удаляется', code == 200, str(res))
code, res = call('GET', f'/api/order/{OID}/pay')
check('цена партнёра не вписана — не пробить, сказано', not res['ok'] and 'цены партнёра' in res['problem'], str(res))
code, cash_card = call('POST', f"/api/cash/partners/{partner['job_id']}/prices", {'our': '3500', 'theirs': '2000'})
code, order = call('GET', f'/api/order/{OID}')
row = next((i for i in order['items'] if i['block'] == 'partner'), {})
check('в строке наряда — наша цена, цены партнёра нет',
      row.get('price') == 3500 and '2000' not in json.dumps(row), str(row))
code, res = call('GET', f'/api/order/{OID}/pay')
check('всё готово — окно оплаты, отзыв можно предложить', res['ok'] and res['review'] and res['total'] > 0, str(res))
code, res = call('POST', f'/api/order/{OID}/receipt')
check('просмотр чека', code == 200 and res['ok'], str(res))
code, res = call('GET', '/api/orders/review-qr')
check('QR для отзыва без адреса — понятно', code == 400 and 'отзыв' in res['error'].lower(), str(res))
code, paid = call('POST', f'/api/order/{OID}/pay', {'method': 'card', 'expected_total': res and call('GET', f'/api/order/{OID}/pay')[1]['total'],
                                                    'review': True})
check('пробили с «предложить отзыв»', code == 200 and paid['ok'], str(paid))
db = SessionLocal()
row = db.get(WorkOrder, OID)
check('отзыв предложен — пометка в наряде', bool(row.ask_review))
warranty = OrderService(db).create_warranty(OID, 'опять спускает')
WID = warranty.id
db.close()
code, order = call('GET', f'/api/order/{WID}')
check('гарантийный наряд — метка «по наряду №»', order['warranty'] == f'гарантия · по наряду №{OID}', str(order['warranty']))
code, order = call('GET', f'/api/order/{OID}')
check('оплаченный: «пробит» в шапке, кому начислено', 'пробит' in order['stamp'] and order['paid_masters'], order['stamp'])
code, res = call('POST', f'/api/order/{OID}/delete')
check('оплаченный не удалить', code == 400 and 'черновики' in res['error'], str(res))

# Работу начали, а пост не выбран — наряд всё равно открывается (01.12.2026)
db = SessionLocal()
bare = OrderService(db).create_order('Е321КХ77', 'R16', create_client=False)
bare.post_number = None
bare.started_at = utils.get_moscow_time() - timedelta(minutes=10)
db.commit()
BARE = bare.id
db.close()
code, order = call('GET', f'/api/order/{BARE}')
check('начатый наряд без поста открывается', code == 200 and order.get('id') == BARE, str(order)[:200])

# Клиент к уже открытому наряду (02.12.2026)
check('наряд создан без клиента', order.get('client') is None)
code, res = call('POST', f'/api/order/{BARE}/client', {})
check('пусто — понятный отказ', code == 400 and 'телефон' in res.get('error', '').lower(), str(res))
code, order = call('POST', f'/api/order/{BARE}/client', {'phone': '+7 999 555-44-33', 'name': 'Пётр Смирнов'})
check('клиент прикреплён по телефону и имени', code == 200 and order['client'] and order['client']['name'] == 'Пётр Смирнов',
      str(order.get('client')))
db = SessionLocal()
bare = db.get(WorkOrder, BARE)
check('машина закреплена за клиентом, автоскидка', bare.car.client_id == bare.client_id and bare.auto_discount)
other = OrderService(db).client_service.get_or_create(name='Анна', phone='+79995554400')[0]
OTHER = other.id
db.commit()
db.close()
code, order = call('POST', f'/api/order/{BARE}/client', {'client_id': OTHER})
check('сменили клиента выбором из поиска', code == 200 and order['client']['id'] == OTHER, str(order.get('client')))
code, res = call('POST', f'/api/order/{OID}/client', {'client_id': OTHER})
check('к оплаченному наряду клиента не прикрепить', code == 400 and 'оплачен' in res.get('error', ''), str(res))

# Марка и модель (02.12.2026): добавили — марка обязательна, модель нет
car_body = {'directions': ['tire'], 'diameter': 'R17', 'performers': [1], 'vehicle_type': 'car'}
code, res = call('POST', '/api/orders/create', dict(car_body, plate='К700КК77', car_brand='  ', car_model='X6'))
check('добавили марку и не вписали — нельзя', code == 400 and 'марку' in res.get('error', ''), str(res))
code, res = call('POST', '/api/orders/create', dict(car_body, plate='К700КК77', car_brand='BMW'))
check('только марка — можно', code == 200 and res.get('id'), str(res))
code, order = call('GET', f"/api/order/{res['id']}")
check('марка видна в наряде', order.get('car_title') == 'BMW', order.get('car_title'))
code, order = call('POST', f"/api/order/{res['id']}/car", {'brand': 'BMW', 'model': ' X6 '})
check('модель дописали из наряда', code == 200 and order.get('car_title') == 'BMW X6', str(order.get('car_title')))
code, res2 = call('POST', f"/api/order/{res['id']}/car", {'brand': '', 'model': 'X6'})
check('модель без марки — нельзя', code == 400, str(res2))
code, form = call('GET', '/api/orders/form?plate=' + urllib.parse.quote('К700КК77'))
check('знакомая машина — марка и модель подставятся', form.get('brand') == 'BMW' and form.get('model') == 'X6'
      and 'BMW' in form.get('brands', []), str({k: form.get(k) for k in ('brand', 'model')}))
code, res = call('POST', '/api/orders/create', dict(car_body, plate='Т100ТТ77'))
check('без марки — как раньше', code == 200 and res.get('id'), str(res))

server.stop()
finish()
