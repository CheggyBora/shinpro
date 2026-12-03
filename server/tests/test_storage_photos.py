"""
Фото колёс при сдаче на хранение (решение владельца 29.11.2026).

  · выключено в цеху — вкладки нет, снимать нельзя;
  · комплект появляется у мастера сам, «Без фото» — сверху;
  · снимок колеса с отметкой, пересъёмка заменяет, «ещё фото» копятся;
  · клиент видит снимки, только если цех разрешил;
  · программа цеха получает список и файлы;
  · снимки живут, пока комплект лежит, и 3 месяца после выдачи.
"""
import os
import shutil
import sys
import tempfile
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_storage_photo_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
_photo_dir = os.path.join(tempfile.gettempdir(), 'tire_storage_photo_files')
shutil.rmtree(_photo_dir, ignore_errors=True)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-storage-photo-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-storage-photo'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PHOTO_DIR'] = _photo_dir
os.environ.pop('SERVER_PLATFORM_DOMAIN', None)
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Car, Client, OrderPhoto, Shop, StoredSet
from app.security import create_token
from app.services import storage_photos
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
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


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}
JPEG = bytes.fromhex('ffd8ffe000104a46494600010100000100010000ffd9')
NOW = shop_now().replace(microsecond=0)


def push(**body):
    answer = http.post('/sync/push', headers=KEY, json=body)
    check('обмен принят', answer.status_code == 200, answer.text[:200])


def shoot(set_id, wheel='', mark='', comment=''):
    return phone.post(f'/m/storage/{set_id}/photo',
                      files={'photo': ('w.jpg', JPEG, 'image/jpeg')},
                      data={'wheel': wheel, 'mark': mark, 'comment': comment})


with TestClient(app) as http:
    db = SessionLocal()
    shop = db.query(Shop).first()
    account_id = shop.account_id
    owner = Client(account_id=account_id, phone='79160000011', name='Смирнов')
    db.add(owner)
    db.commit()
    db.add(Car(account_id=account_id, license_plate='А123ВВ777', client_id=owner.id, local_id=5))
    owner_id = owner.id
    owner.local_id = 50
    db.commit()
    db.close()

    sets = [
        {'local_id': 214, 'client_local_id': 50, 'license_plate': 'А123ВВ777',
         'storage_type': 'Шины с дисками', 'wheel_type': 'литые', 'diameter': '17',
         'brand': 'Nokian', 'accepted_at': NOW.isoformat(),
         'expires_at': (NOW + timedelta(days=180)).isoformat(), 'status': 'stored'},
        {'local_id': 215, 'license_plate': 'Е555КХ750', 'storage_type': 'Шины',
         'diameter': '16', 'accepted_at': (NOW - timedelta(days=3)).isoformat(),
         'status': 'stored'},
        {'local_id': 100, 'license_plate': 'М007ОР77', 'storage_type': 'Шины',
         'diameter': '18', 'accepted_at': (NOW - timedelta(days=200)).isoformat(),
         'status': 'released', 'released_at': (NOW - timedelta(days=10)).isoformat()},
    ]
    push(storage=sets, settings={'storage_photo_enabled': '0'})
    # Владелец комплекта — как его найдёт обмен по машине цеха
    db = SessionLocal()
    for row in db.query(StoredSet).filter(StoredSet.local_id == 214).all():
        row.client_id = owner_id
    db.commit()
    db.close()

    link = http.post('/sync/master-link', headers=KEY).json()['link']
    phone = TestClient(app)
    check('телефон подключён', phone.post('/m/connect', json={'link': link}).status_code == 200)
    from phone_login import sign_in
    sign_in()

    print('\n=== Выключено ===')
    me = phone.get('/m/me').json()
    check('вкладки «Хранение» нет', me['storage_photo'] is False)
    off = phone.get('/m/storage')
    check('список не отдаётся', off.status_code == 400 and 'выключено' in off.text, off.text)

    print('\n=== Включили ===')
    push(settings={'storage_photo_enabled': '1'})
    check('вкладка появилась', phone.get('/m/me').json()['storage_photo'] is True)
    listed = phone.get('/m/storage').json()
    plates = [s['plate'] for s in listed['sets']]
    check('на хранении, без фото, свежие сверху', plates == ['А123ВВ777', 'Е555КХ750'], str(plates))
    check('выданный не показан', 'М007ОР77' not in plates)
    first = listed['sets'][0]
    check('клиент и описание комплекта', first['client'] == 'Смирнов' and 'Nokian' in first['title']
          and first['accepted'].startswith('сегодня'), str(first))
    check('счётчики', listed['counts'] == {'nophoto': 2, 'today': 1, 'all': 2}, str(listed['counts']))
    set_id = first['id']

    card = phone.get(f'/m/storage/{set_id}').json()
    check('лист: 4 колеса без снимков', [w['wheel'] for w in card['wheels']] == ['fl', 'fr', 'rl', 'rr']
          and card['done'] == 0 and 'Без повреждений' in card['marks'], str(card)[:200])

    print('\n=== Снимки ===')
    one = shoot(set_id, 'fl', 'Без повреждений')
    check('снимок колеса принят', one.status_code == 200 and one.json()['done'] == 1, one.text[:200])
    fl = one.json()['wheels'][0]['photo']
    check('с отметкой и автором', fl['mark'] == 'Без повреждений' and fl['author'], str(fl))
    pic = phone.get(fl['url'])
    check('телефон открывает снимок', pic.status_code == 200 and pic.content == JPEG)

    again = shoot(set_id, 'fl', 'Царапина на диске').json()
    check('пересъёмка заменяет', again['done'] == 1 and again['wheels'][0]['photo']['id'] != fl['id']
          and again['wheels'][0]['photo']['mark'] == 'Царапина на диске')
    db = SessionLocal()
    check('старый снимок убран', db.query(OrderPhoto).filter(OrderPhoto.id == fl['id']).first() is None)
    db.close()
    check('старый файл недоступен', phone.get(fl['url']).status_code == 404)

    shoot(set_id, 'fr')
    extra1 = shoot(set_id, '', comment='секретка').json()
    extra2 = shoot(set_id, '').json()
    check('«ещё фото» копятся', len(extra2['extra']) == 2 and extra1['extra'][0]['comment'] == 'секретка')
    fr = extra2['wheels'][1]['photo']
    upd = phone.post(f'/m/storage/photo/{fr["id"]}', json={'mark': 'Скол', 'comment': 'у вентиля'})
    check('отметку поменяли', upd.status_code == 200
          and upd.json()['wheels'][1]['photo']['mark'] == 'Скол', upd.text[:200])
    gone = phone.post(f'/m/storage/photo/{extra2["extra"][1]["id"]}/delete')
    check('снимок убрали', gone.status_code == 200 and len(gone.json()['extra']) == 1)
    bad = shoot(set_id, 'xx')
    check('непонятное колесо — отказ', bad.status_code == 400)
    notphoto = phone.post(f'/m/storage/{set_id}/photo',
                          files={'photo': ('a.txt', b'hello', 'text/plain')}, data={'wheel': 'rl'})
    check('не фото — отказ', notphoto.status_code == 400)

    listed = phone.get('/m/storage?view=all').json()
    row = [s for s in listed['sets'] if s['id'] == set_id][0]
    check('в списке «3 фото» и кто снял', row['photos'] == 3 and row['by'], str(row))
    check('«Без фото» — только второй', [s['plate'] for s in phone.get('/m/storage').json()['sets']]
          == ['Е555КХ750'])
    found = phone.get('/m/storage?q=смирн').json()['sets']
    check('поиск по фамилии', [s['plate'] for s in found] == ['А123ВВ777'], str(found))
    found = phone.get('/m/storage?q=е555').json()['sets']
    check('поиск по номеру', [s['plate'] for s in found] == ['Е555КХ750'], str(found))

    print('\n=== Программа цеха ===')
    got = http.get('/sync/storage-photos?local_id=214', headers=KEY).json()
    check('список снимков комплекта по порядку колёс',
          got['enabled'] and [p['wheel'] for p in got['photos']] == ['fl', 'fr', ''], str(got)[:300])
    counts = http.get('/sync/storage-photos/counts?ids=214,215', headers=KEY).json()
    check('сколько у каждого', counts['counts'] == {'214': 3}, str(counts))
    file = http.get(f'/sync/storage-photos/{got["photos"][0]["id"]}/file', headers=KEY)
    check('файл по ключу обмена', file.status_code == 200 and file.content == JPEG)
    check('без ключа — нельзя', http.get(f'/sync/storage-photos/{got["photos"][0]["id"]}/file')
          .status_code in (401, 403))

    print('\n=== Клиент ===')
    client = {'Authorization': f'Bearer {create_token(owner_id)}'}
    seen = http.get('/history/photos', headers=client).json()
    check('цех не разрешил — клиент не видит', not any(p.get('storage') for p in seen), str(seen)[:200])
    db = SessionLocal()
    any_photo = db.query(OrderPhoto).filter(OrderPhoto.kind == 'storage').first()
    from app.security import photo_key
    hidden_url = f'/history/photo/{any_photo.id}?key={photo_key(any_photo.id, owner_id)}'
    db.close()
    check('и по ссылке не открыть', http.get(hidden_url).status_code == 404)

    push(settings={'storage_photo_client': '1'})
    seen = http.get('/history/photos', headers=client).json()
    mine = [p for p in seen if p.get('storage')]
    check('разрешили — видит свои 3 снимка с подписью', len(mine) == 3
          and any('Хранение · Перед. левое · Царапина на диске' == p['comment'] for p in mine),
          str(mine)[:300])
    check('файл открывается', http.get(hidden_url).status_code == 200)

    push(settings={'storage_photo_enabled': '0'})
    seen = http.get('/history/photos', headers=client).json()
    check('выключили фото совсем — клиенту тоже не видно', not any(p.get('storage') for p in seen))
    check('и снимать нельзя', shoot(set_id, 'rl').status_code == 400)
    push(settings={'storage_photo_enabled': '1'})

    print('\n=== Срок ===')
    check('лежит — не трогаем', storage_photos.drop_old(SessionLocal()) == 0)
    sets[0].update(status='released', released_at=(NOW - timedelta(days=30)).isoformat())
    push(storage=[sets[0]])
    db = SessionLocal()
    check('выдали месяц назад — ещё держим', storage_photos.drop_old(db) == 0)
    check('дата выдачи доехала', db.query(StoredSet).filter(StoredSet.local_id == 214).first()
          .released_at is not None)
    db.close()
    check('выданный — снимать нельзя', shoot(set_id, 'rl').status_code == 400)
    db = SessionLocal()
    check('через 3 месяца после выдачи — убираем',
          storage_photos.drop_old(db, now=NOW + timedelta(days=70)) == 3)
    check('строк не осталось', db.query(OrderPhoto).filter(OrderPhoto.kind == 'storage').count() == 0)
    db.close()

finish()
