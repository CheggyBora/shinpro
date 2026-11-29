"""
Посты шиномонтажа и мойки в одном окне (решения владельца 27.11.2026).

  · шиномонтаж по постам — как мойка: отсчёт с «Сохранить», «Готово»
    освобождает пост, прогноз «готова ≈», очередь на занятый пост;
  · без постов у шиномонтажа ничего этого нет;
  · один график: сначала посты шиномонтажа, потом мойки;
  · машина едет с шиномонтажа на мойку — наряд тот же, шиномонтаж
    «Готово», мойка добавляется и встаёт на свой пост.
"""
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('post_board')
shown = _setup.silence_dialogs()

# Время — сегодня с полудня: проверки не зависят от часа запуска
import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service
from services import EmployeeService, OrderService, SalaryService, directions
from services.live_queue_service import LiveQueueService
from services.settings_service import SettingsService
from services.shift_service import ShiftService
from services.wash_timing import TireTiming, WashTiming, WashBoard, lanes
from utils import as_naive, get_moscow_time

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
SettingsService(db).set('wash_posts', '2')
SettingsService(db).set('order_base_minutes', '10')
db.add(Service(name='Шиномонтаж R16', vehicle_type='car', price_r16=2000, duration_minutes=40))
db.commit()
MOUNT = db.query(Service).filter_by(name='Шиномонтаж R16').first()
ShiftService(db).open_shift(open_posts=2)
EmployeeService(db).register_employee(1, name='Иван')
EmployeeService(db).start_shift(1)
orders = OrderService(db)
queue = LiveQueueService(db)
tire = TireTiming(db)

print('=== Без постов — у шиномонтажа времени постов нет ===')
queue.set_mode('off')
check('шиномонтажа нет в графике, мойка есть', [t.DIRECTION for t in lanes(db)] == ['wash'])

print('\n=== По постам — как у мойки ===')
queue.set_mode('on')
for post in (1, 2):
    tire.set_hours(post, '08:00', '22:00')
    WashTiming(db).set_hours(post, '08:00', '22:00')
check('в графике оба: шиномонтаж и мойка', [t.DIRECTION for t in lanes(db)] == ['tire', 'wash'])
first = orders.create_order('А111АА77', 'R16', 'car', create_client=False)
first.post_number = 1
db.commit()
orders.add_service_to_order(first.id, MOUNT.id)
# С мойкой мастеров шиномонтажа выбирают в наряде
check('без мастеров отсчёт не пойдёт — сказано', tire.missing(first) == ['мастера'], str(tire.missing(first)))
orders.set_order_masters(first.id, [1])
check('время наряда — приём 10 + шиномонтаж 40', tire.order_minutes(first) == 50, str(tire.order_minutes(first)))
orders.save_order_composition(first.id)
check('«Сохранить» — отсчёт пошёл', tire.start_if_ready(first) and first.started_at is not None)
due = tire.due(first)
check('до: начало + 50 мин', abs((due - as_naive(first.started_at)).total_seconds() - 3000) < 5)

second = orders.create_order('В222ВВ77', 'R16', 'car', create_client=False)
queue.set_order_post(second.id, 1, queue_behind=True)
db.refresh(second)
orders.add_service_to_order(second.id, MOUNT.id)
orders.set_order_masters(second.id, [1])
check('на занятый пост — в очередь', second.post_number == 1 and [o.id for o in tire.ahead(second)] == [first.id])
begin, end = tire.forecast(second)
check('начнут, когда освободится; готова через 50 мин после',
      abs((begin - due).total_seconds()) < 60 and abs((end - begin).total_seconds() - 3000) < 60,
      f'{begin} … {end}')
orders.save_order_composition(second.id)
check('пост занят — отсчёт ждёт', not tire.start_if_ready(second) and second.started_at is None)
line = next(i for i in orders.get_order_items(second.id))
tire.set_line_minutes(line, 25)
check('минуты строки поменяли — 10 + 25', tire.order_minutes(second) == 35, str(tire.order_minutes(second)))

print('\n=== Один график на оба направления ===')
data = WashBoard(db).day(as_naive(get_moscow_time()).date())
titles = [p['title'] for p in data['posts']]
check('сначала посты шиномонтажа, потом мойки', titles == ['Шиномонтаж 1', 'Шиномонтаж 2', 'Мойка 1', 'Мойка 2'],
      str(titles))
row = data['posts'][0]
cards = {c['plate']: c for c in row['cards']}
check('на шиномонтаже 1 — та, что делается, и та, что ждёт', set(cards) == {'А111АА77', 'В222ВВ77'}
      and cards['А111АА77']['state'] == 'work' and cards['В222ВВ77']['state'] == 'preparing', str(cards.keys()))
check('только мойка — фильтр', [p['lane'] for p in WashBoard(db, only='wash').day(
    as_naive(get_moscow_time()).date())['posts']] == ['wash', 'wash'])

print('\n=== «Готово» у шиномонтажа ===')
tire.done(first)
db.refresh(second)
check('первая «Готово» — пост ждёт оплаты не на посту, вторая заехала', first.finished_at is not None
      and second.started_at is not None)
busy = {s['post']: s for s in queue.posts()}
check('живая очередь: пост 1 занят второй машиной', busy[1]['state'] == 'busy'
      and busy[1]['order'].id == second.id, str(busy[1]))

print('\n=== С шиномонтажа на мойку ===')
import tkinter as tk
root = tk.Tk()
root.geometry('+-3000+0')
import styles
styles.apply_modern_styles(root)
import ui.order_screen.directions as screen_directions
screen_directions.ask_choice = lambda parent, title, prompt, options: (
    'sedan' if 'Класс' in prompt else options[0][0])
from ui.order_screen.widget import OrderWidget
widget = OrderWidget(tk.Frame(root), second, db, orders, SalaryService(db), None, lambda *a: None, None)
widget.pick_services = lambda direction: None
texts = [w.cget('text') for w in widget.post_timers['tire'].winfo_children() if w.winfo_class() == 'TButton']
check('в блоке шиномонтажа — «Готово» и «На мойку →»', 'Готово' in texts and 'На мойку →' in texts, str(texts))
check('у шиномонтажа на постах — колонка «Мин»', 'Мин' in widget.trees['tire']['displaycolumns'])
widget.move_to('tire', 'wash')
db.refresh(second)
check('шиномонтаж «Готово», пост свободен', second.finished_at is not None)
check('мойка добавилась и встала на пост мойки', 'wash' in directions.parse(second.directions)
      and second.wash_post_number is not None, f'{second.directions} {second.wash_post_number}')
check('наряд тот же', second.id == widget.order.id)
check('клиенту «готово» не писали — машина ещё моется', second.client_told_at is None)
root.destroy()

print('\n=== Оплата ===')
orders.finish_work(first.id)
SalaryService(db).process_payment(first.id, 'cash', orders.calculate_total(first.id))
db.refresh(first)
check('оплаченный — оплачен, «Готово» осталось', first.status == 'paid' and first.finished_at is not None)

db.close()
finish()
