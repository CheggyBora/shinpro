"""
Классы машин — свои у точки (решение владельца 03.12.2026): раздельные у
шиномонтажа и мойки или общие. Добавить, переименовать, убрать; цены не
теряются ни при переключении режима, ни при уборке класса.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('vehicle_classes')

import json

from config import init_db, SessionLocal
from models import Service, WorkOrder
from models.stock import ServiceMaterial
from services import directions, vehicle_classes as vc
from services.order_service import OrderService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.sync_service import SyncService
from services.price_list_service import PriceListService
from webui import api, orders_api, price_api, settings_api, storage_api

init_db()
db = SessionLocal()
SettingsService(db).ensure_defaults()
directions.set_enabled(db, True, True)
ShiftService(db).open_shift(open_posts=1)
for kind, price in (('car', 1000), ('suv', 1500), ('truck', 3000)):
    db.add(Service(name='Балансировка', vehicle_type=kind, price_r16=price, duration_minutes=20))
db.add(Service(name='Внутреннее колесо', vehicle_type='truck', price_r16=700))
db.add(Service(name='Вентиль', vehicle_type='all', flat_price=100, is_goods=True))
db.add(Service(name='Комплекс', vehicle_type='all', direction='wash', price_sedan=800, price_crossover=1000,
               price_jeep=1200, price_minivan=1400, minutes_sedan=30, minutes_jeep=50))
db.commit()
jeep_row = db.query(Service).filter_by(name='Балансировка', vehicle_type='suv').one()
db.add(ServiceMaterial(service_id=jeep_row.id, item_id=1, quantity=4))
db.commit()
orders = OrderService(db)
KEY = settings_api.login('0000')['key']


def price(order, name, direction='tire'):
    found = [s for s in api.services(order.id, direction)['services'] if s['name'] == name]
    return found[0]['price'] if found else None


def refused(what, text, fn):
    try:
        fn()
        check(what, False)
    except Exception as e:
        check(what, text in str(e), str(e))


print('=== Из коробки — как было ===')
check('шиномонтаж', vc.options(db) == [['car', 'Легковой'], ['suv', 'Джип/Кроссовер'], ['truck', 'Категория С']])
check('мойка', vc.keys(db, 'wash') == ['sedan', 'crossover', 'jeep', 'minivan'] and not vc.is_common(db))
old = orders.create_order('А100АА77', 'R16', 'suv', create_client=False, directions=['tire', 'wash'], wash_class='jeep')
check('цены джипа', price(old, 'Балансировка') == 1500 and price(old, 'Комплекс', 'wash') == 1200)

print('\n=== Свой класс: раздельные списки ===')
settings_api.classes_do(KEY, {'do': 'add', 'list': 'tire', 'title': 'Бизнес', 'like': 'suv'})
settings_api.classes_do(KEY, {'do': 'add', 'list': 'wash', 'title': 'Мотоцикл', 'like': 'sedan'})
db.expire_all()
biz, moto = vc.keys(db)[-1], vc.keys(db, 'wash')[-1]
check('списки разные', vc.title(db, biz) == 'Бизнес' and vc.title(db, moto, 'wash') == 'Мотоцикл' and moto not in vc.keys(db))
refused('одно название дважды — отказ', 'уже есть', lambda: vc.add(db, 'tire', 'бизнес'))
refused('без названия — отказ', 'Впишите', lambda: vc.add(db, 'tire', '  '))
row = db.query(Service).filter_by(name='Балансировка', vehicle_type=biz).one()
check('цены и расход — как у джипа', row.price_r16 == 1500
      and db.query(ServiceMaterial).filter_by(service_id=row.id).one().quantity == 4)
o = orders.create_order('Б200ББ77', 'R16', biz, create_client=False, directions=['tire', 'wash'], wash_class=moto)
check('наряд со своими классами', o.vehicle_type == biz and o.wash_class == moto and price(o, 'Балансировка') == 1500
      and price(o, 'Комплекс', 'wash') == 800)
wash_id = db.query(Service).filter_by(name='Комплекс').one().id
pkey = price_api.login('0000')['key']
page = price_api.wash(pkey)
cells = next(r for r in page['rows'] if r['id'] == wash_id)['classes']
check('в прайсе мойки — новый столбец', page['classes'][-1]['title'] == 'Мотоцикл')
price_api.wash_save(pkey, wash_id, {c['key']: '500' if c['key'] == moto else cells[c['key']]['price']
                                    for c in page['classes']}, {moto: '15'}, None)
db.expire_all()
check('своя цена и минуты сохранились', price(o, 'Комплекс', 'wash') == 500
      and db.get(Service, wash_id).wash_minutes(moto) == 15 and db.get(Service, wash_id).price_jeep == 1200)
check('в прайсе шиномонтажа — вкладка', price_api.state(pkey)['classes'][-1]['title'] == 'Бизнес'
      and price_api.tire(pkey, biz)['rows'][0]['prices']['16'] == 1500)

print('\n=== Переименовать, порядок, грузовой, убрать ===')
vc.rename(db, 'tire', 'car', 'Легковушка')
vc.move(db, 'tire', biz, -1)
check('название и порядок', vc.options(db)[0][1] == 'Легковушка' and vc.keys(db) == ['car', 'suv', biz, 'truck'])
vc.set_truck(db, 'tire', biz, True)
check('грузовой — диаметры R15–R19', price_api.tire(pkey, biz)['radii'] == [15, 16, 17, 18, 19] and vc.is_truck(db, biz))
vc.set_truck(db, 'tire', biz, False)
refused('убрать без замены — отказ', 'перевести', lambda: vc.remove(db, 'tire', biz, biz))
vc.remove(db, 'tire', biz, 'suv')
again = orders.create_order('Б200ББ77', 'R16', None, create_client=False)
check('машина убранного класса — в выбранный', again.vehicle_type == 'suv' and price(again, 'Балансировка') == 1500)
check('старый наряд помнит название и цены', vc.title(db, o.vehicle_type) == 'Бизнес' and price(o, 'Балансировка') == 1500)
db.query(Service).filter_by(name='Балансировка', vehicle_type=biz).one().price_r16 = 1777
db.commit()
check('добавили то же название — вернулся со своими ценами', vc.add(db, 'tire', 'бизнес')['key'] == biz
      and db.query(Service).filter_by(name='Балансировка', vehicle_type=biz).one().price_r16 == 1777)

print('\n=== Общие классы ===')
settings_api.classes_do(KEY, {'do': 'mode', 'common': True})
db.expire_all()
check('список: классы мойки и грузовой', [t for _k, t in vc.options(db)] ==
      ['Седан', 'Кроссовер', 'Джип', 'Минивэн', 'Мотоцикл', 'Категория С'] and vc.keys(db) == vc.keys(db, 'wash'))
table = {k: price_api.tire(pkey, k)['rows'] for k in vc.keys(db)}
cost = {k: next(r['prices']['16'] for r in rows if r['name'] == 'Балансировка') for k, rows in table.items()}
check('цены шиномонтажа не пропали', cost == {'sedan': 1000, 'crossover': 1500, 'jeep': 1500, 'minivan': 1500,
                                              moto: 1000, 'truck': 3000}, str(cost))
check('услуга только для грузовых — только у грузовых', [k for k, rows in table.items()
                                                         if any(r['name'] == 'Внутреннее колесо' for r in rows)] == ['truck'])
form = orders_api.create_form('А100АА77')
check('в наряде класс спрашивают один раз, машина узнана', form['common_class'] and form['wash_classes'] == []
      and form['vehicle_type'] == 'jeep', f"{form['vehicle_type']}")
made = orders_api.create({'plate': 'В300ВВ77', 'directions': ['tire', 'wash'], 'diameter': 'R16', 'vehicle_type': 'minivan'})
db.expire_all()
o2 = db.get(WorkOrder, made['id'])
check('один класс — обе цены', o2.vehicle_type == o2.wash_class == 'minivan' and price(o2, 'Балансировка') == 1500
      and price(o2, 'Комплекс', 'wash') == 1400)
tire_only = orders.create_order('Г400ГГ77', 'R16', 'jeep', create_client=False)
card = api.add_direction(tire_only.id, 'wash', api._order_json(db, tire_only)['known_class'])
check('«+ Мойка» класс не спрашивает', 'wash' in card['directions'] and price(tire_only, 'Комплекс', 'wash') == 1200)
db.expire_all()
check('открытый до переключения наряд — с прежними ценами', price(db.get(WorkOrder, old.id), 'Балансировка') == 1500)
check('хранение знает класс', storage_api.from_order(old.id)['vehicle'] == 'jeep')
props = next(r for r in price_api.props(pkey)['rows'] if r['name'] == 'Балансировка')
check('в «Свойствах» — только действующие классы', len(props['each']) == 6, props['machines'])
price_api.props_set(pkey, 'tire', 'Балансировка', 'minutes', value='25')
PriceListService(db).add_service('Жгут', prices={'sedan': {16: 300}, 'jeep': {16: 400}})
names = [s['name'] for s in SyncService(db)._collect_services() if s['direction'] == 'tire']
check('на сервер — без строк прежнего режима', names.count('Балансировка') == 6, str(names.count('Балансировка')))
pushed = SyncService(db)._collect_settings()
wash_list = json.loads(pushed['wash_classes'])
check('серверу — названия; грузовой без цены мойки клиенту не предлагаем',
      [c['title'] for c in wash_list] == ['Седан', 'Кроссовер', 'Джип', 'Минивэн', 'Мотоцикл'], str(wash_list))

print('\n=== Обратно на раздельные ===')
refused('правка списка чужого режима — отказ', 'заново', lambda: vc.rename(db, 'tire', 'car', 'X'))
settings_api.classes_do(KEY, {'do': 'mode', 'common': False})
db.expire_all()
check('прежние списки на месте', vc.options(db)[0] == ['car', 'Легковушка'] and vc.keys(db, 'wash')[-1] == moto)
back = {r['name']: r['prices']['16'] for r in price_api.tire(pkey, 'suv')['rows'] if 'prices' in r}
check('прежние цены на месте, новая услуга не потерялась', back['Балансировка'] == 1500 and back['Жгут'] == 400, str(back))
check('время поменяли всем сразу', db.query(Service).filter_by(name='Балансировка', vehicle_type='suv').one().duration_minutes == 25)
o3 = orders.create_order('В300ВВ77', 'R16', None, create_client=False)
check('машина из общих классов — в ближайший', o3.vehicle_type == 'suv', o3.vehicle_type)
before = db.query(Service).count()
vc.set_mode(db, True)
vc.set_mode(db, False)
check('туда-обратно — лишних строк не плодится', db.query(Service).count() - before <= 8, str(db.query(Service).count() - before))
before = db.query(Service).count()
vc.set_mode(db, True)
vc.set_mode(db, False)
check('ещё раз — ни одной новой', db.query(Service).count() == before)
db.close()
finish()
