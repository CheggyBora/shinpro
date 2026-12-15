"""
Новый вид, раздел «Хранение шин» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/tire_storage_tab.py):

  · приём: номер обязателен, цена по диаметру, дата «отвезти» понятная;
    «Оплатить» — оплаченный наряд с услугой «Хранение шин» без клиента-
    заглушки, комплект привязан к наряду, «надо отвезти на склад» и
    сообщение складу; из наряда — форма заполнена;
  · документы: чек + акт приёма, акт выдачи, наклейка (выключена — отказ);
  · список: все / умный поиск / «Истекает хранение», цвета сроков, статусы;
  · выдача: акт, второй раз — отказ;
  · заказ со склада (Telegram), «Едут со склада» → «Приехало»,
    «Надо отвезти» → «Отвезли».
"""
import json
import os
import tempfile
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_storage')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

# Акты пишутся в receipts/ рабочей папки, наклейки — в свою: всё во временную
WORK = tempfile.mkdtemp(prefix='webui_storage_')
os.chdir(WORK)
from services.label_service import LabelService
LabelService.get_labels_dir = lambda self: WORK

from config import init_db, SessionLocal
from models import Client, Service, TireStorage, WorkOrder, WorkOrderItem, TelegramOutbox
from services import ClientService, OrderService, directions
from services.settings_service import SettingsService
from services.tire_storage_service import TireStorageService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, False)
db.add(Service(name='Хранение шин', vehicle_type='all', price_r16=5000, editable_price=False))
db.commit()
clients = ClientService(db)
anna, _ = clients.get_or_create('Анна Семёнова', '+7 909 901-89-31')
db.commit()
clients.attach_car('а111аа77', anna.id)
order = OrderService(db).create_order('А111АА77', 'R18', 'suv', client_id=anna.id, create_client=False)
ORDER_ID, ANNA_ID = order.id, anna.id
# Старые комплекты: срок вышел, на исходе, выдан
storage = TireStorageService(db)
old = storage.accept_storage('В222ВВ77', '', 'Шины', 'R17', 'Michelin', '', '', client_name='Пётр',
                             client_phone='+79165554433')
old.expires_at = _NOON - timedelta(days=3)
soon = storage.accept_storage('К333КК77', '', 'Шины с дисками', 'R16', 'Nokian', '', '', wheel_type='Литые')
soon.expires_at = _NOON + timedelta(days=10)
gone = storage.accept_storage('М444ММ77', '', 'Шины', 'R15', 'Cordiant', '', '')
db.commit()
storage.release_storage(gone.id)
OLD, SOON, GONE = old.id, soon.id, gone.id
db.close()

from webui import server, storage_api
events = []
storage_api.on_changed = events.append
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


def q(text):
    return urllib.parse.quote(text)


print('=== Страница и меню ===')
page = urllib.request.urlopen(base + '/storage').read().decode('utf-8')
check('страница «Хранение шин» отдаётся', '<title>Хранение шин' in page and 'Выдача с хранения' in page)
# Значок окна: без него в панели задач у окна Edge — глобус (02.12.2026)
icon = urllib.request.urlopen(base + '/favicon.ico')
check('значок окна — значок программы', 'rel="icon" href="/favicon.ico"' in page
      and icon.headers['Content-Type'] == 'image/x-icon' and icon.read()[:4] == b'\x00\x00\x01\x00')
code, nav = call('GET', '/api/pages')
check('в меню — новый вид, только шиномонтаж', any(s['title'] == 'Хранение шин' and s['path'] == '/storage'
                                                   and s['tire_only'] for s in nav['sections']), str(nav)[:200])
code, res = call('GET', '/api/storage', key='wrong')
check('без ключа — нет доступа', code == 403)

print('\n=== Форма приёма ===')
code, f = call('GET', '/api/storage/form')
tomorrow = (_NOON + timedelta(days=1)).date().isoformat()
check('цены по диаметрам, «отвезти» — завтра', code == 200 and f['prices']['R16'] == 5000
      and f['prices']['R21'] == 8000 and f['warehouse_day'] == tomorrow and f['prefill'] is None, str(f)[:300])
code, f = call('GET', f'/api/storage/form?order={ORDER_ID}')
p = f.get('prefill') or {}
check('из наряда: номер, клиент, телефон, джип, R18', p.get('plate') == 'А111АА77' and p.get('client_id') == ANNA_ID
      and p.get('phone') == '+7 (909) 901-89-31' and p.get('vehicle') == 'suv' and p.get('diameter') == 'R18', str(p))
code, res = call('GET', '/api/storage/form?order=99999')
check('нет такого наряда — понятно', code == 400 and 'не найден' in res['error'], str(res))

code, res = call('POST', '/api/storage/check', {'plate': '  '})
check('без номера — «Введите номер»', code == 400 and 'номер' in res['error'], str(res))
code, res = call('POST', '/api/storage/check', {'plate': 'а111аа77', 'diameter': 'R16', 'warehouse_day': '35.13'})
check('непонятная дата «отвезти» — отказ', code == 400, str(res))
code, res = call('POST', '/api/storage/check', {'plate': 'а111аа77', 'diameter': 'R19'})
check('к оплате — цена размера', code == 200 and res['price'] == 6000 and res['plate'] == 'А111АА77', str(res))

print('\n=== Оплатить ===')
form = {'plate': 'а111аа77', 'name': p['name'], 'phone': p['phone'],
        'client_id': ANNA_ID, 'vehicle': 'suv', 'storage_type': 'Шины с дисками', 'wheel_type': 'Литые',
        'diameter': 'R18', 'brand': 'Nokian Hakka', 'damage': 'нет', 'wear': '30%', 'comments': 'в пакетах',
        'warehouse_day': tomorrow}
code, res = call('POST', '/api/storage/accept', form)
check('без способа оплаты — отказ', code == 400 and 'способ' in res['error'], str(res))
code, res = call('POST', '/api/storage/accept', dict(form, method='card'))
check('принят, наряд, «отвезти» завтра', code == 200 and res.get('id') and res.get('order_id')
      and res.get('warehouse') == (_NOON + timedelta(days=1)).strftime('%d.%m'), str(res))
NEW, NEW_ORDER = res['id'], res['order_id']
check('старое окно узнаёт о правке', 'storage' in events, str(events))
db = SessionLocal()
row = db.get(TireStorage, NEW)
wo = db.get(WorkOrder, NEW_ORDER)
items = db.query(WorkOrderItem).filter_by(work_order_id=NEW_ORDER).all()
check('комплект: всё из формы, срок поставлен', row.car_number == 'А111АА77' and row.wheel_type == 'Литые'
      and row.client_id == ANNA_ID and row.client_phone and row.vehicle_type == 'suv' and row.expires_at is not None
      and row.work_order_id == NEW_ORDER, f'{row.car_number} {row.client_id} {row.work_order_id}')
check('наряд оплачен картой, одна услуга «Хранение шин» по 5 000', wo.status == 'paid' and wo.payment_method == 'card'
      and wo.total_amount == 5000 and len(items) == 1 and items[0].service.name == 'Хранение шин'
      and items[0].price == 5000, f'{wo.status} {wo.payment_method} {wo.total_amount} {len(items)}')
check('клиента-заглушки нет, клиент из наряда', wo.client_id == ANNA_ID and db.query(Client).count() == 1)
check('«надо отвезти на склад» к завтра', row.warehouse_state == 'to_send'
      and row.warehouse_due.date().isoformat() == tomorrow)
check('складу — сообщение «Отвезти на склад»', db.query(TelegramOutbox).filter(
    TelegramOutbox.text.like('%Отвезти на склад%')).count() == 1)
db.close()

code, res = call('POST', '/api/storage/accept', {'plate': 'Р555РР77', 'diameter': 'R14', 'method': 'cash',
                                                 'warehouse_day': ''})
check('пустая дата — «отвезти» не ставится', code == 200 and res['warehouse'] is None, str(res))
CASH = res['id']
db = SessionLocal()
row = db.get(TireStorage, CASH)
check('без клиента: наряд без клиента, наличные', row.warehouse_state is None and row.work_order.client_id is None
      and row.work_order.payment_method == 'cash' and row.price == 4000)
db.close()

code, d = call('GET', f'/api/storage/{NEW}')
check('окно «Документы»: комплект, оплата, наряд', code == 200 and d['order_id'] == NEW_ORDER
      and 'Шины с дисками' in d['title'] and d['method_title'] == 'Безналичный расчёт', str(d))
code, res = call('POST', f'/api/storage/{NEW}/documents', {})
check('документы: чек и акт приёма собраны', code == 200 and len(res['files']) == 2
      and all(os.path.exists(x) for x in res['files']) and not res['printed'], str(res))
code, res = call('POST', f'/api/storage/{NEW}/label', {})
check('наклейки выключены — подсказка, где включить', code == 200 and 'Настройки' in res.get('off', ''), str(res))
db = SessionLocal()
SettingsService(db).set('label_printing_enabled', '1')
db.close()
code, res = call('POST', f'/api/storage/{NEW}/label', {})
check('наклейки включены — собрана', code == 200 and os.path.exists(res.get('path', '')), str(res))

print('\n=== Список и поиск ===')
code, res = call('GET', '/api/storage')
ids = [r['id'] for r in res['sets']]
check('все: сначала лежащие, выданный в конце', code == 200 and ids[-1] == GONE and len(ids) == 5, str(ids))
by = {r['id']: r for r in res['sets']}
check('цвета: вышел — красный, на исходе — жёлтый, выдан — серый', by[OLD]['tone'] == 'overdue'
      and by[SOON]['tone'] == 'expiring' and by[GONE]['tone'] == 'released' and by[CASH]['tone'] == '',
      str({k: v['tone'] for k, v in by.items()}))
check('статусы: отвезти на склад, выдан', by[NEW]['status'] == 'Отвезти на склад' and by[GONE]['status'] == 'Выдан'
      and by[CASH]['status'] == 'На хранении', str({k: v['status'] for k, v in by.items()}))
check('кнопки со счётчиком: отвезти 1, едут 0', res['counts'] == {'transit': 0, 'to_warehouse': 1}, str(res['counts']))
for text, want in (('111', NEW), ('семён', NEW), ('4433', OLD), ('нокиан', SOON), ('michelin', OLD), (str(GONE), GONE)):
    code, res = call('GET', '/api/storage?q=' + q(text))
    check(f'поиск «{text}»', code == 200 and want in [r['id'] for r in res['sets']][:2],
          str([r['id'] for r in res['sets']]))
code, res = call('GET', '/api/storage?q=' + q('нетакого'))
check('ничего — понятная строка', code == 200 and not res['sets'] and 'ничего' in res['status'], str(res)[:200])
code, res = call('GET', '/api/storage?expiring=1')
check('«Истекает хранение»: вышел и на исходе, по сроку', [r['id'] for r in res['sets']] == [OLD, SOON]
      and res['expiring'], str([r['id'] for r in res['sets']]))

print('\n=== Склад ===')
code, res = call('POST', f'/api/storage/{OLD}/call', {'day': '', 'time': '10:00'})
check('без дня — отказ', code == 400, str(res))
code, res = call('POST', f'/api/storage/{OLD}/call', {'day': tomorrow, 'time': '25:00'})
check('непонятное время — отказ', code == 400 and 'время' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{OLD}/call', {'day': tomorrow, 'time': '10:30', 'why': 'перекидка'})
check('заказано со склада', code == 200 and 'Telegram' in res['message'], str(res))
code, res = call('GET', '/api/storage/transit?mode=transit')
check('«Едут со склада»: к дате и часу, клиент', code == 200 and [r['id'] for r in res['rows']] == [OLD]
      and res['rows'][0]['when'].endswith('10:30') and 'Пётр' in res['rows'][0]['who'], str(res))
code, res = call('GET', '/api/storage')
check('в списке — «Едет к …»', next(r for r in res['sets'] if r['id'] == OLD)['status'].startswith('Едет к'))
db = SessionLocal()
check('складу — «Привезти со склада» с причиной', db.query(TelegramOutbox).filter(
    TelegramOutbox.text.like('%Привезти со склада%перекидка%')).count() == 1)
db.close()
code, res = call('POST', '/api/storage/transit', {'mode': 'transit', 'ids': []})
check('ничего не выбрано — отказ', code == 400, str(res))
code, res = call('POST', '/api/storage/transit', {'mode': 'transit', 'ids': [OLD]})
check('«Приехало»', code == 200 and 'приехало' in res['message'], str(res))
code, res = call('POST', '/api/storage/transit', {'mode': 'transit', 'ids': [OLD]})
check('второй раз — «не заказывали»', code == 400 and 'не заказывали' in res['error'], str(res))
code, res = call('GET', '/api/storage')
check('в списке — «Привезли»', next(r for r in res['sets'] if r['id'] == OLD)['status'] == 'Привезли')
code, res = call('GET', '/api/storage/transit?mode=to_warehouse')
check('«Надо отвезти»: принятый сегодня', [r['id'] for r in res['rows']] == [NEW], str(res))
code, res = call('POST', '/api/storage/transit', {'mode': 'to_warehouse', 'ids': [NEW]})
check('«Отвезли»', code == 200 and res['done'] == 1, str(res))
code, res = call('GET', '/api/storage/transit?mode=to_warehouse')
check('отвозить нечего', res['rows'] == [] and res['counts']['to_warehouse'] == 0, str(res))

print('\n=== Выдача ===')
code, res = call('GET', f'/api/storage/order/{ORDER_ID}')
check('из наряда «выдать» — номер машины', code == 200 and res['plate'] == 'А111АА77', str(res))
code, res = call('POST', f'/api/storage/{GONE}/call', {'day': tomorrow})
check('выданный со склада не заказать', code == 400 and 'выдан' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{NEW}/release-act', {})
check('акта выдачи до выдачи нет', code == 400, str(res))
code, res = call('POST', f'/api/storage/{NEW}/release', {})
check('выдан, акт собран', code == 200 and res['act'] and os.path.exists(res['path']), str(res))
code, res = call('POST', f'/api/storage/{NEW}/release', {})
check('второй раз — «уже был выдан»', code == 400 and 'выдан' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{NEW}/release-act', {})
check('акт выдачи — перепечатать', code == 200 and not res['printed'], str(res))
db = SessionLocal()
row = db.get(TireStorage, NEW)
check('в базе: выдан, дата выдачи, наряд остался оплаченным', row.status == 'released' and row.released_date
      and row.work_order.status == 'paid')
db.close()
print('\n=== Продлить хранение (29.11.2026) ===')
db = SessionLocal()
keep = db.query(TireStorage).filter(TireStorage.status == 'stored').order_by(TireStorage.id).first()
KEEP, before = keep.id, keep.expires_at
db.close()
code, form = call('GET', f'/api/storage/{KEEP}/extend')
check('окно продления: сейчас до, цена размера', code == 200 and form['price'] > 0, str(form))
code, res = call('POST', f'/api/storage/{KEEP}/extend', {'months': 3, 'paid': False})
db = SessionLocal()
row = db.get(TireStorage, KEEP)
check('без оплаты: срок +3 месяца', code == 200 and row.expires_at is not None
      and (row.expires_at - max(before, row.accepted_date)).days >= 89, str(res))
after = row.expires_at
db.close()
code, res = call('POST', f'/api/storage/{KEEP}/extend', {'months': 1, 'paid': True, 'method': 'cash', 'amount': '1500'})
db = SessionLocal()
row = db.get(TireStorage, KEEP)
from models import WorkOrder as _WO
order = db.get(_WO, res.get('order_id')) if code == 200 else None
check('с оплатой: срок +1 месяц и оплаченный наряд 1 500 ₽', code == 200 and order is not None
      and order.status == 'paid' and float(order.total_amount) == 1500
      and (row.expires_at - after).days == 30, str(res))
db.close()
code, res = call('POST', f'/api/storage/{KEEP}/extend', {'until': '2020-01-01'})
check('дата в прошлом — понятная ошибка', code == 400 and 'позже' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{KEEP}/extend', {'months': 2, 'paid': True, 'method': 'cash', 'amount': '0'})
check('с оплатой и нулём — нельзя', code == 400 and 'больше нуля' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{NEW}/extend', {'months': 1})
check('выданный комплект не продлить', code == 400 and 'выдан' in res['error'], str(res))

code, res = call('POST', '/api/storage/99999/release', {})
check('нет такого комплекта — понятно', code == 400 and 'не найден' in res['error'], str(res))

print('\n=== Фото колёс при сдаче (кабинет мастера, 29.11.2026) ===')
code, res = call('GET', '/api/storage')
check('выключено — кнопки «Фото при сдаче» нет', code == 200 and res['photo_on'] is False)
code, res = call('GET', f'/api/storage/{SOON}/photos')
check('без обмена — понятно, почему фото нет', code == 200 and not res['rows']
      and 'Обмен с сервером не настроен' in res['state'], str(res))
db = SessionLocal()
SettingsService(db).set('storage_photo_enabled', '1')
db.close()
code, res = call('GET', '/api/storage')
check('включили — кнопка есть', res['photo_on'] is True)

from services.sync_service import SyncService
JPEG = bytes.fromhex('ffd8ffe000104a46494600010100000100010000ffd9')
asked = []
SyncService.is_enabled = lambda self: True
SyncService.storage_photos = lambda self, sid: asked.append(sid) or {'enabled': True, 'photos': [
    {'id': 7, 'wheel': 'fl', 'wheel_title': 'Перед. левое', 'mark': 'Без повреждений',
     'comment': None, 'author': 'Сергей', 'created_at': '2026-11-29T14:31:00'},
    {'id': 8, 'wheel': '', 'wheel_title': 'Ещё фото', 'mark': 'Царапина на диске',
     'comment': 'секретка', 'author': 'Сергей', 'created_at': '2026-11-29T14:33:00'}]}
SyncService.storage_photo_file = lambda self, pid: JPEG
code, res = call('GET', f'/api/storage/{SOON}/photos')
check('снимки с сервера: колесо, отметка, кто и когда, картинка', code == 200 and asked == [SOON]
      and [r['wheel'] for r in res['rows']] == ['Перед. левое', 'Ещё фото']
      and res['rows'][0]['mark'] == 'Без повреждений' and res['rows'][0]['who'] == 'Сергей'
      and res['rows'][0]['when'] == '29.11 14:31' and res['rows'][0]['src'].startswith('data:image/jpeg;base64,')
      and res['state'] == 'Снимков: 2', str(res)[:400])
SyncService.storage_photos = lambda self, sid: {'enabled': True, 'photos': []}
code, res = call('GET', f'/api/storage/{SOON}/photos')
check('не снимали — подсказка про вкладку «Хранение»', not res['rows'] and 'вкладка «Хранение»' in res['state'])

db = SessionLocal()
sync = SyncService(db)
payload = {row['local_id']: row for row in sync._collect_storage()}
check('в обмен уходит дата выдачи', payload[GONE]['released_at'] is not None
      and payload[SOON]['released_at'] is None, str(payload.get(GONE))[:200])
pushed = sync._collect_settings()
check('выключатели фото уходят на сервер', pushed.get('storage_photo_enabled') == '1'
      and pushed.get('storage_photo_client') == '0', str({k: v for k, v in pushed.items() if 'photo' in k}))
db.close()

page = urllib.request.urlopen(base + '/storage').read().decode('utf-8')
check('на странице кнопка «Фото при сдаче»', 'id="photoBtn"' in page)

print('\n=== Размер шин и подстановка по номеру (02.12.2026) ===')
from services import tire_sizes
check('размер: как ни впиши — «225/45 R17»', [tire_sizes.parse(x)['size'] for x in
      ('2254517', '225/45r17', '225 45 17', '225/45 ZR17')] == ['225/45 R17'] * 4)
check('только диаметр и грузовые', tire_sizes.parse('р16с') == {'size': 'R16C', 'd': 'R16'}
      and tire_sizes.parse('17')['size'] == 'R17')
for bad in ('225/45 R30', '99/45 R17', 'абв'):
    try:
        tire_sizes.parse(bad)
        check(f'«{bad}» — отказ', False)
    except ValueError:
        check(f'«{bad}» — отказ понятным текстом', True)
code, res = call('POST', '/api/storage/check', {'plate': 'в222вв77', 'sizes': [{'size': ''}]})
check('без размера — «Впишите размер»', code == 400 and 'размер' in res['error'], str(res))
code, res = call('POST', '/api/storage/check', {'plate': 'в222вв77', 'sizes': [
    {'size': '2454019', 'qty': 2, 'brand': 'Michelin'}, {'size': '275/30 R21', 'qty': 2, 'brand': 'Michelin'}]})
check('разноширокие R19 + R21 — цена по большему', code == 200 and res['price'] == 8000
      and res['size'] == '245/40 R19 ×2 + 275/30 R21 ×2', str(res))
code, res = call('POST', '/api/storage/accept', {'plate': 'в222вв77', 'method': 'cash', 'name': 'Олег',
    'phone': '+7 916 000-11-22', 'storage_type': 'Шины с дисками', 'wheel_type': 'Литые',
    'sizes': [{'size': '2454019', 'qty': 2, 'brand': 'Michelin'}, {'size': '2753520', 'qty': 2, 'brand': 'Pirelli'}]})
check('разноширокий принят', code == 200, str(res))
STAG = res['id']
db = SessionLocal()
row = db.get(TireStorage, STAG)
check('комплект: две строки, диаметр больший, марки обе', row.diameter == 'R20'
      and tire_sizes.label(row) == '245/40 R19 ×2 Michelin + 275/35 R20 ×2 Pirelli'
      and row.brand == 'Michelin / Pirelli', f'{row.diameter} {tire_sizes.label(row)} {row.brand}')
from models import Car
car = db.query(Car).filter(Car.license_plate == 'В222ВВ77').first()
check('размер запомнен за машиной', car is not None and len(tire_sizes.load(car.tire_sizes)) == 2)
from services.calendar_service import storage_title
check('название комплекта — с размером (Telegram, окна)', '245/40 R19 ×2' in storage_title(row), storage_title(row))
db.close()
code, res = call('GET', '/api/storage?q=' + urllib.parse.quote('275/35'))
check('поиск по размеру находит', code == 200 and [r['id'] for r in res['sets']] == [STAG]
      and res['sets'][0]['diameter'].startswith('245/40 R19'), str(res)[:300])
code, d = call('GET', '/api/storage/lookup?plate=' + urllib.parse.quote('b222bb77'))
check('номер вписали — подставляется: клиент и телефон', code == 200 and d['found']
      and d['name'] == 'Олег' and d['phone'] == '+7 (916) 000-11-22' and 'license' not in d, str(d))
check('… размер обе оси со штуками, тип хранения и диски', [x['size'] for x in d['sizes']] == ['245/40 R19', '275/35 R20']
      and d['sizes'][0]['qty'] == 2 and d['storage_type'] == 'Шины с дисками' and d['wheel_type'] == 'Литые', str(d))
check('… и прошлые комплекты: лежит сейчас', d['history'] and d['history'][0]['id'] == STAG and d['history'][0]['stored'])
code, d = call('GET', '/api/storage/lookup?plate=' + urllib.parse.quote('а111аа77'))
check('машина из нарядов: владелец из карточки клиента', d['found'] and d['client_id'] == ANNA_ID
      and d['name'] == 'Анна Семёнова', str(d))
code, d = call('GET', '/api/storage/lookup?plate=' + urllib.parse.quote('х999хх99'))
check('незнакомый номер — ничего не подставляем', code == 200 and d['found'] is False, str(d))
page = urllib.request.urlopen(base + '/storage').read().decode('utf-8')
check('на форме размер, штуки, «Разноширокие»', all(x in page for x in ('id="fSize1"', 'id="fQty1"', 'id="fStaggered"', 'id="fSize2"')))

print('\n=== Документы ещё раз (02.12.2026) ===')
code, res = call('POST', f'/api/storage/{STAG}/reprint', {'what': 'accept'})
check('акт приёма — ещё раз', code == 200 and os.path.exists(res['path']) and 'акт приёма' in res['message'], str(res))
code, res = call('POST', f'/api/storage/{STAG}/reprint', {'what': 'receipt'})
check('чек оплаты хранения — ещё раз', code == 200 and os.path.exists(res['path']), str(res))
code, res = call('POST', f'/api/storage/{STAG}/reprint', {'what': 'release'})
check('не выдан — акта выдачи нет', code == 400 and 'не выдан' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{STAG}/release', {})
code, res = call('POST', f'/api/storage/{STAG}/reprint', {'what': 'release'})
check('выдан — акт выдачи ещё раз', code == 200 and os.path.exists(res['path']) and 'акт выдачи' in res['message'], str(res))
code, d = call('GET', f'/api/storage/{STAG}')
check('окно «Документы»: когда принят и выдан', d.get('accepted') and d.get('released'), str(d))
check('на странице кнопка «Документы»', 'id="docsBtn"' in page)

print('\n=== Хранение из наряда: одна оплата (04.12.2026) ===')
from models import Employee, WorkShift, SalaryTransaction
from services.shift_service import ShiftService
db = SessionLocal()
if ShiftService(db).get_current_shift() is None:
    ShiftService(db).open_shift(2)
db.add(Service(name='Балансировка', vehicle_type='all', price_r18=1000))
man = Employee(name='Иван', salary_percent=50)
db.add(man)
db.commit()
db.add(WorkShift(employee_id=man.id))
orders = OrderService(db)
mine = orders.create_order('А111АА77', 'R18', 'suv', client_id=ANNA_ID, create_client=False)
mine.employee_ids = str(man.id)
BAL = db.query(Service).filter_by(name='Балансировка').first().id
STO = db.query(Service).filter_by(name='Хранение шин').first().id
db.commit()
MINE, MAN = mine.id, man.id
KIT_FORM = {'plate': 'а111аа77', 'vehicle': 'suv', 'storage_type': 'Шины', 'sizes': [{'size': '245/40 R18', 'qty': 4}], 'client_id': ANNA_ID}
db.close()
code, res = call('GET', f'/api/services?direction=tire&order={MINE}')
check('кнопка «Хранение шин» — приём, остальные — как были',
      {s['name']: s['storage'] for s in res['services']}['Хранение шин'] is True
      and {s['name']: s['storage'] for s in res['services']}['Балансировка'] is False)
code, res = call('POST', f'/api/order/{MINE}/items', {'service_id': STO})
check('просто строкой хранение не добавить', code == 400 and 'Принять на хранение' in res['error'], str(res))
call('POST', f'/api/order/{MINE}/items', {'service_id': BAL})
code, f = call('GET', f'/api/storage/form?order={MINE}')
check('приём знает, что наряд не пробит', f['prefill']['open'] is True, str(f['prefill'])[:200])
code, res = call('POST', '/api/storage/accept', dict(KIT_FORM, plate='В777ВВ77', order_id=MINE))
check('другая машина — отказ', code == 400 and 'другая машина' in res['error'], str(res))
code, res = call('POST', '/api/storage/accept', dict(KIT_FORM, order_id=MINE))
KIT = res.get('id')
check('принят, цена — в том же наряде', code == 200 and res['in_order'] and res['order_id'] == MINE, str(res))
db = SessionLocal()
wo = db.get(WorkOrder, MINE)
line = next(i for i in wo.items if i.storage_id)
check('наряд не оплачен, строка по цене размера, без зарплаты', wo.status != 'paid' and line.price == 5000
      and line.storage_id == KIT and line.no_salary and line.discount_percent == 0)
LINE = line.id
db.close()
code, d = call('GET', f'/api/storage/{KIT}')
check('в документах — «ещё не пробит»', d['unpaid'] and d['method_title'] is None, str(d))
code, res = call('POST', f'/api/storage/{KIT}/documents', {})
check('до оплаты печатаем только акт', code == 200 and len(res['files']) == 1, str(res))
code, res = call('POST', f'/api/storage/{KIT}/reprint', {'what': 'receipt'})
check('чек — после оплаты', code == 400 and 'не пробит' in res['error'], str(res))
code, res = call('DELETE', f'/api/order/{MINE}/items/{LINE}')
check('комплект лежит — строку не убрать', code == 400 and 'Сначала выдайте' in res['error'], str(res))
code, res = call('POST', f'/api/order/{MINE}/delete', {})
check('и наряд не удалить', code != 200, str(res))
code, res = call('POST', f'/api/order/{MINE}/discount', {'percent': 10})
db = SessionLocal()
check('общая скидка хранение не трогает', db.get(WorkOrderItem, LINE).discount_percent == 0)
OrderService(db).set_general_discount(MINE, 0) if hasattr(OrderService, 'set_general_discount') else None
db.close()
code, res = call('POST', f'/api/order/{MINE}/pay', {'method': 'cash'})
db = SessionLocal()
wo = db.get(WorkOrder, MINE)
got = sum(t.amount for t in db.query(SalaryTransaction).filter_by(work_order_id=MINE, employee_id=MAN))
work = sum(OrderService.item_total(i) for i in wo.items if not i.storage_id)
check('пробили вместе: хранение и работа', code == 200 and wo.status == 'paid' and wo.total_amount == 5000 + work,
      f'{code} {res} {wo.total_amount}')
check('зарплата — только с работы', got == work / 2, f'{got} {work}')
db.close()
code, res = call('GET', '/api/history')
if code == 200:
    ids = [r['id'] for r in res['orders']]
    # Владелец 16.12.2026: хранения в истории видны — и строкой в наряде, и своим нарядом
    check('в истории нарядов оба: наряд с хранением и чисто хранение', MINE in ids and NEW_ORDER in ids, str(ids))
    rows = {r['id']: r for r in res['orders']}
    check('у наряда видно хранение', rows[MINE]['storage'].startswith('Хранение №'), rows[MINE]['storage'])
    check('у наряда хранения видно хранение', rows[NEW_ORDER]['storage'].startswith('Хранение №'), rows[NEW_ORDER]['storage'])
    check('у строки есть клиент и телефоны', all('client' in r and 'phones' in r for r in res['orders']))
    st = SessionLocal().get(TireStorage, NEW)
    code, res = call('GET', '/api/history?q=' + q(st.client_phone[-7:]))
    ids = [r['id'] for r in res.get('orders', [])]
    check('по телефону из комплекта находится наряд хранения', NEW_ORDER in ids, f'{code} {res}')
    row = next((r for r in res.get('orders', []) if r['id'] == NEW_ORDER), {})
    check('в строке хранения — имя и телефон из комплекта', row.get('client') == st.client_name and row.get('phones'), str(row))

    print('\n=== Переходы из истории (16.12.2026) ===')
    code, res = call('GET', '/api/history?car=' + q('а111аа77'))
    plates = {r['plate'] for r in res.get('orders', [])}
    check('все наряды машины — только она', code == 200 and plates == {'А111АА77'} and res['car'] == 'А111АА77', f'{code} {plates}')
    code, res = call('GET', '/api/history')
    today, yesterday = res['days']['today'], res['days']['yesterday']
    code, res = call('GET', f'/api/history?from={today}&to={today}')
    ids = [r['id'] for r in res.get('orders', [])]
    check('«Сегодня» — сегодняшние', code == 200 and MINE in ids and NEW_ORDER in ids, f'{code} {ids}')
    code, res = call('GET', f'/api/history?from={yesterday}&to={yesterday}')
    check('«Вчера» — вчерашних нет', code == 200 and res['orders'] == [], f'{code} {res.get("orders")}')
    code, res = call('GET', '/api/history?from=31.31.2026')
    check('непонятная дата — отказ', code == 400, str(res))
    code, res = call('GET', f'/api/history/{NEW_ORDER}')
    check('в наряде хранения — комплект, машина и клиент из комплекта',
          code == 200 and res['storage'] and res['plate'] == 'А111АА77'
          and any(r[0] == 'Телефон' for r in res['rows']), str(res.get('storage')) + str(res.get('rows')))
    code, res = call('GET', f'/api/history/{MINE}')
    check('в наряде с хранением строкой — тоже комплект', code == 200 and res['storage'], str(res.get('storage')))
else:
    check('история нарядов', False, str(res))

server.stop()
finish()
