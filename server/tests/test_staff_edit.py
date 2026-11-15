"""
Доступ: смотреть и редактировать — отдельно (решение владельца 15.11.2026).

  · у каждого человека по каждому разделу: нет / смотрит / редактирует;
  · «смотрит» — открыть можно, поменять нельзя (сервер отвечает 403);
  · «редактирует» включает «смотрит»;
  · партнёры — свой раздел, не вместе с календарём;
  · сняли всё — у человека ничего, а не «как у роли»;
  · в списке разделов нет выключенного: склада, хранения без шиномонтажа.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_staff_edit_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER_PHONE = '+7 909 901-89-61'
ADMIN_PHONE = '+7 916 555-12-61'

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-key-for-staff-edit-12345'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-staff-edit'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_OWNER_PHONE'] = OWNER_PHONE
os.environ['SERVER_OWNER_NAME'] = 'Иван Владелец'

import logging

from fastapi.testclient import TestClient

from app.main import app

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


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
KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}


def enter(http, phone, pin):
    http.post('/staff/code', json={'phone': phone})
    token = http.post('/staff/verify', json={'phone': phone, 'code': catcher.code}).json()['token']
    headers = {'Authorization': f'Bearer {token}'}
    given = http.post('/staff/pin', json={'pin': pin}, headers=headers).json()
    return {'Authorization': f"Bearer {given['token']}"}


with TestClient(app) as http:
    http.post('/sync/push', headers=KEY, json={'settings': {'shop_name': 'РИФ'}})
    owner = enter(http, OWNER_PHONE, '4832')
    added = http.post('/staff/people', headers=owner, json={
        'phone': ADMIN_PHONE, 'name': 'Ольга', 'role': 'admin'}).json()
    person = f"/staff/people/{added['id']}"

    enter(http, ADMIN_PHONE, '5821')

    def as_admin(permissions):
        # Права поменяли — прежний вход не годится, входим ПИНом заново
        http.patch(person, headers=owner, json={'permissions': permissions})
        token = http.post('/staff/login', json={'phone': ADMIN_PHONE, 'pin': '5821'}).json()['token']
        return {'Authorization': f'Bearer {token}'}

    def blocked(response):
        return response.status_code == 403

    print('=== Админ по умолчанию — как было: и смотрит, и редактирует ===')
    check('у админа по роли — календарь и партнёры с правкой, запись с настройками',
          {'calendar', 'calendar_edit', 'partners', 'partners_edit', 'booking', 'booking_edit'}
          <= set(added['permissions']) and 'staff' not in added['permissions'],
          str(added['permissions']))

    print('\n=== Календарь ===')
    admin = as_admin(['calendar'])
    check('смотрит — задачи открываются', http.get('/dashboard/tasks', headers=admin).status_code == 200)
    check('смотрит — поставить задачу нельзя',
          blocked(http.post('/dashboard/tasks', headers=admin, json={'title': 'Позвонить'})))
    check('смотрит — поправить нельзя',
          blocked(http.patch('/dashboard/tasks/abc', headers=admin, json={'done': True})))
    check('партнёры вместе с календарём больше не открываются',
          blocked(http.get('/dashboard/partners', headers=admin)))
    admin = as_admin(['calendar_edit'])
    check('редактирует — и смотреть тоже', http.get('/dashboard/tasks', headers=admin).status_code == 200)
    check('редактирует — ставить можно (не 403)',
          not blocked(http.post('/dashboard/tasks', headers=admin, json={'title': 'Позвонить'})))

    print('\n=== Партнёры ===')
    admin = as_admin(['partners'])
    check('смотрит — список работ', http.get('/dashboard/partners', headers=admin).status_code == 200)
    check('смотрит — оплатить партнёру нельзя',
          blocked(http.post('/dashboard/partners/pay', headers=admin,
                            json={'uids': ['x'], 'method': 'cash'})))
    check('смотрит — цену вписать нельзя',
          blocked(http.post('/dashboard/partners/x/price', headers=admin, json={'price': 100})))
    admin = as_admin(['partners_edit'])
    check('редактирует — оплата доходит до проверки работы (не 403)',
          not blocked(http.post('/dashboard/partners/pay', headers=admin,
                                json={'uids': ['x'], 'method': 'cash'})))

    print('\n=== Онлайн-запись ===')
    admin = as_admin(['booking'])
    check('смотрит — настройки видно',
          http.get('/dashboard/booking-settings', headers=admin).status_code == 200)
    check('смотрит — поменять нельзя',
          blocked(http.put('/dashboard/booking-settings', headers=admin, json={'booking_posts': 2})))
    admin = as_admin(['booking_edit'])
    check('редактирует — меняет',
          http.put('/dashboard/booking-settings', headers=admin, json={'booking_posts': 2}).status_code == 200)

    print('\n=== Доступ ===')
    admin = as_admin(['staff_view'])
    check('смотрит — видно, у кого какой доступ',
          http.get('/staff/people', headers=admin).status_code == 200)
    check('смотрит — завести человека нельзя',
          blocked(http.post('/staff/people', headers=admin, json={'phone': '+7 900 000-00-61'})))
    check('смотрит — поменять права нельзя',
          blocked(http.patch(person, headers=admin, json={'permissions': ['staff']})))

    print('\n=== Сняли всё ===')
    admin = as_admin([])
    check('ничего — и календаря нет, а не права роли',
          blocked(http.get('/dashboard/tasks', headers=admin))
          and blocked(http.get('/dashboard/partners', headers=admin)))

    print('\n=== Выключенное не показывается ===')
    sections = {s['key'] for s in http.get('/staff/roles', headers=owner).json()['sections']}
    check('склад выключен — раздела «Склад» нет', 'stock' not in sections, str(sections))
    check('шиномонтаж есть — «Хранение шин» есть', 'storage' in sections)
    http.post('/sync/push', headers=KEY, json={'settings': {'stock_enabled': '1', 'direction_tire': '0'}})
    roles = http.get('/staff/roles', headers=owner).json()
    sections = {s['key']: s for s in roles['sections']}
    check('склад включили — появился', 'stock' in sections)
    check('шиномонтаж выключили — «Хранения шин» нет', 'storage' not in sections)
    check('у раздела только смотреть — нет «редактирует»', sections['orders']['edit'] is None)
    check('у календаря — что значит «редактирует»',
          sections['calendar']['edit'] == 'calendar_edit' and sections['calendar']['edit_hint'])

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
