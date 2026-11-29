"""
Время на мойке (решения владельца 13–27.11.2026).

  · минуты услуги по классу машины подставляются в строку, в наряде их
    можно поменять;
  · окончание — только в часы поста: 20 ч при посте 9–21 с 10:00 → завтра
    18:00; начали до открытия — с открытия, после закрытия — с утра;
  · отсчёт с «Сохранить», когда есть пост, услуги и мойщики;
  · «Готово» освобождает пост, «Вернуть в работу» — с того же места;
  · оплата без «Готово» ставит его сама;
  · пост закрывают на день — на него не ставят;
  · часы поста и «принимает запись».
"""
from datetime import datetime, timedelta, date

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('wash_timing')
_setup.silence_dialogs()

# Время — сегодня с полудня и идёт вперёд: проверки про часы постов не
# зависят от того, во сколько их запустили (в 23:37 «40 мин» уходили
# на завтра)
import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Employee
from services import EmployeeService, OrderService, SalaryService, directions
from services.price_list_service import PriceListService
from services.shift_service import ShiftService
from services.settings_service import SettingsService
from services.wash_posts import WashPosts
from services.wash_timing import WashTiming, service_minutes
from utils import as_naive, get_moscow_time

init_db()
db = SessionLocal()
directions.set_enabled(db, True, True)
SettingsService(db).set('wash_posts', '3')
ShiftService(db).open_shift(open_posts=1)
EmployeeService(db).register_employee(1, name='Дима')
EmployeeService(db).start_shift(1)
db.query(Employee).get(1).wash_percent = 30
db.commit()
timing = WashTiming(db)
orders = OrderService(db)

print('=== Минуты по классу ===')
prices = PriceListService(db)
# Включили мойку — стартовые услуги уже в прайсе
body = db.query(Service).filter_by(name='Мойка кузова, 2 фазы', direction='wash').first()
body.price_sedan, body.price_crossover = 900, 1100
body.minutes_sedan, body.minutes_crossover = 30, 40
salon = db.query(Service).filter_by(name='Уборка салона', direction='wash').first()
salon.price_crossover, salon.minutes_crossover = 1400, 30
db.commit()
check('по классу: кроссовер 40, седан 30',
      service_minutes(body, 'crossover') == 40 and service_minutes(body, 'sedan') == 30)

order = orders.create_order('К555КК77', '', 'car', create_client=False, directions=['wash'],
                            wash_class='crossover')
line_body = orders.add_service_to_order(order.id, body.id)
line_salon = orders.add_service_to_order(order.id, salon.id)
check('в строку подставились минуты кроссовера', (line_body.minutes, line_salon.minutes) == (40, 30))
timing.set_line_minutes(line_salon, 45)
check('минуты в наряде поменяли — 40 + 45', timing.order_minutes(order) == 85)
check('прайс не поменялся', salon.minutes_crossover == 30)
try:
    timing.set_line_minutes(line_salon, 'abc')
    check('кривые минуты — понятная ошибка', False)
except ValueError as e:
    check('кривые минуты — понятная ошибка', 'целым' in str(e))

print('\n=== Окончание только в часы поста ===')
for post in (1, 2, 3):
    timing.set_hours(post, '09:00', '21:00')
day = date(2026, 11, 27)
at = lambda h, m=0, d=0: datetime.combine(day + timedelta(days=d), datetime.min.time()) + timedelta(hours=h, minutes=m)
check('40 мин с 14:30 → 15:10', timing.end_at(1, at(14, 30), 40) == at(15, 10))
check('20 ч с 10:00 при 9–21 → завтра 18:00', timing.end_at(1, at(10), 20 * 60) == at(18, 0, 1),
      str(timing.end_at(1, at(10), 20 * 60)))
check('начали в 7:00 — считаем с 9:00', timing.end_at(1, at(7), 60) == at(10))
check('начали в 22:00 — с завтрашних 9:00', timing.end_at(1, at(22), 30) == at(9, 30, 1))
check('ровно до закрытия — в тот же день', timing.end_at(1, at(20), 60) == at(21))
timing.set_hours(2, '10:00', '20:00')
check('у поста свои часы', timing.hours(2) == ('10:00', '20:00') and timing.hours(1) == ('09:00', '21:00'))
try:
    timing.set_hours(2, '20:00', '10:00')
    check('закрытие раньше открытия — нельзя', False)
except ValueError:
    check('закрытие раньше открытия — нельзя', True)
try:
    timing.set_hours(2, '25:00', '10:00')
    check('кривое время — нельзя', False)
except ValueError:
    check('кривое время — нельзя', True)
check('когда кончится: сегодня — «14:40», завтра — с датой',
      WashTiming.when_text(at(14, 40), day) == '14:40'
      and WashTiming.when_text(at(18, 0, 1), day) == '28.11, 18:00')

print('\n=== Отсчёт с «Сохранить» ===')
check('без мойщиков — не начинается, сказано чего нет',
      not timing.start_if_ready(order) and timing.missing(order) == ['мойщики'], str(timing.missing(order)))
check('пост держит, пока готовится', WashPosts(db).posts()[order.wash_post_number - 1]['state'] == 'busy')
orders.set_wash_masters(order.id, [1])
check('всё выбрано — пошёл отсчёт', timing.start_if_ready(order) and order.wash_started_at is not None)
first = order.wash_started_at
check('второй «Сохранить» начало не сдвигает', not timing.start_if_ready(order) and order.wash_started_at == first)
order.wash_started_at = as_naive(get_moscow_time()) - timedelta(minutes=100)
db.commit()
check('85 мин прошло 100 назад — опаздывает 15', timing.state(order) == 'late'
      and 14 <= timing.late_minutes(order) <= 16, str(timing.late_minutes(order)))

print('\n=== «Готово» и «Вернуть в работу» ===')
post = order.wash_post_number
timing.done(order)
check('после «Готово» пост свободен', WashPosts(db).posts()[post - 1]['state'] == 'free')
check('состояние — готово, не опаздывает', timing.state(order) == 'done' and timing.late_minutes(order) == 0)
due_before = timing.due(order)
order.wash_done_at = as_naive(get_moscow_time()) - timedelta(minutes=10)
db.commit()
timing.reopen(order)
check('вернули в работу — пост снова занят', WashPosts(db).posts()[post - 1]['state'] == 'busy')
check('отсчёт с того же места: окончание сдвинулось на 10 мин',
      abs((timing.due(order) - due_before).total_seconds() - 600) < 5,
      f'{due_before} → {timing.due(order)}')

print('\n=== Оплата без «Готово» ===')
SalaryService(db).process_payment(order.id, 'cash', orders.calculate_total(order.id))
db.refresh(order)
check('оплата поставила «Готово»', order.wash_done_at is not None and timing.state(order) == 'paid')
check('пост свободен', WashPosts(db).posts()[post - 1]['state'] == 'free')
try:
    timing.reopen(order)
    check('оплаченный в работу не вернуть', False)
except ValueError:
    check('оплаченный в работу не вернуть', True)

print('\n=== Пост закрыт на день ===')
today = as_naive(get_moscow_time()).date()
timing.block(3, today, 'заболел')
check('закрытый — «blocked» с причиной', WashPosts(db).posts()[2] == {
    'post': 3, 'state': 'blocked', 'order': None, 'reason': 'заболел'})
second = orders.create_order('Е444ЕЕ77', '', 'car', create_client=False, directions=['wash'],
                             wash_class='sedan')
try:
    WashPosts(db).set_post(second, 3)
    check('на закрытый пост не поставить', False)
except ValueError as e:
    check('на закрытый пост не поставить', 'закрыт' in str(e), str(e))
third = orders.create_order('Н456НН77', '', 'car', create_client=False, directions=['wash'],
                            wash_class='sedan')
check('новый наряд на закрытый не встаёт', third.wash_post_number != 3, str(third.wash_post_number))
timing.unblock(3, today)
check('открыли — снова свободен', WashPosts(db).posts()[2]['state'] == 'free')

print('\n=== Принимает запись ===')
check('по умолчанию все посты принимают', timing.takes_booking(1) and timing.takes_booking(3))
count = timing.set_takes_booking(3, False)
check('сняли у поста 3 — под запись 2 поста', count == 2
      and SettingsService(db).get('wash_booking_posts') == '2' and not timing.takes_booking(3))

print('\n=== График постов ===')
from models import Appointment
from services.wash_timing import WashBoard, short_name
board = WashBoard(db)
check('«Мойка кузова, 2 фазы» на полосе — «Кузов»', short_name('Мойка кузова, 2 фазы') == 'Кузов'
      and short_name('Уборка салона') == 'Уборка салона')
for post in (1, 2, 3):
    timing.set_hours(post, '00:00', '23:59')
now = as_naive(get_moscow_time())
long_job = orders.create_order('Р321РР77', '', 'car', create_client=False, directions=['wash'],
                               wash_class='crossover')
long_line = orders.add_service_to_order(long_job.id, body.id)
timing.set_line_minutes(long_line, 30 * 60)
orders.set_wash_masters(long_job.id, [1])
timing.start_if_ready(long_job)
today = board.day(now.date(), now=now)
cards = [c for p in today['posts'] for c in p['cards'] if c.get('order_id') == long_job.id]
check('долгая мойка на графике сегодня, «до» — с датой завтра', len(cards) == 1
      and cards[0]['to_next'] and 'до ' + (now + timedelta(days=1)).strftime('%d.%m') in cards[0]['caption'],
      str(cards and cards[0]['caption']))
post_row = next(p for p in today['posts'] if p['lane'] == 'wash' and p['post'] == long_job.wash_post_number)
check('у поста — до когда и кто', post_row['tone'] == 'work' and 'Дима' in post_row['status'], post_row['status'])
tomorrow = board.day(now.date() + timedelta(days=1), now=now)
cards = [c for p in tomorrow['posts'] for c in p['cards'] if c.get('order_id') == long_job.id]
check('завтра та же машина — «с сегодня»', len(cards) == 1 and cards[0]['from_prev']
      and 'с ' + now.strftime('%d.%m') in cards[0]['caption'], str(cards and cards[0]['caption']))
timing.done(long_job)
today = board.day(now.date(), now=now)
card = next(c for p in today['posts'] for c in p['cards'] if c.get('order_id') == long_job.id)
check('после «Готово» карточка обрезана и бледная', card['state'] == 'done' and 'готово' in card['caption']
      and not card['to_next'], card['caption'])
yesterday = board.day(now.date() - timedelta(days=1), now=now)
check('вчера этой машины не было', not any(c.get('order_id') == long_job.id
                                           for p in yesterday['posts'] for c in p['cards']))

timing.set_takes_booking(1, False)
visit = Appointment(scheduled_at=now.replace(second=0, microsecond=0) + timedelta(hours=1),
                    duration_minutes=45, license_plate='С333СС77', direction='wash',
                    status=Appointment.STATUS_SCHEDULED, post_column=0)
db.add(visit)
db.commit()
today = board.day(now.date(), now=now, appointments=[(visit, 0)])
booked = [(p['post'], c) for p in today['posts'] for c in p['cards'] if c['kind'] == 'booking']
check('запись — на первом посту, который принимает запись (пост 1 не принимает)',
      len(booked) == 1 and booked[0][0] == 2 and booked[0][1]['caption'].endswith('С333СС77'),
      str([(n, c['caption']) for n, c in booked]))
timing.set_takes_booking(1, True)
timing.block(3, now.date(), 'ремонт')
row = next(p for p in board.day(now.date(), now=now)['posts'] if p['lane'] == 'wash' and p['post'] == 3)
check('закрытый пост — с причиной', row['blocked'] == 'ремонт')
timing.unblock(3, now.date())

print('\n=== Пост занят — прогноз «когда будет готова» (27.11.2026) ===')
for post in (1, 2, 3):
    timing.set_hours(post, '00:00', '23:59')
    for other in timing.queue(post):
        other.wash_done_at = as_naive(get_moscow_time())
db.commit()
washing = orders.create_order('А100АА77', '', 'car', create_client=False, directions=['wash'],
                              wash_class='crossover')
WashPosts(db).set_post(washing, 1)
orders.add_service_to_order(washing.id, body.id)          # 40 мин
orders.set_wash_masters(washing.id, [1])
timing.start_if_ready(washing)
due = timing.due(washing)
waiting = orders.create_order('В200ВВ77', '', 'car', create_client=False, directions=['wash'],
                              wash_class='crossover')
WashPosts(db).set_post(waiting, 1)
check('на занятый пост можно — встаёт в очередь', waiting.wash_post_number == 1)
line = orders.add_service_to_order(waiting.id, body.id)
timing.set_line_minutes(line, 30)
begin, end = timing.forecast(waiting)
check('начнут, когда освободится пост; готова через 30 мин после',
      abs((begin - due).total_seconds()) < 60 and abs((end - due).total_seconds() - 1800) < 60,
      f'{due} → {begin} … {end}')
check('перед ней — та, что моется', [o.id for o in timing.ahead(waiting)] == [washing.id])
begin2, end2 = timing.forecast(waiting, post=2)
check('на свободный пост 2 — готова через 30 мин от сейчас',
      abs((end2 - as_naive(get_moscow_time())).total_seconds() - 1800) < 60, str(end2))
orders.set_wash_masters(waiting.id, [1])
check('пост занят — «Сохранить» отсчёт не пускает', not timing.start_if_ready(waiting)
      and waiting.wash_started_at is None)
orders.save_order_composition(waiting.id)
timing.done(washing)
db.refresh(waiting)
check('первая «Готово» — вторая заехала, отсчёт пошёл сам', waiting.wash_started_at is not None)
other = orders.create_order('С300СС77', '', 'car', create_client=False, directions=['wash'],
                            wash_class='sedan')
check('новый наряд — на свободный пост, не в очередь', other.wash_post_number != 1, str(other.wash_post_number))

print('\n=== График и наряд на экране ===')
import tkinter as tk
root = tk.Tk()
root.geometry('+-3000+0')
import styles
styles.apply_modern_styles(root)
opened = []
from ui.wash_board import WashBoardView
view = WashBoardView(root, db, on_open_order=opened.append)
view.pack(fill='both', expand=True)
root.update()
fresh = orders.create_order('Е010ЕЕ77', '', 'car', create_client=False, directions=['wash'],
                            wash_class='crossover')
orders.add_service_to_order(fresh.id, body.id)
orders.set_wash_masters(fresh.id, [1])
timing.start_if_ready(fresh)
view.refresh()
root.update()
tag = f'cardwash{fresh.id}'
check('машина нарисована', bool(view.canvas.find_withtag(tag)))
view._open(next(c for p in view._data['posts'] for c in p['cards'] if c.get('order_id') == fresh.id))
check('нажали — открывается её наряд', opened == [fresh.id], str(opened))

from ui.order_screen.widget import OrderWidget
holder = tk.Frame(root)
widget = OrderWidget(holder, fresh, db, orders, SalaryService(db), None, lambda *a: None, None)


def timer_text():
    return ' '.join(str(w.cget('text')) for w in widget.wash_timer.winfo_children()
                    if w.winfo_class() == 'Label')


check('в наряде — «Начато → до»', 'Начато' in timer_text() and '→ до' in timer_text(), timer_text())
check('у мойки нет скидки на диски', widget.rim_box.winfo_manager() == '')
queued = orders.create_order('Х808ХХ77', '', 'car', create_client=False, directions=['wash'],
                             wash_class='crossover')
WashPosts(db).set_post(queued, fresh.wash_post_number)
orders.add_service_to_order(queued.id, body.id)
second = OrderWidget(tk.Frame(root), queued, db, orders, SalaryService(db), None, lambda *a: None, None)
text = ' '.join(str(w.cget('text')) for w in second.wash_timer.winfo_children() if w.winfo_class() == 'Label')
check('вторая на занятом посту — «начнут ≈ … · готова ≈ …»', 'занят' in text and 'готова ≈' in text, text)
tree = widget.trees['wash']
check('у мойки колонка «Мин»', 'Мин' in tree['displaycolumns'], str(tree['displaycolumns']))
row = tree.get_children()[0]
check('в строке — минуты кроссовера', str(tree.set(row, 'Мин')) == '40', str(tree.set(row, 'Мин')))
widget.wash_done()
check('«Готово» в наряде — «Готово в …, ждёт оплаты»', 'Готово в' in timer_text()
      and 'ждёт оплаты' in timer_text(), timer_text())
widget.wash_reopen()
check('«Вернуть в работу» — снова отсчёт', 'Начато' in timer_text(), timer_text())
root.destroy()

db.close()
finish()
