"""
Накопительная скидка клиента: +1% за каждую оплаченную сумму, не больше предела.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('client_discount')

from config import init_db, SessionLocal
from models import Client, Service, WorkOrder
from services import OrderService, EmployeeService, client_discount as cd
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
ShiftService(db).open_shift(open_posts=2)
emp = EmployeeService(db)
emp.register_employee(1)
emp.start_shift(1)
orders = OrderService(db)
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=10000.0, max_discount_percent=100))
db.add(Service(name='Балансировка', vehicle_type='car', price_r16=1000.0, max_discount_percent=6))
db.commit()
tire, balance = [db.query(Service).filter_by(name=n).one() for n in ('Шиномонтаж', 'Балансировка')]


def visit(plate='А123ВВ777', phone='79099018931', name='Андрей', total=None, **kw):
    order = orders.create_order(plate, 'R16', 'car', client_name=name, client_phone=phone, **kw)
    for service in (tire, balance):
        orders.add_service_to_order(order.id, service.id)
    if total is not None:
        order.status, order.total_amount = 'paid', total
        db.commit()
    return order


def percents(order):
    return [i.discount_percent for i in orders.get_order_items(order.id)]


def refused(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


print('=== Выключено — как раньше ===')
first = visit(total=9999)
check('имя и телефон — 5%', percents(first) == [5, 5] and cd.of_order(first) == 5, str(percents(first)))
client = db.query(Client).one()
visit(total=15000)
check('накопленное не действует', cd.state(db, client)['percent'] == 5 and cd.text(cd.state(db, client)) == 'скидка 5%')

print('\n=== Включено ===')
cd.set_on(db, True)
cd.save(db, 'step', '10 000')
cd.save(db, 'max', '8%')
info = cd.state(db, client)
check('оплатил 24 999 — 5 + 2 = 7%', info['percent'] == 7 and info['paid'] == 24999, str(info))
check('сколько до следующего процента', cd.text(info) == 'скидка 7%, до 8% — ещё 5 001 ₽', cd.text(info))
order = visit()
check('в новом наряде 7%, у услуги с пределом 6%', percents(order) == [7, 6], str(percents(order)))
orders.update_general_discount(order.id, 5)
check('общая меньше — действует скидка клиента', percents(order) == [7, 6], str(percents(order)))
orders.update_general_discount(order.id, 15)
check('общая больше — действует общая', percents(order) == [15, 6], str(percents(order)))
orders.update_general_discount(order.id, 0)

print('\n=== Предел, возврат, организация ===')
big = visit(total=500000)
check('больше предела не растёт', cd.state(db, client)['percent'] == 8 and cd.text(cd.state(db, client)) == 'скидка 8%')
check('открытый наряд не переписался', percents(order) == [7, 6])
big.refunded_amount = 500000
db.commit()
check('вернули деньги — не считаются', cd.state(db, client)['percent'] == 7, str(cd.state(db, client)))
big.refunded_amount, big.counterparty_uid = 0, 'firm'
db.commit()
check('платила организация — не считается', cd.state(db, client)['percent'] == 7)
big.counterparty_uid, big.is_deleted = None, True
db.commit()
check('удалённый наряд — не считается', cd.state(db, client)['percent'] == 7)

print('\n=== Без телефона, с нуля, старые наряды ===')
bare = visit('В222ВВ77', phone='79990001122', name=None, total=30000)
check('нет имени — начальной скидки нет', cd.of_order(bare) == 0)
other = db.query(Client).filter_by(phone='79990001122').one()
check('но накопленное его: 3%', cd.state(db, other)['percent'] == 3, str(cd.state(db, other)))
cd.save(db, 'start', '0')
check('начальная 0 — растёт с нуля: 2%', cd.state(db, client)['percent'] == 2)
late = orders.create_order('С333СС77', 'R16', 'car', create_client=False)
orders.add_service_to_order(late.id, tire.id)
orders.set_client(late.id, client_id=other.id)
check('клиента вписали потом — скидка встала', percents(late) == [3], str(percents(late)))
old = db.get(WorkOrder, order.id)
old.client_discount = None
check('наряд до обновления — прежние 5%', cd.of_order(old) == 5)

print('\n=== Настройки ===')
check('буквы, 0 ₽ и больше 100% — нельзя', refused(lambda: cd.save(db, 'step', 'много'))
      and refused(lambda: cd.save(db, 'step', '0')) and refused(lambda: cd.save(db, 'max', '101')))
check('начальная больше наибольшей — нельзя', refused(lambda: cd.save(db, 'start', '20')))
cd.save(db, 'start', '5')
check('наибольшая меньше начальной — нельзя', refused(lambda: cd.save(db, 'max', '3')))
cd.set_on(db, False)
cd.save(db, 'start', '12')
cd.set_on(db, True)
check('включили при начальной 12% — предел подтянулся', cd.rules(db)['max'] == 12, str(cd.rules(db)))
db.close()
finish()
