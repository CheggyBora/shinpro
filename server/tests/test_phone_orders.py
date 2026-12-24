"""
Наряд целиком с телефона (решение владельца 03.12.2026, docs/phone_orders.md).

Проверяем то, что ломается молча:

  · без права телефон наряды не ведёт;
  · цех не на связи — сразу понятный отказ, а не ожидание;
  · команда доходит, не теряется и отменённая не выполняется;
  · чужой точке — ни команд, ни переписки;
  · страница клиента открывается только по своей ссылке и без входа;
  · открыл страницу — снимки, вопросы и «готово» он видит там.
"""
import hashlib
import os
import shutil
import sys
import tempfile
import threading
import time
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_phone_orders_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
_photo_dir = os.path.join(tempfile.gettempdir(), 'tire_phone_orders_files')
shutil.rmtree(_photo_dir, ignore_errors=True)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-phone-orders-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-phone-orders'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PHOTO_DIR'] = _photo_dir
os.environ['SERVER_CORS_ORIGINS'] = 'https://lk.rif-test.ru,https://admin.rif-test.ru'
os.environ.pop('SERVER_PLATFORM_DOMAIN', None)
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Arrival, DeskCommand, OrderChat, OrderMessage, OrderPhoto, Shop, ShopEmployee
from app.services import arrivals, desk, tenancy
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}
JPEG = bytes.fromhex('ffd8ffe000104a46494600010100000100010000ffd9')


def pin_hash(pin):
    return hashlib.sha256(f'tire-master-pin:{pin}'.encode('utf-8')).hexdigest()


def car(number, plate, **more):
    return dict({'local_id': number, 'license_plate': plate, 'state': 'work', 'masters': '1', 'wheel_diameter': 'R16',
                 'planned_minutes': 30, 'started_at': shop_now().isoformat(), 'services': 'Балансировка'}, **more)


with TestClient(app) as http:
    pushed = http.post('/sync/push', headers=KEY, json={
        'employees': [{'local_id': 1, 'name': 'Иван', 'pin_hash': pin_hash('4827'), 'can_orders': True},
                      {'local_id': 2, 'name': 'Пётр', 'pin_hash': pin_hash('9153'), 'can_orders': False}],
        'services': [{'local_id': 11, 'name': 'Замена шины', 'prices': {'R16': 650}}],
        'queue': {'cars_in_work': 1, 'open_posts': 2, 'shift_is_open': True, 'cars': [car(101, 'А123ВВ777')]}})
    check('обмен принят', pushed.status_code == 200, pushed.text[:200])
    http.post('/sync/push', headers=KEY, json={'employees': [{'local_id': 1, 'name': 'Иван'}]})
    db = SessionLocal()
    check('старая программа право не снимает',
          db.query(ShopEmployee).filter(ShopEmployee.local_id == 1).first().can_orders is True)
    db.close()

    phones = {}
    for number, pin in ((1, '4827'), (2, '9153')):
        time.sleep(1.1)   # код из цеха одноразовый, в ту же секунду он был бы тем же
        link = http.post('/sync/master-link', headers=KEY).json()['link']
        phone = phones[number] = TestClient(app)
        phone.post('/m/connect', json={'link': link})
        if number == 1:
            r = phone.post('/m/desk', json={'op': 'start', 'args': {}})
            check('без входа — нельзя', r.status_code == 403, r.text)
        phone.post('/m/login', json={'employee_local_id': number, 'pin': pin})
    ivan, petr = phones[1], phones[2]

    print('\n=== Право и связь с цехом ===')
    check('телефон знает о праве', ivan.get('/m/me').json()['orders'] is True and petr.get('/m/me').json()['orders'] is False)
    r = petr.post('/m/desk', json={'op': 'start', 'args': {}})
    check('без права — отказ', r.status_code == 403 and 'не включены' in r.text, r.text)
    check('и переписки нет', petr.get('/m/order/101/chat').status_code == 403)
    began = time.monotonic()
    r = ivan.post('/m/desk', json={'op': 'start', 'args': {}})
    check('цех не на связи — сразу понятно', r.status_code == 400 and 'не на связи' in r.text and time.monotonic() - began < 2, r.text)

    print('\n=== Команда цеху ===')
    r = http.get('/sync/desk?wait=0', headers=KEY)
    check('цех спрашивает — команд нет', r.json() == {'commands': []}, r.text)
    check('чужой ключ не пускает', http.get('/sync/desk?wait=0', headers={'X-Sync-Key': 'чужой'.encode().hex()}).status_code in (401, 403))

    from app.models import Arrival
    db = SessionLocal()
    row = Arrival(shop_id=db.query(Shop).first().id, plate='Р111РР77', directions='tire', created_at=shop_now())
    db.add(row)
    db.commit()
    began = time.monotonic()
    r = http.get('/sync/desk?wait=10&arrival=0', headers=KEY).json()
    check('машина с телефона приходит сразу', r['arrivals'] == [{'id': row.id, 'plate': 'Р111РР77'}]
          and time.monotonic() - began < 2, str(r))
    check('о ней знаем — ждём дальше', http.get(f'/sync/desk?wait=0&arrival={row.id}', headers=KEY).json() == {'commands': []})
    db.delete(row)
    db.commit()
    db.close()

    db = SessionLocal()
    photo = OrderPhoto(shop_id=1, kind='cover', path='x.jpg', created_at=shop_now())
    photo.shop_id = db.query(Shop).first().id
    db.add(photo)
    db.commit()
    photo_id = photo.id
    db.close()

    got = {}

    def shop_program():
        # Как services/phone_desk.py: ждёт команду, выполняет, отвечает
        commands = TestClient(app).get('/sync/desk?wait=10', headers=KEY).json()['commands']
        got['commands'] = commands
        TestClient(app).post(f"/sync/desk/{commands[0]['id']}", headers=KEY, json={
            'ok': True, 'answer': {'id': 102}, 'cars': [car(101, 'А123ВВ777'), car(102, 'К900ОР99', masters='2')]})

    worker = threading.Thread(target=shop_program)
    worker.start()
    r = ivan.post('/m/desk', json={'op': 'create', 'args': {'plate': 'К900ОР99', 'photo_id': photo_id, 'arrival_id': 999}})
    worker.join()
    check('ответ дошёл до телефона', r.status_code == 200 and r.json() == {'id': 102}, r.text)
    command = got['commands'][0]
    check('цех знает, кто просит', command['employee_local_id'] == 1 and command['op'] == 'create', str(command))
    check('снимок стал машиной цеха, свой номер не подставить',
          command['args'].get('arrival_id') not in (None, 999) and 'photo_id' not in command['args'], str(command))
    db = SessionLocal()
    shop = db.query(Shop).first()
    check('окно у приёмщика не всплывёт', arrivals.pending(db, shop) == [] and db.query(Arrival).count() == 1)
    db.close()
    check('новый наряд сразу в телефоне', {c['order_local_id'] for c in ivan.get('/m/cars').json()['cars']} == {101, 102})

    from app.models import SalaryPayout, PENDING
    db = SessionLocal()
    quiet = http.get('/sync/desk?wait=0&payouts=1&commands=0', headers=KEY).json()
    db.add(SalaryPayout(shop_id=db.query(Shop).first().id, employee_local_id=1, amount=500, method='card',
                        paid_at=shop_now(), source='dashboard', sync_state=PENDING))
    db.commit()
    check('выдача зарплаты будит программу сразу', quiet == {'commands': []}
          and http.get('/sync/desk?wait=10&payouts=1&commands=0', headers=KEY).json() == {'commands': [], 'payouts': True})
    check('старая программа о ней не спрашивает', http.get('/sync/desk?wait=0', headers=KEY).json() == {'commands': []})
    pay = http.get('/sync/payouts', headers=KEY).json()[0]
    # Корректировка ждёт только программу, которая их понимает (25.12.2026)
    db = SessionLocal()
    fix = SalaryPayout(shop_id=db.query(Shop).first().id, employee_local_id=pay['employee_local_id'], amount=-100, method='correction',
                       comment='проверка', source='dashboard', sync_state=PENDING)
    db.add(fix)
    db.commit()
    fix_id = fix.id
    db.close()
    old = [p['server_id'] for p in http.get('/sync/payouts', headers=KEY).json()]
    new = [p['server_id'] for p in http.get('/sync/payouts?corrections=1', headers=KEY).json()]
    check('старой программе корректировку не отдаём', fix_id not in old, str(old))
    check('новой — отдаём', fix_id in new, str(new))
    db = SessionLocal()
    db.query(SalaryPayout).filter(SalaryPayout.id == fix_id).delete()
    db.commit()
    db.close()
    http.post('/sync/payouts/ack', headers=KEY, json={'payouts': [{'server_id': pay['server_id'], 'local_id': 1, 'accepted': True}]})
    check('забрали — больше не будит', http.get('/sync/desk?wait=0&payouts=1', headers=KEY).json() == {'commands': []})
    db.close()

    db = SessionLocal()
    shop = db.query(Shop).first()
    person = db.query(ShopEmployee).filter(ShopEmployee.local_id == 1).first()
    first = desk.ask(db, shop, person, 'order', {'id': 101})
    check('команду забрали', [c['id'] for c in desk.take(db, shop.id)] == [first])
    check('сразу второй раз не отдаём', desk.take(db, shop.id) == [])
    row = db.get(DeskCommand, first)
    row.taken_at = shop_now() - timedelta(seconds=10)
    db.commit()
    check('без ответа — отдаём снова', [c['id'] for c in desk.take(db, shop.id)] == [first])
    check('не дождались — объясняем', 'не успел' in desk.give_up(db, first))
    row = db.get(DeskCommand, first)
    row.taken_at = None
    db.commit()
    check('отменённую цех не получит', desk.take(db, shop.id) == [])
    second = desk.ask(db, shop, person, 'order', {})
    desk.reply(db, shop, second, False, 'Смена закрыта')
    check('отказ цеха — словами', desk.answer_of(db, second) == {'ok': False, 'answer': 'Смена закрыта'})
    _account, other, _key = tenancy.create_account(db, 'Чужие', 'Чужая точка', slug='chuzhie', own=False)
    third = desk.ask(db, shop, person, 'order', {})
    check('чужая точка команду не видит и не ответит',
          desk.take(db, other.id) == [] and desk.reply(db, other, third, True, 1) is False)
    db.close()

    print('\n=== Страница клиента ===')
    talk = ivan.get('/m/order/101/chat').json()
    token = talk['link'].rsplit('/', 1)[1]
    check('ссылка есть, клиент ещё не открывал', len(token) >= 12 and talk['opened'] is False, str(talk))
    r = ivan.post('/m/order/101/chat', json={'text': 'Подойдите к машине'})
    check('пока не открыл — не доставлено', r.json()['channel'] is None, r.text)
    guest = TestClient(app)
    check('чужая ссылка не открывается', guest.get('/public/order/abcdefabcdef').status_code == 404)
    check('страница открывается без входа', guest.get(f'/n/{token}').status_code == 200 and 'Ваша машина' in guest.get(f'/n/{token}').text)
    page = guest.get(f'/public/order/{token}').json()
    check('клиент видит машину и сообщение', page['license_plate'] == 'А123ВВ777' and page['state'] == 'work'
          and page['messages'][0]['text'] == 'Подойдите к машине' and page['ready'], str(page))
    check('телефона и имени клиента на странице нет', 'phone' not in page and 'client' not in page)
    check('сотрудник видит: открыл и прочитал', (lambda t: t['opened'] and t['messages'][0]['read'])(ivan.get('/m/order/101/chat').json()))

    r = guest.post(f'/public/order/{token}', json={'text': 'А долго?'})
    check('клиент написал', r.status_code == 200 and r.json()['messages'][-1]['side'] == 'client', r.text)
    cars = {c['order_local_id']: c['unread'] for c in ivan.get('/m/cars').json()['cars']}
    check('у машины отметка', cars == {101: 1, 102: 0}, str(cars))
    check('приёмщику сразу не шумим', http.get('/sync/chat-notes', headers=KEY).json()['notes'] == [])
    db = SessionLocal()
    db.query(OrderMessage).filter(OrderMessage.side == 'client').update({'created_at': shop_now() - timedelta(minutes=5)})
    db.commit()
    db.close()
    notes = http.get('/sync/chat-notes', headers=KEY).json()['notes']
    check('пять минут не читают — приёмщику, один раз', notes and notes[0]['texts'] == ['А долго?']
          and http.get('/sync/chat-notes', headers=KEY).json()['notes'] == [], str(notes))
    ivan.get('/m/order/101/chat')
    check('прочитали — отметки нет', all(not c['unread'] for c in ivan.get('/m/cars').json()['cars']))
    check('пустое сообщение — нельзя', guest.post(f'/public/order/{token}', json={'text': '  '}).status_code == 400)

    r = ivan.post('/m/photo', files={'file': ('p.jpg', JPEG, 'image/jpeg')},
                  data={'order_local_id': '101', 'license_plate': 'А123ВВ777', 'comment': 'Грыжа'})
    check('фото доставлено на страницу — без Telegram и кабинета', r.status_code == 200 and r.json().get('sent') is True, r.text)
    page = guest.get(f'/public/order/{token}').json()
    check('снимок на странице', [m['comment'] for m in page['media']] == ['Грыжа'], str(page['media']))
    media = page['media'][0]['id']
    check('файл открывается по своей ссылке', guest.get(f'/public/order/{token}/media/{media}').content == JPEG)
    check('обложки и чужие файлы — нет', guest.get(f'/public/order/{token}/media/{photo_id}').status_code == 404)

    r = ivan.post('/m/offer', json={'order_local_id': 101, 'services': [11], 'comment': 'Ездить нельзя', 'photo_id': media})
    check('предложение без клиента в базе — раз страница открыта', r.status_code == 200 and r.json().get('sent'), r.text)
    offer = guest.get(f'/public/order/{token}').json()['offers'][0]
    check('вопрос с ценой', offer['total'] == 650 and offer['state'] == 'pending', str(offer))
    guest.post(f"/public/offer/{offer['token']}", json={'answer': 'yes'})
    check('согласие видно', guest.get(f'/public/order/{token}').json()['offers'][0]['state'] == 'yes')
    check('цех получит согласие', [o['state'] for o in http.get('/sync/offers', headers=KEY).json()['offers']] == ['yes'])

    r = http.post('/sync/ready', headers=KEY, json={'license_plate': 'А123ВВ777', 'order_local_id': 101})
    check('«Готово» — на страницу, хоть телефона и нет', r.json() == {'sent': True, 'channel': 'page'}, r.text)
    http.post('/sync/ready', headers=KEY, json={'license_plate': 'А123ВВ777', 'order_local_id': 101})
    texts = [m['text'] for m in guest.get(f'/public/order/{token}').json()['messages']]
    check('и один раз', texts.count('Машина готова, можно забирать') == 1, str(texts))
    r = http.post('/sync/ready', headers=KEY, json={'license_plate': 'К900ОР99', 'order_local_id': 102})
    check('страницу не открывал — честно «не сказали»', r.json()['sent'] is False, r.text)

    print('\n=== Статусы по машине ===')
    for kind, direction in (('start', 'tire'), ('move', 'wash')):
        r = http.post('/sync/status', headers=KEY, json={'kind': kind, 'direction': direction, 'license_plate': 'А123ВВ777', 'order_local_id': 101})
        check(f'{kind} — на страницу', r.status_code == 200 and r.json() == {'sent': True, 'channel': 'page'}, r.text)
    said = [m['text'] for m in guest.get(f'/public/order/{token}').json()['messages'] if m['side'] != 'client']
    check('клиент видит, что перевели', any('мойк' in t.lower() for t in said), str(said))
    r = http.post('/sync/status', headers=KEY, json={'kind': 'boom', 'direction': 'tire', 'license_plate': 'А123ВВ777', 'order_local_id': 101})
    check('неизвестный статус — отказ', r.status_code == 422, r.text)

    print('\n=== Календарь в телефоне ===')
    check('без права — нельзя', petr.post('/m/desk', json={'op': 'cal_day', 'args': {}}).status_code == 403)
    http.post('/sync/push', headers=KEY, json={'employees': [{'local_id': 2, 'name': 'Пётр', 'calendar_access': 1}]})
    check('телефон знает', petr.get('/m/me').json()['calendar'] == 1 and petr.get('/m/me').json()['orders'] is False)
    check('и наряды ему закрыты', petr.post('/m/desk', json={'op': 'start', 'args': {}}).status_code == 403)

    print('\n=== Чужая машина под тем же номером наряда ===')
    http.post('/sync/push', headers=KEY, json={'queue': {'cars_in_work': 1, 'open_posts': 2, 'shift_is_open': True,
                                                         'cars': [car(101, 'Е555ЕЕ77')]}})
    fresh = ivan.get('/m/order/101/chat').json()
    check('переписка новая, ссылка другая', fresh['messages'] == [] and not fresh['link'].endswith(token), str(fresh))
    check('старая ссылка — заказ закрыт', guest.get(f'/public/order/{token}').json()['state'] == 'gone')
    db = SessionLocal()
    db.query(OrderChat).filter(OrderChat.token == token).update({'created_at': shop_now() - timedelta(days=5)})
    db.commit()
    db.close()
    r = guest.post(f'/public/order/{token}', json={'text': 'Ау'})
    check('через три дня писать уже некуда', r.status_code == 400 and 'закончена' in r.text, r.text)

    print('\n=== Сотрудник работает в двух организациях ===')
    from app.api.photos import issue_link
    from app.models import Account
    db = SessionLocal()
    other = Account(name='Другая', slug='drugaya')
    db.add(other)
    db.flush()
    place = Shop(account_id=other.id, name='Шины на Мира', slug='mira')
    db.add(place)
    db.flush()
    db.add(ShopEmployee(shop_id=place.id, local_id=7, name='Иван', is_active=True, pin_hash=pin_hash('1111'), can_orders=False))
    db.commit()
    place_id = place.id
    db.close()
    def places():
        return ivan.get('/m/places').json()['places']

    check('одна точка — переключать нечего', len(places()) == 1)
    r = ivan.post('/m/connect', json={'link': issue_link(place_id)})
    rows = places()
    check('второй QR — телефон во второй точке, первую помнит', r.status_code == 200 and len(rows) == 2
          and [p['title'] for p in rows if p['current']] == ['Шины на Мира'], str(rows))
    check('нет кабинета в тарифе второй — к первой всё равно вернуться', ivan.get('/m/me').status_code == 402)
    db = SessionLocal()
    db.query(Account).filter(Account.slug == 'drugaya').update({'is_own': True})
    db.commit()
    db.close()
    me = ivan.get('/m/me').json()
    check('вход во второй — заново', me['shop'] == 'Шины на Мира' and me['employee'] is None, str(me))
    check('ПИН чужой точки не подходит', ivan.post('/m/login', json={'employee_local_id': 7, 'pin': '4827'}).status_code == 400)
    ivan.post('/m/login', json={'employee_local_id': 7, 'pin': '1111'})
    check('права у каждой точки свои', ivan.get('/m/me').json()['orders'] is False and ivan.get('/m/cars').json()['cars'] == [])
    back = next(p['id'] for p in rows if not p['current'])
    key = ivan.post('/m/place', json={'id': back}).json()['key']
    me = ivan.get('/m/me').json()
    check('вернулся — вход и права на месте, без QR и ПИН', me['orders'] is True and me['employee']['name'] == 'Иван' and len(places()) == 2 and key, str(me))
    check('чужую точку не открыть', petr.post('/m/place', json={'id': back}).status_code == 404)
    ivan.post('/m/connect', json={'link': issue_link(place_id)})
    check('QR второй раз — точка в списке одна', len(places()) == 2)

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for item in _failures:
        print(f'  - {item}')
    sys.exit(1)
print('Все проверки пройдены')
