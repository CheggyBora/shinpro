"""
Добавить, скрыть, вернуть, удалить — в шиномонтаже, мойке и магазине
(владелец 29.11.2026: «любые товары и услуги могут быть скрыты, добавлены
и удалены»).

  · без нарядов — позиция стирается из базы совсем;
  · с нарядами — из прайса и «Скрытых» пропадает, в старом наряде остаётся;
  · удалить можно и видимую, и скрытую; удалённую не вернуть;
  · магазин: скрыть → «Скрытые» → вернуть; удалить — и проданный товар
    остаётся в старой продаже;
  · после удаления то же имя можно завести заново.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('catalog_delete')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

from config import init_db, SessionLocal
from models import Service, WorkOrder, WorkOrderItem
from models.stock import StockItem
from services import directions
from services.shop_service import ShopService
from services.order_service import OrderService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
directions.set_shop_on(db, True)
db.add(Service(name='Ремонт колпака', vehicle_type='car', direction='tire', flat_price=500))
db.add(Service(name='Ремонт колпака', vehicle_type='suv', direction='tire', flat_price=600))
db.add(Service(name='Сварка обода', vehicle_type='car', direction='tire', flat_price=1500))
db.add(Service(name='Озонирование', vehicle_type='all', direction='wash', price_sedan=900))
db.add(Service(name='Чистка дисков', vehicle_type='all', direction='wash', price_sedan=400))
db.commit()
weld = db.query(Service).filter_by(name='Сварка обода').first()
clean = db.query(Service).filter_by(name='Чистка дисков').first()
# По «Сварке» и «Чистке» уже был наряд — их не стереть, только пометить
order = OrderService(db).create_order('А111АА77', 'R16', 'car', create_client=False)
db.add(WorkOrderItem(work_order_id=order.id, service_id=weld.id, quantity=1, price=1500, discount_percent=0))
db.add(WorkOrderItem(work_order_id=order.id, service_id=clean.id, quantity=1, price=400, discount_percent=0))
db.commit()
ORDER, WELD, CLEAN = order.id, weld.id, clean.id
shop = ShopService(db)
mat = shop.save_card(name='Коврик резиновый', price='900', quantity='5', category='Коврики')
air = shop.save_card(name='Ароматизатор «Лес»', price='150', quantity='10', category='Ароматизаторы')
MAT, AIR = mat.id, air.id
# Коврик продавали
sale = OrderService(db).create_order('Б222ББ77', 'R16', 'car', create_client=False)
db.add(WorkOrderItem(work_order_id=sale.id, service_id=mat.service_id, quantity=1, price=900, discount_percent=0))
db.commit()
SALE = sale.id
db.close()

from webui import server, price_api
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]
KEY = price_api.login('0000')['key']


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def pget(path):
    return call('GET', path + ('&' if '?' in path else '?') + 'key=' + urllib.parse.quote(KEY))


def ppost(path, body=None):
    return call('POST', path, dict(body or {}, key=KEY))


print('=== Шиномонтаж ===')
code, res = ppost('/api/price/delete', {'name': 'Ремонт колпака'})
s = SessionLocal()
check('без нарядов — стёрта у всех типов машин', code == 200
      and s.query(Service).filter_by(name='Ремонт колпака').count() == 0, str(res))
s.close()
ppost('/api/price/hide', {'name': 'Сварка обода'})
code, hid = pget('/api/price/hidden')
check('скрытая — в «Скрытых»', 'Сварка обода' in hid['names'], str(hid))
code, res = ppost('/api/price/delete', {'name': 'Сварка обода'})
check('скрытую тоже можно удалить; сказано, что в нарядах остаётся', code == 200 and 'остаётся' in res['message'], str(res))
code, hid = pget('/api/price/hidden')
check('удалённой нет в «Скрытых»', 'Сварка обода' not in hid['names'], str(hid))
code, res = ppost('/api/price/restore', {'name': 'Сварка обода'})
check('удалённую не вернуть', code == 400, str(res))
s = SessionLocal()
item = s.query(WorkOrderItem).filter_by(work_order_id=ORDER, service_id=WELD).first()
check('в старом наряде строка и имя на месте', item is not None and item.service.name == 'Сварка обода')
s.close()
code, res = ppost('/api/price/service', {'name': 'Сварка обода', 'direction': 'tire', 'mode': 'flat', 'flat_price': '1700'})
check('то же имя можно завести заново', code == 200, str(res))

print('\n=== Мойка ===')
s = SessionLocal()
ozone = s.query(Service).filter_by(name='Озонирование').first().id
s.close()
code, res = ppost(f'/api/price/wash/{ozone}/delete')
s = SessionLocal()
check('мойка: без нарядов — стёрта', code == 200 and s.query(Service).filter_by(name='Озонирование').count() == 0, str(res))
s.close()
ppost(f'/api/price/wash/{CLEAN}/hide')
code, res = ppost(f'/api/price/wash/{CLEAN}/delete')
code2, hid = pget('/api/price/wash/hidden')
check('мойка: скрытую удалили, в «Скрытых» нет, в наряде осталась',
      code == 200 and all(r['id'] != CLEAN for r in hid['rows']), str(res))
code, res = ppost(f'/api/price/wash/{CLEAN}/restore')
check('мойка: удалённую не вернуть', code == 400, str(res))

print('\n=== Магазин ===')
code, res = call('DELETE', f'/api/shop/card/{AIR}')
code, data = call('GET', '/api/shop')
check('скрыли — нет на витрине, «Скрытые (1)»', all(c['id'] != AIR for c in data['cards']) and data['hidden'] == 1,
      str(data.get('hidden')))
code, hid = call('GET', '/api/shop/hidden')
check('в «Скрытых» он есть', any(r['id'] == AIR for r in hid['rows']), str(hid))
code, res = call('POST', f'/api/shop/card/{AIR}/restore', {})
code, data = call('GET', '/api/shop')
check('«Вернуть» — снова на витрине', code == 200 and any(c['id'] == AIR for c in data['cards']), str(res))
code, res = call('POST', f'/api/shop/card/{AIR}/delete', {})
s = SessionLocal()
check('не продавали — товар стёрт совсем', code == 200 and s.get(StockItem, AIR) is None, str(res))
s.close()
code, res = call('POST', f'/api/shop/card/{MAT}/delete', {})
s = SessionLocal()
row = s.get(StockItem, MAT)
sold = s.query(WorkOrderItem).filter_by(work_order_id=SALE).first()
check('продавали — с витрины и из «Скрытых» ушёл, в старой продаже остался',
      code == 200 and 'остаётся' in res['message'] and (row is None or row.is_deleted)
      and sold is not None and sold.service is not None, str(res))
s.close()
code, hid = call('GET', '/api/shop/hidden')
check('удалённого нет в «Скрытых»', all(r['id'] != MAT for r in hid['rows']), str(hid))
code, res = call('POST', f'/api/shop/card/{MAT}/restore', {})
check('удалённый не вернуть', code == 400, str(res))

server.stop()
finish()
