"""
Точка начинает с чистого листа (04.12.2026).

  · без разрешения на сервере — отказ, данные на месте;
  · разрешили — наряды, смены, касса, хранение, фото, клиенты стёрты;
  · сотрудники, прайс, настройки и соседняя организация не тронуты.
"""
import os
import sys
import tempfile
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_start_over_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-start-over-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-start-over'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Client, OrderPhoto, Shop, ShopEmployee, ShopShift, StoredSet, Visit
from app.services import shop_settings, tenancy
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}
NOW = shop_now().replace(microsecond=0)


def data():
    moment = NOW.isoformat()
    return {'clients': [{'local_id': 1, 'phone': '+79990000001', 'name': 'Анна'}],
            'cars': [{'local_id': 1, 'license_plate': 'А111АА77', 'client_local_id': 1}],
            'employees': [{'local_id': 1, 'name': 'Марат', 'salary_percent': 40, 'is_active': True}],
            'shifts': [{'local_id': 1, 'started_at': moment, 'status': 'open'}],
            'visits': [{'local_id': 1, 'client_local_id': 1, 'license_plate': 'А111АА77', 'visited_at': moment,
                        'changed_at': moment, 'total_amount': 1000, 'shift_local_id': 1}],
            'storage': [{'local_id': 1, 'client_local_id': 1, 'license_plate': 'А111АА77', 'storage_type': 'Шины',
                         'diameter': 'R16', 'accepted_at': moment, 'status': 'stored'}]}


with TestClient(app) as http:
    db = SessionLocal()
    shop = db.query(Shop).first()
    _, stranger, stranger_key = tenancy.create_account(db, 'Чужой шиномонтаж')
    for key in (KEY, {'X-Sync-Key': stranger_key}):
        answer = http.post('/sync/push', headers=key, json=data())
        check('данные приняты', answer.status_code == 200, answer.text[:300])
    db.add(OrderPhoto(shop_id=shop.id, order_local_id=1, kind='cover', path='no.jpg', created_at=NOW))
    db.commit()

    def count(model, of=None):
        db.expire_all()
        return db.query(model).filter(model.shop_id == (of or shop).id).count()

    check('не разрешили — так и скажет', http.get('/sync/start-over', headers=KEY).json() == {'allowed': False})
    check('и не сотрёт', http.post('/sync/start-over', headers=KEY).status_code == 403 and count(Visit) == 1)
    shop_settings.set_value(db, 'start_over_until', (NOW - timedelta(days=1)).isoformat(), shop=shop)
    check('разрешение вышло — не сотрёт', http.post('/sync/start-over', headers=KEY).status_code == 403)
    shop_settings.set_value(db, 'start_over_until', (NOW + timedelta(days=1)).isoformat(), shop=shop)
    check('без ключа — нельзя', http.post('/sync/start-over').status_code in (401, 403))
    answer = http.post('/sync/start-over', headers=KEY)
    check('разрешили — стёрто', answer.status_code == 200, answer.text[:300])
    for model in (Visit, ShopShift, StoredSet, OrderPhoto):
        check(f'{model.__tablename__} пусто', count(model) == 0, str(count(model)))
    check('клиентов нет', db.query(Client).filter(Client.account_id == shop.account_id).count() == 0)
    check('сотрудники на месте', count(ShopEmployee) == 1)
    check('чужая организация цела', count(Visit, stranger) == 1 and count(StoredSet, stranger) == 1
          and db.query(Client).filter(Client.account_id == stranger.account_id).count() == 1)
    check('дальше точка работает', http.post('/sync/push', headers=KEY, json=data()).status_code == 200
          and count(Visit) == 1)
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
