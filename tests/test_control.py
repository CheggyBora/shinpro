"""
Контроль в отчётах и выработка мастеров (решения владельца 13.11.2026).

  · контроль: скидка не меньше порога, удалённый наряд, возврат,
    расхождение кассы — в «Отчётах» и в сводке смены; скидка ниже
    порога — не замечание;
  · выработка: машин, выручка, средний чек, начислено, гарантийные
    переделки — по чьей работе.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('control')
_setup.silence_dialogs()

from datetime import datetime, timedelta

from config import init_db, SessionLocal
from models import Service, Employee
from services import EmployeeService, OrderService, SalaryService
from services import control_service
from services.shift_report_service import ShiftReportService
from services.shift_service import ShiftService
from services.statistics_service import StatisticsService

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
staff.register_employee(2, name='Пётр')
for e in db.query(Employee).all():
    e.salary_percent = 40
db.commit()
shift = ShiftService(db).open_shift(open_posts=2)
staff.start_shift(1)
orders = OrderService(db)
salary = SalaryService(db)


def paid(plate, discount=0, masters=(1,)):
    order = orders.create_order(plate, 'R16', 'car', create_client=False)
    orders.add_service_to_order(order.id, 1)
    orders.set_order_masters(order.id, list(masters))
    if discount:
        orders.update_general_discount(order.id, discount)
    salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
    db.refresh(order)
    return order


small = paid('А001АА77', discount=10)
big = paid('А002АА77', discount=20)
# Оплаченный наряд не удаляют — только возврат (решение 26.10.2026): удаляют черновик
gone = orders.create_order('А003АА77', 'R16', 'car', create_client=False)
orders.add_service_to_order(gone.id, 1)
orders.delete_work_order(gone.id, 'ошибка')
refunded = paid('А004АА77')
orders.refund_order(refunded.id, amount=500, reason='клиент недоволен', cash=500)
shift.cash_diff, shift.cash_diff_reason = -300, 'не нашли'
db.commit()

start, end = datetime.now() - timedelta(hours=1), datetime.now() + timedelta(hours=1)
report = control_service.control(db, start, end)
print('=== Контроль ===')
check('скидка 20% — замечание, 10% — нет (порог 15%)',
      [r['order_id'] for r in report['discounts']] == [big.id], str(report['discounts']))
check('скидка в рублях: 2000 × 20% = 400', report['discounts'] and report['discounts'][0]['amount'] == 400)
check('удалённый наряд виден', [r['order_id'] for r in report['deleted']] == [gone.id], str(report['deleted']))
check('возврат 500 с причиной', report['refunds'] and report['refunds'][0]['amount'] == 500
      and report['refunds'][0]['reason'] == 'клиент недоволен', str(report['refunds']))
check('касса: недостача 300', report['cash'] and report['cash'][0]['diff'] == -300, str(report['cash']))

print('\n=== Номер машины, цены, черновики (19.12.2026) ===')
from models import Service as _S, WorkOrderItem
from webui import reports_api
db.add(_S(name='Ремонт', vehicle_type='car', price_r16=1000, editable_price=True))
db.commit()
REPAIR = db.query(_S).filter_by(name='Ремонт').one().id


def repaired(plate, price):
    order = orders.create_order(plate, 'R16', 'car', create_client=False)
    item = orders.add_service_to_order(order.id, REPAIR)
    orders.update_item_price(item.id, price)
    orders.set_order_masters(order.id, [1])
    salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
    return order.id


cheap, near, dear = repaired('А010АА77', 400), repaired('А011АА77', 900), repaired('А012АА77', 2000)
no_number = paid('777').id
still_open = orders.create_order('БЕЗ НОМЕРА', 'R16', 'car', create_client=False).id
orders.add_service_to_order(still_open, 1)
draft = orders.create_order('А013АА77', 'R16', 'car', create_client=False).id
orders.add_service_to_order(draft, 1)
orders.hard_delete_unpaid_order(draft)
report = control_service.control(db, start, end)
check('цена 1000 → 400 и → 2000 видна, → 900 (10%) — нет',
      [(r['order_id'], r['amount']) for r in report['prices']] == [(cheap, -600), (dear, 1000)], str(report['prices']))
check('без номера — только пробитый «777»; не пробитый «БЕЗ НОМЕРА» — просто считали цену',
      [(r['order_id'], r['total']) for r in report['no_plate']] == [(no_number, 2000)], str(report['no_plate']))
check('стёртый черновик — не замечание', draft not in [r['order_id'] for r in report['deleted']], str(report['deleted']))
rows = reports_api._control_rows(report)
check('в «Отчётах» строки есть', {'Цена изменена', 'Нет номера машины', 'Удалён наряд'} <= {r['what'] for r in rows}, str(rows))
path, _title = reports_api._build_export(db, 'control', start, end)
check('и Excel собирается', bool(path), str(path))
text = ShiftReportService(db).format_summary(ShiftReportService(db).build_summary(shift))
check('в сводке смены — блок «Контроль»', '<b>Контроль</b>' in text and 'скидка 20%' in text
      and 'недостача 300' in text and 'возврат' in text
      and 'без номера машины: №' in text and 'цена изменена: №' in text, text[-400:])
from services.settings_service import SettingsService
SettingsService(db).set(control_service.THRESHOLD_KEY, '5')
check('порог 5% — обе скидки', len(control_service.control(db, start, end)['discounts']) == 2)

print('\n=== Выработка мастеров ===')
redo = orders.create_warranty(small.id, 'бортировка')
redo = redo[0] if isinstance(redo, tuple) else redo
orders.set_order_masters(redo.id, [2])
salary.process_payment(redo.id, 'cash', orders.calculate_total(redo.id))
rows = {r['employee_id']: r for r in StatisticsService(db).get_masters_report(start, end)}
ivan = rows.get(1, {})
check('Иван по имени', ivan.get('name') == 'Иван (№1)', str(ivan))
check('у Ивана гарантийная переделка — по его работе, у Петра нет',
      ivan.get('warranty') == 1 and rows.get(2, {}).get('warranty', 0) == 0, str(rows))
check('средний чек = выручка ÷ машин', ivan.get('orders') and
      abs(ivan['average_check'] - ivan['revenue'] / ivan['orders']) < 0.01, str(ivan))

db.close()
finish()
