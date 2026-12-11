"""
Второй телефон клиента и адреса «Заезда» (владелец 11.12.2026).

  · второй номер приходит из цеха обменом и убирается так же;
  · по второму номеру находится карточка из цеха, а не пустой кабинет;
  · у чужой организации тот же номер — другой человек;
  · сайт и страницы скачивания (setup) переезжают к главной организации.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_second_phone_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-second-phone-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-second-phone'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Client, Shop
from app.models.account import AccountDomain, ROLE_SETUP, KIND_OURS, DOMAIN_ACTIVE
from app.services import client_phones, tenancy
from app.services.auth_service import AuthService

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}
MAIN, SECOND = '79990000001', '79990000002'


def push(http, key, phone2):
    client = {'local_id': 1, 'phone': '+' + MAIN, 'name': 'Анна'}
    if phone2 is not None:
        client['phone2'] = phone2
    return http.post('/sync/push', headers=key, json={'clients': [client]})


with TestClient(app) as http:
    db = SessionLocal()
    shop = db.query(Shop).first()
    account = shop.account_id

    print('=== Второй номер приходит из цеха ===')
    # Человек сначала завёл кабинет на второй номер — пустой
    lonely = Client(phone=SECOND, account_id=account)
    db.add(lonely)
    db.commit()
    check('обмен принят', push(http, KEY, '8 (999) 000-00-02').status_code == 200)
    db.expire_all()
    card = db.query(Client).filter(Client.phone == MAIN, Client.account_id == account).one()
    check('второй номер записан', card.phone2 == SECOND, str(card.phone2))
    check('по основному — карточка из цеха', client_phones.find(db, MAIN, account).id == card.id)
    check('по второму — тоже она, а не пустой кабинет', client_phones.find(db, SECOND, account).id == card.id)
    check('вход в кабинет по второму номеру — к ней же',
          AuthService(db, account_id=account)._client(SECOND).id == card.id)

    print('\n=== Чужая организация ===')
    _, stranger, stranger_key = tenancy.create_account(db, 'Чужой шиномонтаж')
    check('у чужих этот номер — никто', client_phones.find(db, SECOND, stranger.account_id) is None)

    print('\n=== Второй номер убрали ===')
    push(http, KEY, '')
    db.expire_all()
    card = db.query(Client).filter(Client.phone == MAIN, Client.account_id == account).one()
    check('второго номера нет', card.phone2 is None, str(card.phone2))
    check('по нему снова свой кабинет', client_phones.find(db, SECOND, account).id == lonely.id)
    push(http, KEY, None)
    db.expire_all()
    check('старая программа без поля — тоже «нет»', db.get(Client, card.id).phone2 is None)

    print('\n=== Адреса «Заезда» — у главной организации ===')
    other, _shop, _key = tenancy.create_account(db, 'Заезд-тест', 'Заезд-тест', slug='zaezd-test', own=True)
    os.environ['SERVER_HOME_ACCOUNT'] = 'zaezd-test'
    db.add(AccountDomain(account_id=account, name='setup.old-test.ru', role=ROLE_SETUP,
                         kind=KIND_OURS, status=DOMAIN_ACTIVE))
    db.commit()
    moved = tenancy.setup_to_home(db)
    db.expire_all()
    row = db.query(AccountDomain).filter(AccountDomain.name == 'setup.old-test.ru').one()
    check('setup-адрес переехал к главной', moved >= 1 and row.account_id == other.id, f'{moved} {row.account_id}')
    check('второй раз переносить нечего', tenancy.setup_to_home(db) == 0)
    os.environ.pop('SERVER_HOME_ACCOUNT', None)
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
