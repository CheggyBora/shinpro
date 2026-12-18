"""
Наряд по фото машины — сторона цеха (docs/order_photo.md).

Телефон снял машину, сервер прочитал номер. Цех забирает «машину с
телефона» и скачивает снимок. Наряд создаёт приёмщик; снимок становится
обложкой — в наряде и во «Всё по машине». Закрыли окно — машина снимается.
Окно создания в новом виде — test_webui_orders_full.py.
"""
import _setup
from _setup import use_temp_db, check, finish

import io
import os

use_temp_db('arrivals_shop')
os.chdir(_setup.PROJECT_DIR)
_setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Service, WorkOrder
from services.shift_service import ShiftService
from services.sync_service import SyncService
from services.arrival_service import ArrivalService, cover_file, covers_dir

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.commit()
ShiftService(db).open_shift(cash_start=0)


def jpeg():
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', (640, 480), (60, 70, 80)).save(buffer, 'JPEG')
    return buffer.getvalue()


# Сервер подменяем: проверяем цех, а не сеть
server = {'arrivals': [{'id': 7, 'plate': 'А123ВВ777', 'directions': ['tire'],
                        'photo_id': 70, 'created_at': '2026-10-26T14:50:00'}],
          'done': [], 'downloads': 0}


def fake_photo(self, arrival_id):
    server['downloads'] += 1
    return jpeg()


SyncService.is_enabled = lambda self: True
SyncService.arrivals = lambda self: [a for a in server['arrivals']
                                     if a['id'] not in [d[0] for d in server['done']]]
SyncService.arrival_photo = fake_photo
SyncService.arrival_done = lambda self, arrival_id, order_local_id=None: server['done'].append(
    (arrival_id, order_local_id))

print('=== Включается отдельно у шинки и мойки ===')
from services import directions
check('по умолчанию выключено', directions.photo_directions(db) == [])
check('выключено — машины с телефона не забираем', ArrivalService(db).pending() == [])
directions.set_photo_on(db, 'wash', True)
check('мойка выключена — и фото мойки нет', directions.photo_directions(db) == [])
directions.set_photo_on(db, 'tire', True)
check('включили у шиномонтажа', directions.photo_directions(db) == ['tire'])
payload = SyncService(db)._collect_settings()
check('сервер узнаёт, где включено', payload['arrival_photo_tire'] == '1'
      and payload['arrival_photo_wash'] == '0')

print()
print('=== Забираем машину с телефона ===')
arrivals = ArrivalService(db).pending()
check('пришла одна машина с номером', len(arrivals) == 1 and arrivals[0]['plate'] == 'А123ВВ777')
check('снимок скачан в папку обложек', arrivals[0]['photo'] and os.path.exists(arrivals[0]['photo'])
      and os.path.dirname(arrivals[0]['photo']) == covers_dir())
ArrivalService(db).pending()
check('второй раз не качаем', server['downloads'] == 1)

print()
print('=== Наряд по машине с телефона ===')
from services import OrderService, EmployeeService
EmployeeService(db).register_employee(1)
EmployeeService(db).start_shift(1)
order = OrderService(db).create_order(arrivals[0]['plate'], 'R16', 'car', create_client=False, directions=['tire'])
ArrivalService(db).attach(order, arrivals[0]['photo'])
ArrivalService(db).done(arrivals[0]['id'], order.id)
check('снимок стал обложкой', cover_file(order) is not None and order.cover_path == f'order_{order.id}.jpg')
check('сервер узнал номер наряда', server['done'] == [(7, order.id)], str(server['done']))

print()
print('=== Не создали наряд — машина снята ===')
server['arrivals'].append({'id': 8, 'plate': 'К555КК77', 'directions': [], 'photo_id': 80,
                          'created_at': '2026-10-26T15:00:00'})
fresh = ArrivalService(db).pending()
check('пришла вторая', [a['id'] for a in fresh] == [8], str(fresh))
ArrivalService(db).done(8)
check('машина снята без наряда', server['done'][-1] == (8, None), str(server['done']))

print()
print('=== Всё по машине ===')
found, path = ArrivalService(db).latest_for_car(order.car_id)
check('последнее фото машины', found is not None and found.id == order.id and path == cover_file(order))

print()
print('=== Выключили у шиномонтажа ===')
directions.set_photo_on(db, 'tire', False)
check('обложка не видна', cover_file(order, db) is None and cover_file(order) is not None)
check('и во «Всё по машине» нет', ArrivalService(db).latest_for_car(order.car_id) == (None, None))
directions.set_photo_on(db, 'tire', True)
check('включили — снова видна', cover_file(order, db) is not None)

db.close()
finish()
