"""
Уровни тарифа в цеху (владелец 01.12.2026).

  · «Старт»: наряд без клиента (обезличен), сотрудники и зарплата — по
    нарядам или общим котлом; выдачи зарплаты и ведомости нет; раздела
    «Клиенты» нет;
  · «Стандарт»: клиенты, машина и история; наряд по фото номера;
  · «Бизнес»: выдача зарплаты и ведомость;
  · детейлинг: своё название направления и группы услуг.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('levels', real_tariff=True)
_setup.silence_dialogs()
import _plans  # noqa: E402 — только после пробной базы

from config import init_db, SessionLocal
from models import Service, SalaryTransaction, Client
from services import EmployeeService, OrderService, SalaryService, directions, tariff
from services.employee_role_service import EmployeeRoleService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.sync_service import SyncService
from webui import api as webapi, orders_api, staff_api, server as webserver
from webui.api import ApiError

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=4000, consumable_cost=300))
db.commit()
master_role = next(r for r in EmployeeRoleService(db).roles() if r.title == 'Мастер')
ShiftService(db).open_shift(open_posts=2)
staff = EmployeeService(db)
for n in (1, 2):
    staff.register_employee(n, role_id=master_role.id)
    staff.start_shift(n)
SettingsService(db).set('tire_assign_employees', '1')
_plans.connect(db)

COMMON = ['wash', 'shop', 'staff', 'salary']
STANDARD = COMMON + ['clients', 'plates', 'storage', 'booking', 'dashboard']
BUSINESS = STANDARD + ['stock', 'payouts', 'posts', 'paint', 'telegram', 'cabinet']
orders = OrderService(db)


def level(features, name):
    SyncService(db)._adopt_plan(_plans.plan(features, name=name))


def workers_edit(order):
    return any(block.get('workers_edit') for block in webapi._order_json(db, order)['blocks'])


def new_order(plate, **client):
    res = orders_api.create(dict({'plate': plate, 'directions': ['tire'], 'diameter': 'R16', 'performers': [1, 2]}, **client))
    db.expire_all()
    from models import WorkOrder
    return db.query(WorkOrder).get(res['id']) if isinstance(res, dict) and res.get('id') else None


def refused(fn):
    try:
        fn()
        return ''
    except (ApiError, ValueError) as e:
        return str(e)


print('=== Старт ===')
level(COMMON, 'Старт')
form = orders_api.create_form('А001АА77')
check('в окне наряда нет блока «Клиент»', form.get('clients') is False)
order = new_order('А001АА77', client_name='Иван', client_phone='+7 900 000-00-01')
check('наряд создан без клиента, даже если вписали телефон', order is not None and order.client_id is None)
check('клиентов в базе не появилось', db.query(Client).count() == 0)
check('искать клиентов нельзя', 'Клиенты' in refused(lambda: orders_api.client_search('Иван', 'А001АА77')))
titles = [s['title'] for s in webserver.nav_items()['sections']]
check('раздела «Клиенты» в шапке нет', 'Клиенты' not in titles, str(titles))
check('назначать сотрудников можно', workers_edit(order))
orders.add_service_to_order(order.id, 1)
SalaryService(db).process_payment(order.id, 'cash', orders.calculate_total(order.id))
check('зарплата начислена', db.query(SalaryTransaction).filter(SalaryTransaction.work_order_id == order.id).count() == 2)
state = staff_api.state() if hasattr(staff_api, 'state') else None
check('выдачи зарплаты и ведомости нет', 'Бизнес' in refused(lambda: staff_api.pay({'employee_id': 1, 'amount': 100}))
      or 'тариф' in refused(lambda: staff_api.pay({'employee_id': 1, 'amount': 100})).lower())
check('наряда по фото нет', not directions.photo_on(db, 'tire'))

print('\n=== Стандарт ===')
level(STANDARD, 'Стандарт')
form = orders_api.create_form('А002АА77')
check('в окне наряда есть «Клиент»', form.get('clients') is True)
order = new_order('А002АА77', client_name='Ольга', client_phone='+7 900 000-00-02')
check('клиент заведён и привязан', order is not None and order.client_id is not None)
check('«Клиенты» в шапке есть', 'Клиенты' in [s['title'] for s in webserver.nav_items()['sections']])
SettingsService(db).set('arrival_photo_tire', '1')
check('наряд по фото есть — без кабинета мастера', directions.photo_on(db, 'tire') and not tariff.allowed(db, 'master'))

print('\n=== Бизнес ===')
level(BUSINESS, 'Бизнес')
check('выдача зарплаты открыта', 'тариф' not in refused(lambda: staff_api.pay({'employee_id': 1, 'amount': 100})).lower())

print('\n=== Детейлинг: своё название направления и группы услуг ===')
SettingsService(db).set('direction_wash', '1')
check('по умолчанию — «Мойка»', directions.title(db, 'wash') == 'Мойка')
SettingsService(db).set('wash_title', '  Детейлинг ')
check('владелец назвал «Детейлинг»', directions.title(db, 'wash') == 'Детейлинг')
nav = webserver.nav_items()
check('в шапке — «Детейлинг»', any(d['key'] == 'wash' and d['title'] == 'Детейлинг' for d in nav['directions']),
      str([d['title'] for d in nav['directions']]))
for name, group in (('Полировка', 'Детейлинг'), ('Мойка кузова', 'Мойка'), ('Керамика', 'Детейлинг')):
    db.add(Service(name=name, vehicle_type='car', direction='wash', group_name=group, price_sedan=1000))
db.commit()
names = [(x['group'], x['name']) for x in webapi.service_buttons('wash')['services'] if x['group']]
groups = [g for g, _n in names]
check('в наряде услуги одной группы — вместе', groups[:2] == ['Детейлинг', 'Детейлинг'] and groups.count('Детейлинг') == 2, str(names))

db.close()
finish()
