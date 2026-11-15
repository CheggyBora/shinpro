"""
Возврат по услугам, галочками (решение владельца 15.11.2026).

  · вернули одну услугу — сумма её, остальное в наряде остаётся;
  · зарплата снимается только за неё: у того, кто её делал, и
    администраторский процент с неё; остальным — как было;
  · списанное по ней — обратно на склад, дважды не возвращается;
  · вернули остальное — всё, наряд возвращён целиком;
  · ту же услугу второй раз не вернуть, без отметок — нельзя.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('refund_items')
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Service, Employee, SalaryTransaction, WorkOrderItem
from models.stock import GOODS, MATERIAL
from services import EmployeeService, OrderService, SalaryService, directions
from services.employee_role_service import EmployeeRoleService
from services.price_list_service import PriceListService
from services.shift_service import ShiftService
from services.stock_service import StockService

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
roles = EmployeeRoleService(db)
admin_role = next(r for r in roles.roles() if r.is_admin)
master_role = next(r for r in roles.roles() if r.title == 'Мастер')
ShiftService(db).open_shift(open_posts=1)
staff = EmployeeService(db)
MASTER, WASHER, ADMIN = 1, 2, 3
for n, role in ((MASTER, master_role), (WASHER, master_role), (ADMIN, admin_role)):
    staff.register_employee(n, role_id=role.id)
    staff.start_shift(n)
for e in db.query(Employee).all():
    e.salary_percent, e.wash_percent = 40, 30
db.query(Employee).get(ADMIN).admin_percent = 10
db.commit()

prices = PriceListService(db)
polish = prices.add_service('Полировка фар', direction='wash')[0]
polish.price_sedan = 1000
db.commit()
stock = StockService(db)
stock.set_enabled(True)
chem = stock.save_item(None, direction='wash', kind=MATERIAL, name='Паста', unit='шт',
                       price=100, quantity=10)
stock.set_material(polish.id, chem.id, 2)
scent = stock.save_item(None, direction='wash', kind=GOODS, name='Ароматизатор', price=300,
                        purchase_price=120, quantity=5)
goods = db.query(Service).filter(Service.name == 'Ароматизатор').first()

orders = OrderService(db)
order = orders.create_order('К200КК77', 'R16', 'car', create_client=False)
tire = orders.add_service_to_order(order.id, db.query(Service).filter_by(name='Шиномонтаж', vehicle_type='car').first().id)
orders.add_direction(order.id, 'wash', wash_class='sedan')
wash = orders.add_service_to_order(order.id, polish.id)
scent_line = orders.add_service_to_order(order.id, goods.id)
orders.set_order_masters(order.id, [MASTER])
orders.assign_wash(order.id, WASHER)
SalaryService(db).process_payment(order.id, 'cash', orders.calculate_total(order.id))
db.refresh(order)


def pay(employee_id):
    return round(sum(t.amount for t in db.query(SalaryTransaction).filter_by(
        work_order_id=order.id, employee_id=employee_id)), 2)


def qty(item):
    db.refresh(item)
    return item.quantity


before = {who: pay(who) for who in (MASTER, WASHER, ADMIN)}
check('оплачено 2000 + 1000 + 300', order.total_amount == 3300, str(order.total_amount))
check('паста и ароматизатор списаны', qty(chem) == 8 and qty(scent) == 4, f'{qty(chem)} {qty(scent)}')

print('=== Ошибки ===')
ok, message = orders.refund_order(order.id, items=[], reason='тест')
check('без отметок — нельзя', not ok and 'Отметьте' in message, message)

print('\n=== Вернули полировку ===')
ok, message = orders.refund_order(order.id, items=[wash.id], reason='не понравилось')
db.refresh(order)
check('возврат на её сумму — 1000', ok and order.refunded_amount == 1000, message)
check('строка отмечена «возвращено»', db.query(WorkOrderItem).get(wash.id).refunded
      and not db.query(WorkOrderItem).get(tire.id).refunded)
check('мастер шиномонтажа — как было', pay(MASTER) == before[MASTER], f'{pay(MASTER)} {before}')
check('мойщику сняли всё за полировку', pay(WASHER) == 0, str(pay(WASHER)))
check('администратору сняли 10% с 1000', pay(ADMIN) == round(before[ADMIN] - 100, 2),
      f'{pay(ADMIN)} {before}')
check('паста вернулась, ароматизатор — нет', qty(chem) == 10 and qty(scent) == 4,
      f'{qty(chem)} {qty(scent)}')
ok, message = orders.refund_order(order.id, items=[wash.id], reason='ещё раз')
check('ту же услугу второй раз не вернуть', not ok, message)
left = [line.id for line, _m in orders.refund_lines(order)]
check('к возврату остались шиномонтаж и ароматизатор', left == [tire.id, scent_line.id], str(left))

print('\n=== Вернули остальное ===')
ok, message = orders.refund_order(order.id, reason='остальное')
db.refresh(order)
check('возвращено всё 3300', ok and order.refunded_amount == 3300, message)
check('зарплата у всех 0', all(pay(w) == 0 for w in (MASTER, WASHER, ADMIN)),
      str([pay(w) for w in (MASTER, WASHER, ADMIN)]))
check('ароматизатор вернулся, паста второй раз — нет', qty(chem) == 10 and qty(scent) == 5,
      f'{qty(chem)} {qty(scent)}')
check('все строки отмечены', all(i.refunded for i in db.query(WorkOrderItem).filter_by(
    work_order_id=order.id)))

db.close()
finish()
