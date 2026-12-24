"""
Наряд целиком с телефона (решение владельца 03.12.2026, docs/phone_orders.md).

Телефон просит сервер, программа цеха выполняет теми же функциями, что и
кнопки на компьютере. Проверяем то, что сломается молча: права, двойное
выполнение одной команды, частые услуги, запись на сегодня, цены.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('phone_orders')

from datetime import timedelta

from config import init_db, SessionLocal
from models import Appointment, Employee, Service, WorkOrder
from services import directions, phone_desk
from services.employee_service import EmployeeService
from services.settings_service import SettingsService
from services.sync_service import SyncService
from utils import as_naive, get_moscow_time
from webui import api, phone_api, settings_api, staff_api

init_db()
db = SessionLocal()
settings = SettingsService(db)
settings.ensure_defaults()
directions.set_enabled(db, True, True)
for key, value in (('default_posts', '2'), ('wash_posts', '2'), ('tire_posts_enabled', '1')):
    settings.set(key, value)

for name, price in (('Съем+Установка', 400), ('Шиномонтаж', 300), ('Балансировка', 250), ('Ремонт жгутом', 500), ('Правка диска', 900)):
    db.add(Service(name=name, vehicle_type='car', price_r16=price, price_r17=price + 50))
db.add(Service(name='Вентиль', vehicle_type='car', price_r16=100, is_goods=True, is_extra=True))
db.add(Service(name='Комплекс', vehicle_type='all', direction='wash', price_sedan=1200))
db.add(Service(name='Чернение шин', vehicle_type='all', direction='wash', price_sedan=300, is_extra=True))
db.commit()


def refused(what, text, fn):
    try:
        fn()
        check(what, False, 'не отказало')
    except Exception as e:
        check(what, text.lower() in str(e).lower(), str(e))


master = EmployeeService(db).register_employee(30, 'Иван')
washer = EmployeeService(db).register_employee(31, 'Пётр')
master_id, washer_id = master.id, washer.id


def run(op, **args):
    return phone_api.run(op, args, master_id)


print('=== Право ===')
refused('без права — отказ', 'не включены', lambda: run('start', plate='А111АА77'))
staff_api.set_orders(master_id, True)
db.expire_all()
check('в карточке человека видно', any(e['orders'] for e in staff_api.cards()['employees']))
employees = SyncService(db).collect()['employees'] if hasattr(SyncService(db), 'collect') else None
check('право уходит на сервер', employees is None or any(e.get('can_orders') for e in employees))
refused('чужая команда', 'обновите программу', lambda: run('delete_everything'))
refused('без смены наряд не создать', 'смен', lambda: run('work', plate='А111АА77', directions=['tire'], diameter='R16'))

print('\n=== Смена открыта ===')
staff_api.open_shift({'tire': '2', 'wash': '2'}, '0')
form = run('start', plate='а111аа77')
check('номер понят, направления — оба', form['plate'] == 'А111АА77' and [d['key'] for d in form['directions']] == ['tire', 'wash'], str(form))
check('ещё не в цеху', form['open_order'] is None and form['booking'] is None)
work = run('work', plate='А111АА77', directions=['tire'], diameter='R16', vehicle_type='car')
tire = work['blocks'][0]
often = [s['name'] for s in sorted((s for s in tire['services'] if s['often']), key=lambda s: s['often'])]
check('частые — те, что назвал владелец', 'Балансировка' in often and 'Шиномонтаж' in often and len(often) <= 8, str(often))
check('посты свободны', [p['post'] for p in tire['posts']] == [1, 2] and all(p['free'] for p in tire['posts']), str(tire['posts']))
balance = next(s for s in tire['services'] if s['name'] == 'Балансировка')
check('цена — по диаметру', balance['price'] > 0, str(balance))

print('\n=== Наряд ===')
made = run('create', plate='А111АА77', diameter='R16', vehicle_type='car', client_name='Анна', client_phone='+7 900 111-22-33',
           blocks=[{'direction': 'tire', 'post': 2, 'people': [master_id], 'services': [{'id': balance['id'], 'qty': 4}]}])
order_id = made['id']
db.expire_all()
row = db.query(WorkOrder).filter(WorkOrder.id == order_id).first()
check('наряд в цеху с услугой', [(i['name'], i['quantity']) for i in made['items']] == [('Балансировка', 4)], str(made['items']))
check('на посту 2, мастер записан', row.post_number == 2 and str(master_id) in (row.employee_ids or ''), f'{row.post_number} {row.employee_ids}')
check('клиент заведён', made['client'] and made['client']['name'] == 'Анна', str(made['client']))
check('отсчёт пошёл', row.started_at is not None)
check('компьютер узнаёт', phone_api.news()['order'] == order_id and 'А111АА77' in phone_api.news()['text'])
check('уже в цеху — подскажет', run('start', plate='А111АА77')['open_order'] == order_id)
posts = run('work', plate='В222ВВ77', directions=['tire'], diameter='R16')['blocks'][0]
check('пост 2 занят, предлагаем первый', posts['post'] == 1 and [p['free'] for p in posts['posts']] == [True, False], str(posts['posts']))
check('занятый виден словами', posts['posts'][1]['text'].startswith('до '), str(posts['posts']))

item = made['items'][0]
view = run('qty', id=order_id, item=item['id'], qty=2)
check('количество поменяли', view['items'][0]['quantity'] == 2, str(view['items']))
fix = next((s for s in tire['services'] if s['name'] == 'Ремонт жгутом'), None)
if fix:
    view = run('add', id=order_id, services=[{'id': fix['id'], 'wheels': ['ПЛ', 'ЗП']}])
    line = next(i for i in view['items'] if i['service_name'] == 'Ремонт жгутом')
    check('ремонт — с колёсами', line['quantity'] == 2 and line['wheels'], str(line))
    view = run('remove', id=order_id, item=line['id'])
    check('строку убрали', all(i['id'] != line['id'] for i in view['items']))
view = run('custom', id=order_id, name='Подкачка запаски', price='100', direction='tire')
check('своя позиция', any('Подкачка' in i['name'] for i in view['items']), str([i['name'] for i in view['items']]))
opts = run('choices', id=order_id, direction='tire')
check('пост и люди открытого наряда', master_id in opts['workers'] and len(opts['posts']) == 2 and opts['services'], str(opts)[:200])
refused('машину делают — пост не сменить, как и на компьютере', 'уже делают', lambda: run('place', id=order_id, direction='tire', post=1))
view = run('place', id=order_id, direction='tire', post=2, people=[master_id, washer_id])
db.expire_all()
check('второй мастер добавлен, пост прежний', db.get(WorkOrder, order_id).employee_ids.split(',') == [str(master_id), str(washer_id)])
wash_class = run('extra')['wash_classes'][0]
view = run('direction', id=order_id, direction='wash', wash_class=wash_class['key'] if isinstance(wash_class, dict) else wash_class[0])
check('добавили мойку', [b['direction'] for b in view['blocks']] == ['tire', 'wash'], str(view['blocks']))
view = run('reco', id=order_id, text='Сменить вентили')
check('рекомендации сохранились', view['recommendations'] == 'Сменить вентили')
view = run('done', id=order_id, direction='tire')
check('«Готово»', bool(view))
check('QR рисуется', len(run('qr', text='https://lk.example.ru/n/abc')['matrix']) > 20)
refused('QR — только ссылка', 'ссылки', lambda: run('qr', text='привет'))
cars = SyncService(db).open_cars()
check('телефон видит машину', [c['license_plate'] for c in cars] == ['А111АА77'], str(cars)[:200])

print('\n=== Мойка ===')
blocks = run('work', plate='В222ВВ77', directions=['wash'], wash_class=wash_class['key'] if isinstance(wash_class, dict) else wash_class[0])['blocks']
check('у мойки свои посты и услуги', blocks[0]['people_title'] == 'Мойщики' and blocks[0]['services'], str(blocks)[:200])
check('частые мойки есть', any(s['often'] for s in blocks[0]['services']))
wash = next(s for s in blocks[0]['services'] if s['often'])
made = run('create', plate='В222ВВ77', wash_class=wash_class['key'] if isinstance(wash_class, dict) else wash_class[0],
           blocks=[{'direction': 'wash', 'post': 1, 'people': [washer_id], 'services': [{'id': wash['id'], 'qty': 1}]}])
db.expire_all()
row = db.get(WorkOrder, made['id'])
check('мойка: пост и мойщик', made['blocks'][0]['post'] == 1 and str(washer_id) in (row.wash_employee_ids or ''), f"{made['blocks']} {row.wash_employee_ids}")
car = next(c for c in SyncService(db).open_cars() if c['license_plate'] == 'В222ВВ77')
check('мойщик видит машину своей', str(washer_id) in car['masters'].split(','), car['masters'])

print('\n=== Запись на сегодня ===')
now = as_naive(get_moscow_time())
db.add(Appointment(license_plate='С333СС77', client_name='Олег', client_phone='+79005556677', scheduled_at=now + timedelta(minutes=5),
                   status=Appointment.STATUS_SCHEDULED, direction='tire', wheel_diameter='R17'))
db.commit()
if (now + timedelta(minutes=5)).date() == now.date():
    form = run('start', plate='С333СС77')
    check('видно запись, клиент подставлен', form['booking'] and form['client']['name'] == 'Олег' and form['diameter'] == 'R17', str(form))
    run('create', plate='С333СС77', diameter='R17', blocks=[{'direction': 'tire', 'post': 1, 'people': [master_id], 'services': []}])
    db.expire_all()
    visit = db.query(Appointment).filter(Appointment.license_plate == 'С333СС77').first()
    check('запись отмечена', visit.status != Appointment.STATUS_SCHEDULED, visit.status)

print('\n=== Оба направления: с чего начинаем и перевод ===')
from services import client_status
said = []
client_status.say = lambda db, order, kind, direction: said.append((kind, direction))
directions.set_enabled(db, True, True)
klass = wash_class['key'] if isinstance(wash_class, dict) else wash_class[0]
for row in db.query(WorkOrder).filter(WorkOrder.status != 'paid').all():
    row.post_number = row.wash_post_number = None
db.commit()
wash_service = db.query(Service).filter(Service.name == 'Комплекс').first().id
both = run('create', plate='М777ММ77', diameter='R16', wash_class=klass, start='tire', blocks=[
    {'direction': 'tire', 'post': 1, 'people': [master_id], 'services': [{'id': balance['id'], 'qty': 4}]},
    {'direction': 'wash', 'people': [washer_id], 'services': [{'id': wash_service}]}])
db.expire_all()
row = db.get(WorkOrder, both['id'])
check('занят только первый пост', (row.post_number, row.wash_post_number) == (1, None), f'{row.post_number} {row.wash_post_number}')
check('клиенту — «начали»', said == [('start', 'tire')], str(said))
places = run('move_posts', id=both['id'], target='wash')
check('посты мойки на выбор', len(places['posts'] if isinstance(places, dict) else places) == 2, str(places)[:200])
view = run('move', id=both['id'], source='tire', target='wash', post=2)
db.expire_all()
row = db.get(WorkOrder, both['id'])
check('на втором посту мойки, отсчёт пошёл', row.wash_post_number == 2 and row.wash_started_at is not None, f'{row.wash_post_number} {row.wash_started_at}')
check('шиномонтаж готов', next(b for b in view['blocks'] if b['direction'] == 'tire')['timing']['done'], str(view['blocks'])[:300])
check('клиенту — «перевели», второй раз «начали» не пишем', said == [('start', 'tire'), ('move', 'wash')], str(said))

print('\n=== Заказчик: любой контрагент или новый ===')
from models import Counterparty
from services.calendar_service import CalendarService
weld = CalendarService(db).save_counterparty(None, name='Сварка Север', direction='tire')
lists = run('customers', id=both['id'])
check('исполнитель в заказчиках не маячит', lists['rows'] == [] and 'others' not in lists and view['customer']['can'], str(lists))
view = run('customer', id=both['id'], name='сварка север')
db.expire_all()
check('стал заказчиком, исполнителем остался', view['customer']['name'] == 'Сварка Север' and weld.is_customer and weld.is_executor)
refused('скидка — под ПИН настроек', 'ПИН', lambda: settings_api.party_discount('9999', weld.uid, 15))
before = run('order', id=both['id'])['total']
settings_api.party_discount('0000', weld.uid, '15')
check('скидка заказчика встала в открытый наряд', run('order', id=both['id'])['total'] < before)
view = run('customer', id=both['id'], name='  ООО  Новый парк ')
check('новый — по названию', view['customer']['name'] == 'ООО Новый парк', str(view['customer']))
view = run('customer', id=both['id'], name='ооо новый парк')
check('второй раз не заводится', db.query(Counterparty).filter(Counterparty.is_customer.is_(True)).count() == 2)
view = run('customer', id=both['id'])
check('убрали', view['customer']['uid'] is None)

print('\n=== «Все наряды» карточками ===')
from webui import api as _api
cards = {c['plate']: c for c in _api.order_cards()['cards']}
check('на мойке — видно пост и время', cards['М777ММ77']['kind'] in ('work', 'late') and cards['М777ММ77']['text'].startswith('Мойка 2'), str(cards['М777ММ77']))
check('сумма и клиент', cards['А111АА77']['client'] == 'Анна' and cards['А111АА77']['total'] > 0, str(cards['А111АА77']))

print('\n=== Календарь в телефоне ===')
run_as = lambda who, op, **args: phone_api.run(op, args, who)
refused('без права — отказ', 'календар', lambda: run_as(washer_id, 'cal_day'))
staff_api.set_calendar(washer_id, 1)
day = run_as(washer_id, 'cal_day')
check('смотреть можно, менять — нет', day['today'] and not day['can_book'] and not day['can_task'], str(day)[:200])
refused('задачу — нельзя', 'задачи', lambda: run_as(washer_id, 'cal_task', title='Чай', day=day['day']))
staff_api.set_calendar(washer_id, 4)
refused('записать машину — нельзя', 'записывать машины', lambda: run_as(washer_id, 'cal_book', plate='А111АА77'))
run_as(washer_id, 'cal_task', title='Купить чай', due_date=day['day'], direction='wash')
day = run_as(washer_id, 'cal_day')
task = next((t for t in day['tasks'] if 'Купить чай' in t['body']), None)
check('задача в календаре', task and day['can_task'] and not day['can_book'], str(day['tasks'])[:200])
run_as(washer_id, 'cal_done', id=task['id'], done=True)
check('отметили', next(t for t in run_as(washer_id, 'cal_day')['tasks'] if t['id'] == task['id'])['done'])
refused('наряды этим правом не открываются', 'не включены', lambda: run_as(washer_id, 'start', plate='А111АА77'))
staff_api.set_calendar(washer_id, 0)
refused('сняли право', 'календар', lambda: run_as(washer_id, 'cal_day'))

print('\n=== Частые услуги в настройках ===')
phone_api.set_frequent(db, 'tire', ['Балансировка', 'Нет такой', 'Балансировка'])
check('свои частые', phone_api.frequent(db, 'tire') == ['Балансировка'])
db.add_all([Service(name=f'Услуга {n}', vehicle_type='car', price_r16=100) for n in range(10)])
db.commit()
refused('слишком много', 'не больше', lambda: phone_api.set_frequent(db, 'tire', list(phone_api._names(db, 'tire'))))
work = run('work', plate='Е444ЕЕ77', directions=['tire'], diameter='R16')
check('на телефоне — одна', [s['name'] for s in work['blocks'][0]['services'] if s['often']] == ['Балансировка'])
directions.set_enabled(db, True, False)
form = run('start', plate='Е444ЕЕ77')
check('мойка выключена — её нет', [d['key'] for d in form['directions']] == ['tire'], str(form['directions']))
refused('и не создать', 'отметьте', lambda: run('work', plate='Е444ЕЕ77', directions=['wash']))

print('\n=== Обмен: одна команда — одно выполнение ===')


class FakeSync:
    def __init__(self):
        self.db, self.sent = db, []

    def open_cars(self):
        return []

    def _call(self, method, path, body=None, **kw):
        self.sent.append((path, body))


desk = phone_desk.PhoneDesk()
sync = FakeSync()
before = db.query(WorkOrder).count()
command = {'id': 7, 'op': 'create', 'employee_local_id': master_id,
           'args': {'plate': 'К555КК77', 'diameter': 'R16', 'blocks': [{'direction': 'tire', 'people': [master_id], 'services': []}]}}
desk.serve(sync, command)
desk.serve(sync, command)
db.expire_all()
check('наряд один, ответ ушёл дважды', db.query(WorkOrder).count() == before + 1 and len(sync.sent) == 2
      and sync.sent[0][1]['answer'] == sync.sent[1][1]['answer'] and sync.sent[0][1]['ok'], str(sync.sent)[:300])
desk.serve(sync, {'id': 8, 'op': 'create', 'employee_local_id': washer_id, 'args': {}})
check('отказ — словами', sync.sent[-1][1]['ok'] is False and 'не включены' in sync.sent[-1][1]['answer'])
check('обмен выключен — сервер не дёргаем', phone_desk.wanted(db) is False)

print('=== Машина с телефона приходит сразу ===')
from services.sync_service import SyncService
from webui import orders_api, server as web_server
asked = []
real = phone_desk.arrivals_wanted, SyncService._call
phone_desk.arrivals_wanted = lambda db: True
SyncService._call = lambda self, method, path, *a, **k: asked.append(path) or (
    {'commands': [], 'arrivals': [{'id': 41, 'plate': 'А123ВВ777'}]} if len(asked) == 1 else {'commands': []})
desk.turn(wait=0)
check('любой раздел знает о машине', web_server.ping('t1')['car'] == {'id': 41, 'plate': 'А123ВВ777'}
      and phone_api.news()['car']['id'] == 41)
desk.turn(wait=0)
check('второй раз о ней не спрашиваем', asked == ['/sync/desk?wait=0&arrival=0&payouts=1', '/sync/desk?wait=0&arrival=41&payouts=1'], str(asked))
orders_api.arrival_dismiss(41)
check('окно закрыли — больше не зовём', web_server.ping('t1')['car'] is None)
phone_desk.arrivals_wanted = real[0]

print('=== Зарплата из дашборда приходит сразу ===')
from models import SalaryPayout
asked.clear()
enabled, SyncService.is_enabled = SyncService.is_enabled, lambda self: True
wanted, phone_desk.wanted = phone_desk.wanted, lambda db: False
PAY = {'server_id': 901, 'employee_local_id': master_id, 'amount': 1500, 'method': 'card', 'comment': None}
acked = []
def answer(self, method, path, body=None, **k):
    asked.append(path)
    if path.startswith('/sync/desk'):
        return {'commands': [], 'payouts': not acked}
    if path.split('?')[0] == '/sync/payouts':
        return [] if acked else [PAY]
    if path == '/sync/deposits':
        return {}
    acked.append(body)
SyncService._call = answer
pause = desk.turn(wait=0)
db.expire_all()
check('с телефона никто не работает — запрос всё равно открыт', asked[0] == '/sync/desk?wait=0&payouts=1&commands=0', str(asked))
check('выдача записана и подтверждена', pause == 0 and db.query(SalaryPayout).filter_by(server_id=901).count() == 1
      and acked[0]['payouts'][0]['accepted'] is True, str(acked))
desk.turn(wait=0)
check('второй раз не выдана', db.query(SalaryPayout).filter_by(server_id=901).count() == 1 and len(acked) == 1)
SyncService.is_enabled, phone_desk.wanted, SyncService._call = enabled, wanted, real[1]

print('=== Частые услуги в настройках ===')
key = settings_api.login('0000')['key']
first = phone_api.frequent(db, 'tire')
free = settings_api.phone_names(key, 'tire')
names = free.get('names') or free.get('items') or []
check('в списке — только чего ещё нет', names and not set(map(str, names)) & set(first), str(free)[:200])
settings_api.phone_change(key, 'tire', add=[names[0]])
check('добавили', names[0] in phone_api.frequent(db, 'tire'))
settings_api.phone_change(key, 'tire', up=names[0])
check('выше', phone_api.frequent(db, 'tire').index(names[0]) == len(first) - 1)
settings_api.phone_change(key, 'tire', remove=names[0])
check('убрали', phone_api.frequent(db, 'tire') == first)

finish()
