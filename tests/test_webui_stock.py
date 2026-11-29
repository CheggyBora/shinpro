"""
Новый вид, раздел «Склад» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/stock_tab.py):

  · раздел в меню — когда склад ведут или работает магазин;
  · остатки: «мало» и «в минусе», сначала минус; «Склад (N)» — числом на
    странице; фильтры направления, вида и «только мало и минус»;
  · поиск умный (services/search_service): опечатка, раскладка;
  · «+ Позиция»: проверки — понятным текстом; товар попадает в прайс;
  · карточка: правка, пересчёт, «Убрать», последние движения;
  · приход: сколько, закупка, от кого; ошибки — текстом;
  · расход по услугам: общий у одноимённых услуг, итог в рублях;
  · списание по наряду в минус — сообщение в очередь Telegram (не
    отправляется), позиция красная;
  · выгрузка — во временную папку; без ключа — нет доступа.
"""
import json
import os
import tempfile
import urllib.parse
import urllib.request
import urllib.error

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_stock')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

from config import init_db, SessionLocal
from models import Service, Employee
from models.calendar import TelegramOutbox
from models.stock import StockItem, StockMove, ServiceMaterial
from services import EmployeeService, OrderService, SalaryService, directions
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.stock_service import StockService

init_db()
db = SessionLocal()
db.add_all([Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000),
            Service(name='Шиномонтаж', vehicle_type='suv', price_r16=2500),
            Service(name='Балансировка', vehicle_type='car', price_r16=800),
            Service(name='Мойка кузова', vehicle_type='car', price_r16=900, direction='wash')])
db.commit()
TIRE_CAR = db.query(Service).filter(Service.name == 'Шиномонтаж', Service.vehicle_type == 'car').first().id
TIRE_SUV = db.query(Service).filter(Service.name == 'Шиномонтаж', Service.vehicle_type == 'suv').first().id
BAL = db.query(Service).filter(Service.name == 'Балансировка').first().id

# Выгрузки — во временную папку, не в exports рядом с программой
EXPORTS = os.path.join(tempfile.gettempdir(), 'tire_shop_test_webui_stock_exports')
os.makedirs(EXPORTS, exist_ok=True)
SettingsService(db).set('export_folder', EXPORTS)
stock = StockService(db)

from webui import server, stock_api
changes = []
stock_api.on_changed = changes.append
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


def listing(**params):
    code, data = call('GET', '/api/stock?' + urllib.parse.urlencode(params))
    return data


def names(data):
    return [i['name'] for i in data['items']]


print('=== Склад выключен ===')
code, nav = call('GET', '/api/pages')
check('склад выключен, магазина нет — «Склада» в меню нет',
      not any(s['title'] == 'Склад' for s in nav['sections']), str(nav)[:300])
stock.set_enabled(True)
code, nav = call('GET', '/api/pages')
check('склад включён — «Склад» ведёт на новый вид',
      any(s['title'] == 'Склад' and s['path'] == '/stock' for s in nav['sections']), str(nav)[:300])
page = urllib.request.urlopen(base + '/stock').read().decode('utf-8')
check('страница «Склад» отдаётся', '<title>Склад' in page and 'stock.js' in page)
data = listing()
check('пустой склад: позиций нет, счётчик 0, фильтра направления нет',
      code == 200 and data['items'] == [] and data['problems'] == 0 and data['directions'] == []
      and data['enabled'] and data['note'] is None, str(data))
code, res = call('GET', '/api/stock/receive')
check('приход без позиций — «Сначала заведите позиции»', code == 200 and not res['items']
      and 'Сначала заведите' in res['message'], str(res))

print('\n=== + Позиция ===')
code, form = call('GET', '/api/stock/form')
check('где: шиномонтаж и мойка (магазин выключен); вид: товар или материал',
      [p[0] for p in form['places']] == ['tire', 'wash'] and [k[0] for k in form['kinds']] == ['goods', 'material']
      and form['unit'] == 'шт' and 'л' in form['units'], str(form))
new = {'direction': 'tire', 'kind': 'material', 'name': 'Грибок', 'price': '50', 'purchase_price': '',
       'min_quantity': '2', 'quantity': '1', 'unit': 'шт'}
for bad, text in (({'name': ''}, 'Напишите название'), ({'direction': ''}, 'шиномонтаж это, мойка'),
                  ({'kind': ''}, 'товар или материал'), ({'price': 'дорого'}, 'Цена — числом'),
                  ({'price': '-5'}, 'меньше нуля'), ({'purchase_price': 'x'}, 'Закупка — числом'),
                  ({'min_quantity': 'много'}, 'числами'), ({'unit': 'ведро'}, 'единица')):
    code, res = call('POST', '/api/stock/item', dict(new, **bad))
    check(f'ошибка текстом: {text}', code == 400 and text in res['error'], str(res))
check('после ошибок позиций нет', db.query(StockItem).count() == 0)
code, res = call('POST', '/api/stock/item', new)
MUSH = res.get('id')
check('грибок заведён', code == 200 and 'Грибок' in res['message'] and changes[-1:] == ['stock'], str(res))
code, res = call('POST', '/api/stock/item', {'direction': 'tire', 'kind': 'goods', 'name': 'Вентиль', 'price': '150',
                                             'purchase_price': '40', 'min_quantity': '0', 'quantity': '1', 'unit': 'шт'})
VALVE = res.get('id')
valve_service = db.query(Service).filter(Service.is_goods.is_(True), Service.name == 'Вентиль').first()
check('товар попал в прайс с той же ценой', valve_service is not None and valve_service.flat_price == 150, str(res))
call('POST', '/api/stock/item', {'direction': 'tire', 'kind': 'material', 'name': 'Герметик бортовой', 'price': '900',
                                 'min_quantity': '0,5', 'quantity': '2,5', 'unit': 'л'})
call('POST', '/api/stock/item', {'direction': 'wash', 'kind': 'material', 'name': 'Шампунь Koch', 'price': '400',
                                 'min_quantity': '1', 'quantity': '-0,4', 'unit': 'л'})
data = listing()
check('сначала минус, потом мало, потом по названию',
      names(data) == ['Шампунь Koch', 'Грибок', 'Вентиль', 'Герметик бортовой'], str(names(data)))
rows = {i['name']: i for i in data['items']}
check('строки как в старом: остаток с единицей, цена «/л», закупка «—»',
      rows['Шампунь Koch']['qty'] == '−0,4 л' and rows['Шампунь Koch']['state'] == 'neg'
      and rows['Грибок']['state'] == 'low' and rows['Грибок']['state_title'] == 'мало'
      and rows['Герметик бортовой']['price'] == '900 ₽/л' and rows['Грибок']['purchase'] == '—'
      and rows['Вентиль']['purchase'] == '40 ₽' and rows['Вентиль']['kind'] == 'товар'
      and rows['Шампунь Koch']['where'] == 'Мойка' and rows['Герметик бортовой']['min'] == '0,5', str(rows))
check('«Склад (N)»: мало и в минусе — 2', data['problems'] == 2, str(data['problems']))

print('\n=== Фильтры и поиск ===')
check('только мало и минус', names(listing(problems='1')) == ['Шампунь Koch', 'Грибок'])
check('только товары', names(listing(kind='goods')) == ['Вентиль'])
check('направление без мойки и магазина не фильтрует', len(listing(direction='wash')['items']) == 4)
directions.set_enabled(db, True, True)
data = listing(direction='wash')
check('мойка включена — фильтр направления, мойка', [d[0] for d in data['directions']] == ['', 'tire', 'wash']
      and names(data) == ['Шампунь Koch'] and data['direction'] == 'wash', str(data['directions']))
check('кривой вид — все', len(listing(kind='xx')['items']) == 4)
check('поиск по части названия', names(listing(q='герм')) == ['Герметик бортовой'])
check('поиск с опечаткой', names(listing(q='гирметик')) == ['Герметик бортовой'])
check('поиск в другой раскладке', names(listing(q='uhb,jr')) == ['Грибок'])
check('поиск латиницей/кириллицей', names(listing(q='кох')) == ['Шампунь Koch'])
check('поиск ничего не нашёл', listing(q='колесо')['items'] == [])

print('\n=== Приход ===')
code, res = call('GET', f'/api/stock/receive?item={MUSH}')
check('приход: выбрана позиция, «сейчас 1 шт»', res['item_id'] == MUSH
      and any(i['title'] == 'Грибок · сейчас 1 шт' for i in res['items']), str(res))
code, res = call('GET', '/api/stock/receive?q=' + urllib.parse.quote('вентиль'))
check('приход: поиск позиции', [i['id'] for i in res['items']] == [VALVE] and res['item_id'] == VALVE, str(res))
for amount, text in (('', 'числом'), ('пять', 'числом'), ('0', 'больше нуля'), ('-2', 'больше нуля')):
    code, res = call('POST', '/api/stock/receive', {'item_id': MUSH, 'amount': amount})
    check(f'приход «{amount}» — {text}', code == 400 and text in res['error'], str(res))
code, res = call('POST', '/api/stock/receive', {'item_id': MUSH, 'amount': '5', 'purchase': 'дёшево'})
check('кривая закупка — ошибка, остаток прежний', code == 400 and 'Закупка' in res['error']
      and db.get(StockItem, MUSH).quantity == 1, str(res))
code, res = call('POST', '/api/stock/receive', {'item_id': None, 'amount': '5'})
check('без позиции — «Выберите позицию»', code == 400 and 'Выберите' in res['error'], str(res))
code, res = call('POST', '/api/stock/receive', {'item_id': MUSH, 'amount': '5', 'purchase': '30', 'note': 'Шинсервис'})
db.expire_all()
mush = db.get(StockItem, MUSH)
check('оприходовано: +5, закупка 30, уже не «мало»', code == 200 and mush.quantity == 6 and mush.purchase_price == 30
      and mush.state == 'ok' and '+5 шт' in res['message'] and 'теперь 6 шт' in res['message'], str(res))

print('\n=== Карточка позиции ===')
code, card = call('GET', f'/api/stock/item/{MUSH}')
check('карточка: поля как в старом окне', code == 200 and card['name'] == 'Грибок' and card['price'] == '50'
      and card['purchase_price'] == '30' and card['min_quantity'] == '2' and card['quantity'] == '6 шт'
      and card['where'] == 'Шиномонтаж' and card['kind'] == 'материал', str(card))
check('история: приход +5 от кого', card['history'][0]['what'] == 'приход' and card['history'][0]['change'] == '+5 шт'
      and card['history'][0]['note'] == 'Шинсервис', str(card['history']))
code, res = call('PATCH', f'/api/stock/item/{MUSH}', {'name': 'Грибок', 'price': 'x', 'purchase_price': '30',
                                                    'min_quantity': '2', 'unit': 'шт'})
check('правка: кривая цена — ошибка', code == 400 and 'Цена' in res['error'], str(res))
code, res = call('PATCH', f'/api/stock/item/{MUSH}', {'name': 'Грибок ремонтный', 'price': '55', 'purchase_price': '',
                                                    'min_quantity': '10', 'unit': 'шт'})
db.expire_all()
mush = db.get(StockItem, MUSH)
check('правка сохранена: имя, цена, закупка пусто, минимум 10 — снова мало',
      code == 200 and mush.name == 'Грибок ремонтный' and mush.price == 55 and mush.purchase_price is None
      and mush.state == 'low', str(res))
code, res = call('PATCH', f'/api/stock/item/{VALVE}', {'name': 'Вентиль хром', 'price': '170', 'purchase_price': '40',
                                                     'min_quantity': '0', 'unit': 'шт'})
db.expire_all()
check('правка товара — и в прайсе', db.get(Service, valve_service.id).name == 'Вентиль хром'
      and db.get(Service, valve_service.id).flat_price == 170)
code, res = call('GET', '/api/stock/item/99999')
check('чужая позиция — «не найдена»', code == 400 and 'не найдена' in res['error'], str(res))

print('\n=== Пересчёт ===')
for value in ('', 'много'):
    code, res = call('POST', f'/api/stock/item/{MUSH}/correct', {'quantity': value})
    check(f'пересчёт «{value}» — «Нужно число»', code == 400 and res['error'] == 'Нужно число', str(res))
code, res = call('POST', f'/api/stock/item/{MUSH}/correct', {'quantity': '4,5'})
db.expire_all()
code2, card = call('GET', f'/api/stock/item/{MUSH}')
check('пересчитали: 4,5, в истории «пересчёт» −1,5', code == 200 and db.get(StockItem, MUSH).quantity == 4.5
      and card['history'][0]['what'] == 'пересчёт' and card['history'][0]['change'] == '−1,5 шт'
      and card['history'][0]['tone'] == 'bad', str(card['history'][:1]))

print('\n=== Расход по услугам ===')
code, res = call('GET', '/api/stock/recipes')
check('услуги шиномонтажа: по одной на название, без товаров',
      [s['name'] for s in res['services']] == ['Балансировка', 'Шиномонтаж'] and res['wash'], str(res))
code, res = call('GET', '/api/stock/recipes?direction=wash')
check('мойка — свои услуги', [s['name'] for s in res['services']] == ['Мойка кузова'], str(res))
code, res = call('GET', '/api/stock/recipes?q=' + urllib.parse.quote('шиномонтаж'))
check('поиск услуги', [s['name'] for s in res['services']] == ['Шиномонтаж'], str(res))
TIRE = res['services'][0]['id']
code, mats = call('GET', f'/api/stock/recipes/{TIRE}/materials')
check('материалы шиномонтажа (без товаров и мойки)',
      sorted(m['title'] for m in mats['materials']) == ['Герметик бортовой (л)', 'Грибок ремонтный (шт)'], str(mats))
for value in ('', '0', 'чуть'):
    code, res = call('POST', f'/api/stock/recipes/{TIRE}', {'item_id': MUSH, 'quantity': value})
    check(f'расход «{value}» — «Нужно число больше нуля»', code == 400 and 'больше нуля' in res['error'], str(res))
code, res = call('POST', f'/api/stock/recipes/{TIRE}', {'item_id': VALVE, 'quantity': '1'})
check('товар как материал — нельзя', code == 400 and 'не подходит' in res['error'], str(res))
code, res = call('POST', f'/api/stock/recipes/{TIRE}', {'item_id': MUSH, 'quantity': '2'})
check('грибок 2 шт на шиномонтаж', code == 200, str(res))
check('расход общий у одноимённых услуг (легковой и джип)',
      {r.service_id for r in db.query(ServiceMaterial).all()} == {TIRE_CAR, TIRE_SUV})
code, recipe = call('GET', f'/api/stock/recipes/{TIRE}')
check('рецепт: 2 шт, 110 ₽, итог', recipe['rows'] == [{'item_id': MUSH, 'name': 'Грибок ремонтный', 'qty': '2 шт',
                                                       'cost': '110'}]
      and recipe['total'] == 'Итого расходник: 110 ₽', str(recipe))
code, res = call('GET', f'/api/stock/recipes/{BAL}/materials')
code, res = call('POST', f'/api/stock/recipes/{BAL}', {'item_id': MUSH, 'quantity': '1'})
code, res = call('DELETE', f'/api/stock/recipes/{BAL}/{MUSH}')
code, recipe = call('GET', f'/api/stock/recipes/{BAL}')
check('убрать материал из расхода', code == 200 and recipe['rows'] == [] and recipe['total'] == 'Итого расходник: 0 ₽',
      str(recipe))
WASH = db.query(Service).filter(Service.direction == 'wash').first().id
code, res = call('GET', f'/api/stock/recipes/{WASH}/materials')
check('у мойки — свои материалы', code == 200 and [m['title'] for m in res['materials']] == ['Шампунь Koch (л)'],
      str(res))
code, res = call('GET', f'/api/stock/recipes/{valve_service.id}')
check('товар — не услуга для расхода', code == 400 and 'не найдена' in res['error'], str(res))

print('\n=== Наряд списал в минус — сообщение в очередь Telegram ===')
ShiftService(db).open_shift(open_posts=2)
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
staff.start_shift(1)
for e in db.query(Employee).all():
    e.salary_percent = 40
db.commit()
orders, salary = OrderService(db), SalaryService(db)
order = orders.create_order('А100АА77', 'R16', 'car', create_client=False)
orders.add_service_to_order(order.id, TIRE_CAR)
for _ in range(3):
    orders.add_service_to_order(order.id, valve_service.id)
orders.set_order_masters(order.id, [1])
before = db.query(TelegramOutbox).filter(TelegramOutbox.kind == 'stock').count()
salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
db.expire_all()
data = listing()
rows = {i['name']: i for i in data['items']}
check('вентиль 1 − 3 = −2 — красным, грибок 4,5 − 2 = 2,5 — мало',
      rows['Вентиль хром']['qty'] == '−2 шт' and rows['Вентиль хром']['state'] == 'neg'
      and rows['Грибок ремонтный']['qty'] == '2,5 шт', str(rows))
check('ушло в минус — одно сообщение в очереди (не отправлено)',
      db.query(TelegramOutbox).filter(TelegramOutbox.kind == 'stock').count() == before + 1
      and db.query(TelegramOutbox).filter(TelegramOutbox.kind == 'stock', TelegramOutbox.sent_at.isnot(None)).count() == 0)
check('«Склад (N)» — 3', data['problems'] == 3, str(data['problems']))
code, card = call('GET', f'/api/stock/item/{VALVE}')
check('в истории — наряд', card['history'][0]['what'] == 'наряд' and card['history'][0]['order_id'] == order.id,
      str(card['history'][:1]))

print('\n=== Выгрузка ===')
code, res = call('POST', '/api/stock/export', {'q': 'колесо'})
check('пустой список — выгружать нечего', code == 400 and 'нечего' in res['error'], str(res))
code, res = call('POST', '/api/stock/export', {'problems': True})
path = res.get('path', '')
check('файл — во временной папке', code == 200 and os.path.dirname(path) == EXPORTS and res['count'] == 3, str(res))
text = open(path, encoding='utf-8-sig').read() if os.path.exists(path) else ''
check('в файле — шапка, отметки, только мало и минус', 'только мало и минус' in text and 'Позиция;Вид;Где' in text
      and 'Вентиль хром;товар;Шиномонтаж;-2,00;шт' in text and 'в минусе' in text and 'Герметик' not in text,
      text[:400])
import services.export_service as export_service
opened = []
export_service.open_file = lambda p: opened.append(p) or True
code, res2 = call('POST', f"/api/stock/export/{res['id']}/open", {})
check('«Открыть» — тот же файл', code == 200 and opened == [path], str(res2))
code, res2 = call('POST', '/api/stock/export/999/open', {})
check('чужой номер — «выгрузите ещё раз»', code == 400 and 'ещё раз' in res2['error'], str(res2))

print('\n=== Убрать ===')
code, res = call('POST', f'/api/stock/item/{MUSH}/remove', {})
db.expire_all()
check('убрано: нет в списке, расход по услугам снят', code == 200 and 'Грибок ремонтный' not in names(listing())
      and db.query(ServiceMaterial).filter(ServiceMaterial.item_id == MUSH).count() == 0, str(res))
code, res = call('GET', f'/api/stock/item/{MUSH}')
check('убранную не открыть', code == 400, str(res))
code, res = call('POST', f'/api/stock/item/{VALVE}/remove', {})
db.expire_all()
check('товар убран — и из прайса', db.get(Service, valve_service.id).is_active is False)

print('\n=== Склад выключен, магазин включён ===')
stock.set_enabled(False)
directions.set_shop_on(db, True)
code, nav = call('GET', '/api/pages')
data = listing()
code, form = call('GET', '/api/stock/form?direction=shop')
check('магазин — «Склад» в меню, счётчика нет, подсказка про выключенный склад',
      any(s['title'] == 'Склад' for s in nav['sections']) and data['problems'] == 0 and 'выключен' in data['note']
      and [p[0] for p in form['places']] == ['tire', 'wash', 'shop'] and form['direction'] == 'shop', str(data)[:300])

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/stock', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
count = db.query(StockMove).count()
code, res = call('POST', '/api/stock/receive', {'item_id': VALVE, 'amount': '5'}, key='')
db.expire_all()
check('приход без ключа не провести', code == 403 and db.query(StockMove).count() == count, str(res))

server.stop()
db.close()
finish()
