"""
Запись на мойку в цеху (docs/booking_wash.md) — без сервера, своей базой.

  · запись на мойку не занимает пост шиномонтажа и наоборот;
  · у мойки свои посты под запись и своя длительность;
  · «Запись» в режиме «Мойка» показывает только мойку, живой очереди нет;
  · «Приехал» по записи на мойку открывает наряд мойки с классом;
  · живая очередь шиномонтажа записи мойки не видит.
"""
import _setup
from _setup import use_temp_db, check, finish

import os
from datetime import datetime, timedelta

use_temp_db('booking_wash_shop')
os.chdir(_setup.PROJECT_DIR)
shown = _setup.silence_dialogs()

from config import init_db, SessionLocal
from models import Appointment, WorkOrder
from services import EmployeeService, directions
from services.shift_service import ShiftService
from services.settings_service import SettingsService
from services.appointment_service import AppointmentService
from services import booking_gateway
from utils import get_moscow_time, as_naive

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
settings = SettingsService(db)
settings.set('wash_booking_posts', '1')
settings.set('wash_booking_minutes', '40')
service = AppointmentService(db)
day = as_naive(get_moscow_time()).date() + timedelta(days=1)
at = datetime(day.year, day.month, day.day, 12, 0)

print('=== Занятость раздельная ===')
service.set_posts_for_day(day, 1)
service.create(at, 60, license_plate='А100АА77', client_phone='79160000001')
free, busy, posts = service.check_capacity(at, 30, direction='wash')
check('шиномонтаж занят — мойка свободна', free and busy == 0 and posts == 1, f'{free} {busy} {posts}')
service.create(at, 40, license_plate='К555КК77', client_phone='79160000002',
               direction='wash', wash_class='crossover')
free, busy, posts = service.check_capacity(at, 30, direction='wash')
check('второй на мойку в то же время — нельзя (1 пост)', not free and busy == 1)
free, _b, _p = service.check_capacity(at + timedelta(hours=2), 30, direction='tire')
check('шиномонтаж через два часа — свободно', free)
check('лента мойки — только мойка',
      [a.license_plate for a, _c in service.layout_day(day, direction='wash')] == ['К555КК77'])
check('лента шиномонтажа — без мойки',
      [a.license_plate for a, _c in service.layout_day(day, direction='tire')] == ['А100АА77'])

print()
print('=== Шлюз записи: направление с переключателя ===')
booking_gateway.CURRENT_DIRECTION = 'wash'
gateway = booking_gateway.get_booking(db)
state = gateway.load_day(day)
check('посты мойки под запись — из настроек', state['posts'] == 1)
check('длительность мойки — из настроек', booking_gateway.wash_duration(db) == 40)
booking_gateway.CURRENT_DIRECTION = 'tire'

print()
print('=== Живая очередь не видит мойку ===')
today_wash = service.create(as_naive(get_moscow_time()).replace(second=0, microsecond=0),
                            40, license_plate='Р200РР77', client_phone='79160000003',
                            direction='wash', wash_class='sedan')
from services.live_queue_service import LiveQueueService
seen = [a.license_plate for a in LiveQueueService(db)._today_bookings()]
check('записи мойки в очереди шиномонтажа нет', 'Р200РР77' not in seen, str(seen))
db.close()
finish()
