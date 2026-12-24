"""
Минимум за смену (владелец 25.12.2026).

Смена 9–9 = 24 часа. Минимум у сотрудника в карточке — за 24 часа, час —
его 1/24 (5 000 ₽ → 208,33 ₽). При закрытии смены сделка сравнивается с
«часы × цена часа»: сделка больше — платится сделка, меньше — доплата
разницы. Выключатель общий, условие «на участке не больше N человек» —
в карточке.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('shift_minimum')

from datetime import timedelta

from config import init_db, SessionLocal
from models import Service, SalaryPayout, WorkShift, Employee, METHOD_MINIMUM
from services import OrderService, SalaryService, EmployeeService, PayoutService
from services import shift_minimum
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.shift_report_service import ShiftReportService
from utils import get_moscow_time, as_naive

init_db()
db = SessionLocal()
shifts = ShiftService(db)
people = EmployeeService(db)
orders, salaries, payouts = OrderService(db), SalaryService(db), PayoutService(db)

db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000.0, consumable_cost=0.0))
db.commit()
service_id = db.query(Service).first().id
for n, name in ((1, 'Игорь'), (2, 'Пётр'), (3, 'Иван')):
    people.register_employee(n, name)


def start(hours_ago_shift, crew):
    """Смена началась N часов назад; crew — {номер: сколько часов назад пришёл}."""
    shift = shifts.open_shift()
    now = as_naive(get_moscow_time())
    shift.start_time = now - timedelta(hours=hours_ago_shift)
    for emp_id, ago in crew.items():
        db.add(WorkShift(employee_id=emp_id, start_time=now - timedelta(hours=ago)))
    db.commit()
    return shift


def leave_all():
    for ws in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all():
        ws.end_time = get_moscow_time()
    db.commit()


def pay(employee_ids, count=1):
    order = orders.create_order('А111АА77', 'R16', 'car')
    for _ in range(count):
        orders.add_service_to_order(order.id, service_id)
    order.employee_ids = employee_ids
    db.commit()
    salaries.process_payment(order.id, 'cash', orders.calculate_total(order.id))


def topups(shift_id):
    return shift_minimum.of_shift(db, shift_id)


print('=== Выключено — минимума нет ===')
for emp in db.query(Employee).all():
    emp.min_shift_pay = 5000
db.commit()
shift = start(24, {1: 24})
pay('1')
shifts.close_shift(shift.id)
leave_all()
check('выключатель снят — доплат нет', topups(shift.id) == {}, str(topups(shift.id)))

print('\n=== Включено: 24 часа, сделка 400 ₽ — доплата до 5 000 ₽ ===')
SettingsService(db).set('shift_minimum', '1')
shift = start(24, {1: 24, 2: 10, 3: 10})
pay('1')            # Игорь: 40% от 1 000 = 400
pay('3', count=7)   # Иван: 40% от 7 000 = 2 800 — больше, чем 10 ч × 208,33
result = shifts.close_shift(shift.id)
leave_all()
got = topups(shift.id)
check('Игорь: 24 ч × 208,33 = 5 000, сделка 400 — доплата 4 600', abs(got.get(1, 0) - 4600) < 0.05, str(got))
check('Пётр: 10 ч, сделки нет — доплата 2 083,33', abs(got.get(2, 0) - 2083.33) < 0.05, str(got))
check('Иван: сделка 2 800 больше 10 ч по часам — без доплаты', 3 not in got, str(got))
check('в итоге смены доплаты учтены', abs(result['total_salary'] - (400 + 2800 + 4600 + 2083.33)) < 0.1,
      str(result['total_salary']))
check('в окне закрытия у Игоря строка доплаты', result['employees'][1]['minimum']['topup'] == 4600.0
      and abs(result['employees'][1]['salary'] - 5000) < 0.05, str(result['employees'][1].get('salary')))
check('остаток Игоря: сделка + доплата', abs(payouts.balance(1) - (400 + 400 + 4600)) < 0.05, str(payouts.balance(1)))
check('«выдано» доплата не меняет', payouts.paid(1) == 0.0)
row = db.query(SalaryPayout).filter(SalaryPayout.method == METHOD_MINIMUM, SalaryPayout.employee_id == 2).first()
check('у доплаты смена и расчёт в описании', row.shift_id == shift.id and '10 ч × 208.33' in row.comment, row.comment)

summary = ShiftReportService(db).build_summary(shift)
check('сводка смены: доплаты в зарплате смены', abs(summary['salary_total'] - (400 + 2800 + 4600 + 2083.33)) < 0.1
      and abs(summary['minimum'][1] - 4600) < 0.05, str(summary['salary_total']))

statement = {r['employee_id']: r for r in payouts.statement(get_moscow_time() - timedelta(days=2),
                                                            get_moscow_time() + timedelta(days=1))}
check('в ведомости доплата отдельно', abs(statement[2]['minimum'] - 2083.33) < 0.05, str(statement[2]['minimum']))

print('\n=== Повторно не доплачивается ===')
shift_minimum.apply(db, shift, get_moscow_time())
db.commit()
check('вторая запись не появилась', db.query(SalaryPayout).filter(SalaryPayout.method == METHOD_MINIMUM,
                                                                   SalaryPayout.shift_id == shift.id).count() == 2)

print('\n=== Условие «на участке не больше N человек» ===')
db.get(Employee, 2).min_shift_people = 2
db.commit()
shift = start(24, {1: 24, 2: 24, 3: 24})
shifts.close_shift(shift.id)
leave_all()
got = topups(shift.id)
check('трое на смене, у Петра «до 2» — без доплаты', 2 not in got, str(got))
check('у остальных условия нет — доплата есть', 1 in got and 3 in got, str(got))

print('\n=== Отмена доплаты ===')
fix = db.query(SalaryPayout).filter(SalaryPayout.method == METHOD_MINIMUM, SalaryPayout.employee_id == 1).first()
before = payouts.balance(1)
payouts.cancel(fix.id, pin='0000')
check('отменили — остаток уменьшился на доплату', abs(payouts.balance(1) - (before + fix.amount)) < 0.05,
      f'{payouts.balance(1)} / {before}')

db.close()
finish()
