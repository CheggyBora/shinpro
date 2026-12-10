"""
Заказчики и депозит (решения владельца 29.11.2026):

  · контрагент — исполнитель, заказчик или оба; скидка у каждого своя;
  · депозит: пополнить наличными (приходный в кассу) или безналом;
    вернуть с депозита (расходный); больше остатка — нельзя;
  · в наряде выбрали заказчика — его скидка встала на строки;
  · «+ Своя позиция»: любое название и сумма, в прайсе её нет;
  · оплата «С депозита»: хватает — весь наряд с депозита; не хватает —
    сколько есть, остаток наличными или картой; не выбрали чем — не
    пробивается, наряд открыт (в долг не работаем);
  · возврат по такому наряду — обратно на депозит;
  · ордер депозита из кассы не отменить;
  · акт сверки за период: начало, движения, итоги, остаток;
  · в работы у партнёров — только исполнители.
"""
import json
import os
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('deposit')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Employee, WorkOrder
from models.cash import CashOrder
from models.deposit import DepositMove
from services import EmployeeService, OrderService
from services.calendar_service import CalendarService, TaskError
from services.cash_service import CashService, CashError
from services.deposit_service import DepositService, DepositError
from services.shift_service import ShiftService
from services.shift_report_service import ShiftReportService
from services.price_list_service import PriceListService

init_db()
db = SessionLocal()
from services.settings_service import SettingsService as _Settings
_Settings(db).set('cash_pin', '0')      # ПИН на деньги проверяем отдельно, в конце
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000, max_discount_percent=50))
db.commit()
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
for e in db.query(Employee).all():
    e.salary_percent = 40
db.commit()
shift = ShiftService(db).open_shift(open_posts=2, cash_start=1000)
staff.start_shift(1)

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


def fresh():
    db.expire_all()


print('=== Контрагент: кто он и скидка ===')
calendar = CalendarService(db)
romashka = calendar.save_counterparty(None, name='ООО «Ромашка»', direction='tire', is_executor=False,
                                      is_customer=True, discount_percent='10', inn='7700000000')
check('заказчик со скидкой 10%', romashka.is_customer and not romashka.is_executor
      and romashka.discount_percent == 10)
painter = calendar.save_counterparty(None, name='Покраска Север', direction='tire')
check('новый контрагент по умолчанию — исполнитель', painter.is_executor and not painter.is_customer)
try:
    calendar.save_counterparty(painter, name='Покраска Север', discount_percent='150')
    check('скидка больше 100% — отказ', False)
except TaskError as e:
    check('скидка больше 100% — отказ', '100' in str(e), str(e))
code, form = call('GET', '/api/cash/partners/form')
titles = [p['title'] for p in form.get('parties', [])]
check('в «Работу у партнёра» — только исполнители', any('Покраска' in t for t in titles)
      and not any('Ромашка' in t for t in titles), str(titles))

print('\n=== Пополнение ===')
code, res = call('POST', '/api/deposit/topup', {'uid': romashka.uid, 'amount': '0', 'method': 'cash'})
check('ноль — отказ', code == 400 and 'больше нуля' in res['error'], str(res))
code, res = call('POST', '/api/deposit/topup', {'uid': painter.uid, 'amount': '100', 'method': 'cash'})
check('не заказчику — отказ', code == 400 and 'не заказчик' in res['error'], str(res))
code, res = call('POST', '/api/deposit/topup', {'uid': romashka.uid, 'amount': '3000', 'method': 'cash'})
check('пополнили наличными 3 000', code == 200 and '3 000' in res['message'], str(res))
code, res = call('POST', '/api/deposit/topup', {'uid': romashka.uid, 'amount': '2000', 'method': 'noncash',
                                                'note': 'по счёту №14'})
check('пополнили безналом 2 000', code == 200, str(res))
fresh()
deposits = DepositService(db)
check('на депозите 5 000', deposits.balance(romashka.uid) == 5000, str(deposits.balance(romashka.uid)))
register = CashService(db)
ins = db.query(CashOrder).filter(CashOrder.category == 'Пополнение депозита').all()
check('в кассе два приходных: наличный и безнал', sorted(o.method for o in ins) == ['cash', 'noncash'], str(ins))
check('наличные в кассе: 1 000 + 3 000', register.expected(shift) == 4000, str(register.totals(shift)))
try:
    register.reverse([o for o in ins if o.method == 'cash'][0])
    check('ордер депозита из кассы не отменить', False)
except CashError as e:
    check('ордер депозита из кассы не отменить', 'депозита' in str(e), str(e))
code, lst = call('GET', '/api/deposits')
check('«Депозиты» в кассе: Ромашка, 5 000', code == 200 and lst['rows'][0]['name'] == 'ООО «Ромашка»'
      and lst['rows'][0]['balance'] == 5000, str(lst))
code, card = call('GET', '/api/deposit?uid=' + romashka.uid)
check('история: два пополнения, свежее сверху', code == 200 and len(card['history']) == 2
      and 'по счёту №14' in card['history'][0]['text'] and card['history'][0]['balance_text'] == '5 000 ₽', str(card)[:400])

print('\n=== Наряд: заказчик, скидка, своя позиция ===')
orders = OrderService(db)
order = orders.create_order('А123ВВ77', 'R16', 'car', create_client=False)
orders.add_service_to_order(order.id, 1)
orders.set_order_masters(order.id, [1])
code, o = call('GET', f'/api/order/{order.id}')
check('в наряде есть «Заказчик ▾» (заказчики заведены)', o['customer'] and o['customer']['can'] and not o['customer']['uid'], str(o.get('customer')))
code, lst = call('GET', f'/api/order/{order.id}/customers')
check('выбор заказчика: только заказчики', [r['name'] for r in lst['rows']] == ['ООО «Ромашка»'], str(lst))
code, o = call('POST', f'/api/order/{order.id}/customer', {'uid': romashka.uid})
check('выбрали Ромашку: депозит и скидка 10% видны', code == 200 and o['customer']['name'] == 'ООО «Ромашка»'
      and o['customer']['balance'] == 5000 and o['customer']['discount'] == 10, str(o.get('customer')))
check('скидка заказчика встала на строку: 2 000 → 1 800', o['items'][0]['discount'] == 10 and o['total'] == 1800, str(o['items']))
code, o = call('POST', f'/api/order/{order.id}/custom', {'name': '', 'price': '1500'})
check('своя позиция без названия — отказ', code == 400 and 'Напишите' in o['error'], str(o))
code, o = call('POST', f'/api/order/{order.id}/custom', {'name': 'Замена датчика давления', 'price': '1500'})
line = [i for i in o.get('items', []) if i['name'] == 'Замена датчика давления']
check('своя позиция в наряде: 1 500 − 10% = 1 350', code == 200 and line and line[0]['custom']
      and line[0]['total'] == 1350 and o['total'] == 3150, str(o.get('items')))
fresh()
hidden = PriceListService(db).hidden('tire') if hasattr(PriceListService(db), 'hidden') else []
check('своей позиции нет в скрытых прайса', not any('датчика' in str(getattr(h, 'name', h)) for h in hidden), str(hidden))
code, buttons = call('GET', f'/api/order/{order.id}/services?direction=tire')
check('своей позиции нет на кнопках услуг', 'датчика' not in json.dumps(buttons, ensure_ascii=False))

print('\n=== Оплата с депозита: хватает ===')
code, chk = call('GET', f'/api/order/{order.id}/pay')
check('окно оплаты знает депозит', chk['deposit'] and chk['deposit']['balance'] == 5000 and chk['total'] == 3150, str(chk))
code, res = call('POST', f'/api/order/{order.id}/pay', {'method': 'deposit', 'expected_total': 3150})
check('пробили с депозита', code == 200, str(res))
fresh()
order = db.query(WorkOrder).get(order.id)
check('наряд оплачен: 3 150 с депозита, наличных и карты нет', order.status == 'paid' and order.deposit_part == 3150
      and order.cash_part == 0 and order.card_part == 0 and order.payment_title == 'С депозита', order.payment_title)
check('на депозите осталось 1 850', deposits.balance(romashka.uid) == 1850, str(deposits.balance(romashka.uid)))
check('наличные в кассе не изменились', register.expected(shift) == 4000, str(register.totals(shift)))
from models import SalaryTransaction
check('зарплата начислена при закрытии', any(t.amount > 0 for t in db.query(SalaryTransaction).filter_by(
    work_order_id=order.id).all()))
lines = register.lines(shift)
check('в кассе строка наряда «с депозита — в кассу не идёт»',
      any('с депозита' in l['text'] and 'не идёт' in l['text'] for l in lines), str([l['text'] for l in lines]))

print('\n=== Оплата с депозита: не хватает ===')
second = orders.create_order('Е777КХ77', 'R16', 'car', create_client=False)
orders.add_service_to_order(second.id, 1)
orders.set_order_masters(second.id, [1])
call('POST', f'/api/order/{second.id}/customer', {'uid': romashka.uid})
code, res = call('POST', f'/api/order/{second.id}/pay', {'method': 'deposit', 'expected_total': 1800})
check('1 800 при 1 850 — хватает', code == 200, str(res))
fresh()
check('осталось 50', deposits.balance(romashka.uid) == 50, str(deposits.balance(romashka.uid)))
third = orders.create_order('К555КК77', 'R16', 'car', create_client=False)
orders.add_service_to_order(third.id, 1)
orders.set_order_masters(third.id, [1])
call('POST', f'/api/order/{third.id}/customer', {'uid': romashka.uid})
code, res = call('POST', f'/api/order/{third.id}/pay', {'method': 'deposit', 'expected_total': 1800})
check('не хватает и не выбрали чем доплатить — отказ', code == 400 and 'не хватает' in res['error'], str(res))
fresh()
check('наряд остался открытым, депозит не тронут', db.query(WorkOrder).get(third.id).status != 'paid'
      and deposits.balance(romashka.uid) == 50)
code, res = call('POST', f'/api/order/{third.id}/pay', {'method': 'deposit', 'expected_total': 1800, 'rest': 'cash'})
check('50 с депозита + 1 750 наличными', code == 200, str(res))
fresh()
third = db.query(WorkOrder).get(third.id)
check('наряд: депозит 50, наличные 1 750', third.deposit_part == 50 and third.cash_part == 1750 and third.card_part == 0,
      f'{third.deposit_part} {third.cash_part} {third.card_part}')
check('подпись оплаты', third.payment_title == 'С депозита 50 ₽ + наличные 1 750 ₽', third.payment_title)
check('депозит пуст', deposits.balance(romashka.uid) == 0)
check('наличные в кассе +1 750', register.expected(shift) == 5750, str(register.totals(shift)))
code, res = call('POST', f'/api/order/{third.id}/pay', {'method': 'deposit'})
check('второй раз не пробить', code == 400)
fourth = orders.create_order('М111ММ77', 'R16', 'car', create_client=False)
orders.add_service_to_order(fourth.id, 1)
orders.set_order_masters(fourth.id, [1])
call('POST', f'/api/order/{fourth.id}/customer', {'uid': romashka.uid})
code, res = call('POST', f'/api/order/{fourth.id}/pay', {'method': 'deposit', 'rest': 'card'})
check('депозит пуст — с депозита не пробить', code == 400 and 'пополните' in res['error'], str(res))

print('\n=== Возврат по наряду с депозита ===')
ok, message = orders.refund_order(order.id, items=[i.id for i in order.items if i.service.is_custom],
                                  reason='датчик не подошёл')
fresh()
check('возврат своей позиции — 1 350 обратно на депозит', ok and deposits.balance(romashka.uid) == 1350
      and 'депозит' in message, message)
check('наличные в кассе не тронуты', register.expected(shift) == 5750)
ok, message = orders.refund_order(third.id, reason='сторно')
fresh()
check('возврат наряда 50+1 750: 50 на депозит, 1 750 из кассы', ok and deposits.balance(romashka.uid) == 1400
      and register.expected(shift) == 4000, f'{message} {deposits.balance(romashka.uid)} {register.expected(shift)}')

print('\n=== Вернуть с депозита ===')
code, res = call('POST', '/api/deposit/withdraw', {'uid': romashka.uid, 'amount': '5000', 'method': 'cash'})
check('больше остатка — отказ', code == 400 and 'больше вернуть нельзя' in res['error'], str(res))
code, res = call('POST', '/api/deposit/withdraw', {'uid': romashka.uid, 'amount': '400', 'method': 'cash'})
check('вернули 400 наличными', code == 200, str(res))
fresh()
check('депозит 1 000, в кассе −400', deposits.balance(romashka.uid) == 1000 and register.expected(shift) == 3600,
      f'{deposits.balance(romashka.uid)} {register.expected(shift)}')

print('\n=== Акт сверки ===')
today = utils.get_moscow_time().date()
code, a = call('GET', f'/api/deposit/act?uid={romashka.uid}&from={today:%Y-%m-%d}&to={today:%Y-%m-%d}')
check('акт: начало 0, пополнено 5 000 + возвраты 1 400', code == 200 and a['opening'] == '0 ₽'
      and a['came'] == '6 400 ₽', str({k: a.get(k) for k in ('opening', 'came', 'went', 'closing')}))
check('акт: списано 3 150 + 1 800 + 50 + 400, остаток 1 000', a['went'] == '5 400 ₽' and a['closing'] == '1 000 ₽', str(a.get('went')))
check('строка наряда с номером машины и услугами', any('Наряд №' in r['text'] and 'А123ВВ77' in r['text']
                                                    and 'Шиномонтаж' in r['text'] for r in a['rows']), str(a['rows'])[:300])
check('реквизиты заказчика: ИНН', any('7700000000' in x for x in a['theirs']), str(a['theirs']))
tomorrow = today + timedelta(days=1)
code, a2 = call('GET', f'/api/deposit/act?uid={romashka.uid}&from={tomorrow:%Y-%m-%d}&to={tomorrow:%Y-%m-%d}')
check('акт за завтра: остаток на начало 1 000, движений нет', a2['opening'] == '1 000 ₽' and not a2['rows'], str(a2)[:200])
page = urllib.request.urlopen(base + '/deposit_act').read().decode('utf-8')
check('страница акта отдаётся', 'Печать / PDF' in page)

print('\n=== Сводка смены ===')
summary = ShiftReportService(db).build_summary(shift) if hasattr(ShiftReportService(db), 'build_summary') else None
if summary is not None:
    check('в сводке — с депозитов отдельно', summary['deposit'] == 3150 + 1800 + 50, str(summary.get('deposit')))
    text = ShiftReportService(db).format_summary(summary)
    check('в тексте сводки строка депозита', 'с депозитов' in text)
    check('внесли 5 000, списали 5 000, вернули 1 400 и 400, осталось 1 000', summary['deposits'] == {
        'topup': 5000, 'spent': 5000, 'refunded': 1400, 'withdrawn': 400, 'left': 1000}, str(summary['deposits']))
    check('и в тексте', all(t in text for t in ('внесли на депозиты: 5 000', 'вернули с депозитов: 400',
                                                 'на депозитах всего осталось: 1 000')), text)
    from services.sync_service import SyncService
    check('остаток уходит в дашборд', SyncService(db)._collect_settings()['deposit_total'] == '1000.0')

print('\n=== Убрать заказчика из наряда ===')
fifth = orders.create_order('Н222НН77', 'R16', 'car', create_client=False)
orders.add_service_to_order(fifth.id, 1)
call('POST', f'/api/order/{fifth.id}/customer', {'uid': romashka.uid})
code, o = call('POST', f'/api/order/{fifth.id}/customer', {'uid': None})
check('убрали — скидка заказчика ушла', code == 200 and o['customer']['uid'] is None and o['total'] == 2000, str(o.get('customer')))

print('\n=== Пополнение из дашборда (04.12.2026) ===')
from models import DepositMove
from services.sync_service import SyncService
db.refresh(romashka)
before, cash_was = deposits.balance(romashka.uid), register.expected(shift)
box = {'pending': [{'uid': 'dash-1', 'counterparty_uid': romashka.uid, 'kind': 'topup', 'amount': 7000,
                    'text': 'Пополнение · безнал (по счёту №14)', 'author': 'Андрей'},
                   {'uid': 'dash-2', 'counterparty_uid': romashka.uid, 'kind': 'withdraw', 'amount': 900000, 'text': '', 'author': None}],
       'last_id': 0, 'count': 0}
sent = []
class FakeSync(SyncService):
    def _call(self, method, path, payload=None, **kw):
        if method == 'GET':
            return box
        sent.append(payload)
        return {}
FakeSync(db).deposits_exchange()
fresh()
check('депозит вырос на 7 000, наличные в кассе те же', deposits.balance(romashka.uid) == before + 7000
      and register.expected(shift) == cash_was, f'{before} {deposits.balance(romashka.uid)}')
move = db.query(DepositMove).filter_by(uid='dash-1').one()
check('видно, по какому счёту и кто пополнил', 'по счёту №14' in move.note and 'Андрей' in move.note, move.note)
check('в кассе — приходный ордер безналом', register.orders()[-1].category == 'Пополнение депозита'
      and register.orders()[-1].method == 'noncash')
check('больше остатка не вернули — с причиной', [r['uid'] for r in sent[0]['refused']] == ['dash-2']
      and 'больше вернуть нельзя' in sent[0]['refused'][0]['reason'], str(sent[0]['refused']))
check('в дашборд ушли все движения', len(sent[0]['moves']) == db.query(DepositMove).count()
      and any('А123ВВ77' in m['text'] for m in sent[0]['moves']))
FakeSync(db).deposits_exchange()
fresh()
check('прислали второй раз — деньги не задвоились', deposits.balance(romashka.uid) == before + 7000)
last = db.query(DepositMove).order_by(DepositMove.id.desc()).first().id
box.update(pending=[], last_id=last, count=db.query(DepositMove).count())
sent.clear()
FakeSync(db).deposits_exchange()
check('нового нет — сервер не дёргаем', sent == [])

print('\n=== Роли и скидка в обмене с сервером ===')
from services.calendar_service import CalendarService
payload = CalendarService.counterparty_payload(romashka)
check('роли и скидка уходят на сервер', payload['is_customer'] is True and payload['discount_percent'] == 10,
      str({k: payload.get(k) for k in ('is_executor', 'is_customer', 'discount_percent')}))
from datetime import datetime as _dt
# Часы программы в проверке — полдень (utils.get_moscow_time): правки сервера
# новее неё, а не «настоящего сейчас» — ночью проверка падала (02.12.2026)
later = (utils.get_moscow_time() + timedelta(hours=1)).replace(microsecond=0).isoformat()
CalendarService(db).apply_server({'tasks': [], 'counterparties': [
    {'uid': romashka.uid, 'name': romashka.name, 'note': 'без ролей', 'updated_at': later}]})
db.refresh(romashka)
check('сервер без ролей их не стирает', romashka.is_customer and romashka.discount_percent == 10)
later2 = (utils.get_moscow_time() + timedelta(hours=2)).replace(microsecond=0).isoformat()
CalendarService(db).apply_server({'tasks': [], 'counterparties': [
    {'uid': romashka.uid, 'name': romashka.name, 'is_executor': True, 'is_customer': True,
     'discount_percent': 12, 'updated_at': later2}]})
db.refresh(romashka)
check('правка с сервера доехала', romashka.is_executor and romashka.discount_percent == 12)

finish()
