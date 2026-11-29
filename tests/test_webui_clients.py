"""
Новый вид, раздел «Клиенты» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране:

  · список клиентов и умный поиск (имя, цифры телефона, кусок номера);
  · карточка: данные, телефон занят — отказ, группа (только коды),
    машины: добавить (чужая — вопрос), изменить, открепить, удалить
    (с нарядами — нельзя), рекомендации, визиты;
  · история нарядов: поиск «что помню», страницы, подробности;
  · возврат по услугам галочками (только во временной базе теста),
    раздельная оплата, ошибки текстом; гарантия — новый наряд;
    перепечатка чека; оплаченный наряд не удаляется.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_clients')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Client, WorkOrder, WorkOrderItem
from services import ClientService, EmployeeService, OrderService, SalaryService, directions
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, False)
db.add(Service(name='Шиномонтаж R16', vehicle_type='car', price_r16=2000, duration_minutes=40))
db.add(Service(name='Балансировка', vehicle_type='car', price_r16=800, duration_minutes=20))
db.commit()
ShiftService(db).open_shift(open_posts=1, cash_start=5000)
EmployeeService(db).register_employee(1, name='Иван')
EmployeeService(db).start_shift(1)
MOUNT = db.query(Service).filter_by(name='Шиномонтаж R16').first().id
BALANCE = db.query(Service).filter_by(name='Балансировка').first().id

clients = ClientService(db)
anna, _ = clients.get_or_create('Анна Семёнова', '+7 909 901-89-31')
petr, _ = clients.get_or_create('Пётр Иванов', '+7 916 555-44-33')
db.commit()
clients.attach_car('а111аа77', anna.id)
clients.attach_car('в222вв77', petr.id)
orders = OrderService(db)


def paid_order(plate, client_id, method='cash', cash=None, note=None):
    order = orders.create_order(plate, 'R16', 'car', client_id=client_id, create_client=False)
    orders.add_service_to_order(order.id, MOUNT)
    orders.add_service_to_order(order.id, BALANCE)
    orders.set_order_masters(order.id, [1])
    if note:
        order.recommendations = note
        db.commit()
    orders.finish_work(order.id)
    SalaryService(db).process_payment(order.id, method, orders.calculate_total(order.id), cash)
    return order.id


ANNA_ORDER = paid_order('А111АА77', anna.id, note='Заменить передние колодки')
MIXED_ORDER = paid_order('А111АА77', anna.id, method='mixed', cash=1000)
PETR_ORDER = paid_order('В222ВВ77', petr.id)
ANNA_ID, PETR_ID = anna.id, petr.id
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


def q(text):
    return urllib.parse.quote(text)


print('=== Страница и список ===')
page = urllib.request.urlopen(base + '/clients').read().decode('utf-8')
check('страница «Клиенты» отдаётся', '<title>Клиенты' in page and 'История нарядов' in page)
code, nav = call('GET', '/api/pages')
check('в меню «Клиенты» — новый вид', any(s['title'] == 'Клиенты' and s['path'] == '/clients'
                                          for s in nav['sections']), str(nav)[:200])
code, res = call('GET', '/api/clients', key='wrong')
check('без ключа — нет доступа', code == 403)
code, res = call('GET', '/api/clients')
check('все клиенты: двое, визиты и сумма', code == 200 and len(res['clients']) == 2
      and res['status'] == 'Найдено: 2', str(res)[:300])
anna_row = next(c for c in res['clients'] if c['id'] == ANNA_ID)
check('строка: телефон, машины, 2 визита', anna_row['phone'] == '+7 (909) 901-89-31'
      and anna_row['plates'] == 'А111АА77' and anna_row['visits'] == 2, str(anna_row))

for query, who in (('семен', ANNA_ID), ('8931', ANNA_ID), ('в222', PETR_ID), ('bdfyjd', PETR_ID)):
    code, res = call('GET', '/api/clients?q=' + q(query))
    check(f'умный поиск «{query}»', code == 200 and [c['id'] for c in res['clients']] == [who],
          str([c['name'] for c in res['clients']]))
code, res = call('GET', '/api/clients?q=' + q('нетакого'))
check('никого — понятный текст', not res['found'] and 'никого не нашлось' in res['status'], str(res))

print('\n=== Карточка ===')
code, card = call('GET', f'/api/clients/{ANNA_ID}')
check('карточка: имя, телефон, машина, сводка', code == 200 and card['name'] == 'Анна Семёнова'
      and card['cars'][0]['plate'] == 'А111АА77' and 'Визитов: 2' in card['summary'], str(card)[:300])
check('рекомендации мастера видны', card['recommendations']
      and card['recommendations'][0]['text'] == 'Заменить передние колодки', str(card['recommendations']))
check('визиты: два оплаченных, по 2 услуги', len(card['visits']) == 2
      and all(v['count'] == 2 for v in card['visits']), str(card['visits']))
code, res = call('GET', '/api/clients/99999')
check('нет такого клиента', code == 400 and 'не найден' in res['error'], str(res))
code, res = call('PATCH', f'/api/clients/{ANNA_ID}', {'name': 'Анна С.', 'phone': '89099018931',
                                                       'license': ' 77  12 345678 '})
check('сохранили имя, телефон, права', code == 200, str(res))
code, card = call('GET', f'/api/clients/{ANNA_ID}')
check('права без лишних пробелов', card['name'] == 'Анна С.' and card['license'] == '77 12 345678', str(card)[:200])
code, res = call('PATCH', f'/api/clients/{ANNA_ID}', {'name': 'Анна', 'phone': '+7 916 555-44-33', 'license': ''})
check('чужой телефон — отказ с именем владельца', code == 400 and 'Пётр Иванов' in res['error'], str(res))

print('\n=== Группа ===')
code, g = call('GET', f'/api/clients/{ANNA_ID}/groups')
check('группы — только коды', code == 200 and [x['code'] for x in g['groups']][:2] == ['11', '22']
      and all(set(x) == {'id', 'code'} for x in g['groups']) and g['current'] is None, str(g))
code, res = call('POST', f'/api/clients/{ANNA_ID}/group', {'group_id': g['groups'][1]['id']})
code, card = call('GET', f'/api/clients/{ANNA_ID}')
check('группа поставлена — в карточке код 22', card['group'] == '22', str(card['group']))
code, res = call('POST', f'/api/clients/{ANNA_ID}/group', {'group_id': None})
code, card = call('GET', f'/api/clients/{ANNA_ID}')
check('«Снять группу»', card['group'] is None)
code, res = call('POST', f'/api/clients/{ANNA_ID}/group', {'group_id': 99999})
check('нет такой группы — текстом', code == 400 and 'группы' in res['error'], str(res))

print('\n=== Машины ===')
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars', {'plate': '   '})
check('кривой номер — «не распознан»', code == 400 and 'не распознан' in res['error'], str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars', {'plate': 'е333ее77'})
check('добавили вторую машину', code == 200 and res['plate'] == 'Е333ЕЕ77', str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars', {'plate': 'в222вв77'})
check('чужая машина — сначала вопрос', code == 200 and 'Пётр Иванов' in res.get('ask', ''), str(res))
code, card = call('GET', f'/api/clients/{PETR_ID}')
check('без «да» машина у Петра', card['cars'] and card['cars'][0]['plate'] == 'В222ВВ77')
code, res = call('PATCH', f'/api/clients/{ANNA_ID}/cars', {'plate': 'Е333ЕЕ77', 'new_plate': 'е334ее77',
                                                            'vehicle_type': 'suv', 'diameter': 'R18',
                                                            'wheels': 'assembled'})
check('изменили номер, тип, диаметр, колёса', code == 200 and res['plate'] == 'Е334ЕЕ77', str(res))
code, card = call('GET', f'/api/clients/{ANNA_ID}')
car = next(c for c in card['cars'] if c['plate'] == 'Е334ЕЕ77')
check('в карточке: джип, R18, в сборе', car['type'] == 'suv' and car['diameter'] == 'R18'
      and car['wheels_title'] == 'В сборе (на дисках)', str(car))
code, res = call('PATCH', f'/api/clients/{ANNA_ID}/cars', {'plate': 'Е334ЕЕ77', 'new_plate': 'А111АА77',
                                                            'vehicle_type': 'car', 'wheels': 'unknown'})
check('номер занят — отказ', code == 400 and 'уже есть' in res['error'], str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars/delete', {'plate': 'А111АА77'})
check('машину с нарядами удалить нельзя', code == 200 and 'открепите' in res.get('blocked', ''), str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars/delete', {'plate': 'В222ВВ77'})
check('чужую машину из карточки не тронуть', code == 400 and 'не закреплён' in res['error'], str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars/delete', {'plate': 'Е334ЕЕ77'})
check('без нарядов — сначала вопрос', code == 200 and res.get('ask'), str(res))
code, res = call('POST', f'/api/clients/{ANNA_ID}/cars/delete', {'plate': 'Е334ЕЕ77', 'confirmed': True})
code, card = call('GET', f'/api/clients/{ANNA_ID}')
check('удалена', all(c['plate'] != 'Е334ЕЕ77' for c in card['cars']), str(card['cars']))
code, res = call('POST', f'/api/clients/{PETR_ID}/cars', {'plate': 'к777кк77'})
code, res = call('POST', f'/api/clients/{PETR_ID}/cars/detach', {'plate': 'К777КК77'})
code, card = call('GET', f'/api/clients/{PETR_ID}')
check('«Открепить» — машина ушла из карточки', code == 200
      and [c['plate'] for c in card['cars']] == ['В222ВВ77'], str(card['cars']))
db = SessionLocal()
check('…но осталась в базе', ClientService(db).get_car('К777КК77') is not None)
db.close()

print('\n=== История нарядов ===')
code, hist = call('GET', '/api/history')
check('все наряды: три оплаченных', code == 200 and hist['total'] == 3 and hist['info'] == 'Всего нарядов: 3'
      and hist['pages'] == 1, str(hist)[:300])
row = next(o for o in hist['orders'] if o['id'] == MIXED_ORDER)
check('строка: услуг, раздельная оплата', row['services'] == '2 услуги' and 'карта' in row['payment'], str(row))
code, hist = call('GET', '/api/history?q=' + q('петр'))
check('«петр» — наряды Петра', [o['id'] for o in hist['orders']] == [PETR_ORDER]
      and 'клиентов: 1' in hist['filter'], str(hist)[:300])
code, hist = call('GET', '/api/history?q=' + q(f'№{ANNA_ORDER}'))
check('по номеру наряда', ANNA_ORDER in [o['id'] for o in hist['orders']], str(hist)[:300])
code, hist = call('GET', '/api/history?q=' + q('я999яя'))
check('ничего — понятный текст, список не трогаем', code == 200 and 'ничего не найдено' in hist.get('nothing', ''),
      str(hist))
code, det = call('GET', f'/api/history/{ANNA_ORDER}')
check('подробности: машина, услуги, итог', code == 200 and ['Автомобиль', 'А111АА77'] in det['rows']
      and len(det['items']) == 2 and not det['can_delete'], str(det)[:300])
code, res = call('GET', '/api/history/99999')
check('нет наряда', code == 400 and 'не найден' in res['error'], str(res))

print('\n=== Возврат (временная база) ===')
code, form = call('GET', f'/api/history/{ANNA_ORDER}/refund')
check('форма возврата: две строки, весь остаток', code == 200 and len(form['lines']) == 2
      and form['available'] == form['paid'] > 0 and not form['mixed'], str(form)[:300])
balance_line = next(l for l in form['lines'] if l['name'].startswith('Балансировка'))
code, res = call('POST', f'/api/history/{ANNA_ORDER}/refund', {'items': [], 'reason': 'x', 'kind': 'refund'})
check('без отметок — нельзя', code == 400 and 'Отметьте' in res['error'], str(res))
code, res = call('POST', f'/api/history/{ANNA_ORDER}/refund', {'items': [balance_line['id']], 'reason': ' ',
                                                                'kind': 'refund'})
check('без причины — нельзя', code == 400 and 'причину' in res['error'], str(res))
code, res = call('POST', f'/api/history/{ANNA_ORDER}/refund', {'items': [balance_line['id']],
                                                                'reason': 'не понравилось', 'kind': 'refund'})
BACK = balance_line['money']
check('вернули балансировку — её сумму', code == 200 and f'{BACK:.2f}' in res['message'], str(res))
code, form = call('GET', f'/api/history/{ANNA_ORDER}/refund')
check('балансировка — «возвращено»', any(l['refunded'] for l in form['lines']) and form['already'] == BACK,
      str(form['lines']))
code, hist = call('GET', '/api/history')
row = next(o for o in hist['orders'] if o['id'] == ANNA_ORDER)
check('в списке — «~», остаток и возврат', row['icon'] == '~' and f'возврат {BACK:.0f}' in row['amount'], str(row))
code, res = call('POST', f'/api/history/{ANNA_ORDER}/refund', {'items': [balance_line['id']],
                                                                'reason': 'ещё', 'kind': 'refund'})
check('ту же услугу второй раз — нельзя', code == 400, str(res))
code, form = call('GET', f'/api/history/{MIXED_ORDER}/refund')
check('раздельная оплата: наличными до 1 000', form['mixed'] and form['cash_left'] == 1000
      and 'раздельно' in form['split'], str(form)[:300])
ids = [l['id'] for l in form['lines']]
code, res = call('POST', f'/api/history/{MIXED_ORDER}/refund', {'items': ids, 'reason': 'x', 'kind': 'reversal',
                                                                 'cash': 'много'})
check('наличные не числом — текстом', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', f'/api/history/{MIXED_ORDER}/refund', {'items': ids, 'reason': 'x', 'kind': 'reversal',
                                                                 'cash': 2000})
check('наличных больше, чем дали, — нельзя', code == 400 and '1000' in res['error'].replace(' ', ''), str(res))
code, res = call('POST', f'/api/history/{MIXED_ORDER}/refund', {'items': ids, 'reason': 'пробили дважды',
                                                                 'kind': 'reversal', 'cash': '1000'})
check('сторно целиком', code == 200 and 'Сторно' in res['message'], str(res))
code, res = call('GET', f'/api/history/{MIXED_ORDER}/refund')
check('после — «уже возвращена вся сумма»', code == 400 and 'вся сумма' in res['error'], str(res))
db = SessionLocal()
order = db.get(WorkOrder, MIXED_ORDER)
check('в базе: сторно, 1 000 из кассы', order.refund_type == 'reversal' and order.refunded_cash == 1000,
      f'{order.refund_type} {order.refunded_cash}')
db.close()

print('\n=== Гарантия, чек, удаление ===')
code, res = call('POST', f'/api/history/{PETR_ORDER}/warranty', {'check': True})
check('смена открыта — можно', code == 200, str(res))
code, res = call('POST', f'/api/history/{PETR_ORDER}/warranty', {'reason': 'бьёт руль'})
check('гарантия — новый наряд', code == 200 and res.get('order_id'), str(res))
db = SessionLocal()
new = db.get(WorkOrder, res['order_id'])
check('переделка: та же машина, услуги по 0 ₽', new.is_warranty and new.warranty_of_id == PETR_ORDER
      and new.status != 'paid' and all((i.price or 0) == 0 for i in db.query(WorkOrderItem).filter_by(
          work_order_id=new.id)), f'{new.is_warranty} {new.status}')
db.close()
code, res = call('GET', f'/api/order/{new.id}')
check('наряд открывается в «Нарядах»', code == 200 and res['plate'] == 'В222ВВ77', str(res)[:200])
code, res = call('POST', f'/api/history/{PETR_ORDER}/receipt', {})
check('чек собран заново', code == 200 and os.path.exists(res['path']), str(res))
code, res = call('POST', f'/api/history/{PETR_ORDER}/delete', {})
check('оплаченный не удаляется — «оформите возврат»', code == 400 and 'возврат' in res['error'], str(res))
db = SessionLocal()
shifts = ShiftService(db)
shifts.close_shift(shifts.get_current_shift().id)
db.close()
code, res = call('POST', f'/api/history/{PETR_ORDER}/warranty', {'check': True})
check('смена закрыта — гарантию не начать', code == 400 and 'смену' in res['error'], str(res))

server.stop()
finish()
