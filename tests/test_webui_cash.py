"""
Новый вид, раздел «Касса» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/cash_tab.py):

  · плитки остатка и список за смену: наличные, карта (серая), ордера;
  · приходный и расходный ордер: статья, сумма, наличные или безнал, кто;
    ошибки — понятным текстом; смены нет — «Сначала откройте смену»;
  · отмена ошибочного ордера обратным; отмену и выдачу зарплаты — нельзя;
  · выбор прошлой смены; закрытая смена — «Пересчитали при закрытии»;
  · оплата партнёрам: список, карточка работы, оплата пачкой (РКО),
    «+ Работа у партнёра» с правилом зарплаты;
  · без ключа — нет доступа.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_cash')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Employee, CalendarTask
from models.cash import CashOrder
from services import EmployeeService, OrderService, SalaryService
from services.calendar_service import CalendarService
from services.cash_service import CashService
from services.partner_service import PartnerService, ST_WAIT, ST_PAID
from services.payout_service import PayoutService
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
from services.settings_service import SettingsService as _Settings
_Settings(db).set('cash_pin', '0')      # ПИН на деньги проверяем отдельно, в конце
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
staff.register_employee(2, name='Пётр')
for e in db.query(Employee).all():
    e.salary_percent = 40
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


print('=== Смен ещё не было ===')
code, data = call('GET', '/api/cash')
check('пусто — подсказка открыть смену', code == 200 and data['shift_id'] is None
      and 'откройте смену' in data['empty'], str(data))
code, res = call('GET', '/api/cash/form?kind=out')
check('ордер без смены — «Сначала откройте смену»', code == 400 and res['error'] == 'Сначала откройте смену', str(res))
page = urllib.request.urlopen(base + '/cash').read().decode('utf-8')
check('страница «Касса» отдаётся', '<title>Касса' in page)
code, nav = call('GET', '/api/pages')
check('в меню «Касса» ведёт на новый вид',
      any(s['title'] == 'Касса' and s['path'] == '/cash' for s in nav['sections']), str(nav)[:300])

print('\n=== Смена: плитки и список ===')
first = ShiftService(db).open_shift(open_posts=2, cash_start=5000)
staff.start_shift(1)
orders, salary = OrderService(db), SalaryService(db)
paid_cash = orders.create_order('А100АА77', 'R16', 'car', create_client=False)
orders.add_service_to_order(paid_cash.id, 1)
salary.process_payment(paid_cash.id, 'cash', orders.calculate_total(paid_cash.id))
paid_card = orders.create_order('В200ВВ77', 'R16', 'car', create_client=False)
orders.add_service_to_order(paid_card.id, 1)
salary.process_payment(paid_card.id, 'card', orders.calculate_total(paid_card.id))
code, data = call('GET', '/api/cash')
tiles = {t['title']: t['value'] for t in data['tiles']}
check('плитки: на начало 5 000, пришло +2 000, должно быть 7 000',
      tiles.get('На начало смены') == '5 000 ₽' and tiles.get('Пришло наличными') == '+ 2 000 ₽'
      and tiles.get('Должно быть в кассе') == '7 000 ₽' and data['tiles'][-1]['main'], str(data['tiles']))
lines = data['lines']
check('в списке: открытие, наличные (+), карта (серая)',
      [l['what'] for l in lines][:1] == ['Открытие']
      and any(l['tone'] == 'ok' and 'наличными' in l['text'] for l in lines)
      and any(l['tone'] == 'muted' and 'картой' in l['text'] for l in lines), str(lines))
check('строки нарядов не отменяются (нет ордера)', all(l['order_id'] is None for l in lines))
check('смена в списке смен, «открыта»', data['shifts'][0]['title'].endswith('· открыта')
      and data['open'], str(data['shifts']))

print('\n=== Окно ордера ===')
code, form = call('GET', '/api/cash/form?kind=out')
check('расходный №1: статьи, кто выдал — один на смене',
      code == 200 and form['title'] == 'Расходный ордер №1' and 'Вода' in form['categories']
      and form['who'] == 1 and form['who_label'] == 'Кто выдал', str(form))
code, form_in = call('GET', '/api/cash/form?kind=in')
check('приходный: «Наличные в кассу», «Кто принял»', form_in['methods'][0][1] == 'Наличные в кассу'
      and form_in['who_label'] == 'Кто принял', str(form_in))
code, res = call('GET', '/api/cash/form?kind=xx')
check('непонятный вид — ошибка текстом', code == 400 and 'Приходный' in res['error'], str(res))

print('\n=== Провести ордер ===')
order = {'kind': 'out', 'category': 'Вода', 'amount': '1 000', 'method': 'cash', 'note': '6 бутылей',
         'employee_id': 1}
code, res = call('POST', '/api/cash/order', dict(order, category=''))
check('без статьи — «Выберите статью»', code == 400 and res['error'] == 'Выберите статью', str(res))
code, res = call('POST', '/api/cash/order', dict(order, amount='abc'))
check('сумма буквами — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/cash/order', dict(order, amount='0'))
check('ноль — «больше нуля»', code == 400 and 'больше нуля' in res['error'], str(res))
code, res = call('POST', '/api/cash/order', dict(order, category='Казино'))
check('чужая статья — нельзя', code == 400 and 'статьи нет' in res['error'], str(res))
import config as _config
from models.cash import CashOrder as _Order
code, res = call('POST', '/api/cash/order', dict(order, category='  ', own=True))
check('своя статья без названия — нельзя', code == 400 and 'Впишите' in res['error'], str(res))
code, res = call('POST', '/api/cash/order', dict(order, kind='in', category='Сдали  металл', amount=100, own=True))
check('своя статья на один раз', code == 200
      and 'Сдали металл' not in call('GET', '/api/cash/form?kind=in')[1]['categories'], str(res))
_one = res['id']
code, res = call('POST', '/api/cash/order', dict(order, kind='in', category='Аренда бокса', amount=100, own=True, keep=True))
check('своя статья осталась в списке прихода, в расходе её нет', code == 200
      and call('GET', '/api/cash/form?kind=in')[1]['categories'] == ['Внесение', 'Прочее', 'Аренда бокса']
      and 'Аренда бокса' not in call('GET', '/api/cash/form?kind=out')[1]['categories'], str(res))
_two = res['id']
code, res = call('POST', '/api/cash/order', dict(order, kind='in', category='аренда БОКСА', amount=100, own=True, keep=True))
_s = _config.SessionLocal()
check('та же статья другими буквами — не двоится', code == 200
      and _s.get(_Order, res['id']).category == 'Аренда бокса'
      and len(call('GET', '/api/cash/form?kind=in')[1]['categories']) == 3)
_s.query(_Order).filter(_Order.id.in_([_one, _two, res['id']])).delete()
_s.commit()
_s.close()
code, res = call('POST', '/api/cash/order', dict(order, employee_id=2))
check('кто выдал — только из тех, кто на смене', code == 400 and 'нет на смене' in res['error'], str(res))
code, res = call('POST', '/api/cash/order', order)
check('расходный проведён', code == 200 and 'Расходный ордер №1' in res['message'], str(res))
WATER = res['id']
code, res = call('POST', '/api/cash/order', {'kind': 'in', 'category': 'Внесение', 'amount': 3000,
                                              'method': 'cash', 'note': 'внёс владелец'})
check('приходный проведён', code == 200, str(res))
code, res = call('POST', '/api/cash/order', {'kind': 'out', 'category': 'Расходники', 'amount': 500,
                                              'method': 'noncash', 'note': 'по счёту'})
check('безнал проведён', code == 200, str(res))
code, data = call('GET', '/api/cash')
tiles = {t['title']: t['value'] for t in data['tiles']}
check('должно быть: 7 000 − 1 000 + 3 000 = 9 000 (безнал не трогает)',
      tiles['Должно быть в кассе'] == '9 000 ₽', str(tiles))
noncash = next(l for l in data['lines'] if 'по счёту' in l['text'])
check('безнал — серая строка с пометкой', noncash['tone'] == 'muted' and 'безнал' in noncash['text'], str(noncash))
water = next(l for l in data['lines'] if l['order_id'] == WATER)
check('расходный — «− 1 000 ₽», красный', water['amount'] == '− 1 000 ₽' and water['tone'] == 'bad', str(water))

print('\n=== Отмена ошибочного ордера ===')
code, info = call('GET', f'/api/cash/order/{WATER}')
check('спрашиваем: что за ордер и что будет', info['reversible'] and info['title'] == 'Расходный ордер №1'
      and 'Вода, 1 000 ₽ · 6 бутылей' == info['text'] and 'обратный' in info['question'], str(info))
code, res = call('POST', f'/api/cash/order/{WATER}/reverse', {})
check('отменили — обратный ордер', code == 200 and 'отменён' in res['message'], str(res))
code, info = call('GET', f'/api/cash/order/{WATER}')
check('второй раз — «уже отменён»', not info['reversible'] and 'уже отменён' in info['message'], str(info))
code, res = call('POST', f'/api/cash/order/{WATER}/reverse', {})
check('и провести второй раз нельзя', code == 400 and 'уже отменён' in res['error'], str(res))
back = db.query(CashOrder).filter(CashOrder.reverses_id == WATER).first()
check('отмену отменил тот, кто один на смене', back is not None and back.employee_id == 1)
code, info = call('GET', f'/api/cash/order/{back.id}')
check('отмену не отменяют', not info['reversible'] and 'её не отменяют' in info['message'], str(info))
code, data = call('GET', '/api/cash')
tiles = {t['title']: t['value'] for t in data['tiles']}
check('деньги вернулись в кассу: 10 000', tiles['Должно быть в кассе'] == '10 000 ₽', str(tiles))
payout = PayoutService(db).pay(1, 400, 'cash', pin='0000', allow_advance=True)  # смена открыта — аванс
row = db.query(CashOrder).filter(CashOrder.payout_id == payout.id).first()
code, info = call('GET', f'/api/cash/order/{row.id}')
check('выдачу зарплаты — в «Сотрудниках»', not info['reversible'] and 'Сотрудниках' in info['message'], str(info))
code, res = call('POST', f'/api/cash/order/{row.id}/reverse', {})
check('и напрямую выдачу не отменить', code == 400 and 'Сотрудниках' in res['error'], str(res))
code, res = call('GET', '/api/cash/order/99999')
check('чужой номер — «Ордер не найден»', code == 400 and res['error'] == 'Ордер не найден', str(res))

print('\n=== Оплата партнёрам ===')
weld = CalendarService(db).save_counterparty(name='Сварка Плюс', kind='сварка дисков')
partners = PartnerService(db)
partners.save_offering(counterparty_uid=weld.uid, name='Сварка диска', our_price=3500, partner_price=2000,
                       salary_to='creator', salary_mode='margin_pct', salary_value=10)
job1 = partners.create_job(weld.uid, 'Сварка диска', 3500, 2000, plate='К111КК77')
job2 = partners.create_job(weld.uid, 'Правка диска', 1500, 800, plate='К111КК77')
partners.finish(job1)
partners.finish(job2)
J1, J2 = job1.id, job2.id
code, data = call('GET', '/api/cash/partners')
check('ждут оплаты обе, итог 2 800', code == 200 and len(data['rows']) == 2
      and data['total'] == 'Оплата партнёрам: 2 800 ₽', str(data))
check('строка: работа, партнёр, маржа, статус', data['rows'][0]['party'] == 'Сварка Плюс'
      and data['rows'][0]['margin'] == '1 500 ₽' and data['rows'][0]['status_title'] == 'Закрыто — ждёт оплаты',
      str(data['rows'][0]))
code, card = call('GET', f'/api/cash/partners/{J1}')
check('карточка: «Оплатить партнёру…»', code == 200 and [a['do'] for a in card['actions']] == ['pay']
      and card['our'] == '3500' and card['theirs'] == '2000', str(card))
code, res = call('POST', f'/api/cash/partners/{J1}/prices', {'our': '3500', 'theirs': '2100'})
db.expire_all()
check('«Сохранить цены»: цена партнёра 2 100', code == 200
      and db.get(CalendarTask, J1).partner_price == 2100, str(res))
code, res = call('GET', '/api/cash/partners/pay?ids=')
check('ничего не отмечено — «Отметьте работы»', code == 400 and 'Отметьте' in res['error'], str(res))
code, info = call('GET', f'/api/cash/partners/pay?ids={J1},{J2}')
check('окно оплаты: сумма 2 900, три способа', info['total'] == 'Сумма: 2 900 ₽' and len(info['methods']) == 3, str(info))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [J1, J2], 'method': 'bitcoin'})
check('непонятный способ — «чем платим»', code == 400 and 'чем платим' in res['error'], str(res))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [J1, J2], 'method': 'cash', 'note': 'за неделю'})
check('оплатили наличными — один РКО', code == 200 and 'ордеров — 1' in res['message'], str(res))
db.expire_all()
check('обе работы оплачены', all(db.get(CalendarTask, i).partner_status == ST_PAID for i in (J1, J2)))
code, data = call('GET', '/api/cash')
rko = next((l for l in data['lines'] if l['what'].startswith('Расходный') and 'Партнёры' in l['text']), None)
check('в кассе — расходный «Партнёры» на 2 900', rko is not None and rko['amount'] == '− 2 900 ₽', str(data['lines']))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [J1], 'method': 'cash'})
check('второй раз — «уже оплачена»', code == 400 and 'уже оплачена' in res['error'], str(res))
code, data = call('GET', '/api/cash/partners')
check('ждущих нет', data['rows'] == [] and data['total'] == 'Оплата партнёрам: 0 ₽', str(data))
code, data = call('GET', '/api/cash/partners?all=1')
check('«все работы» — обе, оплачены', len(data['rows']) == 2 and all(r['status'] == ST_PAID for r in data['rows']), str(data))
code, card = call('GET', f'/api/cash/partners/{J1}')
check('карточка оплаченной: «Оплачено: наличные…», цены не меняются', not card['prices'] and not card['actions']
      and card['paid'].startswith('Оплачено: наличные'), str(card))

print('\n=== + Работа у партнёра ===')
code, form = call('GET', '/api/cash/partners/form')
check('форма: партнёр, виды, кто оформил', code == 200 and form['parties'][0]['title'] == 'Сварка Плюс — сварка дисков'
      and len(form['kinds']) == 3 and form['people'][0]['id'] == 1, str(form)[:300])
code, offers = call('GET', '/api/cash/partners/offerings?party=' + urllib.parse.quote(weld.uid))
check('постоянная услуга партнёра с ценами и правилом',
      offers['offerings'][0]['our'] == '3500' and offers['offerings'][0]['salary_mode'] == 'margin_pct', str(offers))
job = {'party': weld.uid, 'name': 'Сварка диска', 'kind': 'work', 'our': '3500', 'theirs': '',
       'plate': 'м333мм77', 'client': '', 'phone': '', 'needs_client': False, 'creator_id': None,
       'salary': {'to': 'creator', 'mode': 'margin_pct', 'value': '10', 'people': []}}
code, res = call('POST', '/api/cash/partners/job', job)
check('«тому, кто оформил» без оформившего — нельзя', code == 400 and 'кто оформил' in res['error'], str(res))
code, res = call('POST', '/api/cash/partners/job', dict(job, party=''))
check('без партнёра — «Выберите партнёра»', code == 400 and res['error'] == 'Выберите партнёра', str(res))
code, res = call('POST', '/api/cash/partners/job', dict(job, our='', creator_id=1))
check('без цены клиенту — нельзя', code == 400 and 'цену клиенту' in res['error'], str(res))
code, res = call('POST', '/api/cash/partners/job', dict(job, creator_id=1))
check('оформили: цена партнёра пусто — согласование', code == 200 and res['message'].startswith('Оформлено: П-'), str(res))
NEW = res['id']
code, card = call('GET', f'/api/cash/partners/{NEW}')
check('карточка: согласование, «Отказ партнёра»', card['status_title'] == 'Согласование с партнёром'
      and [a['do'] for a in card['actions']] == ['refuse'] and card['prices'], str(card))
code, res = call('POST', f'/api/cash/partners/{NEW}/prices', {'our': '3500', 'theirs': 'много'})
check('цена буквами — понятная ошибка', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', f'/api/cash/partners/{NEW}/prices', {'our': '3500', 'theirs': '1900'})
code, card = call('GET', f'/api/cash/partners/{NEW}')
check('цену назвали — в работе, «Партнёр сделал»', card['status_title'] == 'В работе у партнёра'
      and card['actions'][0]['do'] == 'finish', str(card))
code, res = call('POST', f'/api/cash/partners/{NEW}/finish', {})
code, card = call('GET', f'/api/cash/partners/{NEW}')
check('«Партнёр сделал» — ждёт оплаты', code == 200 and card['status_title'] == 'Закрыто — ждёт оплаты', str(card))
code, res = call('POST', f'/api/cash/partners/{NEW}/finish', {})
check('второй раз «сделал» — ошибка текстом', code == 400 and 'уже' in res['error'], str(res))
code, res = call('POST', '/api/cash/partners/job', dict(job, creator_id=1, kind='paint', theirs='1000',
                                                        needs_client=True, name='Покраска диска'))
PAINT = res['id']
code, card = call('GET', f'/api/cash/partners/{PAINT}')
check('покраска: согласование с клиентом', [a['do'] for a in card['actions']] == ['client_yes', 'client_no', 'refuse'],
      str(card))
code, res = call('POST', f'/api/cash/partners/{PAINT}/client', {'yes': False})
code, card = call('GET', f'/api/cash/partners/{PAINT}')
check('клиент отказался — отказ, действий нет', card['status_title'] == 'Отказ' and not card['actions'], str(card))
code, res = call('POST', f'/api/cash/partners/{PAINT}/refuse', {})
check('отказ — работа закрыта', code == 200, str(res))
code, res = call('GET', '/api/cash/partners/99999')
check('чужая работа — «не найдена»', code == 400 and 'не найдена' in res['error'], str(res))

print('\n=== Прошлая смена ===')
cash = CashService(db)
db.refresh(first)
cash.count(first, cash.expected(first) - 100, 'не нашли сдачу')
ShiftService(db).close_shift(first.id)
second = ShiftService(db).open_shift(open_posts=2, cash_start=8000)
code, data = call('GET', '/api/cash')
check('по умолчанию — открытая смена', data['shift_id'] == second.id, str(data['shift_id']))
code, data = call('GET', f'/api/cash?shift={first.id}')
last = data['tiles'][-1]
check('закрытая: «Пересчитали при закрытии», недостача красным',
      data['shift_id'] == first.id and last['title'] == 'Пересчитали при закрытии'
      and '(− 100 ₽)' in last['value'] and last['tone'] == 'bad', str(last))
code, res = call('GET', '/api/cash?shift=abc')
check('кривой номер смены — ошибка текстом', code == 400 and 'числом' in res['error'], str(res))

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/cash', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
code, res = call('POST', '/api/cash/order', order, key='')
check('ордер без ключа не провести', code == 403, str(res))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [NEW], 'method': 'cash'}, key='x')
db.expire_all()
check('оплату без ключа не провести', code == 403
      and db.get(CalendarTask, NEW).partner_status == ST_WAIT, str(res))

print('=== Деньги — под ПИНом администратора (04.12.2026) ===')
_Settings(db).set('cash_pin', '1')
code, res = call('GET', '/api/cash/pin')
check('страница знает, что нужен ПИН', res == {'need': True}, str(res))
before = db.query(CashOrder).count()
for path, body in (('/api/cash/partners/pay', {'ids': [NEW], 'method': 'cash'}),
                   ('/api/deposit/topup', {'uid': 'x', 'amount': 100, 'method': 'cash'}),
                   ('/api/deposit/withdraw', {'uid': 'x', 'amount': 100, 'method': 'cash'})):
    code, res = call('POST', path, body)
    check(f'{path} — без ПИНа нельзя', code == 400 and res['error'] == 'Нужен ПИН администратора', str(res))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [NEW], 'method': 'cash', 'pin': '9999'})
check('чужой ПИН не подходит', code == 400 and res['error'] == 'Неверный ПИН-код', str(res))
db.expire_all()
check('ничего не провелось', db.query(CashOrder).count() == before)
code, res = call('POST', '/api/cash/order', order)
db.expire_all()
check('приходный и расходный ордер — без ПИНа', code == 200 and db.query(CashOrder).count() == before + 1, str(res))
code, res = call('POST', f"/api/cash/order/{res['id']}/reverse", {})
check('и отмена ордера — без ПИНа', code == 200, str(res))
code, res = call('POST', '/api/cash/partners/pay', {'ids': [NEW], 'method': 'cash', 'pin': '0000'})
db.expire_all()
check('оплата партнёру с ПИНом прошла', code == 200 and db.get(CalendarTask, NEW).partner_status == ST_PAID, str(res))

server.stop()
db.close()
finish()
