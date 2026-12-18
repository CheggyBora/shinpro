"""
С чистого листа, хранение — из старой программы (владелец 04.12.2026).

  · рядом с программой папка «старая» с tire_shop.db — находим;
  · стираются наряды, смены, касса, клиенты, записи, задачи; сотрудники,
    прайс и настройки остаются;
  · комплекты приезжают с прежними номерами (они на наклейках), хозяином,
    телефоном и сроком; старые наряды не приезжают;
  · сервер не разрешил или копия не ушла — ничего не стёрто;
  · номер удалённого наряда следующему не достаётся.
"""
import os
import sqlite3
import tempfile

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('start_over')

from config import init_db, SessionLocal
from models import (CalendarTask, Car, Client, Employee, Service, Settings, Shift, TireStorage, WorkOrder)
from services import OrderService, cloud_backup, old_storage, start_over
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
db.add_all([Employee(name='Марат', salary_percent=40), Service(name='Шиномонтаж', vehicle_type='all', price_r16=500),
            Settings(key='company_name', value='РИФ')])
db.commit()

print('=== Номер удалённого наряда не повторяется ===')
orders = OrderService(db)
orders.create_order('А111АА77', 'R16', 'car', client_name='Анна', client_phone='+79990000001')
second = orders.create_order('В222ВВ77', 'R16', 'car', create_client=False).id
check('удалили последний', orders.hard_delete_unpaid_order(second)[0])
third = orders.create_order('С333СС77', 'R16', 'car', create_client=False).id
check('новому — следующий номер', (second, third) == (2, 3), f'{second} {third}')

print('=== Старая программа ===')
folder = tempfile.mkdtemp()
os.mkdir(os.path.join(folder, 'старая'))
old_path = os.path.join(folder, 'старая', 'tire_shop.db')
old = sqlite3.connect(old_path)
old.execute('PRAGMA journal_mode=WAL')
old.executescript("""
create table clients (id integer primary key, name text, phone text);
create table cars (id integer primary key, license_plate text);
create table work_orders (id integer primary key, car_id int, client_id int);
create table tire_storage (id integer primary key, car_number text, driver_license text, storage_type text,
  diameter text, brand text, damage text, wear text, comments text, wheel_type text, price float, status text,
  work_order_id int, accepted_date text, released_date text, created_at text);
insert into clients values (1, 'Пётр', '8 999 000-00-02'), (2, 'Хранение (К555КК77)', null);
insert into cars values (1, 'к555кк 077'), (2, 'М666ММ77');
insert into work_orders values (10, 1, 1), (11, 2, 2);
insert into tire_storage values (7, 'K555KK77', '77 00', 'Шины', 'R17', 'Nokian', null, null, null, null, 5000, 'stored',
  10, '2026-11-16 14:34:30.000000', null, '2026-11-16 14:34:30');
insert into tire_storage values (12, 'М666ММ77', null, 'Шины с дисками', 'R18', null, null, null, 'царапина', 'Литые', 5000,
  'stored', 11, '2026-11-20 10:00:00.000000', null, null);
insert into tire_storage values (13, 'Х777ХХ77', null, 'Шины', 'R16', null, null, null, null, null, 4000, 'released',
  null, '2026-04-01 10:00:00.000000', '2026-10-01 10:00:00.000000', null);
""")
old.commit()        # база открыта: последние записи ещё в журнале -wal
check('нашли рядом с программой', start_over.find(folder) == old_path)
check('нет папки — нечего предлагать', start_over.find(tempfile.mkdtemp()) is None)
info = old_storage.summary(old_path)
check('видно, сколько комплектов', (info['stored'], info['released'], info['last']) == (2, 1, '20.11.2026'), str(info))

print('=== Отказ — ничего не стёрто ===')
sent = []
cloud_backup.upload = lambda path, force=False: sent.append('копия')


def refuse(method, path, payload=None):
    raise ValueError('не разрешена')


try:
    start_over.run(db, old_path, call=refuse)
    check('сервер отказал — ошибка', False)
except ValueError:
    check('сервер отказал — ошибка', True)
check('наряды на месте', db.query(WorkOrder).count() == 2)

print('=== Чистый лист ===')
ShiftService(db).open_shift()
res = start_over.run(db, old_path, call=lambda method, path, payload=None: sent.append(path))
check('сначала копия, потом сервер', sent[-2:] == ['копия', '/sync/start-over'], str(sent))
check('нарядов, смен, задач нет', not any(db.query(m).count() for m in (WorkOrder, Shift, CalendarTask)))
check('сотрудники, прайс, настройки остались', db.query(Employee).count() == 1 and db.query(Service).count() >= 1
      and db.query(Settings).filter_by(key='company_name').first().value == 'РИФ')
check('перенесли', (res['moved'], res['stored'], res['renumbered']) == (3, 2, 0), str(res))
first = db.get(TireStorage, 7)
check('номер комплекта прежний, хозяин по наряду старой базы', first is not None and first.client_name == 'Пётр'
      and first.client_phone == '79990000002' and first.car_number == 'К555КК77', str(first and vars(first)))
check('срок посчитан от приёмки', first.expires_at and first.expires_at.year == 2027, str(first.expires_at))
check('служебный клиент — не хозяин', db.get(TireStorage, 12).client_name is None)
check('клиент и машина заведены', db.query(Client).count() == 1
      and db.query(Car).filter_by(license_plate='К555КК77').first().client_id == first.client_id)
check('повторный перенос ничего не двоит', old_storage.take(db, old_path)['moved'] == 0 and db.query(TireStorage).count() == 3)
check('наряды снова с №1', OrderService(db).create_order('А111АА77', 'R16', 'car', create_client=False).id == 1)

print('=== Только кнопкой в настройках, под ПИН (владелец 18.12.2026) ===')
main_src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'main.py'), encoding='utf-8').read()
check('при запуске старую базу не ищем', 'start_over' not in main_src.replace('# Старую базу', ''))
check('окна-вопроса при запуске больше нет', not hasattr(start_over, 'offer'))
from webui import settings_api
from webui.api import ApiError
from services.sync_service import SyncService
_find = start_over.find
start_over.find = lambda app_dir=None: _find(folder)
try:
    settings_api.old_base('чужой')
    check('без ПИН — нельзя', False)
except ApiError:
    check('без ПИН — нельзя', True)
KEY = settings_api.login('0000')['key']
got = settings_api.old_base(KEY)
check('кнопка «Найти»: что в старой базе', got['found'] and got['stored'] == 2 and got['released'] == 1, str(got))
got = settings_api.old_base_take(KEY)
check('«Взять хранение» — только недостающее', got['message'] == 'Добавлено комплектов: 0, уже были: 3', str(got))
SyncService._call = lambda self, method, path, payload=None, **kw: {'allowed': False}
try:
    settings_api.old_base_start_over(KEY)
    check('чистый лист без разрешения сервера — отказ', False)
except ApiError as e:
    check('чистый лист без разрешения сервера — отказ', 'не разрешил' in str(e), str(e))
check('ничего не стёрто', SessionLocal().query(TireStorage).count() == 3)

old.close()
start_over.put_away(old_path)
check('сделано — больше не спросит', start_over.find(folder) is None)
check('кнопка «Найти»: старой базы нет', settings_api.old_base(KEY) == {'found': False})
db.close()
finish()
