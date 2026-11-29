"""
Календарь задач: обмен с цехом, дашборд, задачи из кабинета, сводка.

  · обмен: побеждает более поздняя правка — с любой стороны; при
    равенстве сервер свою строку не трогает;
  · since: отдаём только изменённое после; первый обмен — живые задачи
    за два месяца и всё, что впереди;
  · удаление доходит до второй стороны, а не теряется;
  · чужая точка чужих задач не видит и не затирает;
  · дашборд: поставить, поправить, перенести, отметить, удалить;
  · клиент заказал комплект из кабинета — ровно одна задача кладовщику,
    отменил запись — задача снята, перенесли — едет следом;
  · сообщения о складе — получателям склада, если они заданы;
  · сводка владельцу: утром раз и вечером раз, своим получателям;
  · мойка: направление ездит в обмене, старый цех — это шиномонтаж,
    у мойки только Рабочая и Поставки; календарь дашборда один на оба
    направления (direction пусто или all), tire и wash — фильтр; знает,
    включена ли мойка; в сводке — «Мойка:».
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_tasks_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER_PHONE = '+7 909 901-89-31'

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-key-for-tasks-calendar'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-tasks'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_OWNER_PHONE'] = OWNER_PHONE
os.environ['SERVER_OWNER_NAME'] = 'Иван Владелец'

import logging
from datetime import datetime, timedelta, time

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Appointment, Client, Shop, StoredSet, Task
from app.security import create_token
from app.services import notify, shop_settings, tasks, tenancy
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" +
          (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


def finish():
    print('-' * 60)
    if _failures:
        print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
        for item in _failures:
            print(f'  - {item}')
        sys.exit(1)
    print('Все проверки пройдены')
    sys.exit(0)


class CodeCatcher(logging.Handler):
    def __init__(self):
        super().__init__()
        self.code = None

    def emit(self, record):
        message = record.getMessage()
        if 'код' in message:
            self.code = message.strip().split()[-1]


catcher = CodeCatcher()
logging.getLogger('tire_server').addHandler(catcher)


# Telegram подменён: что ушло и в какой чат
sent = []


def fake_post(token, chat, text):
    sent.append((chat, text))
    return True


def sync_background(text, shop=None, kind=None):
    """Тот же путь, что в потоке, только сразу: тесту ждать нечего."""
    db = SessionLocal()
    try:
        notify.send(db, text, shop=getattr(shop, 'id', shop), kind=kind)
    finally:
        db.close()


notify._post = fake_post
notify.send_in_background = sync_background

KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}
TODAY = shop_now().date()
HOUR_AGO = (shop_now() - timedelta(hours=1)).replace(microsecond=0)


def iso(moment):
    return moment.isoformat(timespec='seconds')


def enter(http, phone, pin):
    http.post('/staff/code', json={'phone': phone})
    token = http.post('/staff/verify',
                      json={'phone': phone, 'code': catcher.code}).json()['token']
    headers = {'Authorization': f'Bearer {token}'}
    given = http.post('/staff/pin', json={'pin': pin}, headers=headers).json()
    return {'Authorization': f"Bearer {given['token']}"}


def task_row(uid, **extra):
    row = {'uid': uid, 'category': 'work', 'due_date': TODAY.isoformat(),
           'due_time': '10:00', 'title': 'Заказать грузики',
           'updated_at': iso(HOUR_AGO), 'created_by': 'Пётр'}
    row.update(extra)
    return row


def by_uid(rows, uid):
    return next((row for row in rows if row['uid'] == uid), None)


def server_task(uid):
    db = SessionLocal()
    try:
        return db.query(Task).filter(Task.uid == uid).all()
    finally:
        db.close()


with TestClient(app) as http:
    db = SessionLocal()
    shop = db.query(Shop).first()
    shop_id, slug, account_id = shop.id, shop.slug, shop.account_id
    other, other_key = tenancy.add_shop(db, shop.account, 'РИФ на Южной')
    other_id = other.id
    db.close()
    OTHER = {'X-Sync-Key': other_key}

    def exchange(since=None, tasks_in=(), counterparties=(), headers=KEY):
        answer = http.post('/sync/tasks', headers=headers, json={
            'since': since, 'tasks': list(tasks_in),
            'counterparties': list(counterparties)})
        return answer.status_code, answer.json()

    print('=== Обмен: первая присылка из цеха ===')
    code, first = exchange(None, [
        task_row('u-1'),
        task_row('u-old', due_date=(TODAY - timedelta(days=90)).isoformat(),
                 title='Давняя'),
        task_row('u-gone', deleted=True, title='Удалена в цеху'),
        task_row('u-bad', category='лишнее'),
        task_row('u-long', title='Я' * 500, note='н' * 9000,
                 license_plate='а 123 вв 777'),
    ], [{'uid': 'c-1', 'name': 'Еврошины', 'kind': 'Поставщик шин',
         'updated_at': iso(HOUR_AGO)}])
    check('обмен принят', code == 200, str(first)[:200])
    check('в ответе now', bool(first.get('now')), str(first.get('now')))
    check('принятая задача вернулась цеху', by_uid(first['tasks'], 'u-1') is not None)
    check('задача старше двух месяцев в первый обмен не едет',
          by_uid(first['tasks'], 'u-old') is None)
    check('удалённая в первый обмен не едет',
          by_uid(first['tasks'], 'u-gone') is None)
    check('чужой раздел не принят', 'u-bad' in first.get('rejected', []),
          str(first.get('rejected')))
    check('и не записан', not server_task('u-bad'))
    long_row = by_uid(first['tasks'], 'u-long')
    check('длинный заголовок обрезан',
          long_row is not None and len(long_row['title']) == 200)
    check('номер приведён к виду', long_row['license_plate'] == 'А123ВВ777',
          str(long_row['license_plate']))
    check('контрагент принят', by_uid(first['counterparties'], 'c-1') is not None)
    one = by_uid(first['tasks'], 'u-1')
    check('дата строкой YYYY-MM-DD', one['due_date'] == TODAY.isoformat())
    check('время правки — присланное, а не время доезда',
          one['updated_at'] == iso(HOUR_AGO), one['updated_at'])
    check('источник — цех', one['source'] == 'shop')
    cursor = first['now']

    print()
    print('=== since: только изменённое после ===')
    code, quiet = exchange(cursor)
    check('ничего не менялось — ничего не едет',
          code == 200 and quiet['tasks'] == [] and quiet['counterparties'] == [],
          str(quiet)[:200])

    print()
    print('=== Слияние: побеждает более поздняя правка ===')
    older = iso(HOUR_AGO - timedelta(minutes=30))
    exchange(cursor, [task_row('u-1', title='Старая правка', updated_at=older)])
    check('старая правка из цеха не затирает новую',
          server_task('u-1')[0].title == 'Заказать грузики')

    exchange(cursor, [task_row('u-1', title='Та же минута', updated_at=iso(HOUR_AGO))])
    check('при равенстве сервер свою строку не трогает',
          server_task('u-1')[0].title == 'Заказать грузики')

    newer = iso(HOUR_AGO + timedelta(minutes=10))
    code, answer = exchange(cursor, [task_row('u-1', title='Грузики, 2 коробки',
                                              updated_at=newer)])
    check('новая правка из цеха принята',
          server_task('u-1')[0].title == 'Грузики, 2 коробки')
    check('одна строка, не две', len(server_task('u-1')) == 1)
    cursor = answer['now']

    print()
    print('=== Дашборд ===')
    owner = enter(http, OWNER_PHONE, '4831')

    week = {'from': TODAY.isoformat(),
            'to': (TODAY + timedelta(days=6)).isoformat()}
    listed = http.get('/dashboard/tasks', headers=owner, params=week).json()
    check('задачи недели видны', by_uid(listed['tasks'], 'u-1') is not None,
          str(listed)[:200])
    check('название контрагента подставляется по uid',
          'counterparty_name' in by_uid(listed['tasks'], 'u-1'))
    check('удалённой в календаре нет', by_uid(listed['tasks'], 'u-gone') is None)

    nobody = http.post('/dashboard/tasks', headers=owner, json={
        'category': 'work', 'due_date': TODAY.isoformat(), 'title': 'Куда?'})
    check('точек две — без выбора точки задачу не ставим',
          nobody.status_code == 409, str(nobody.status_code))

    bad = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'category': 'garden', 'due_date': TODAY.isoformat(), 'title': 'x'})
    check('чужой раздел — отказ', bad.status_code == 400, str(bad.status_code))
    bad = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'category': 'work', 'due_date': TODAY.isoformat(), 'title': 'x',
        'due_time': '25:00'})
    check('несуществующее время — отказ', bad.status_code == 400)

    made = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'category': 'paint', 'due_date': TODAY.isoformat(), 'due_time': '9:30',
        'title': 'Покраска К555КК77', 'license_plate': 'к555кк77',
        'counterparty_uid': 'c-1', 'amount': '18700', 'note': 'R17 × 4'})
    check('задача поставлена', made.status_code == 200, made.text[:200])
    made = made.json()
    uid = made['uid']
    check('uid выдан сервером', len(uid) == 36, uid)
    check('источник — дашборд', made['source'] == 'dashboard')
    check('кто поставил', made['created_by'] == 'Иван Владелец',
          str(made['created_by']))
    check('время приведено к виду', made['due_time'] == '09:30')
    check('сумма числом', made['amount'] == 18700.0)
    check('контрагент по имени', made['counterparty_name'] == 'Еврошины')

    code, answer = exchange(cursor)
    check('задача из дашборда приехала в цех',
          by_uid(answer['tasks'], uid) is not None, str(answer)[:200])
    cursor = answer['now']

    moved = http.patch(f'/dashboard/tasks/{uid}', headers=owner, json={
        'due_date': (TODAY + timedelta(days=1)).isoformat(), 'due_time': None})
    check('перенесена на завтра',
          moved.status_code == 200 and moved.json()['due_date']
          == (TODAY + timedelta(days=1)).isoformat(), moved.text[:200])
    check('время снято', moved.json()['due_time'] is None)
    check('остальное не тронуто', moved.json()['title'] == 'Покраска К555КК77')

    done = http.patch(f'/dashboard/tasks/{uid}', headers=owner,
                      json={'done': True}).json()
    check('отмечено «сделано»', done['done_at'] is not None)
    check('и кем', done['done_by'] == 'Иван Владелец', str(done['done_by']))

    code, answer = exchange(cursor)
    pulled = by_uid(answer['tasks'], uid)
    check('правка из дашборда доехала до цеха',
          pulled is not None and pulled['done_at'] is not None, str(pulled))
    cursor = answer['now']

    undone = http.patch(f'/dashboard/tasks/{uid}', headers=owner,
                        json={'done': False}).json()
    check('отметку можно снять', undone['done_at'] is None
          and undone['done_by'] is None)

    gone = http.patch(f'/dashboard/tasks/{uid}', headers=owner,
                      json={'deleted': True})
    check('удалена', gone.status_code == 200 and gone.json()['deleted'] is True)
    listed = http.get('/dashboard/tasks', headers=owner,
                      params={'from': TODAY.isoformat(),
                              'to': (TODAY + timedelta(days=6)).isoformat()}).json()
    check('удалённой в календаре больше нет', by_uid(listed['tasks'], uid) is None)

    print()
    print('=== Удаление доходит до цеха ===')
    code, answer = exchange(cursor)
    pulled = by_uid(answer['tasks'], uid)
    check('цех получил удаление', pulled is not None and pulled['deleted'] is True,
          str(pulled))
    code, fresh = exchange(None)
    check('цеху с чистого листа удалённая не нужна',
          by_uid(fresh['tasks'], uid) is None)

    print()
    print('=== Удаление из цеха доходит до дашборда ===')
    exchange(answer['now'], [task_row('u-1', deleted=True,
                                      updated_at=iso(shop_now()))])
    listed = http.get('/dashboard/tasks', headers=owner, params=week).json()
    check('удалённая в цеху пропала из дашборда',
          by_uid(listed['tasks'], 'u-1') is None)

    print()
    print('=== Неотмеченные прошлые — сверху сегодня ===')
    exchange(None, [task_row('u-late', due_date=(TODAY - timedelta(days=3)).isoformat(),
                             title='Позвонить бухгалтеру', updated_at=iso(shop_now())),
                    task_row('u-late-done', due_date=(TODAY - timedelta(days=3)).isoformat(),
                             done_at=iso(HOUR_AGO), done_by='Пётр',
                             updated_at=iso(shop_now()))])
    listed = http.get('/dashboard/tasks', headers=owner, params=week).json()
    check('просроченная в списке «просрочено»',
          by_uid(listed['overdue'], 'u-late') is not None, str(listed['overdue'])[:200])
    check('сделанная прошлая — нет',
          by_uid(listed['overdue'], 'u-late-done') is None)
    later = http.get('/dashboard/tasks', headers=owner, params={
        'from': (TODAY + timedelta(days=7)).isoformat(),
        'to': (TODAY + timedelta(days=13)).isoformat()}).json()
    check('на будущей неделе «просрочено» не показываем', later['overdue'] == [])

    people = http.get('/dashboard/counterparties', headers=owner).json()
    check('контрагенты для выбора', [row['name'] for row in people] == ['Еврошины'],
          str(people))

    print()
    print('=== Чужая точка ===')
    code, alien = exchange(None, headers=OTHER)
    check('чужих задач не видит', alien['tasks'] == [] and alien['counterparties'] == [],
          str(alien)[:200])
    exchange(None, [task_row('u-late', title='Чужая с тем же uid',
                             updated_at=iso(shop_now() + timedelta(minutes=5)))],
             headers=OTHER)
    rows = server_task('u-late')
    mine = [row for row in rows if row.shop_id == shop_id]
    check('тот же uid у другой точки — другая задача',
          len(rows) == 2 and mine and mine[0].title == 'Позвонить бухгалтеру',
          str([(row.shop_id, row.title) for row in rows]))
    only = http.get('/dashboard/tasks', headers=owner,
                    params=dict(week, shop=other_id)).json()
    shown = only['overdue'] + only['tasks']
    check('дашборд по точке показывает только её',
          shown and all(row['shop_id'] == other_id for row in shown),
          str([(row['shop_id'], row['title']) for row in shown]))

    print()
    print('=== Кабинет: запись с комплектом со склада ===')
    db = SessionLocal()
    shop_settings.set_value(db, 'telegram_token', 'tok', shop=shop_id)
    shop_settings.set_value(db, 'telegram_chats', '100', shop=shop_id)
    shop_settings.set_value(db, 'telegram_chats_storage', '200', shop=shop_id)
    person = Client(account_id=account_id, phone='79160000001', name='Иван Петров')
    db.add(person)
    db.flush()
    sets = []
    for local_id, kind in ((58, 'Шины с дисками'), (59, 'Шины'), (60, 'Шины с дисками')):
        row = StoredSet(shop_id=shop_id, local_id=local_id, client_id=person.id,
                        license_plate='А123ВВ777', storage_type=kind,
                        diameter='R16', status='stored',
                        accepted_at=shop_now() - timedelta(days=100),
                        expires_at=shop_now() + timedelta(days=100))
        db.add(row)
        sets.append(row)
    db.commit()
    set_ids = [row.id for row in sets]
    cabinet = {'Authorization': f'Bearer {create_token(person.id)}'}
    db.close()

    at = datetime.combine(TODAY + timedelta(days=3), time(12, 0))
    sent.clear()
    booked = http.post(f'/booking?shop={slug}', headers=cabinet, json={
        'at': at.isoformat(), 'license_plate': 'А123ВВ777',
        'storage_ids': [set_ids[0]]})
    check('записался', booked.status_code == 200, booked.text[:200])
    appointment_id = booked.json()['id']

    # Хранение больше не в календаре (решение владельца 13.11.2026): задачи
    # нет — заказ комплекта уходит в цех обменом («Едут со склада»), а
    # кладовщику сразу Telegram
    check('задачи в календаре нет', not server_task(f'cab-appt-{appointment_id}'))

    def stored(set_id):
        db = SessionLocal()
        try:
            return db.query(StoredSet).filter(StoredSet.id == set_id).first()
        finally:
            db.close()

    check('комплект заказан к записи', stored(set_ids[0]).requested_for == at
          and stored(set_ids[0]).request_state == 'pending')
    check('сообщение ушло получателям склада, а не всем',
          [chat for chat, _ in sent] == ['200'], str(sent))
    check('в сообщении цеховой номер', sent and '№ 58' in sent[0][1],
          sent[0][1] if sent else '')

    cancelled = http.delete(f'/booking/{appointment_id}', headers=cabinet)
    check('запись отменена', cancelled.status_code == 200, cancelled.text[:200])
    check('заказ комплекта снят вместе с записью', stored(set_ids[0]).requested_for is None
          and stored(set_ids[0]).request_state == 'pending')

    print()
    print('=== Цех переносит и отменяет запись ===')
    at2 = datetime.combine(TODAY + timedelta(days=4), time(12, 0))
    booked = http.post(f'/booking?shop={slug}', headers=cabinet, json={
        'at': at2.isoformat(), 'license_plate': 'А123ВВ777',
        'storage_ids': [set_ids[1]]})
    check('записался второй раз', booked.status_code == 200, booked.text[:200])
    second_id = booked.json()['id']

    moved = http.patch(f'/sync/appointments/{second_id}', headers=KEY, json={
        'scheduled_at': at2.replace(hour=15).isoformat()})
    check('перенесли', moved.status_code == 200, moved.text[:200])
    check('заказ комплекта поехал следом', stored(set_ids[1]).requested_for == at2.replace(hour=15),
          str(stored(set_ids[1]).requested_for))

    http.patch(f'/sync/appointments/{second_id}', headers=KEY,
               json={'status': 'cancelled'})
    check('цех отменил — заказ снят', stored(set_ids[1]).requested_for is None)

    print()
    print('=== Кабинет: «привезите комплект к дате» ===')
    sent.clear()
    # За двое суток со следующего дня (13.11.2026) — не раньше чем через три дня
    wanted = datetime.combine(TODAY + timedelta(days=3), time(10, 0))
    first_try = http.post(f'/storage/{set_ids[2]}/request', headers=cabinet,
                          json={'at': wanted.isoformat()})
    check('заявка принята', first_try.status_code == 200, first_try.text[:200])
    check('задачи в календаре нет', not server_task(f'cab-req-{set_ids[2]}'))
    check('сообщения — кладовщику', sent and all(chat == '200' for chat, _ in sent),
          str(sent))

    http.delete(f'/storage/{set_ids[2]}/request', headers=cabinet)
    check('заявку отменили', stored(set_ids[2]).requested_for is None)

    print()
    print('=== Получатели склада не заданы — общие ===')
    db = SessionLocal()
    shop_settings.set_value(db, 'telegram_chats_storage', '', shop=shop_id)
    db.close()
    sent.clear()
    http.post(f'/storage/{set_ids[2]}/request', headers=cabinet,
              json={'at': wanted.isoformat()})
    check('ушло общим получателям', [chat for chat, _ in sent] == ['100'], str(sent))

    db = SessionLocal()
    check('у другой точки сообщения не настроены — ей ничего',
          notify.send(db, 'проверка', shop=other_id) == 0)
    check('без точки — никому', notify.send(db, 'проверка') == 0)
    db.close()

    print()
    print('=== Сводка владельцу ===')
    db = SessionLocal()
    shop_settings.set_value(db, 'telegram_chats_digest', '300', shop=shop_id)
    db.close()

    def digest(hour, minute=0):
        db = SessionLocal()
        try:
            here = db.get(Shop, shop_id)
            return tasks.digest_for_shop(
                db, here, now=datetime.combine(TODAY, time(hour, minute)))
        finally:
            db.close()

    exchange(None, [task_row('u-today', due_time='11:00', title='Привезти шины',
                             category='tires', license_plate='К555КК77',
                             updated_at=iso(shop_now()))])

    sent.clear()
    check('до утра — ничего', digest(8, 30) == [] and sent == [])
    check('утром — сводка', digest(9, 5) == ['morning'], str(sent))
    check('утренняя — получателям сводки', [chat for chat, _ in sent] == ['300'],
          str(sent))
    text = sent[0][1] if sent else ''
    check('в ней задачи на сегодня', 'На сегодня' in text and 'Привезти шины' in text
          and 'К555КК77' in text and 'Шины' in text, text)
    check('и сколько просрочено', 'Просрочено: 2' in text, text)
    check('сделанные не попали', 'Заказать грузики' not in text, text)

    sent.clear()
    check('второй раз утром — нет', digest(9, 10) == [] and sent == [])
    check('днём — нет', digest(15, 0) == [] and sent == [])
    check('вечером — что не отмечено', digest(20, 1) == ['evening'], str(sent))
    text = sent[0][1] if sent else ''
    check('вечерняя — список', 'Не отмечено: 4' in text
          and 'Позвонить бухгалтеру' in text, text)
    sent.clear()
    check('второй раз вечером — нет', digest(20, 6) == [] and sent == [])

    db = SessionLocal()
    for key in ('task_digest_sent_morning', 'task_digest_sent_evening'):
        shop_settings.set_value(db, key, '', shop=shop_id)
    shop_settings.set_value(db, 'telegram_chats_digest', '', shop=shop_id)
    db.close()
    sent.clear()
    check('утро после вечера не шлём', digest(21, 0) == ['evening'], str(sent))
    check('получателей сводки нет — общим', [chat for chat, _ in sent] == ['100'],
          str(sent))

    db = SessionLocal()
    shop_settings.set_value(db, 'task_digest_sent_evening', '', shop=shop_id)
    shop_settings.set_value(db, 'task_digest_enabled', '0', shop=shop_id)
    db.close()
    sent.clear()
    check('выключено — не шлём', digest(21, 0) == [] and sent == [])

    db = SessionLocal()
    result = tasks.send_digests(db, now=datetime.combine(TODAY, time(9, 5)))
    db.close()
    check('обход всех точек не падает на точке без бота',
          result == {'morning': 0, 'evening': 0}, str(result))

    print()
    print('=== Мойка: свой слой календаря ===')
    code, answer = exchange(None, [
        task_row('w-1', direction='wash', category='supply',
                 title='Привезти химию', updated_at=iso(shop_now())),
        task_row('w-old', title='Старый цех', updated_at=iso(shop_now())),
        task_row('w-odd', direction='гараж', title='Непонятное направление',
                 updated_at=iso(shop_now())),
        task_row('w-bad', direction='wash', category='storage',
                 updated_at=iso(shop_now())),
        task_row('w-bad2', category='supply', updated_at=iso(shop_now())),
    ], [{'uid': 'c-wash', 'name': 'АвтоХим', 'direction': 'wash',
         'updated_at': iso(shop_now())},
        {'uid': 'c-old', 'name': 'Старый поставщик',
         'updated_at': iso(shop_now())}])
    check('обмен с мойкой принят', code == 200, str(answer)[:200])
    wash_row = by_uid(answer['tasks'], 'w-1')
    check('направление задачи доехало туда и обратно',
          wash_row is not None and wash_row['direction'] == 'wash'
          and wash_row['category'] == 'supply', str(wash_row))
    check('без направления — шиномонтаж',
          by_uid(answer['tasks'], 'w-old')['direction'] == 'tire')
    check('непонятное направление — шиномонтаж',
          by_uid(answer['tasks'], 'w-odd')['direction'] == 'tire')
    check('«Хранение» у мойки не принято',
          'w-bad' in answer['rejected'] and not server_task('w-bad'),
          str(answer['rejected']))
    check('«Поставки» у шиномонтажа не приняты',
          'w-bad2' in answer['rejected'] and not server_task('w-bad2'),
          str(answer['rejected']))
    check('у контрагента своё направление',
          by_uid(answer['counterparties'], 'c-wash')['direction'] == 'wash'
          and by_uid(answer['counterparties'], 'c-old')['direction'] == 'tire')
    old_one = by_uid(answer['counterparties'], 'c-old')
    check('без ролей — исполнитель без скидки',
          old_one['is_executor'] is True and old_one['is_customer'] is False
          and old_one['discount_percent'] == 0, str(old_one))

    print()
    print('=== Роли и скидка контрагента ===')
    code, answer = exchange(cursor, [], [
        {'uid': 'c-taxi', 'name': 'ООО «Такси-Сервис»', 'is_executor': False,
         'is_customer': True, 'discount_percent': 7, 'updated_at': iso(shop_now())}])
    taxi = by_uid(answer['counterparties'], 'c-taxi')
    check('заказчик со скидкой доехал', code == 200 and taxi is not None
          and taxi['is_customer'] is True and taxi['is_executor'] is False
          and taxi['discount_percent'] == 7, str(taxi))
    code, answer = exchange(cursor, [], [
        {'uid': 'c-taxi', 'name': 'ООО «Такси-Сервис»', 'note': 'старый цех',
         'updated_at': iso(shop_now() + timedelta(seconds=5))}])
    taxi = by_uid(answer['counterparties'], 'c-taxi')
    check('старый цех без ролей их не стирает', taxi is not None
          and taxi['is_customer'] is True and taxi['discount_percent'] == 7, str(taxi))
    code, answer = exchange(cursor, [], [
        {'uid': 'c-taxi', 'name': 'ООО «Такси-Сервис»', 'discount_percent': 900,
         'updated_at': iso(shop_now() + timedelta(seconds=10))}])
    taxi = by_uid(answer['counterparties'], 'c-taxi')
    check('скидка не больше 100%', taxi['discount_percent'] == 100, str(taxi))
    check('у старых задач — шиномонтаж',
          all(row['direction'] == 'tire' for row in answer['tasks']
              if row['uid'] not in ('w-1',)),
          str({row['uid']: row['direction'] for row in answer['tasks']}))

    # Старый цех отметил задачу мойки, не зная о направлении: она
    # остаётся мойкой, а не переезжает в шиномонтаж
    exchange(answer['now'], [task_row('w-1', category='supply', title='Привезти химию',
                                      done_at=iso(shop_now()), done_by='Пётр',
                                      updated_at=iso(shop_now() + timedelta(minutes=1)))])
    kept = server_task('w-1')[0]
    check('правка старого цеха не переносит задачу из мойки',
          kept.direction == 'wash' and kept.done_at is not None, kept.direction)

    print()
    print('=== Мойка в дашборде ===')
    # Календарь у шиномонтажа и мойки один: без direction и с all —
    # обоих направлений, tire и wash — фильтр
    plain_view = http.get('/dashboard/tasks', headers=owner,
                          params=dict(week, shop=slug)).json()
    check('без direction — оба направления',
          plain_view['direction'] == 'all'
          and by_uid(plain_view['tasks'], 'w-1') is not None
          and by_uid(plain_view['tasks'], 'w-old') is not None,
          str([row['uid'] for row in plain_view['tasks']]))
    all_view = http.get('/dashboard/tasks', headers=owner,
                        params=dict(week, shop=slug, direction='all')).json()
    check('direction=all — оба направления',
          all_view['direction'] == 'all'
          and {row['direction'] for row in all_view['tasks']} == {'tire', 'wash'}
          and [row['uid'] for row in all_view['tasks']]
          == [row['uid'] for row in plain_view['tasks']],
          str([(row['uid'], row['direction']) for row in all_view['tasks']]))
    tire_view = http.get('/dashboard/tasks', headers=owner,
                         params=dict(week, shop=slug, direction='tire')).json()
    check('direction=tire — только шиномонтаж',
          tire_view['direction'] == 'tire'
          and by_uid(tire_view['tasks'], 'w-1') is None
          and by_uid(tire_view['tasks'], 'w-old') is not None,
          str([row['uid'] for row in tire_view['tasks']]))
    check('и просроченные — только шиномонтажа',
          all(row['direction'] == 'tire' for row in tire_view['overdue']))
    odd_view = http.get('/dashboard/tasks', headers=owner,
                        params=dict(week, shop=slug, direction='гараж')).json()
    check('непонятный direction — оба, а не отказ',
          odd_view['direction'] == 'all'
          and len(odd_view['tasks']) == len(all_view['tasks']))
    wash_view = http.get('/dashboard/tasks', headers=owner,
                         params=dict(week, shop=slug, direction='wash')).json()
    check('слой мойки — только её задачи',
          [row['uid'] for row in wash_view['tasks']] == ['w-1'],
          str([row['uid'] for row in wash_view['tasks']]))
    check('и просроченные — только мойки',
          all(row['direction'] == 'wash' for row in wash_view['overdue']))
    check('мойка по умолчанию выключена', tire_view['wash_enabled'] is False)

    db = SessionLocal()
    shop_settings.set_value(db, 'direction_wash', '1', shop=shop_id)
    db.close()
    on = http.get('/dashboard/tasks', headers=owner, params=dict(week, shop=slug)).json()
    check('включили мойку — дашборд это знает', on['wash_enabled'] is True)
    off = http.get('/dashboard/tasks', headers=owner,
                   params=dict(week, shop=other_id)).json()
    check('у другой точки мойки нет', off['wash_enabled'] is False)
    every = http.get('/dashboard/tasks', headers=owner, params=week).json()
    check('по всем точкам — есть, если хоть одна с мойкой',
          every['wash_enabled'] is True)
    db = SessionLocal()
    shop_settings.set_value(db, 'direction_wash', '', shop=shop_id)
    db.close()
    blank = http.get('/dashboard/tasks', headers=owner, params=dict(week, shop=slug)).json()
    check('пустая настройка — мойки нет', blank['wash_enabled'] is False)

    people = http.get('/dashboard/counterparties', headers=owner,
                      params={'shop': slug, 'direction': 'wash'}).json()
    check('контрагенты мойки — свои', [row['name'] for row in people] == ['АвтоХим'],
          str(people))
    people = http.get('/dashboard/counterparties', headers=owner,
                      params={'shop': slug, 'direction': 'tire'}).json()
    check('контрагенты шиномонтажа — без мойки',
          'АвтоХим' not in [row['name'] for row in people]
          and 'Еврошины' in [row['name'] for row in people], str(people))
    people = http.get('/dashboard/counterparties', headers=owner,
                      params={'shop': slug}).json()
    check('без direction — контрагенты обоих направлений',
          'АвтоХим' in [row['name'] for row in people]
          and 'Еврошины' in [row['name'] for row in people], str(people))
    people = http.get('/dashboard/counterparties', headers=owner,
                      params={'shop': slug, 'direction': 'all'}).json()
    check('direction=all — тоже оба',
          {row['direction'] for row in people} == {'tire', 'wash'}, str(people))

    made = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'direction': 'wash', 'category': 'supply', 'due_date': TODAY.isoformat(),
        'title': 'Заказать шампунь', 'counterparty_uid': 'c-wash'})
    check('задача мойки из дашборда', made.status_code == 200
          and made.json()['direction'] == 'wash', made.text[:200])
    wash_uid = made.json()['uid']
    check('контрагент мойки по имени', made.json()['counterparty_name'] == 'АвтоХим')
    plain = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'category': 'work', 'due_date': TODAY.isoformat(), 'title': 'Без слоя'})
    check('без direction — шиномонтаж', plain.status_code == 200
          and plain.json()['direction'] == 'tire', plain.text[:200])
    bad = http.post(f'/dashboard/tasks?shop={slug}', headers=owner, json={
        'direction': 'wash', 'category': 'paint', 'due_date': TODAY.isoformat(),
        'title': 'Покраска на мойке'})
    check('покраска у мойки — отказ с понятной причиной',
          bad.status_code == 400 and 'мойки' in bad.json().get('detail', ''),
          bad.text[:200])

    moved = http.patch(f'/dashboard/tasks/{wash_uid}', headers=owner,
                       json={'category': 'work'})
    check('раздел меняется внутри слоя', moved.status_code == 200
          and moved.json()['category'] == 'work'
          and moved.json()['direction'] == 'wash', moved.text[:200])
    wrong = http.patch(f'/dashboard/tasks/{wash_uid}', headers=owner,
                       json={'category': 'storage'})
    check('в раздел другого слоя — отказ', wrong.status_code == 400
          and 'мойки' in wrong.json().get('detail', ''), wrong.text[:200])
    stay = http.patch(f'/dashboard/tasks/{wash_uid}', headers=owner,
                      json={'direction': 'tire', 'title': 'Заказать шампунь, 2 канистры'})
    check('правкой слой не меняется', stay.status_code == 200
          and stay.json()['direction'] == 'wash', stay.text[:200])

    code, answer = exchange(cursor)
    pulled = by_uid(answer['tasks'], wash_uid)
    check('задача мойки из дашборда приехала в цех с направлением',
          pulled is not None and pulled['direction'] == 'wash', str(pulled))

    print()
    print('=== Мойка в сводке ===')
    db = SessionLocal()
    rows = (db.query(Task).filter(Task.shop_id == shop_id,
                                  Task.uid.in_([wash_uid, 'w-old']))
            .order_by(Task.uid).all())
    text = tasks.morning_text(rows, [])
    evening = tasks.evening_text(rows, [])
    db.close()
    lines = text.split('\n')
    check('задача мойки помечена «Мойка:»',
          any(line.startswith('Мойка: ') and 'шампунь' in line for line in lines), text)
    check('задача шиномонтажа — без пометки',
          any('Старый цех' in line and not line.startswith('Мойка') for line in lines),
          text)
    check('и вечером тоже', 'Мойка: ' in evening, evening)

finish()
