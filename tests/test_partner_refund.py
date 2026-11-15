"""
Работа у партнёра: цена партнёра и возврат (решения владельца 15.11.2026).

  · без цены партнёра наряд не пробить;
  · цену поправили после оплаты (партнёру ещё не заплатили) —
    зарплата досчитывается разницей;
  · вернули работу у партнёра — зарплата за неё снята, и поздняя правка
    цены её не возвращает; вернули другую услугу — работа считается
    полностью;
  · гарантийная переделка — с работ у партнёров никому ничего.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('partner_refund')
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import SalaryTransaction, Service
from services import EmployeeService, OrderService, SalaryService, directions
from services.calendar_service import CalendarService
from services.partner_service import PartnerService, SAL_CREATOR, MODE_MARGIN_PCT
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
IVAN = 1
EmployeeService(db).register_employee(IVAN, name='Иван')
ShiftService(db).open_shift(cash_start=10000)
EmployeeService(db).start_shift(IVAN)
directions.set_enabled(db, True, False)
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
TIRE = db.query(Service).filter_by(name='Шиномонтаж', vehicle_type='car').first().id
orders, salary, partners = OrderService(db), SalaryService(db), PartnerService(db)
weld = CalendarService(db).save_counterparty(name='Сварка Плюс', kind='сварка')
RULE = dict(salary_to=SAL_CREATOR, salary_mode=MODE_MARGIN_PCT, salary_value=10)


def ivan(order_id):
    return round(sum(t.amount for t in db.query(SalaryTransaction).filter_by(
        work_order_id=order_id, employee_id=IVAN)), 2)


def job(plate, price=2000, with_tire=False):
    order = orders.create_order(plate, 'R16', 'car', create_client=False)
    tire = orders.add_service_to_order(order.id, TIRE) if with_tire else None
    task = partners.create_job(weld.uid, 'Сварка диска', 3500, price, order_id=order.id,
                               salary=RULE, creator_id=IVAN)
    if price is not None:
        salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
    return order, task, tire


print('=== Без цены партнёра наряд не пробить ===')
order, task, _ = job('А301АА77', price=None)
check('пробить нельзя — сказано почему', 'Сварка диска' in ', '.join(salary.unpriced_partners(order.id)))
try:
    salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
    blocked = False
except ValueError as e:
    blocked = 'цены партнёра' in str(e)
check('оплата не прошла', blocked)
partners.set_partner_price(task, 2000)
check('вписали цену — пробить можно', salary.unpriced_partners(order.id) == [])
salary.process_payment(order.id, 'cash', orders.calculate_total(order.id))
check('10% от маржи 1500 = 150', ivan(order.id) == 150, str(ivan(order.id)))
partners.set_partner_price(task, 2500)
check('цену поправили до 2500 — 100', ivan(order.id) == 100, str(ivan(order.id)))

print('\n=== Вернули работу у партнёра ===')
order, task, tire = job('А302АА77', with_tire=True)
tire_pay = ivan(order.id) - 150
line = partners.line_of(task)
ok, message = orders.refund_order(order.id, items=[line.id], reason='вернули сварку', cash=3500)
check('вернули 3500, шиномонтаж остался', ok and ivan(order.id) == tire_pay,
      f'{message} {ivan(order.id)} {tire_pay}')
partners.set_partner_price(task, 1500)
check('правка цены после возврата ничего не добавила', ivan(order.id) == tire_pay, str(ivan(order.id)))

print('\n=== Вернули шиномонтаж, работа у партнёра осталась ===')
order, task, tire = job('А303АА77', with_tire=True)
ok, _ = orders.refund_order(order.id, items=[tire.id], reason='вернули шиномонтаж', cash=2000)
check('за сварку осталось 150', ok and ivan(order.id) == 150, str(ivan(order.id)))
partners.set_partner_price(task, 2500)
check('правка цены — полностью: 100', ivan(order.id) == 100, str(ivan(order.id)))

print('\n=== Гарантийная переделка: с работ у партнёров не считаем ===')
from models import Employee
OLGA = 5
EmployeeService(db).register_employee(OLGA, name='Ольга', admin_percent=5)
EmployeeService(db).start_shift(OLGA)
first = orders.create_order('А309АА77', 'R16', 'car', create_client=False)
orders.add_service_to_order(first.id, TIRE)
salary.process_payment(first.id, 'cash', orders.calculate_total(first.id))
redo = orders.create_warranty(first.id, 'бортировка')
redo = redo[0] if isinstance(redo, tuple) else redo
task = partners.create_job(weld.uid, 'Сварка диска', 3500, 2000, order_id=redo.id,
                           salary=RULE, creator_id=IVAN)
salary.process_payment(redo.id, 'cash', orders.calculate_total(redo.id))
partners.set_partner_price(task, 1800)
total = round(sum(t.amount for t in db.query(SalaryTransaction).filter_by(work_order_id=redo.id)), 2)
check('никому ничего — ни мастеру, ни администратору', total == 0, str(total))

db.close()
finish()
