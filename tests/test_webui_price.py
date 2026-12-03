"""
Новый вид, раздел «Прайс» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране:

  · вход по PIN администратора, неверный PIN — в журнал, смена PIN;
  · цены по диаметрам у типа машин (категория С — только R15–R19),
    «Сохранить изменения» с записью в журнал, цены хранения шин;
  · одна цена на любой размер — сохраняется сразу, 0 — снова по диаметрам;
  · «+ Услуга» (по радиусам, одна цена, в наряде), «+ Товар», дубли — отказ;
  · переименовать, скрыть, «Скрытые» → «Вернуть»; умный поиск;
  · «Свойства позиций»: вид/тип переключаются, «разное» — вопрос, числа
    одним значением и по типам машин;
  · прайс мойки: цена и минуты по классу, цвет, товар, цена в наряде,
    скрыть; мойка выключена — её прайса нет.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_price')
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Service, Settings, AuditLog
from services import directions
from services.audit_service import AuditService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000, price_r17=1200, duration_minutes=20))
db.add(Service(name='Шиномонтаж', vehicle_type='suv', price_r16=1500))
db.add(Service(name='Шиномонтаж', vehicle_type='truck', price_r16=2500))
db.add(Service(name='Хранение шин', vehicle_type='all', price_r16=1))
db.add(Service(name='Вентиль чёрный', vehicle_type='all', flat_price=150, is_goods=True, is_extra=True))
db.commit()
MOUNT_CAR = db.query(Service).filter_by(name='Шиномонтаж', vehicle_type='car').first().id
VALVE = db.query(Service).filter_by(name='Вентиль чёрный').first().id
WASH_BODY = db.query(Service).filter_by(name='Мойка кузова, 2 фазы', direction='wash').first().id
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


def audit_has(text):
    s = SessionLocal()
    try:
        return any(text in (a.description or '') for a in s.query(AuditLog).all())
    finally:
        s.close()


print('=== Вход по PIN ===')
page = urllib.request.urlopen(base + '/price').read().decode('utf-8')
check('страница «Прайс» отдаётся', '<title>Прайс' in page)
code, pages = call('GET', '/api/pages')
check('«Прайс» в меню нового вида', any(s['title'] == 'Прайс' and s['path'] == '/price' for s in pages['sections']), str(pages)[:200])
code, res = call('GET', '/api/price/tire?vehicle=car')
check('без PIN цены не отдаются', code == 400 and 'PIN' in res['error'], str(res))
code, res = call('POST', '/api/price/login', {'pin': '1234'})
check('неверный PIN — отказ', code == 400 and 'Неверный' in res['error'], str(res))
check('неверный PIN — в журнале', audit_has('Неверный PIN при входе в прайс-лист'))
code, res = call('POST', '/api/price/login', {'pin': '0000'})
KEY = res.get('key')
check('PIN по умолчанию — вход', code == 200 and KEY, str(res))
code, st = call('GET', '/api/price/state?key=' + KEY)
check('предупреждение про PIN 0000, мойка включена', st['default_pin'] and st['wash'] and 'wash' in st['enabled'], str(st))
code, res = call('GET', '/api/price/tire?vehicle=car&key=stranger')
check('чужой ключ — отказ', code == 400 and 'PIN' in res['error'], str(res))


def get(path):
    sep = '&' if '?' in path else '?'
    return call('GET', path + sep + 'key=' + urllib.parse.quote(KEY))


def post(path, body=None):
    return call('POST', path, dict(body or {}, key=KEY))


print('\n=== Цены по диаметрам ===')
code, car = get('/api/price/tire?vehicle=car')
mount = next(r for r in car['rows'] if r['name'] == 'Шиномонтаж')
check('легковой: R13–R24, цена R16', code == 200 and car['radii'] == list(range(13, 25)) and mount['prices']['16'] == 1000, str(car)[:300])
valve = next(r for r in car['rows'] if r['name'] == 'Вентиль чёрный')
check('товар — одна цена на любой размер', valve['flat'] and valve['price'] == 150, str(valve))
check('цены хранения по размерам', len(car['storage']) == 12 and car['storage'][0]['value'] == 4000, str(car['storage'][:2]))
code, truck = get('/api/price/tire?vehicle=truck')
check('категория С: только R15–R19', truck['radii'] == [15, 16, 17, 18, 19]
      and next(r for r in truck['rows'] if r['name'] == 'Шиномонтаж')['prices']['16'] == 2500, str(truck)[:200])
code, res = post('/api/price/tire/save', {'vehicle': 'car', 'rows': {}, 'storage': {}})
check('ничего не меняли — «Нет изменений»', code == 200 and res['saved'] == 0 and 'Нет изменений' in res['message'], str(res))
code, res = post('/api/price/tire/save', {'vehicle': 'car', 'rows': {str(MOUNT_CAR): {'16': '1100', '17': 1300}},
                                         'storage': {'storage_price_r16': '5500'}})
check('сохранили R16, R17 и хранение R16', code == 200 and res['saved'] == 2, str(res))
code, car = get('/api/price/tire?vehicle=car')
mount = next(r for r in car['rows'] if r['name'] == 'Шиномонтаж')
st16 = next(s for s in car['storage'] if s['key'] == 'storage_price_r16')
check('цены и хранение на месте', mount['prices']['16'] == 1100 and mount['prices']['17'] == 1300 and st16['value'] == 5500)
check('в журнале — что именно поменялось', audit_has('R16: 1000 -> 1100, R17: 1200 -> 1300'))
code, res = post('/api/price/tire/save', {'vehicle': 'car', 'storage': {'storage_price_r16': '6000'}})
check('правка хранения — в журнале', code == 200 and audit_has('Хранение R16: 5500 -> 6000'), str(res))
code, res = post('/api/price/tire/save', {'vehicle': 'car', 'rows': {str(MOUNT_CAR): {'16': '-5'}}})
check('минус — понятная ошибка', code == 400 and 'меньше нуля' in res['error'], str(res))
_db = SessionLocal()
from services import OrderService
_st = _db.query(Service).filter_by(name='Хранение шин').first()
check('в наряде хранение — по той же цене', OrderService.price_for(_st, 'R16') == 6000 and OrderService.price_for(_st, 'R13') == 4000,
      str((_st.price_r13, _st.price_r16)))
code, res = post('/api/price/props/set', {'direction': 'tire', 'name': 'Хранение шин', 'column': 'price', 'value': '900'})
check('вторую цену хранения в свойствах не поставить', code == 400 and 'Цены на хранение' in res['error'], str(res))
_db.close()
check('в общем списке хранения нет — только блок сверху', all(r['name'] != 'Хранение шин' for r in get('/api/price/tire?vehicle=car')[1]['rows']))
code, res = post('/api/price/tire/save', {'vehicle': 'car', 'storage': {'storage_price_r13': 'много'}})
check('хранение не числом — ошибка, ничего не сохранено', code == 400 and 'числом' in res['error'], str(res))

code, res = post(f'/api/price/flat/{VALVE}', {'price': '180'})
check('одна цена — сохранилась сразу', code == 200 and audit_has('«Вентиль чёрный» — цена: 150 -> 180'), str(res))
code, res = post(f'/api/price/flat/{VALVE}', {'price': 'abc'})
check('цена буквами — ошибка', code == 400, str(res))

print('\n=== + Услуга, + Товар ===')
code, res = post('/api/price/service', {'name': 'Правка диска', 'mode': 'radius', 'prices': {'car': {'16': '800'}},
                                        'is_extra': True, 'cost': '50', 'minutes': '30'})
check('услуга по радиусам добавлена', code == 200 and res['name'] == 'Правка диска', str(res))
s = SessionLocal()
rows = s.query(Service).filter_by(name='Правка диска').all()
check('одна строка «для любых машин», минуты и расходник',
      len(rows) == 1 and rows[0].vehicle_type == 'all' and rows[0].price_r16 == 800
      and rows[0].duration_minutes == 30 and rows[0].consumable_cost == 50 and rows[0].is_extra, str(rows))
s.close()
code, res = post('/api/price/service', {'name': 'Правка диска', 'mode': 'flat', 'flat_price': '100'})
check('дубль — отказ', code == 400 and 'уже есть' in res['error'], str(res))
code, res = post('/api/price/service', {'name': 'Слесарка', 'mode': 'radius', 'prices': {}})
check('без цен легкового — подсказка', code == 400 and '«Легковой»' in res['error'], str(res))
code, res = post('/api/price/service', {'name': 'Пакет', 'mode': 'flat', 'flat_price': '30'})
check('одна цена на все размеры', code == 200, str(res))
code, res = post('/api/price/service', {'name': 'Прочие работы', 'mode': 'editable'})
check('цену вписывают в наряде', code == 200, str(res))
code, res = post('/api/price/service', {'name': 'Полировка фар', 'direction': 'wash', 'wash_editable': True})
check('услуга мойки из «+ Услуга» — в мойку, плавающая', code == 200 and res['direction'] == 'wash', str(res))
code, res = post('/api/price/goods', {'name': 'Золотник', 'price': '50', 'purchase': '10'})
check('товар добавлен', code == 200, str(res))
code, res = post('/api/price/goods', {'name': 'Колпачок', 'price': '0'})
check('товар без цены — нельзя', code == 400 and 'цену' in res['error'], str(res))

print('\n=== Поиск, переименовать, скрыть ===')
code, found = get('/api/price/tire?vehicle=car&q=' + urllib.parse.quote('правка'))
check('поиск по куску названия', [r['name'] for r in found['rows']] == ['Правка диска'], str(found['rows']))
code, found = get('/api/price/tire?vehicle=car&q=' + urllib.parse.quote('pfkjnybr'))
check('поиск в неправильной раскладке («золотник»)', any(r['name'] == 'Золотник' for r in found['rows']), str(found['rows']))
code, res = post('/api/price/rename', {'name': 'Правка диска', 'new_name': 'Правка литого диска'})
check('переименовали', code == 200 and res['name'] == 'Правка литого диска', str(res))
code, res = post('/api/price/rename', {'name': 'Пакет', 'new_name': 'Шиномонтаж'})
check('в занятое имя — отказ', code == 400 and 'уже есть' in res['error'], str(res))
code, res = post('/api/price/hide', {'name': 'Пакет'})
code, car = get('/api/price/tire?vehicle=car')
check('скрыта — нет в прайсе, счётчик «Скрытые»', code == 200 and 'Пакет' not in [r['name'] for r in car['rows']]
      and car['hidden'] == 1, str(car['hidden']))
code, hid = get('/api/price/hidden')
check('в списке скрытых', hid['names'] == ['Пакет'], str(hid))
code, res = post('/api/price/service', {'name': 'Пакет', 'mode': 'flat', 'flat_price': '30'})
check('добавить скрытую заново — подсказка про «Скрытые»', code == 400 and 'Скрытые' in res['error'], str(res))
code, res = post('/api/price/restore', {'name': 'Пакет'})
code, car = get('/api/price/tire?vehicle=car')
check('вернули', 'Пакет' in [r['name'] for r in car['rows']] and car['hidden'] == 0)

print('\n=== Свойства позиций ===')
code, pr = get('/api/price/props')
mount = next(r for r in pr['rows'] if r['name'] == 'Шиномонтаж' and r['direction'] == 'tire')
check('одна строка на позицию, три типа машин', mount['machines'] == 'Легковой · Джип/Кроссовер · Категория С' and len(mount['each']) == 3, str(mount))
check('время у типов разное', mount['minutes'] == 'разное', str(mount))
check('мойка — в свойствах с пометкой', any(r['title'].endswith('(мойка)') for r in pr['rows']))
code, res = post('/api/price/props/set', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'minutes', 'value': '25'})
check('время всем типам сразу', code == 200 and res['changed'] == 3, str(res))
code, pr = get('/api/price/props?q=' + urllib.parse.quote('шиномонтаж'))
mount = next(r for r in pr['rows'] if r['name'] == 'Шиномонтаж')
check('теперь одинаково — 25', mount['minutes'] == '25', str(mount))
ids = {e['title']: e['id'] for e in mount['each']}
code, res = post('/api/price/props/set', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'cost',
                                          'values': {str(ids['Легковой']): '10', str(ids['Джип/Кроссовер']): '20', str(ids['Категория С']): '30'}})
check('расходник — свой у каждого типа', code == 200 and res['changed'] == 3, str(res))
check('в журнале — с типом машины', audit_has('«Шиномонтаж» (Джип/Кроссовер) — расходник: 0 -> 20'))
code, res = post('/api/price/props/set', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'discount', 'value': '150'})
check('скидка больше 100 — нельзя', code == 400 and 'не больше 100' in res['error'], str(res))
pay = lambda: next(r for r in get('/api/price/props')[1]['rows'] if r['name'] == 'Шиномонтаж' and r['direction'] == 'tire')['pay']
before = pay()
code, res = post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'pay'})
check('зарплата с позиции выключается', before == 'да' and code == 200 and pay() == 'нет', str(res))
post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'pay'})
check('и включается обратно', pay() == 'да')
code, res = post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Правка литого диска', 'column': 'extra'})
s = SessionLocal()
check('вид переключился: допродажа → основная', code == 200
      and s.query(Service).filter_by(name='Правка литого диска').first().is_extra is False, str(res))
s.close()
code, res = post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Правка литого диска', 'column': 'goods'})
s = SessionLocal()
row = s.query(Service).filter_by(name='Правка литого диска').first()
check('в товар — цена берётся наибольшая из диаметров', row.is_goods and row.flat_price == 800, str(row.flat_price))
s.close()
s = SessionLocal()
for r in s.query(Service).filter_by(name='Шиномонтаж', direction='tire').all():
    r.is_extra = r.vehicle_type == 'suv'
s.commit()
s.close()
code, res = post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'extra'})
check('«разное» — сначала вопрос', code == 200 and res.get('ask'), str(res))
code, res = post('/api/price/props/toggle', {'direction': 'tire', 'name': 'Шиномонтаж', 'column': 'extra', 'value': False})
s = SessionLocal()
check('ответили «основная» — у всех основная', not any(r.is_extra for r in s.query(Service).filter_by(name='Шиномонтаж').all()))
s.close()

print('\n=== Прайс мойки ===')
code, w = get('/api/price/wash')
body = next(r for r in w['rows'] if r['id'] == WASH_BODY)
check('классы машин, цвет, минуты', code == 200 and [c['key'] for c in w['classes']] == directions.WASH_CLASSES
      and body['color'] in w['palette'] and 'minutes' in body['classes']['sedan'], str(body))
color = w['palette'][2]
code, res = post(f'/api/price/wash/{WASH_BODY}', {'prices': {'sedan': '900', 'crossover': '1000', 'jeep': '1200', 'minivan': '1300'},
                                                  'minutes': {'sedan': '40', 'crossover': '45', 'jeep': '50', 'minivan': '60'},
                                                  'color': color})
check('цена, минуты и цвет сохранены', code == 200, str(res))
s = SessionLocal()
row = s.get(Service, WASH_BODY)
check('в базе: седан 900 ₽ · 40 мин, цвет', row.price_sedan == 900 and row.minutes_sedan == 40 and row.color == color)
s.close()
check('в журнале — правка мойки', audit_has('Седан: 0 → 900 ₽') and audit_has('Седан: 0 → 40 мин'))
code, res = post(f'/api/price/wash/{WASH_BODY}', {'prices': {'sedan': 'сто'}, 'minutes': {}})
check('цена буквами — ошибка', code == 400 and 'числом' in res['error'], str(res))
code, res = post(f'/api/price/wash/{WASH_BODY}', {'prices': {}, 'minutes': {'jeep': '99999'}})
check('минут больше недели — нельзя', code == 400 and 'недели' in res['error'], str(res))
code, res = post(f'/api/price/wash/{WASH_BODY}', {'prices': {}, 'minutes': {}, 'color': '#000000'})
check('цвет не из палитры — нельзя', code == 400, str(res))
code, res = post('/api/price/wash/service', {'name': 'Мойка радиатора', 'editable': False})
NEW = res.get('id')
check('услуга мойки добавлена', code == 200 and NEW, str(res))
code, res = post('/api/price/wash/service', {'name': 'Мойка радиатора'})
check('дубль мойки — отказ', code == 400 and 'уже есть' in res['error'], str(res))
code, res = post(f'/api/price/wash/{NEW}/editable')
check('цена в наряде — включили', code == 200 and res['editable'], str(res))
code, res = post(f'/api/price/wash/{NEW}/rename', {'name': 'Мойка мотора'})
check('переименовали услугу мойки', code == 200, str(res))
code, res = post('/api/price/wash/goods', {'name': 'Ароматизатор', 'price': '300', 'purchase': ''})
check('товар мойки', code == 200, str(res))
code, w = get('/api/price/wash?q=' + urllib.parse.quote('аромат'))
goods = w['rows'][0] if w['rows'] else {}
check('поиск по мойке, товар с одной ценой', goods.get('goods') and goods.get('price') == 300, str(w['rows']))
code, res = post(f"/api/price/wash/{goods['id']}/goods", {'name': 'Ароматизатор', 'price': '350', 'purchase': '120'})
check('товар мойки — новая цена и закупка', code == 200, str(res))
code, res = post(f"/api/price/wash/{goods['id']}/editable")
check('у товара «цена в наряде» нельзя', code == 400, str(res))
code, res = post(f'/api/price/wash/{NEW}/hide')
code, w = get('/api/price/wash')
check('скрыли — нет в прайсе мойки', code == 200 and NEW not in [r['id'] for r in w['rows']])
check('кнопка «Скрытые (N)» — счёт скрытых', w.get('hidden', 0) >= 1, str(w.get('hidden')))
code, hid = get('/api/price/wash/hidden')
check('скрытая услуга мойки — в «Скрытых»', code == 200 and any(r['id'] == NEW for r in hid['rows']), str(hid))
code, res = post(f'/api/price/wash/{NEW}/restore')
code, w = get('/api/price/wash')
check('«Вернуть» — снова в прайсе мойки', code == 200 and NEW in [r['id'] for r in w['rows']], str(res))
code, res = post(f'/api/price/wash/{NEW}/restore')
check('вернуть то, что не скрыто, — понятная ошибка', code == 400 and 'нет' in res['error'], str(res))
post(f'/api/price/wash/{NEW}/hide')

print('\n=== Мойка выключена, смена PIN ===')
s = SessionLocal()
directions.set_enabled(s, True, False)
s.close()
code, res = get('/api/price/wash')
check('мойка выключена — прайса мойки нет', code == 400 and 'Мойка выключена' in res['error'], str(res))
code, st = get('/api/price/state')
check('переключателя «Мойка» нет', not st['wash'] and st['enabled'] == ['tire'], str(st))
code, pr = get('/api/price/props')
check('в свойствах мойки нет', not any(r['direction'] == 'wash' for r in pr['rows']))
code, res = post('/api/price/service', {'name': 'Мойка колёс', 'direction': 'wash'})
check('в мойку не добавить', code == 400 and 'выключена' in res['error'], str(res))
code, res = post('/api/price/pin', {'old': '0000', 'new': '4321', 'repeat': '1234'})
check('повтор не совпал — отказ', code == 400 and 'не совпадают' in res['error'], str(res))
code, res = post('/api/price/pin', {'old': '0000', 'new': '12', 'repeat': '12'})
check('короткий PIN — понятная причина', code == 400 and 'не короче' in res['error'], str(res))
code, res = post('/api/price/pin', {'old': '0000', 'new': '4321', 'repeat': '4321'})
check('PIN сменён', code == 200, str(res))
code, st = get('/api/price/state')
check('предупреждения про 0000 больше нет', not st['default_pin'], str(st))
code, res = call('POST', '/api/price/login', {'pin': '0000'})
check('старый PIN больше не пускает', code == 400, str(res))
code, res = call('POST', '/api/price/login', {'pin': '4321'})
check('новый PIN пускает', code == 200 and res.get('key'), str(res))
code, au = get('/api/price/audit?q=' + urllib.parse.quote('пин'))
check('журнал действий с поиском', code == 200 and au['rows'] and all('PIN' in r['title'] or 'PIN' in r['text'] for r in au['rows']), str(au)[:300])

server.stop()
finish()
