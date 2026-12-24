"""
Минимум за смену (решение владельца 25.12.2026).

Смена с 9 до 9 — это 24 часа. У сотрудника в карточке «Минимум за смену»,
например 5 000 ₽: значит, час стоит 5 000 / 24. При закрытии смены:

* по часам: отработанные часы × цена часа (10 ч × 208,33 = 2 083,33 ₽);
* сделка (начислено с нарядов) больше — получает сделку;
* меньше — получает по часам: доплата — разница сверху.

Условие из карточки «если на смене не больше N человек»: считаем людей
того же участка (шиномонтаж отдельно, мойка отдельно), кто был на смене.
Больше — минимума нет, только сделка.

Доплата хранится как выплата со знаком выдачи (как корректировка):
−1 800 = +1 800 сотруднику. Так она сама уходит на сервер, в дашборд и в
телефон, и входит в остаток к выдаче.
"""
from sqlalchemy import func

from models import Employee, WorkShift, SalaryTransaction, WorkOrder, SalaryPayout, METHOD_MINIMUM
from utils import as_naive

KEY = 'shift_minimum'          # общий выключатель точки, по умолчанию выключено


def enabled(db):
    from services.settings_service import SettingsService
    return SettingsService(db).get(KEY, '0') == '1'

HOURS = 24.0


def _hours(db, employee_id, start, end):
    """Сколько человек был на смене: отметки «Кто на смене» внутри окна смены."""
    total = 0.0
    for ws in db.query(WorkShift).filter(WorkShift.employee_id == employee_id).all():
        came = max(as_naive(ws.start_time), start) if ws.start_time else start
        left = min(as_naive(ws.end_time), end) if ws.end_time else end
        if left > came:
            total += (left - came).total_seconds() / 3600
    return min(round(total, 2), HOURS)


def _place(db, emp):
    from services.employee_role_service import EmployeeRoleService
    if EmployeeRoleService(db).is_admin(emp):
        return 'admin'
    return emp.place or 'both'


def _same_place(a, b):
    if 'admin' in (a, b):
        return a == b
    return a == b or 'both' in (a, b)


def plan(db, shift, end):
    """Кому сколько доплатить: {employee_id: {...}}; без записи в базу."""
    start = as_naive(shift.start_time)
    end = as_naive(end)
    people = [e for e in db.query(Employee).all() if _hours(db, e.id, start, end) > 0]
    result = {}
    for emp in db.query(Employee).filter(Employee.min_shift_pay > 0).all():
        hours = _hours(db, emp.id, start, end)
        if hours <= 0:
            continue
        place = _place(db, emp)
        crowd = sum(1 for other in people if _same_place(place, _place(db, other)))
        deal = round(float(db.query(func.sum(SalaryTransaction.amount)).join(
            WorkOrder, SalaryTransaction.work_order_id == WorkOrder.id).filter(
            SalaryTransaction.employee_id == emp.id, WorkOrder.shift_id == shift.id,
            WorkOrder.is_deleted.is_(False)).scalar() or 0.0), 2)
        minimum = float(emp.min_shift_pay)
        rate = minimum / HOURS
        guarantee = round(rate * hours, 2)
        limit = emp.min_shift_people
        row = {'employee': emp, 'hours': hours, 'people': crowd, 'deal': deal, 'minimum': minimum,
               'rate': round(rate, 2), 'guarantee': guarantee, 'topup': 0.0, 'why': ''}
        if limit and crowd > limit:
            row['why'] = f'на смене {crowd} чел., минимум — до {limit}'
        elif deal >= guarantee:
            row['why'] = 'сделка больше'
        else:
            row['topup'] = round(guarantee - deal, 2)
        result[emp.id] = row
    return result


def apply(db, shift, end):
    """Записать доплаты при закрытии смены (без commit — одной записью с закрытием)."""
    if not enabled(db):
        return {}
    rows = plan(db, shift, end)
    already = {p.employee_id for p in db.query(SalaryPayout).filter(
        SalaryPayout.method == METHOD_MINIMUM, SalaryPayout.shift_id == shift.id,
        SalaryPayout.cancelled_at.is_(None)).all()}
    for employee_id, row in rows.items():
        if row['topup'] < 0.01 or employee_id in already:
            continue
        db.add(SalaryPayout(
            employee_id=employee_id, amount=-row['topup'], method=METHOD_MINIMUM, paid_at=end,
            shift_id=shift.id, is_advance=False, source='shop',
            comment=(f"доплата до минимума, смена №{shift.id}: {row['hours']:g} ч × {row['rate']:.2f} ₽ = "
                     f"{row['guarantee']:.2f} ₽, сделка {row['deal']:.2f} ₽")))
    return rows


def of_shift(db, shift_id):
    """Доплаты закрытой смены: {employee_id: сумма в пользу сотрудника}."""
    out = {}
    for p in db.query(SalaryPayout).filter(SalaryPayout.method == METHOD_MINIMUM,
                                           SalaryPayout.shift_id == shift_id,
                                           SalaryPayout.cancelled_at.is_(None)).all():
        out[p.employee_id] = round(out.get(p.employee_id, 0.0) - p.amount, 2)
    return out
