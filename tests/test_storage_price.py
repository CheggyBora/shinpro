"""
Сумма хранения (владелец 19.12.2026): сколько взяли с клиента, столько и в
акте. Правили цену или скидку в наряде — акт печатает её; сумму можно
выбрать при приёме и открыть в «Хранении», пока наряд не пробит.
"""
import json
import os
import tempfile
import urllib.error
import urllib.request

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('storage_price')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'
WORK = tempfile.mkdtemp(prefix='storage_price_')
os.chdir(WORK)

from config import init_db, SessionLocal
from models import Service, TireStorage, WorkOrder, WorkOrderItem
from services import OrderService, SalaryService, directions
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, False)
db.add(Service(name='Хранение шин', vehicle_type='all', price_r16=5000, editable_price=True))
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
ShiftService(db).open_shift(open_posts=2)
from services import EmployeeService
EmployeeService(db).register_employee(1, name='Иван')
EmployeeService(db).start_shift(1)
ORDER = OrderService(db).create_order('А111АА77', 'R16', 'car', create_client=False).id
OrderService(db).add_service_to_order(ORDER, 2)
db.close()

from webui import server, storage_api
url = server.start()
base, token = url.split('/orders')[0].split('/welcome')[0], url.split('token=')[1]

# Что напечатано: ловим строки акта, а не только вызов печати
from services import storage_acts
drawn = []
_right = storage_acts.canvas.Canvas.drawRightString
storage_acts.canvas.Canvas.drawRightString = lambda self, x, y, text, *a, **k: (drawn.append(str(text)), _right(self, x, y, text, *a, **k))[1]


def printed(path, body=None):
    drawn.clear()
    code, res = call('POST', path, body or {})
    sums = {t for t in drawn if t.endswith('₽')}
    return code, sums, res


def call(method, path, body=None):
    req = urllib.request.Request(base + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={'X-Token': token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def line(order_id):
    s = SessionLocal()
    try:
        return s.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order_id,
                                             WorkOrderItem.storage_id.isnot(None)).first()
    finally:
        s.close()


FORM = {'plate': 'А111АА77', 'storage_type': 'Шины', 'diameter': 'R16'}

print('=== Цену поправили в наряде — в акте она же ===')
code, res = call('POST', '/api/storage/accept', dict(FORM, order_id=ORDER))
SET = res.get('id')
check('принят в наряд по прайсу', code == 200 and line(ORDER).price == 5000, str(res))
code, sums, res = printed(f'/api/storage/{SET}/documents')
check('акт: 5 000 ₽', code == 200 and sums == {'5000 ₽'}, f'{sums} {res}')
code, res = call('PATCH', f'/api/order/{ORDER}/items/{line(ORDER).id}', {'price': 3500})
check('цена в наряде — 3 500', code == 200 and line(ORDER).price == 3500, str(res)[:200])
code, sums, res = printed(f'/api/storage/{SET}/documents')
check('акт приёма: 3 500 ₽, а не цена прайса', sums == {'3500 ₽'}, str(sums))
code, sums, res = printed(f'/api/storage/{SET}/reprint', {'what': 'accept'})
check('«Распечатать ещё раз» — тоже 3 500', sums == {'3500 ₽'}, str(sums))
code, res = call('PATCH', f'/api/order/{ORDER}/items/{line(ORDER).id}', {'discount': 10})
code, sums, res = printed(f'/api/storage/{SET}/documents')
check('скидка 10% в наряде — в акте 3 150', sums == {'3150 ₽'}, str(sums))

print('\n=== Сумму открыли в «Хранении» ===')
code, d = call('GET', f'/api/storage/{SET}')
check('в окне комплекта — 3 150, менять можно', d['price'] == 3150 and d['price_edit'] is True, str(d))
code, res = call('POST', f'/api/storage/{SET}/price', {'price': '4 000'})
now = line(ORDER)
check('поменяли — и в наряде 4 000 без скидки', code == 200 and now.price == 4000 and now.discount_percent == 0, f'{res} {now.price}')
code, sums, res = printed(f'/api/storage/{SET}/documents')
check('акт: 4 000', sums == {'4000 ₽'}, str(sums))
code, rows = call('GET', '/api/storage')
check('в списке — 4 000', [r['price'] for r in rows['sets']] == ['4 000 ₽'], str(rows['sets'])[:200])
code, res = call('PATCH', f'/api/order/{ORDER}/discount', {'percent': 20})
for bad in ('', 'сто', '-5'):
    code, res = call('POST', f'/api/storage/{SET}/price', {'price': bad})
    check(f'«{bad}» — отказ', code == 400, str(res))

print('\n=== Пробили — сумма как в чеке ===')
db = SessionLocal()
orders = OrderService(db)
orders.set_order_masters(ORDER, [1])
SalaryService(db).process_payment(ORDER, 'cash', orders.calculate_total(ORDER))
paid = orders.item_total(line(ORDER))
db.close()
code, d = call('GET', f'/api/storage/{SET}')
check('после оплаты менять нельзя', d['price_edit'] is False, str(d))
code, res = call('POST', f'/api/storage/{SET}/price', {'price': 1})
check('и сервер не даёт', code == 400 and 'пробит' in res['error'], str(res))
code, res = call('POST', f'/api/storage/{SET}/release', {})
code, sums, res = printed(f'/api/storage/{SET}/release-act')
check('акт выдачи — что заплатили', sums == {f'{int(paid)} ₽'} == {'4000 ₽'}, f'{sums} {paid}')

print('\n=== Своя сумма при приёме без наряда ===')
body = dict(FORM, plate='В222ВВ77', price='4 200')
code, res = call('POST', '/api/storage/check', body)
check('к оплате — 4 200', code == 200 and res['price'] == 4200, str(res))
code, res = call('POST', '/api/storage/accept', dict(body, method='cash'))
db = SessionLocal()
wo = db.get(WorkOrder, res['order_id'])
item = wo.items[0]
check('наряд оплачен на 4 200, прайс запомнен', wo.total_amount == 4200 and item.price == 4200 and item.list_price == 5000,
      f'{wo.total_amount} {item.price} {item.list_price}')
db.close()
code, sums, _ = printed(f"/api/storage/{res['id']}/documents")
check('акт — 4 200', '4200 ₽' in sums and '5000 ₽' not in sums, str(sums))
code, res = call('POST', '/api/storage/accept', dict(FORM, plate='Е333ЕЕ77', method='cash', price=None))
code, sums, _ = printed(f"/api/storage/{res['id']}/documents")
check('сумму не трогали — цена прайса', '5000 ₽' in sums, str(sums))
code, res = call('POST', '/api/storage/accept', dict(FORM, plate='К444КК77', method='cash', price='abc'))
check('сумма не числом — комплект не заведён', code == 400 and 'Сумма' in res['error'], str(res))

print('\n=== Комплект без наряда (из старой программы) ===')
db = SessionLocal()
from services.tire_storage_service import TireStorageService
alone = TireStorageService(db).accept_storage('М555ММ77', '', 'Шины', 'R16', '', '', '').id
db.close()
code, res = call('POST', f'/api/storage/{alone}/price', {'price': 1500})
code, sums, _ = printed(f'/api/storage/{alone}/documents')
check('сумму поменяли, в акте она', sums == {'1500 ₽'}, str(sums))
server.stop()
finish()
