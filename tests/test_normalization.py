"""Госномера и телефоны приводятся к единому виду."""
import _setup
from _setup import check, finish, use_temp_db

use_temp_db('normalization')

from utils import normalize_plate, normalize_phone, format_phone


def eq(fn, arg, expected):
    got = fn(arg)
    check(f'{fn.__name__}({arg!r}) -> {expected!r}', got == expected, f'получено {got!r}')


print('=== Госномера ===')
eq(normalize_plate, 'А123ВВ777', 'А123ВВ777')
eq(normalize_plate, 'а123вв777', 'А123ВВ777')      # нижний регистр
eq(normalize_plate, ' А123 ВВ 777 ', 'А123ВВ777')  # пробелы
eq(normalize_plate, 'А123ВВ-777', 'А123ВВ777')     # дефис
eq(normalize_plate, 'A123BB777', 'А123ВВ777')      # латиница
eq(normalize_plate, 'a123bb777', 'А123ВВ777')
eq(normalize_plate, 'K900OP99', 'К900ОР99')        # латинские K, O, P
# Как пишут клиенты (владелец 04.12.2026): ноль в регионе, «О» вместо нуля, RUS, длинное тире
eq(normalize_plate, 'а123вв077', 'А123ВВ77')
eq(normalize_plate, 'A 123 BB – 077', 'А123ВВ77')
eq(normalize_plate, 'АО12ВВ77', 'А012ВВ77')
eq(normalize_plate, 'А123В077', 'А123ВО77')
eq(normalize_plate, 'a123bb777rus', 'А123ВВ777')
eq(normalize_plate, 'А123ВВ07', 'А123ВВ07')        # регион 07 — настоящий
eq(normalize_plate, 'АО100077', 'АО100077')        # прицеп — не опечатка
eq(normalize_plate, 'АО12377', 'АО12377')          # такси
eq(normalize_plate, '0123АВ01', '0123АВ01')        # Таджикистан
eq(normalize_plate, 'А123ВВ0', 'А123ВВ0')          # набран не до конца
eq(normalize_plate, '', '')
eq(normalize_plate, None, '')

# Разные написания одного номера должны давать ровно один результат
variants = ['А123ВВ777', 'а123вв777', 'A123BB777', 'a123 bb 777', ' А123ВВ-777 ']
check('все написания номера дают один результат',
      len({normalize_plate(v) for v in variants}) == 1,
      str({normalize_plate(v) for v in variants}))

print('\n=== Телефоны ===')
eq(normalize_phone, '+7 (909) 901-89-31', '79099018931')
eq(normalize_phone, '8 909 901 89 31', '79099018931')  # восьмёрка -> семёрка
eq(normalize_phone, '9099018931', '79099018931')       # без кода страны
eq(normalize_phone, '79099018931', '79099018931')
eq(normalize_phone, '', '')
eq(normalize_phone, None, '')

pvariants = ['+7 (909) 901-89-31', '8 909 901 89 31', '89099018931', '9099018931']
check('все написания телефона дают один результат',
      len({normalize_phone(v) for v in pvariants}) == 1,
      str({normalize_phone(v) for v in pvariants}))

print('\n=== Показ телефона человеку ===')
eq(format_phone, '89099018931', '+7 (909) 901-89-31')
eq(format_phone, '79099018931', '+7 (909) 901-89-31')

print('\n=== Номера, сохранённые раньше как набрали ===')
from config import SessionLocal, init_db
from init_data import tidy_plates
from models import Car, Client, TireStorage, WorkOrder
from services.order_service import OrderService
from services.sync_service import SyncService
from webui import storage_api
init_db()
db = SessionLocal()
owner = Client(name='Пётр', phone='79005554433')
db.add(owner)
db.flush()
lone, main, twin = (Car(license_plate='Е111ЕЕ077'), Car(license_plate='Т222ТТ77', vehicle_type='suv'),
                    Car(license_plate='Т222ТТ-77', client_id=owner.id, brand='BMW'))
db.add_all([lone, main, twin, Car(license_plate='МАГАЗИН')])
db.flush()
first = WorkOrder(car_id=main.id, status='paid', wheel_diameter='R17', vehicle_type='suv')
second = WorkOrder(car_id=twin.id, client_id=owner.id, status='paid', wheel_diameter='R17', vehicle_type='suv')
db.add_all([first, second, TireStorage(car_number='T222TT-77', storage_type='Шины', diameter='R17', price=5000, status='stored'),
            TireStorage(car_number='К333КК77', storage_type='Шины', diameter='R16', price=5000, status='stored', client_phone='79001112233')])
db.commit()
main_id = main.id
tidy_plates(db)
plates = sorted(p for (p,) in db.query(Car.license_plate))
check('двойники слиты, номера — к одному виду', plates == ['Е111ЕЕ77', 'МАГАЗИН', 'Т222ТТ77'], str(plates))
car = db.query(Car).filter(Car.license_plate == 'Т222ТТ77').one()
check('история обеих машин — у одной', db.query(WorkOrder).filter(WorkOrder.car_id == car.id).count() == 2 and car.id == main_id)
check('владелец и марка перешли', car.client_id == owner.id and car.brand == 'BMW' and car.vehicle_type == 'suv')
tidy_plates(db)
check('второй запуск ничего не меняет', sorted(p for (p,) in db.query(Car.license_plate)) == plates)

print('\n=== Записали как попало — история и хранение подтянулись ===')
for typed in ('т222тт-77', 't222tt 077', 'T222TT77RUS'):
    found = OrderService(db).get_car_by_license_plate(typed)
    check(f'наряд «{typed}» — та же машина и клиент', found is not None and found.id == car.id and found.client_id == owner.id)
    check(f'хранение «{typed}» — комплект найден',
          len(storage_api.lookup(typed).get('history') or []) == 1, str(storage_api.lookup(typed)))
sets = {row['license_plate']: row for row in SyncService(db)._collect_storage()}
check('комплект уходит на сервер с хозяином', sets['Т222ТТ77']['client_local_id'] == owner.id, str(sets))
check('нет клиента — уходит телефон с приёмки', sets['К333КК77']['client_phone'] == '79001112233'
      and sets['К333КК77']['client_local_id'] is None)
db.close()

finish()
