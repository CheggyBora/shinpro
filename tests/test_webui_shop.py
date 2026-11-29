"""
Новый вид, раздел «Магазин» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/shop_tab.py):

  · магазин выключен — раздела нет в меню, продать нельзя;
  · карточки: завести, поправить (остаток — пересчётом со следом), фото,
    убрать из магазина; ошибки — понятным текстом;
  · каталог: умный поиск, категории, остаток и «закончился»;
  · продажа: итого по нынешним ценам, смена закрыта — нельзя; наличные,
    карта, раздельно; чек; списание со склада; цена поменялась — снова;
  · процент с продаж включён — без продавца нельзя; администратор
    продажи — когда их на смене двое; «не давать продать» — карточка
    серая, больше, чем есть, — нельзя;
  · в открытый наряд — товары с продавцом; продажи без машины в списке нет;
  · без ключа — нет доступа.
"""
import base64
import io
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_shop')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Employee, WorkOrder, WorkOrderItem
from models.stock import StockItem, StockMove
from services import EmployeeService, OrderService, directions
from services.employee_role_service import EmployeeRoleService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.shop_service import ShopService, SALE_PLATE

init_db()
db = SessionLocal()
settings = SettingsService(db)
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
admin_role = next(r for r in EmployeeRoleService(db).roles() if r.is_admin)
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
staff.register_employee(2, name='Анна', role_id=admin_role.id)
staff.register_employee(3, name='Олег', role_id=admin_role.id)
for e in db.query(Employee).all():
    e.shop_percent = 10
db.commit()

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


def picture(color='red', size=(900, 600), kind='PNG'):
    from PIL import Image
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, kind)
    return f'data:image/{kind.lower()};base64,' + base64.b64encode(out.getvalue()).decode('ascii')


print('=== Магазин выключен ===')
code, data = call('GET', '/api/shop')
check('выключен — так и сказано', code == 200 and data == {'on': False}, str(data))
code, nav = call('GET', '/api/pages')
check('в меню магазина нет', not any(s['title'] == 'Магазин' for s in nav['sections']), str(nav)[:200])
code, res = call('POST', '/api/shop/sell', {'lines': [[1, 1]], 'method': 'cash'})
check('продать нельзя — «включите в Настройках»', code == 400 and 'выключен' in res['error'], str(res))

directions.set_shop_on(db, True)
page = urllib.request.urlopen(base + '/shop').read().decode('utf-8')
check('страница «Магазин» отдаётся', '<title>Магазин' in page)
code, nav = call('GET', '/api/pages')
check('в меню «Магазин» ведёт на новый вид',
      any(s['title'] == 'Магазин' and s['path'] == '/shop' for s in nav['sections']), str(nav)[:300])
code, data = call('GET', '/api/shop')
check('пусто: товаров нет, смена закрыта', data['on'] and data['cards'] == [] and not data['shift_open'], str(data))

print('\n=== Карточки ===')
code, res = call('POST', '/api/shop/card', {'name': '', 'price': '100'})
check('без названия — понятная ошибка', code == 400 and 'название' in res['error'], str(res))
code, res = call('POST', '/api/shop/card', {'name': 'Щётка', 'price': 'сто'})
check('цена словами — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/shop/card', {'name': 'Щётка', 'price': '100', 'photo': 'data:image/png;base64,AAAA'})
check('не картинка — «не похоже на фото»', code == 400 and 'фото' in res['error'], str(res))
check('после ошибок карточек нет', not db.query(StockItem).filter(StockItem.direction == 'shop').count())
code, res = call('POST', '/api/shop/card', {'name': 'Ароматизатор «Ёлочка»', 'category': 'Ароматизаторы',
                                            'sku': 'EL-01', 'price': '150', 'purchase_price': '50',
                                            'quantity': '10', 'min_quantity': '3', 'photo': picture()})
check('карточка заведена', code == 200 and res['ok'], str(res))
SCENT = res['id']
code, res = call('POST', '/api/shop/card', {'name': 'Коврики резиновые', 'category': 'Коврики', 'price': '1900',
                                            'purchase_price': '1200', 'quantity': '2', 'min_quantity': '2',
                                            'bonus': '100'})
MATS = res['id']
code, res = call('POST', '/api/shop/card', {'name': 'Омыватель зимний', 'category': 'Автохимия', 'price': '350',
                                            'quantity': '0'})
WASHER = res['id']
scent = db.get(StockItem, SCENT)
shop = ShopService(db)
from PIL import Image
check('фото лежит рядом с базой, уменьшено', shop.photo_path(scent) is not None
      and max(Image.open(shop.photo_path(scent)).size) <= 480)
check('карточка — товар магазина в прайсе', scent.service_id and db.get(Service, scent.service_id).direction == 'shop')
code, info = call('GET', f'/api/shop/card/{SCENT}')
check('окно карточки: поля, категории, фото', info['card']['sku'] == 'EL-01' and info['card']['quantity'] == '10'
      and info['photo'].startswith('data:image/jpeg') and 'Коврики' in info['categories'], str(info)[:300])
code, ph = call('GET', f'/api/shop/card/{SCENT}/photo')
check('фото для карточки — строкой data:', ph['photo'].startswith('data:image/jpeg'))
code, ph = call('GET', f'/api/shop/card/{MATS}/photo')
check('нет фото — пусто', ph['photo'] is None)

code, data = call('GET', '/api/shop')
by = {c['id']: c for c in data['cards']}
check('категории списком', data['categories'] == ['Автохимия', 'Ароматизаторы', 'Коврики'], str(data['categories']))
check('на карточке: цена, остаток, категория · артикул', by[SCENT]['price_text'] == '150 ₽'
      and by[SCENT]['stock'] == 'на складе: 10 шт' and by[SCENT]['meta'] == 'Ароматизаторы · EL-01'
      and by[SCENT]['photo'], str(by[SCENT]))
check('мало — жёлтым, нет — «закончился» красным', by[MATS]['tone'] == 'warn'
      and by[WASHER]['stock'].endswith('— закончился') and by[WASHER]['tone'] == 'bad'
      and not by[WASHER]['disabled'], str(by[WASHER]))
code, data = call('GET', '/api/shop?q=' + urllib.parse.quote('el-0'))
check('поиск по артикулу', [c['id'] for c in data['cards']] == [SCENT], str(data['cards']))
code, data = call('GET', '/api/shop?q=' + urllib.parse.quote('коврки'))
check('поиск с опечаткой', [c['id'] for c in data['cards']] == [MATS], str([c['name'] for c in data['cards']]))
code, data = call('GET', '/api/shop?q=' + urllib.parse.quote('rjdhbrb'))
check('поиск в английской раскладке', [c['id'] for c in data['cards']] == [MATS], str([c['name'] for c in data['cards']]))
code, data = call('GET', '/api/shop?category=' + urllib.parse.quote('Коврики'))
check('фильтр по категории', [c['id'] for c in data['cards']] == [MATS] and data['category'] == 'Коврики')
code, data = call('GET', '/api/shop?category=' + urllib.parse.quote('Нет такой'))
check('неизвестная категория — все', len(data['cards']) == 3 and data['category'] is None)

code, res = call('PATCH', f'/api/shop/card/{SCENT}', {'name': 'Ароматизатор «Ёлочка»', 'category': 'Ароматизаторы',
                                                     'sku': 'EL-01', 'price': '160', 'purchase_price': '50',
                                                     'quantity': '12', 'min_quantity': '3', 'bonus': '',
                                                     'drop_photo': True})
db.expire_all()
scent = db.get(StockItem, SCENT)
move = db.query(StockMove).filter(StockMove.item_id == SCENT).order_by(StockMove.id.desc()).first()
check('правка: цена, остаток пересчётом со следом', code == 200 and scent.price == 160 and scent.quantity == 12
      and move.reason == 'correct' and move.note == 'Правка в карточке магазина' and move.change == 2,
      f'{res} {scent.quantity} {move.reason if move else None}')
check('«Убрать фото» — фото нет', shop.photo_path(scent) is None)
check('цена в прайсе — та же', db.get(Service, scent.service_id).flat_price == 160)
code, res = call('PATCH', f'/api/shop/card/{SCENT}', {'name': 'Ароматизатор «Ёлочка»', 'price': '160', 'quantity': 'много'})
check('остаток словами — «числом»', code == 400 and 'числом' in res['error'], str(res))

print('\n=== Продажа: строки и итого ===')
code, view = call('POST', '/api/shop/basket', {'lines': [[SCENT, 2], [MATS, 1], [999, 1]]})
check('итого по нынешним ценам, чужие строки — мимо', view['total'] == 2220 and view['total_text'] == '2 220 ₽'
      and [(l['id'], l['qty'], l['sum']) for l in view['lines']] == [(SCENT, 2, '320 ₽'), (MATS, 1, '1 900 ₽')], str(view))
code, res = call('POST', '/api/shop/sell', {'lines': [], 'method': 'cash'})
check('пустая продажа — «щёлкните по карточкам»', code == 400 and 'карточкам' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'expected_total': 160})
check('смена закрыта — «откройте смену»', code == 400 and 'Откройте смену' in res['error'], str(res))

ShiftService(db).open_shift(open_posts=1)
staff.start_shift(1)
code, data = call('GET', '/api/shop')
check('смена открыта; процент с продаж выключен — «Продал» не спрашиваем',
      data['shift_open'] and not data['seller']['show'] and not data['admin']['show'], str(data['seller']))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'cash', 'expected_total': 300})
check('цена поменялась — пробить снова', code == 400 and 'Цена поменялась' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'nfc', 'expected_total': 320})
check('непонятный способ оплаты — ошибка', code == 400 and 'чем платят' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'cash', 'expected_total': 320})
db.expire_all()
sale = db.get(WorkOrder, res.get('id'))
check('наличными: пробита, чек, сообщение', code == 200 and res['printed']
      and res['message'] == f'Продажа №{sale.id} пробита: 320 ₽', str(res))
check('продажа — на «машину» МАГАЗИН, оплачена наличными', sale.car.license_plate == SALE_PLATE
      and sale.status == 'paid' and sale.payment_method == 'cash' and sale.total_amount == 320,
      f'{sale.status} {sale.payment_method} {sale.total_amount}')
check('склад: 12 − 2 = 10', db.get(StockItem, SCENT).quantity == 10)
code, res = call('POST', '/api/shop/sell', {'lines': [[MATS, 1]], 'method': 'card', 'expected_total': 1900})
db.expire_all()
check('картой', code == 200 and db.get(WorkOrder, res['id']).payment_method == 'card', str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'mixed', 'cash': '320',
                                            'expected_total': 320})
check('раздельно: наличными всю сумму — нельзя', code == 400 and 'меньше 320 ₽' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'mixed', 'cash': 'xx',
                                            'expected_total': 320})
check('раздельно: сумма словами — нельзя', code == 400 and 'больше 0' in res['error'], str(res))
before = db.query(WorkOrder).count()
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 2]], 'method': 'mixed', 'cash': '120',
                                            'expected_total': 320})
db.expire_all()
mixed = db.get(WorkOrder, res['id'])
check('раздельно: 120 наличными, остальное картой', code == 200 and mixed.payment_method == 'mixed'
      and mixed.cash_amount == 120, f'{res} {mixed.payment_method} {mixed.cash_amount}')
check('неудачные попытки нарядов не оставили', db.query(WorkOrder).count() == before + 1)

print('\n=== Процент с продаж и администратор ===')
directions.set_shop_pay_on(db, True)
code, data = call('GET', '/api/shop')
check('на смене один — продавец подставлен', data['seller']['show'] and data['seller']['default'] == 1,
      str(data['seller']))
staff.start_shift(2)
code, data = call('GET', '/api/shop')
check('на смене двое — продавца выбирают, на смене — первыми, админ первым',
      data['seller']['default'] is None and [p['id'] for p in data['seller']['people']][:2] == [2, 1],
      str(data['seller']))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'expected_total': 160})
check('без продавца — «выберите, кто продал»', code == 400 and 'кто продал' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'seller_id': 1,
                                            'expected_total': 160})
db.expire_all()
item = db.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == res.get('id')).first()
check('с продавцом — пробита, строка на продавце', code == 200 and item.employee_id == 1, str(res))
directions.set_admin_shop_on(db, True)
staff.start_shift(3)
code, data = call('GET', '/api/shop')
check('процент админу, админов двое — спрашиваем администратора',
      data['admin']['show'] and {p['id'] for p in data['admin']['people']} == {2, 3}, str(data['admin']))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'seller_id': 1,
                                            'expected_total': 160})
check('без администратора — «выберите администратора»', code == 400 and 'администратора' in res['error'], str(res))
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'seller_id': 1,
                                            'admin_id': 3, 'expected_total': 160})
check('с администратором — пробита', code == 200, str(res))
directions.set_admin_shop_on(db, False)

print('\n=== Не давать продать, когда нет ===')
settings.set('stock_negative', 'block')
code, data = call('GET', '/api/shop')
by = {c['id']: c for c in data['cards']}
check('нет на складе — карточка серая', by[WASHER]['disabled'] and not by[SCENT]['disabled'])
code, res = call('POST', '/api/shop/sell', {'lines': [[MATS, 5]], 'method': 'cash', 'seller_id': 1,
                                            'expected_total': 9500})
check('больше, чем есть, — нельзя, понятно почему', code == 400 and 'на складе 1' in res['error'], str(res))
db.expire_all()
check('и неоплаченной продажи не осталось', not [o for o in OrderService(db).unpaid_orders() if ShopService.is_sale(o)])
settings.set('stock_negative', 'warn')

print('\n=== В открытый наряд ===')
orders = OrderService(db)
car_order = orders.create_order('А100АА77', 'R16', 'car', create_client=False)
orders.add_service_to_order(car_order.id, 1)
code, data = call('GET', '/api/shop/orders')
check('открытые наряды: машина есть, продаж без машины нет',
      [o['title'] for o in data['orders']] == [f'№{car_order.id} · А100АА77'] and data['orders'][0]['direction'] == 'tire',
      str(data))
code, res = call('POST', '/api/shop/to-order', {'order_id': car_order.id, 'lines': [[SCENT, 2]]})
check('в наряд без продавца — нельзя', code == 400 and 'кто продал' in res['error'], str(res))
code, res = call('POST', '/api/shop/to-order', {'order_id': car_order.id, 'lines': [[SCENT, 2], [MATS, 1]],
                                                'seller_id': 2})
db.expire_all()
rows = [(i.service_id, i.quantity, i.employee_id) for i in db.query(WorkOrderItem).filter(
    WorkOrderItem.work_order_id == car_order.id, WorkOrderItem.direction == 'shop')]
check('товары — в наряде, продавец на строках', code == 200 and res['order_id'] == car_order.id
      and sorted(rows) == sorted([(db.get(StockItem, SCENT).service_id, 2, 2), (db.get(StockItem, MATS).service_id, 1, 2)]),
      f'{res} {rows}')
code, res = call('POST', '/api/shop/to-order', {'order_id': mixed.id, 'lines': [[SCENT, 1]], 'seller_id': 2})
check('в продажу без машины — нельзя', code == 400 and 'нет' in res['error'], str(res))

print('\n=== Убрать из магазина ===')
code, res = call('DELETE', f'/api/shop/card/{WASHER}')
code2, data = call('GET', '/api/shop')
db.expire_all()
check('убран: в каталоге нет, в базе — неактивен', code == 200 and WASHER not in [c['id'] for c in data['cards']]
      and db.get(StockItem, WASHER).is_active is False, str(res))
code, view = call('POST', '/api/shop/basket', {'lines': [[WASHER, 1]]})
check('убранный — из продажи уходит', view['lines'] == [] and view['total'] == 0, str(view))
code, res = call('GET', f'/api/shop/card/{WASHER}')
check('карточки убранного нет', code == 400 and 'нет' in res['error'], str(res))

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/shop', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
count = db.query(WorkOrder).count()
code, res = call('POST', '/api/shop/sell', {'lines': [[SCENT, 1]], 'method': 'cash', 'seller_id': 1}, key='')
db.expire_all()
check('продажу без ключа не пробить', code == 403 and db.query(WorkOrder).count() == count, str(res))

server.stop()
db.close()
finish()
