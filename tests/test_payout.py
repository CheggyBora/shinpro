"""
Выдача зарплаты: остаток, PIN, аванс, ведомость.

Начислено и выдано — разные вещи. Начисление появляется само при
оплате наряда, выдача — когда деньги отдали. Остаток считается за всё
время работы, а не за месяц: иначе прошлый невыданный хвост потеряется
при смене периода.

К выдаче — только закрытые смены (владелец 25.12.2026): начисленное в
открытой смене видно отдельно и выдаётся после закрытия.

Выдать сверх остатка можно, но только осознанно: молча выданный аванс
через месяц превращается в вопрос «почему у него минус».
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('payout')

from datetime import timedelta

from config import init_db, SessionLocal
from models import Service, SalaryPayout, AuditLog, METHOD_CASH, METHOD_CARD
from services import (OrderService, SalaryService, EmployeeService,
                      PayoutService, PayoutError, AuthService)
from services.shift_service import ShiftService
from utils import get_moscow_time

init_db()
db = SessionLocal()

PIN = '0000'          # по умолчанию в программе именно такой

ShiftService(db).open_shift()
employees = EmployeeService(db)
employees.register_employee(1, 'Игорь')
employees.register_employee(2, 'Пётр')
employees.start_shift(1)
employees.start_shift(2)

db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000.0,
               consumable_cost=0.0))
db.commit()
service_id = db.query(Service).first().id

orders = OrderService(db)
salaries = SalaryService(db)
payouts = PayoutService(db)


def pay_order(plate, employee_ids):
    order = orders.create_order(plate, 'R16', 'car')
    orders.add_service_to_order(order.id, service_id)
    order.employee_ids = employee_ids
    db.commit()
    salaries.process_payment(order.id, 'cash', orders.calculate_total(order.id))
    return order


print('=== Пока ничего не выдано, остаток равен начисленному ===')
first = pay_order('А111АА77', '1')
second = pay_order('В222ВВ77', '1')

check('начислено 800', payouts.accrued(1) == 800.0, str(payouts.accrued(1)))
check('выдано ноль', payouts.paid(1) == 0.0)

print('\n=== Пока смена открыта, к выдаче ноль, начисленное видно отдельно ===')
check('к выдаче 0 в открытой смене', payouts.balance(1) == 0.0, str(payouts.balance(1)))
check('за открытую смену 800', payouts.summary(1)['shift'] == 800.0, str(payouts.summary(1)))
try:
    payouts.pay(1, 800, METHOD_CASH, pin=PIN)
    check('выдать открытую смену без «да» нельзя', False)
except PayoutError as e:
    check('выдать открытую смену без «да» нельзя', 'аванс' in str(e), str(e))
    check('в отказе сказано про открытую смену', 'открытую смену начислено 800' in str(e), str(e))

shifts = ShiftService(db)
shifts.close_shift(shifts.get_current_shift().id)
shifts.open_shift()
check('смену закрыли — 800 к выдаче', payouts.balance(1) == 800.0, str(payouts.balance(1)))
check('в новой смене пока ничего', payouts.summary(1)['shift'] == 0.0, str(payouts.summary(1)))
check('остаток 800', payouts.balance(1) == 800.0, str(payouts.balance(1)))

print('\n=== Без верного PIN не выдаётся ===')
try:
    payouts.pay(1, 500, METHOD_CASH, pin='9999')
    check('чужой PIN не пускает', False)
except PayoutError as e:
    check('чужой PIN не пускает', 'PIN' in str(e), str(e))

check('запись о выдаче не появилась', db.query(SalaryPayout).count() == 0)
check('неверный PIN попал в журнал',
      db.query(AuditLog).filter(AuditLog.action == 'auth.pin_failed').count() == 1)

print('\n=== Выдача наличными ===')
payout = payouts.pay(1, 500, METHOD_CASH, pin=PIN)
check('выдача записана', payout.id is not None)
check('способ — наличные', payout.method == METHOD_CASH)
check('не помечена авансом', payout.is_advance is False)
check('остаток уменьшился до 300', payouts.balance(1) == 300.0,
      str(payouts.balance(1)))
check('выдача попала в журнал',
      db.query(AuditLog).filter(AuditLog.action == 'salary.payout').count() == 1)

print('\n=== Сумма должна быть числом больше нуля ===')
for bad in (0, -100, 'много'):
    try:
        payouts.pay(1, bad, METHOD_CASH, pin=PIN)
        check(f'«{bad}» не принимается', False)
    except PayoutError:
        check(f'«{bad}» не принимается', True)

print('\n=== Способ выплаты только из списка ===')
try:
    payouts.pay(1, 100, 'крипта', pin=PIN)
    check('неизвестный способ отвергнут', False)
except PayoutError as e:
    check('неизвестный способ отвергнут', 'способ' in str(e).lower(), str(e))

print('\n=== Аванс: молча не выдаётся, с подтверждением — да ===')
try:
    payouts.pay(1, 1000, METHOD_CARD, pin=PIN)
    check('без подтверждения аванс не выдаётся', False)
except PayoutError as e:
    check('без подтверждения аванс не выдаётся', 'аванс' in str(e), str(e))
    check('в отказе названа сумма к выдаче', '300' in str(e), str(e))

advance = payouts.pay(1, 1000, METHOD_CARD, pin=PIN, allow_advance=True)
check('аванс выдан', advance.id is not None)
check('помечен как аванс', advance.is_advance is True)
check('остаток ушёл в минус', payouts.balance(1) == -700.0,
      str(payouts.balance(1)))

print('\n=== Выплата из дашборда PIN не требует ===')
from_dashboard = payouts.pay(2, 300, METHOD_CARD, source='dashboard',
                             server_id=77, allow_advance=True)
check('выдача с сервера записана', from_dashboard.source == 'dashboard')
check('номер на сервере сохранён', from_dashboard.server_id == 77)
# Петру пока ничего не начисляли — значит, эти 300 ушли авансом
check('остаток Петра ушёл в минус на выданное', payouts.balance(2) == -300.0,
      str(payouts.balance(2)))
check('выдача помечена авансом', from_dashboard.is_advance is True)

print('\n=== Удалённый наряд не приносит начислений ===')
third = pay_order('С333СС77', '2')
check('наряд в открытой смене не меняет остаток Петра', payouts.balance(2) == -300.0, str(payouts.balance(2)))
before = payouts.accrued(2)
third.is_deleted = True
db.commit()
check('начисление по удалённому наряду не считается',
      payouts.accrued(2) == before - 400.0,
      f'{payouts.accrued(2)} против {before}')

print('\n=== Отмена выдачи ===')
try:
    payouts.cancel(advance.id, pin='1234')
    check('без PIN отменить нельзя', False)
except PayoutError:
    check('без PIN отменить нельзя', True)

payouts.cancel(advance.id, pin=PIN)
check('запись помечена отменённой, а не удалена: номер не займёт следующая',
      db.query(SalaryPayout).filter(SalaryPayout.id == advance.id).first().cancelled_at is not None)
check('отменённой нет в истории', advance.id not in [p.id for p in payouts.history(1)])
check('остаток вернулся к 300', payouts.balance(1) == 300.0,
      str(payouts.balance(1)))
check('отмена попала в журнал',
      db.query(AuditLog).filter(
          AuditLog.action == 'salary.payout_cancel').count() == 1)

print('\n=== Остатки по всем сотрудникам ===')
everyone = {row['employee_id']: row for row in payouts.everyone()}
check('в списке оба сотрудника', sorted(everyone) == [1, 2], str(sorted(everyone)))
check('имя показано', everyone[1]['title'] == 'Игорь (№1)', everyone[1]['title'])
check('остаток Игоря 300', everyone[1]['balance'] == 300.0,
      str(everyone[1]['balance']))

print('\n=== Ведомость за период ===')
today = get_moscow_time()
statement = {row['employee_id']: row
             for row in payouts.statement(today - timedelta(days=1),
                                          today + timedelta(days=1))}

check('в ведомости оба', sorted(statement) == [1, 2], str(sorted(statement)))
check('у Игоря начислено 800', statement[1]['accrued'] == 800.0,
      str(statement[1]['accrued']))
check('у Игоря выдано 500 наличными', statement[1]['cash'] == 500.0,
      str(statement[1]['cash']))
check('картой у Игоря ноль — аванс отменили', statement[1]['card'] == 0.0,
      str(statement[1]['card']))
check('у Петра выдано картой 300', statement[2]['card'] == 300.0,
      str(statement[2]['card']))
check('в строке лежат сами выдачи', len(statement[1]['payouts']) == 1)

old = payouts.statement(today - timedelta(days=30), today - timedelta(days=10))
check('за прошлый период ведомость пустая', old == [], str(old))

print('\n=== Корректировка: меняет остаток, касса не трогается ===')
from models import CashOrder, METHOD_CORRECTION
from services import control_service
orders_before = db.query(CashOrder).count()
for bad, why in ((('0', 'ошибка'), 'нулём'), (('100', '  '), 'причину'), (('сто', 'ошибка'), 'числом')):
    try:
        payouts.correct(1, bad[0], bad[1], pin=PIN)
        check(f'корректировка «{bad[0]}» не принимается', False)
    except PayoutError as e:
        check(f'корректировка «{bad[0]}»/«{bad[1]}» — «{why}»', why in str(e), str(e))
try:
    payouts.correct(1, 100, 'ошибка', pin='9999')
    check('без PIN корректировки нет', False)
except PayoutError as e:
    check('без PIN корректировки нет', 'PIN' in str(e), str(e))

plus = payouts.correct(1, 250.5, 'двойной расчёт смены', pin=PIN)
check('плюс 250,50 — остаток вырос', payouts.balance(1) == 550.5, str(payouts.balance(1)))
check('выдано не изменилось', payouts.paid(1) == 500.0, str(payouts.paid(1)))
check('в сводке видна корректировка +250,50', payouts.summary(1)['correction'] == 250.5, str(payouts.summary(1)))
minus = payouts.correct(1, -50, 'штраф за опоздание', pin=PIN)
check('минус 50 — удержали', payouts.balance(1) == 500.5 and payouts.summary(1)['correction'] == 200.5,
      str(payouts.summary(1)))
check('кассовых ордеров корректировка не создаёт', db.query(CashOrder).count() == orders_before)
check('хранится как выдача со знаком выдачи', plus.method == METHOD_CORRECTION and plus.amount == -250.5
      and plus.comment == 'двойной расчёт смены')
check('в журнале действий', db.query(AuditLog).filter(AuditLog.action == 'salary.correction').count() == 2)

statement = {row['employee_id']: row for row in payouts.statement(today - timedelta(days=1), today + timedelta(days=1))}
check('в ведомости корректировка отдельно', statement[1]['correction'] == 200.5 and statement[1]['paid'] == 500.0
      and len(statement[1]['corrections']) == 2, str(statement[1]))
report = control_service.control(db, today - timedelta(days=1), today + timedelta(days=1))
check('в «Контроле» обе корректировки с причиной',
      [(r['amount'], r['reason']) for r in report['salary']] == [(250.5, 'двойной расчёт смены'), (-50.0, 'штраф за опоздание')],
      str(report['salary']))
text = '\n'.join(control_service.lines(report))
check('и в сводке смены строкой', 'корректировка зарплаты: Игорь (№1) +250.50 ₽ — двойной расчёт смены' in text, text)

payouts.cancel(minus.id, pin=PIN)
check('отменили удержание — остаток прежний', payouts.balance(1) == 550.5, str(payouts.balance(1)))
print('\n=== Корректировка от владельца с сервера ===')
from services.sync_service import SyncService
before = payouts.balance(1)
item = {'server_id': 501, 'employee_local_id': 1, 'amount': before, 'method': 'correction',  # знак выдачи: убрать остаток 550,50
        'comment': 'обнулить остаток'}
acks = SyncService(db).apply_payouts([item])
check('принята без PIN', acks['payouts'][0]['accepted'], str(acks))
check('остаток обнулился', payouts.balance(1) == 0.0, str(payouts.balance(1)))
again = SyncService(db).apply_payouts([item])
check('пришла второй раз — не задвоилась', again['payouts'][0]['accepted'] and payouts.balance(1) == 0.0
      and db.query(SalaryPayout).filter(SalaryPayout.server_id == 501).count() == 1, str(payouts.balance(1)))
fix = db.query(SalaryPayout).filter(SalaryPayout.server_id == 501).first()
check('помечена «из дашборда», с причиной', fix.source == 'dashboard' and fix.method == 'correction'
      and fix.comment == 'обнулить остаток')
payouts.cancel(fix.id, pin=PIN)

check('отменённой в «Контроле» нет',
      len(control_service.control(db, today - timedelta(days=1), today + timedelta(days=1))['salary']) == 1)

db.close()
finish()
