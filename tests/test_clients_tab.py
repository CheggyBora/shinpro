"""
Машины клиента: правка, добавление, удаление и открепление (ClientService).

Экраны — в новом виде (test_webui_clients.py); старые экраны убраны 18.12.2026.
"""
import _setup
from _setup import use_temp_db, check, finish

import os

use_temp_db('clients_tab')
os.chdir(_setup.PROJECT_DIR)

from config import init_db, SessionLocal
from init_data import initialize_data
from models import Service, Client, Car
from services import OrderService, SalaryService, EmployeeService, ClientService
from services.shift_service import ShiftService

init_db()
initialize_data()

db = SessionLocal()
ShiftService(db).open_shift(open_posts=2)
emp = EmployeeService(db)
emp.register_employee(1)
emp.start_shift(1)

service = db.query(Service).filter(Service.name == 'Шиномонтаж').first()
order_service = OrderService(db)
order = order_service.create_order('А123ВВ777', 'R16', 'car',
                                   client_name='Андрей', client_phone='79099018931')
order_service.add_service_to_order(order.id, service.id)
SalaryService(db).process_payment(order.id, 'cash', order_service.calculate_total(order.id))
order_service.create_order('К900ОР99', 'R17', 'suv', client_phone='79099018931')
client_service = ClientService(db)
client = client_service.find_by_phone('79099018931')
check('клиент заведён из наряда', client is not None and client.name == 'Андрей')

print('\n=== Правка данных автомобиля ===')
client_service.update_car('А123ВВ777', vehicle_type='suv', wheel_diameter='R18',
                          wheels_assembled=True)
car = client_service.get_car('А123ВВ777')
check('тип транспорта изменён', car.vehicle_type == 'suv', car.vehicle_type)
check('диаметр изменён', car.wheel_diameter == 'R18', car.wheel_diameter)
check('колёса в сборе отмечены', car.wheels_assembled is True)

print('\n=== Добавление автомобиля ===')
client_service.attach_car('м777мм199', client.id)
plates = [c.license_plate for c in client_service.get_client_cars(client.id)]
check('машина добавлена и нормализована', 'М777ММ199' in plates, str(plates))
check('теперь три машины', len(plates) == 3, str(plates))

print('\n=== Удаление и открепление ===')
client_service.delete_car('М777ММ199')
check('машина без нарядов удаляется',
      len(client_service.get_client_cars(client.id)) == 2)

try:
    client_service.delete_car('А123ВВ777')  # по ней есть наряд
    check('машину с историей удалить нельзя', False, 'удалилась')
except ValueError as e:
    check('машину с историей удалить нельзя', True, str(e))

check('количество нарядов по машине видно',
      client_service.count_car_orders('А123ВВ777') == 1,
      str(client_service.count_car_orders('А123ВВ777')))

client_service.detach_car('К900ОР99')
check('открепление оставляет машину в базе',
      client_service.get_car('К900ОР99') is not None)
check('у клиента осталась одна машина',
      len(client_service.get_client_cars(client.id)) == 1,
      str([c.license_plate for c in client_service.get_client_cars(client.id)]))

db.close()
finish()
