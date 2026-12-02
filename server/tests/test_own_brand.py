"""
Свой бренд партнёра в программе (решение владельца 02.12.2026): владелец
«Заезда» включает в админке — программа точки получает при обмене название
и версию логотипа, сам логотип — отдельным запросом; выключили — {own: False}.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_own_brand_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER_PHONE = '+7 909 901-89-52'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-key-own-brand'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-own-brand'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_OWNER_PHONE'] = OWNER_PHONE
os.environ['SERVER_OWNER_NAME'] = 'Иван Владелец'

import logging

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Account, Shop
from app.services import branding

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


class CodeCatcher(logging.Handler):
    code = None

    def emit(self, record):
        message = record.getMessage()
        if 'код' in message:
            CodeCatcher.code = message.strip().split()[-1]


logging.getLogger('tire_server').addHandler(CodeCatcher())

KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}


def enter(http, phone, pin):
    http.post('/staff/code', json={'phone': phone})
    token = http.post('/staff/verify', json={'phone': phone, 'code': CodeCatcher.code}).json()['token']
    headers = {'Authorization': f'Bearer {token}'}
    given = http.post('/staff/pin', json={'pin': pin}, headers=headers).json()
    return {'Authorization': f"Bearer {given['token']}"}


with TestClient(app) as http:
    owner = enter(http, OWNER_PHONE, '4832')
    db = SessionLocal()
    account = db.query(Account).first()
    ACC = account.id
    db.close()

    print('=== Выключено — значок «Заезда» ===')
    pushed = http.post('/sync/push', headers=KEY, json={'settings': {}}).json()
    check('по умолчанию своего бренда нет', pushed.get('brand') == {'own': False}, str(pushed.get('brand')))
    check('логотип программе не отдаётся', http.get('/sync/brand-logo', headers=KEY).status_code == 404)

    print('\n=== Включили в админке ===')
    answer = http.post(f'/platform/accounts/{ACC}/terms', headers=owner, json={'own_brand': True})
    check('выключатель «свой бренд» сохраняется', answer.status_code == 200, answer.text[:200])
    db = SessionLocal()
    check('в базе включено', db.get(Account, ACC).own_brand is True)
    db.close()
    pushed = http.post('/sync/push', headers=KEY, json={'settings': {}}).json()
    check('включено, логотипа нет — версия пустая', pushed['brand']['own'] is True and pushed['brand']['logo'] == ''
          and pushed['brand']['name'], str(pushed['brand']))

    import io
    from PIL import Image
    raw = io.BytesIO()
    Image.new('RGB', (300, 120), (200, 30, 30)).save(raw, 'PNG')
    db = SessionLocal()
    acc = db.get(Account, ACC)
    branding.set_brand(db, acc, name='Колёса+')
    branding.set_logo(db, acc, raw.getvalue())
    db.close()
    pushed = http.post('/sync/push', headers=KEY, json={'settings': {}}).json()
    check('с логотипом: название и версия', pushed['brand']['own'] and pushed['brand']['name'] == 'Колёса+'
          and len(pushed['brand']['logo']) == 14, str(pushed['brand']))
    logo = http.get('/sync/brand-logo', headers=KEY)
    check('логотип программе — PNG', logo.status_code == 200 and logo.content[:4] == b'\x89PNG')
    check('без ключа обмена — нельзя', http.get('/sync/brand-logo').status_code in (401, 403))

    print('\n=== Выключили ===')
    http.post(f'/platform/accounts/{ACC}/terms', headers=owner, json={'own_brand': False})
    pushed = http.post('/sync/push', headers=KEY, json={'settings': {}}).json()
    check('выключили — программе {own: False}', pushed.get('brand') == {'own': False})
    check('и логотип больше не отдаётся', http.get('/sync/brand-logo', headers=KEY).status_code == 404)

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for name in _failures:
        print('  -', name)
    sys.exit(1)
print('Все проверки пройдены')
