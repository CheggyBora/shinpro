"""
Запись держит свой пост (решение владельца 02.12.2026).

  · запись, ставшая нарядом, встаёт на свой пост (где её рисует «График
    постов»); там ещё доделывают — на свободный, где успеет до чужой
    записи; нет такого — всё равно на свой, за машиной;
  · машина с улицы встаёт на пост, только если успевает до ближайшей
    записи на нём: «в 11:00 на 40 минут — да, на 15 перед записью в 12:00 —
    да, больше — нет»;
  · вручную на пост, где не успеет до записи, не поставить; в наряде —
    предупреждение «не успеете».
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('post_reservation')

from datetime import datetime, time, timedelta

import utils
NOW = datetime.combine(datetime.now().date(), time(11, 40))
utils.get_moscow_time = lambda: NOW

from config import init_db, SessionLocal
from models import Appointment, Service
from services import EmployeeService, OrderService
from services.live_queue_service import LiveQueueService, QueueError
from services.settings_service import SettingsService
from services.shift_service import ShiftService

init_db()
db = SessionLocal()
s = SettingsService(db)
s.set('tire_posts_enabled', '1')
s.set('order_base_minutes', '10')
s.set('tire_work_opens_at', '08:00')
s.set('tire_work_closes_at', '22:00')
ShiftService(db).open_shift(open_posts=2)
EmployeeService(db).register_employee(1, name='Иван')
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000, duration_minutes=40))
db.commit()
queue = LiveQueueService(db)
orders = OrderService(db)


def booking(plate, hour, column, minutes=60):
    row = Appointment(scheduled_at=NOW.replace(hour=hour, minute=0), duration_minutes=minutes,
                      license_plate=plate, client_name='Клиент', client_phone='79160000000',
                      wheel_diameter='R16', wheels_assembled=True, post_column=column,
                      status=Appointment.STATUS_SCHEDULED, direction='tire')
    db.add(row)
    db.commit()
    return row


print('=== Запись на Посту 1 в 12:00 (сейчас 11:40) ===')
b1 = booking('Е100ЕЕ77', 12, 0)
check('запись — на Посту 1', queue.booking_post(b1) == 1)
check('на 15 минут до записи — успевает', queue.fits(1, 15)[0])
check('на 40 минут — нет', not queue.fits(1, 40)[0])
check('с улицы — на свободный пост, где успеет: Пост 1 (10 мин до записи — успевает)', queue.first_free_post() == 1)
check('с улицы на 40 минут — Пост 2', queue.first_free_post(40) == 2)

walk = orders.create_order('А111АА77', 'R16', 'car', create_client=False)
walk.post_number = queue.first_free_post(40)
db.commit()
check('машина с улицы на 40 минут встала на Пост 2', walk.post_number == 2)
orders.add_service_to_order(walk.id, 1)
orders.save_order_composition(walk.id)
try:
    queue.set_order_post(walk.id, 1)
    check('вручную на Пост 1 с работой на 40+ минут — отказ', False)
except QueueError as e:
    check('вручную на Пост 1 с работой на 40+ минут — отказ', 'запись' in str(e) and '12:00' in str(e), str(e))

short = orders.create_order('А222АА77', 'R16', 'car', create_client=False)
queue.set_order_post(short.id, 1)
check('короткую (10 мин) — на Пост 1 можно', short.post_number == 1)
orders.add_service_to_order(short.id, 1)
orders.save_order_composition(short.id)
db.refresh(short)
warning = queue.booking_conflict(short)
check('забили работу на 40+ минут — в наряде «не успеете»', warning and 'Не успеете' in warning and '12:00' in warning,
      warning)

print('\n=== Запись приехала — наряд на свой пост ===')
b2 = booking('Е200ЕЕ77', 13, 1)
check('вторая запись — на Посту 2', queue.booking_post(b2) == 2)
short.post_number = None
db.commit()
b1.status = 'arrived'
db.commit()
order = queue.open_booking_order(b1)
check('свой пост свободен — наряд на Посту 1', order.post_number == 1, str(order.post_number))
b2.status = 'arrived'
db.commit()
order2 = queue.open_booking_order(b2)
check('свой пост занят машиной с улицы — всё равно на свой (за машиной)', order2.post_number == 2,
      str(order2.post_number))

print('\n=== Посты выключены — постов нет ===')
s.set('tire_posts_enabled', '0')
check('без постов — пост не выбирается', queue.first_free_post() is None or not queue.enabled())
db.close()
finish()
