"""
Клиент находит свои шины на хранении (решение владельца 04.12.2026):
по телефону с приёмки, по своей машине, по номеру в любом написании.
"""
import os
import sys
import tempfile
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_storage_find_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-storage-find-0001'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-find'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Car, Client, Shop, StoredSet
from app.security import create_token
from app.api import storage as storage_api
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}

with TestClient(app) as http:
    accepted = (shop_now() - timedelta(days=90)).isoformat()

    def item(local_id, plate, **more):
        return {'local_id': local_id, 'license_plate': plate, 'storage_type': 'Шины', 'diameter': 'R17',
                'accepted_at': accepted, 'status': 'stored', **more}

    db = SessionLocal()
    account = db.query(Shop).first().account_id
    people = [Client(phone=f'7900000000{n}', account_id=account) for n in range(4)]
    db.add_all(people)
    db.flush()
    db.add(Car(license_plate='Е222ЕЕ77', client_id=people[1].id, account_id=account))
    db.commit()
    auth = [{'Authorization': 'Bearer ' + create_token(p.id)} for p in people]
    db.close()

    http.post('/sync/push', headers=KEY, json={'storage': [
        item(1, 'А111АА77', client_phone='+7 900 000-00-00'), item(2, 'Е222ЕЕ-77', client_phone=None),
        item(3, 'K333KK077'), item(4, 'М444ММ77'), item(5, 'М444ММ99'), item(6, 'С555СС'),
        item(7, 'Т666ТТ77', client_phone='79995554433')]})

    plates = lambda r: sorted(row['license_plate'] for row in r.json())
    find = lambda n, text: http.post('/storage/find', headers=auth[n], json={'license_plate': text})

    check('телефон с приёмки — шины видно сразу', plates(http.get('/storage', headers=auth[0])) == ['А111АА77'])
    check('шины своей машины — видно сразу', plates(http.get('/storage', headers=auth[1])) == ['Е222ЕЕ77'])
    check('ничего не известно — пусто', plates(http.get('/storage', headers=auth[2])) == [])
    r = find(2, 'к333кк - 77')
    check('сдали английскими и с «077», ищут через тире — нашлось', r.status_code == 200 and plates(r) == ['К333КК77'], r.text)
    r = find(2, 'С555СС77')
    check('на складе номер без региона — нашлось', r.status_code == 200 and 'С555СС' in plates(r), r.text)
    r = find(2, 'м444мм')
    check('двух машин не путаем — просим регион', r.status_code == 404 and 'регион' in r.json()['detail'], r.text)
    check('с регионом — ровно она', plates(find(2, 'м444мм99')) == ['К333КК77', 'М444ММ99', 'С555СС'])
    check('чужой комплект не отдаём', find(3, 'К333КК77').status_code == 409 and plates(http.get('/storage', headers=auth[3])) == [])
    check('записан на другой телефон — тоже', find(3, 'Т666ТТ77').status_code == 409)
    check('нет такого', find(3, 'О777ОО77').status_code == 404)
    http.post('/sync/push', headers=KEY, json={'storage': [item(3, 'К333КК77')]})
    check('обмен с цехом хозяина не стирает', 'К333КК77' in plates(http.get('/storage', headers=auth[2])))
    codes = [find(3, 'О777ОО77').status_code for _ in range(storage_api.FIND_PER_HOUR)]
    check('подбирать номера не дадим', codes[-1] == 429, str(codes))
    check('без входа — нельзя', http.post('/storage/find', json={'license_plate': 'К333КК77'}).status_code in (401, 403))

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
