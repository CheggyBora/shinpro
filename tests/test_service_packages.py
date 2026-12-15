"""
Комплексы услуг (владелец 16.12.2026): одна кнопка в наряде добавляет
несколько отдельных строк — только чтобы быстрее забить наряд.

  · прайс → «Комплексы»: добавить, название, состав с количеством и
    порядком, диаметры и классы машин «все» или выбранные, скрыть/вернуть,
    удалить; у мойки — свои комплексы и классы мойки;
  · в наряде кнопка среди услуг, только для подходящего диаметра и класса;
    нажатие — строки по порядку с количеством, цены из прайса под диаметр
    и класс; нет услуги для этой машины — пропуск и сообщение какой;
  · место кнопки — в «Порядке кнопок» вместе с услугами;
  · услугу переименовали в прайсе — в комплексе тоже.
"""
import json
import urllib.parse
import urllib.request
import urllib.error

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('service_packages')
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Service, ServicePackage, WorkOrder, WorkOrderItem
from services import OrderService, directions
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
for name, car, suv in [('Съем+Установка', 300, 400), ('Шиномонтаж', 500, 700), ('Балансировка', 400, 600)]:
    db.add(Service(name=name, vehicle_type='car', price_r16=car, price_r17=car + 50))
    db.add(Service(name=name, vehicle_type='suv', price_r16=suv, price_r17=suv + 50))
db.add(Service(name='Мойка колеса', vehicle_type='car', price_r16=100, price_r17=120))   # у джипа её нет
db.add(Service(name='Вентиль', vehicle_type='all', flat_price=150, is_goods=True))
db.add(Service(name='Хранение шин', vehicle_type='all', price_r16=1))
db.commit()
ShiftService(db).open_shift(open_posts=2, cash_start=0)
orders = OrderService(db)
CAR16 = orders.create_order('А111АА77', 'R16', 'car', create_client=False).id
SUV16 = orders.create_order('В222ВВ77', 'R16', 'suv', create_client=False).id
CAR18 = orders.create_order('С333СС77', 'R18', 'car', create_client=False).id
WASH = orders.create_order('Е444ЕЕ77', 'R16', 'car', create_client=False, directions=['wash'], wash_class='sedan').id
db.close()

from webui import server
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


code, res = call('POST', '/api/price/login', {'pin': '0000'})
KEY = res['key']
code, res = call('POST', '/api/settings/login', {'pin': '0000'})
SKEY = res['key']


def pget(path):
    return call('GET', path + ('&' if '?' in path else '?') + 'key=' + urllib.parse.quote(KEY))


def ppost(path, body=None):
    return call('POST', path, dict(body or {}, key=KEY))


def lines(order_id):
    s = SessionLocal()
    try:
        rows = s.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order_id).order_by(WorkOrderItem.id).all()
        return [(r.service.name, r.quantity, r.price) for r in rows]
    finally:
        s.close()


def buttons(order_id, direction='tire', q=''):
    code, res = call('GET', f'/api/services?direction={direction}&order={order_id}&q={urllib.parse.quote(q)}')
    return res['services']


print('=== Прайс → «Комплексы» ===')
page = urllib.request.urlopen(base + '/price').read().decode('utf-8')
check('вкладка «Комплексы» на странице прайса', 'data-tab="packages"' in page and 'id="pkgAdd"' in page)
code, res = call('GET', '/api/price/packages?direction=tire')
check('без PIN — отказ', code == 400 and 'PIN' in res['error'], str(res))
code, d = pget('/api/price/packages?direction=tire')
check('пусто; в выборе услуги и товары без «Хранения шин»', code == 200 and d['packages'] == []
      and 'Шиномонтаж' in d['names'] and 'Вентиль' in d['names'] and 'Хранение шин' not in d['names']
      and d['diameters'][0] == 'R13' and [c['key'] for c in d['classes']][:2] == ['car', 'suv'], str(d)[:300])
code, res = ppost('/api/price/packages', {'direction': 'tire', 'name': '  '})
check('без названия — отказ', code == 400 and 'название' in res['error'], str(res))
code, res = ppost('/api/price/packages', {'direction': 'tire', 'name': 'Переобувка'})
PKG = res['id']
check('комплекс добавлен', code == 200 and PKG, str(res))
code, res = ppost('/api/price/packages', {'direction': 'tire', 'name': 'Переобувка'})
check('второй с тем же названием — отказ', code == 400 and 'уже есть' in res['error'], str(res))
check('пустой комплекс — кнопки в наряде нет', not any(b.get('package') for b in buttons(CAR16)))

parts = [{'name': 'Съем+Установка', 'qty': 4}, {'name': 'Мойка колеса', 'qty': 4},
         {'name': 'Шиномонтаж', 'qty': 4}, {'name': 'Балансировка', 'qty': 4}]
code, res = ppost(f'/api/price/packages/{PKG}', {'parts': [{'name': 'Покраска', 'qty': 1}]})
check('услуги нет в прайсе — отказ', code == 400 and 'нет в прайсе' in res['error'], str(res))
code, res = ppost(f'/api/price/packages/{PKG}', {'parts': [{'name': 'Шиномонтаж', 'qty': 0}]})
check('количество 0 — отказ', code == 400 and 'от 1 до 99' in res['error'], str(res))
code, res = ppost(f'/api/price/packages/{PKG}', {'parts': [{'name': 'Хранение шин', 'qty': 1}]})
check('«Хранение шин» в комплекс нельзя', code == 400, str(res))
code, res = ppost(f'/api/price/packages/{PKG}', {'parts': parts, 'diameters': ['R16', 'R17'], 'classes': []})
p = res.get('package') or {}
check('состав, диаметры R16/R17, классы — все', code == 200 and p['parts'] == parts
      and p['diameters'] == ['R16', 'R17'] and p['classes'] is None, str(res))

print('\n=== Кнопка в наряде ===')
b = [x for x in buttons(CAR16) if x.get('package')]
check('легковая R16: кнопка комплекса, цена и состав', len(b) == 1 and b[0]['package'] == PKG
      and b[0]['name'] == 'Переобувка' and b[0]['price'] == 4 * (300 + 100 + 500 + 400)
      and 'Мойка колеса ×4' in b[0]['parts'], str(b))
check('R18 — кнопки нет (только R16/R17)', not any(x.get('package') for x in buttons(CAR18)))
check('мойка — комплекса шиномонтажа нет', not any(x.get('package') for x in buttons(WASH, 'wash')))
check('поиск находит комплекс', any(x.get('package') for x in buttons(CAR16, q='переоб'))
      and not any(x.get('package') for x in buttons(CAR16, q='балан')))
code, res = call('GET', f'/api/order/{CAR16}/services?direction=tire')
check('окно «+ услуга» тоже с комплексом', any(x.get('package') == PKG for x in res['services']))

print('\n=== Нажатие ===')
code, o = call('POST', f'/api/order/{CAR16}/package', {'package_id': PKG})
check('строки по порядку, по 4, цены легковой R16', code == 200 and lines(CAR16) == [
    ('Съем+Установка', 4, 300), ('Мойка колеса', 4, 100), ('Шиномонтаж', 4, 500), ('Балансировка', 4, 400)],
      str(lines(CAR16)))
check('сообщение: что добавлено', o.get('package_message') == 'Добавлено: Съем+Установка ×4, Мойка колеса ×4, Шиномонтаж ×4, Балансировка ×4'
      and o['package_skipped'] == [], str(o.get('package_message')))
code, o = call('POST', f'/api/order/{CAR16}/package', {'package_id': PKG})
check('ещё раз — прибавилось к тем же строкам (как обычная кнопка)', code == 200 and [(n, q) for n, q, _ in lines(CAR16)] == [
    ('Съем+Установка', 8), ('Мойка колеса', 8), ('Шиномонтаж', 8), ('Балансировка', 8)], str(lines(CAR16)))
code, o = call('POST', f'/api/order/{SUV16}/package', {'package_id': PKG})
check('джип: цены джипа, «Мойки колеса» нет — пропущена и сказано', code == 200 and lines(SUV16) == [
    ('Съем+Установка', 4, 400), ('Шиномонтаж', 4, 700), ('Балансировка', 4, 600)]
      and 'Мойка колеса' in o['package_message'] and len(o['package_skipped']) == 1, str((lines(SUV16), o.get('package_message'))))
code, res = call('POST', f'/api/order/{CAR18}/package', {'package_id': PKG})
check('R18 — отказ с понятной причиной', code == 400 and 'не для этого диаметра' in res['error'], str(res))
code, res = call('POST', f'/api/order/{WASH}/package', {'package_id': PKG})
check('в наряд без шиномонтажа — отказ', code == 400 and 'шиномонтажа' in res['error'], str(res))
code, res = call('POST', f'/api/order/{CAR16}/package', {'package_id': 99999})
check('нет такого комплекса — понятно', code == 400 and 'не найден' in res['error'], str(res))

print('\n=== Классы машин ===')
code, res = ppost(f'/api/price/packages/{PKG}', {'classes': ['suv'], 'diameters': []})
check('только джипы, диаметры — все', code == 200 and res['package']['classes'] == ['suv']
      and res['package']['diameters'] is None, str(res))
check('легковая — кнопки нет, джип и R18 джипа — есть',
      not any(x.get('package') for x in buttons(CAR16)) and any(x.get('package') for x in buttons(SUV16)))
code, res = ppost(f'/api/price/packages/{PKG}', {'classes': ['car', 'suv', 'truck']})
check('все классы галочками = «все»', res['package']['classes'] is None, str(res))

print('\n=== Мойка ===')
code, res = ppost('/api/price/packages', {'direction': 'wash', 'name': 'Мойка + сушка'})
WPKG = res['id']
code, d = pget('/api/price/packages?direction=wash')
wash_names = d['names']
check('свои услуги и классы мойки, диаметров нет', d['diameters'] == [] and [c['key'] for c in d['classes']][:1] == ['sedan']
      and 'Шиномонтаж' not in wash_names and len(wash_names) >= 2, str(d)[:300])
code, res = ppost(f'/api/price/packages/{WPKG}', {'parts': [{'name': wash_names[0], 'qty': 1}, {'name': wash_names[1], 'qty': 2}],
                                                  'classes': ['sedan']})
check('комплекс мойки сохранён', code == 200, str(res))
check('в мойке седана — кнопка, в шиномонтаже — нет', any(x.get('package') == WPKG for x in buttons(WASH, 'wash'))
      and not any(x.get('package') == WPKG for x in buttons(CAR16)))
code, o = call('POST', f'/api/order/{WASH}/package', {'package_id': WPKG})
got = lines(WASH)
check('мойка: строки и количество', code == 200 and [(n, q) for n, q, _ in got] == [(wash_names[0], 1), (wash_names[1], 2)], str(got))

print('\n=== Порядок кнопок ===')
code, lay = call('GET', f'/api/settings/layout?direction=tire&key={SKEY}')
key = f'pkg:{PKG}'
check('комплекс в «Порядке кнопок» с подписью', code == 200 and key in lay['names']
      and lay['titles'][key] == 'Комплекс: Переобувка', str(lay)[:300])
names = [key] + [n for n in lay['names'] if n != key]
code, res = call('POST', '/api/settings/layout', {'key': SKEY, 'direction': 'tire', 'names': names})
first = buttons(SUV16)[0]
check('перетащили в начало — в наряде первая', code == 200 and first.get('package') == PKG, str(first))
names = [n for n in lay['names'] if n != key] + [key]
names.insert(1, names.pop())
call('POST', '/api/settings/layout', {'key': SKEY, 'direction': 'tire', 'names': names})
check('на второе место — вторая', buttons(SUV16)[1].get('package') == PKG, str([x['name'] for x in buttons(SUV16)]))
code, lay = call('GET', f'/api/settings/layout?direction=tire&key={SKEY}')
check('в настройках на том же месте', lay['names'][1] == key, str(lay['names']))

print('\n=== Переименование, скрыть, удалить ===')
code, res = ppost('/api/price/rename', {'name': 'Шиномонтаж', 'new_name': 'Монтаж'})
s = SessionLocal()
check('услугу переименовали — в комплексе тоже', code == 200 and [x['name'] for x in s.get(ServicePackage, PKG).parts][2] == 'Монтаж',
      str(res))
s.close()
code, res = ppost(f'/api/price/packages/{PKG}', {'name': 'Переобувка джипа'})
check('название поменяли', code == 200 and res['package']['name'] == 'Переобувка джипа', str(res))
code, res = ppost(f'/api/price/packages/{PKG}/hide', {'hidden': True})
code, d = pget('/api/price/packages?direction=tire')
check('скрыт: в списке скрытых, кнопки нет', code == 200 and d['packages'] == [] and d['hidden'][0]['id'] == PKG
      and not any(x.get('package') for x in buttons(SUV16)))
code, res = call('POST', f'/api/order/{SUV16}/package', {'package_id': PKG})
check('скрытый не добавить', code == 400 and 'скрыт' in res['error'], str(res))
code, res = ppost(f'/api/price/packages/{PKG}/hide', {'hidden': False})
check('вернули — кнопка снова', any(x.get('package') == PKG for x in buttons(SUV16)))
code, res = ppost(f'/api/price/packages/{PKG}/delete')
s = SessionLocal()
check('удалён; строки в нарядах остались', code == 200 and s.get(ServicePackage, PKG) is None and len(lines(CAR16)) == 4, str(res))
s.close()

server.stop()
finish()
