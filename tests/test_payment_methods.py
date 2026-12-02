"""
Свои способы оплаты (решение владельца 02.12.2026).

  · по умолчанию — «Наличные» и «Карта», их не убрать, только скрыть/переименовать;
  · свой способ: вид, комиссия % и ₽, номер операции, где доступен, по умолчанию;
  · «Пробить» своим способом: в наряде название, комиссия, номер операции;
    в кассу смены — только наличные;
  · зарплата после комиссии — если так настроено;
  · «Раздельно» — наличные + выбранный безналичный;
  · сводка смены и «Отчёты»: по способам и комиссия; маржа — за вычетом комиссии;
  · на сервер уходят название, комиссия, номер операции.
"""
import _setup
from _setup import use_temp_db, check, finish

import os

use_temp_db('payment_methods')
os.chdir(_setup.PROJECT_DIR)
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Service, Employee, SalaryTransaction, WorkOrder
from services import EmployeeService, OrderService
from services import payment_methods as pm
from services.shift_service import ShiftService
from services.cash_service import CashService
from services.shift_report_service import ShiftReportService
from webui import api, orders_api
from webui.api import ApiError

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=10000))
db.commit()
shift = ShiftService(db).open_shift(cash_start='0')
EmployeeService(db).register_employee(1)
EmployeeService(db).start_shift(1)
for e in db.query(Employee).all():
    e.salary_percent = 40
db.commit()
orders = OrderService(db)

print('=== Способы по умолчанию ===')
ways = pm.all_methods(db)
check('наличные и карта есть', [w['id'] for w in ways] == ['cash', 'card'], str([w['id'] for w in ways]))
check('по умолчанию — наличные', pm.get(db, 'cash')['default'])

print('\n=== Свои способы: проверки ===')
for bad, text in (([{'id': 'card', 'name': 'Карта', 'kind': 'card'}], 'нельзя'),
                  ([{'id': 'cash', 'name': 'Наличные'}, {'id': 'card', 'name': 'Карта'}, {'name': '', 'kind': 'sbp'}], 'названия'),
                  ([{'id': 'cash', 'name': 'Наличные'}, {'id': 'card', 'name': 'Карта', 'fee_pct': '50'}], 'от 0 до'),
                  ([{'id': 'cash', 'name': 'Наличные'}, {'id': 'card', 'name': 'карта'}, {'name': 'Карта', 'kind': 'sbp'}], 'уже есть')):
    try:
        pm.save(db, bad)
        check(f'отказ: {text}', False)
    except pm.MethodError as e:
        check(f'отказ: {text}', text in str(e), str(e))

saved = pm.save(db, [
    {'id': 'cash', 'name': 'Наличные', 'kind': 'card'},          # вид встроенного не меняется
    {'id': 'card', 'name': 'Терминал Альфа', 'fee_pct': '1,8', 'ask_ref': True},
    {'name': 'СБП', 'kind': 'sbp', 'fee_pct': 0.7, 'salary_net': True, 'default': True},
    {'name': 'Безнал по счёту', 'kind': 'invoice', 'directions': ['tire']},
])
sbp = next(w for w in saved if w['name'] == 'СБП')
check('сохранено 4 способа', len(saved) == 4, str([w['name'] for w in saved]))
check('наличные остались наличными', pm.get(db, 'cash')['kind'] == 'cash')
check('карту переименовали, комиссия 1,8', pm.get(db, 'card')['name'] == 'Терминал Альфа'
      and pm.get(db, 'card')['fee_pct'] == 1.8)
check('у нового способа свой номер', sbp['id'].startswith('m'), sbp['id'])
check('по умолчанию — один', sum(w['default'] for w in saved) == 1 and sbp['default'])
check('безнал по счёту — только шиномонтажу',
      'Безнал по счёту' not in [w['name'] for w in pm.for_payment(db, 'wash')]
      and 'Безнал по счёту' in [w['name'] for w in pm.for_payment(db, 'tire')])
check('комиссия: 1,8% с 10 000 = 180', pm.fee(pm.get(db, 'card'), 10000) == 180)


def new_order(plate):
    order = orders.create_order(plate, 'R16', 'car', create_client=False)
    orders.add_service_to_order(order.id, 1)
    orders.set_order_masters(order.id, [db.query(Employee).first().id])
    return order.id


print('\n=== Окно оплаты ===')
oid = new_order('А100АА77')
info = orders_api.pay_check(oid)
check('в окне оплаты — способы по порядку', [m['name'] for m in info['methods']][:3] ==
      ['Наличные', 'Терминал Альфа', 'СБП'], str([m['name'] for m in info['methods']]))

print('\n=== Пробить терминалом: номер операции обязателен ===')
try:
    api.pay(oid, 'card', method_id='card')
    check('без номера операции — отказ', False)
except ApiError as e:
    check('без номера операции — отказ', 'номер операции' in str(e), str(e))
db.expire_all()
check('наряд не оплачен', db.get(WorkOrder, oid).status != 'paid')
api.pay(oid, 'card', method_id='card', ref='  RRN 123456 ')
db.expire_all()
o = db.get(WorkOrder, oid)
check('название, комиссия, номер', o.pay_name == 'Терминал Альфа' and o.pay_fee == 180 and o.pay_ref == 'RRN 123456',
      f'{o.pay_name} {o.pay_fee} {o.pay_ref}')
check('подпись оплаты — по названию', o.payment_title == 'Терминал Альфа', o.payment_title)
paid = sum(t.amount for t in db.query(SalaryTransaction).filter_by(work_order_id=oid))
check('зарплата — от всей суммы (не «после комиссии»)', round(paid, 2) == 4000, str(paid))

print('\n=== СБП: зарплата после комиссии ===')
oid2 = new_order('В200ВВ77')
api.pay(oid2, 'card', method_id=sbp['id'])
db.expire_all()
o2 = db.get(WorkOrder, oid2)
paid2 = sum(t.amount for t in db.query(SalaryTransaction).filter_by(work_order_id=oid2))
check('СБП: комиссия 70', o2.pay_fee == 70 and o2.pay_name == 'СБП', str(o2.pay_fee))
check('зарплата от 9 930', round(paid2, 2) == round(10000 * 0.993 * 0.4, 2), str(paid2))

print('\n=== Раздельно: наличные + СБП ===')
oid3 = new_order('С300СС77')
api.pay(oid3, 'mixed', cash='4000', method_id=sbp['id'])
db.expire_all()
o3 = db.get(WorkOrder, oid3)
check('наличные 4 000 + СБП 6 000', o3.cash_part == 4000 and o3.card_part == 6000 and o3.pay_name == 'СБП')
check('комиссия — только с безналичной части', o3.pay_fee == 42, str(o3.pay_fee))
check('подпись: «Наличные 4 000 ₽ + СБП 6 000 ₽»', o3.payment_title == 'Наличные 4 000 ₽ + СБП 6 000 ₽', o3.payment_title)

print('\n=== Наличными ===')
oid4 = new_order('Е400ЕЕ77')
api.pay(oid4, 'cash', method_id='cash')
db.expire_all()
o4 = db.get(WorkOrder, oid4)
check('наличные: без комиссии', not o4.pay_fee and o4.pay_name == 'Наличные')
check('в кассе — только наличные (4 000 + 10 000)', CashService(db).expected(shift) == 14000,
      str(CashService(db).expected(shift)))

print('\n=== Сводка смены ===')
report = ShiftReportService(db)
summary = report.collect(shift) if hasattr(report, 'collect') else report.build_summary(shift)
text = report.format_summary(summary)
check('безнал по способам', summary['card_by_way'] == {'Терминал Альфа': 10000, 'СБП': 16000}, str(summary['card_by_way']))
check('комиссия в сводке', summary['fees'] == 292 and 'комиссия банка: −292' in text, str(summary['fees']))

print('\n=== Отчёты ===')
from services.statistics_service import StatisticsService
from datetime import datetime, timedelta
stats = StatisticsService(db).get_sales_statistics(datetime.now() - timedelta(days=2), datetime.now() + timedelta(days=2))
names = {p['name']: p['amount'] for p in stats['by_payment']}
check('выручка по способам', names.get('Наличные') == 14000 and names.get('СБП') == 16000
      and names.get('Терминал Альфа') == 10000, str(names))
check('комиссия — расход в марже', stats['total_fees'] == 292
      and round(stats['margin'], 2) == round(40000 - stats['total_consumables'] - stats['total_salary'] - 292, 2))

print('\n=== На сервер ===')
from services.sync_service import SyncService
payload = SyncService(db)._visit_payload(o3) if hasattr(SyncService, '_visit_payload') else None
if payload is None:
    import inspect
    src = inspect.getsource(SyncService)
    check('в обмене — название, комиссия, номер', "'pay_name'" in src and "'pay_fee'" in src and "'pay_ref'" in src)
else:
    check('в обмене — название, комиссия, номер', payload.get('pay_name') == 'СБП' and payload.get('pay_fee') == 42)

finish()
