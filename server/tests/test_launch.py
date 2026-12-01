"""
Обновление программы и «Запуск» (30.11.2026).

  · первая загруженная версия — сразу всем; следующая ждёт: на пробу
    отмеченным точкам, потом «Выпустить всем»;
  · программа узнаёт положенную версию и скачивает её по ключу обмена;
  · «Запуск»: шаги по тарифу, отметка «Сделано», адрес своего сайта;
  · окно записи разрешено показывать только на их сайте, кнопка widget.js.
"""
import hashlib
import os
import shutil
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_launch_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
_downloads = os.path.join(tempfile.gettempdir(), 'tire_launch_downloads')
shutil.rmtree(_downloads, ignore_errors=True)

OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-launch-0123456789abcdef'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-launch'
os.environ['SERVER_OWNER_PHONE'] = OWNER
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PLATFORM_DOMAIN'] = 'example-tires.ru'
os.environ['SERVER_DOWNLOAD_DIR'] = _downloads
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Account
from app.security import create_staff_token
from app.services import onboarding, plans, tenancy
from app.services.staff_service import StaffService

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


def upload(http, headers, data, note='', signed=True):
    start = http.post('/platform/program/start', headers=headers).json()
    http.post(f'/platform/program/part?upload={start["upload"]}&offset=0', headers=headers, content=data)
    return http.post('/platform/program/finish', headers=headers,
                     params={'upload': start['upload'], 'size': len(data), 'note': note,
                             'sig': sign(data) if signed else 'AAAA'})


from _signing import sign  # noqa: E402

with TestClient(app) as http:
    db = SessionLocal()
    home = db.query(Account).order_by(Account.id).first()
    me = StaffService(db, home.id).ensure_owner(OWNER, 'Владелец')
    from _tiers import old_layout
    old_layout(db)
    ME = {'Authorization': 'Bearer ' + create_staff_token(me)}

    account, shop, _code = onboarding.create_customer(db, 'Колесо', '+7 916 555-12-34', slug='koleso')
    key = tenancy.generate_key()
    shop.sync_key_hash = tenancy.hash_key(key)
    db.commit()
    SHOP = {'X-Sync-Key': key}
    home_shop = home.shops[0]
    HOME = {'X-Sync-Key': 'test-sync-launch'}

    print('\n=== Версии программы ===')
    check('программы ещё нет — точке нечего ставить', http.get('/sync/program', headers=SHOP).json() == {})
    v1 = b'MZ' + b'1' * 1000
    forged = upload(http, ME, v1, 'подмена', signed=False)
    check('без подписи ключом сборки — не принимается', forged.status_code == 400
          and not onboarding.program_info()['exists'], forged.text)
    first = upload(http, ME, v1, 'первая')
    check('первая версия — сразу всем', first.status_code == 200 and first.json().get('exists')
          and first.json().get('next') is None, first.text)
    v1sha = hashlib.sha256(v1).hexdigest()
    got = http.get('/sync/program?have=old', headers=SHOP).json()
    check('точке положена первая, она новее', got.get('sha256') == v1sha and got.get('newer') is True, str(got))
    check('с версией приходит подпись и номер', got.get('sig', '').endswith(':' + got['sig'].split(':', 1)[1])
          and got.get('version', 0) > 0)
    old_sig = got['sig']
    check('файл скачивается по ключу обмена', http.get('/sync/program/file', headers=SHOP).content == v1)
    check('без ключа — отказ', http.get('/sync/program/file').status_code in (401, 403))
    check('с той же версией — не новее', http.get(f'/sync/program?have={v1sha}', headers=SHOP).json()['newer'] is False)

    v2 = b'MZ' + b'2' * 1000
    second = upload(http, ME, v2, 'фото колёс').json()
    v2sha = hashlib.sha256(v2).hexdigest()
    check('вторая ждёт выпуска', second['next'] and second['next']['sha256'] == v2sha
          and second['sha256'] == v1sha and second['next']['note'] == 'фото колёс', str(second))
    check('точкам пока положена первая', http.get('/sync/program', headers=SHOP).json()['sha256'] == v1sha)
    pilot = http.post('/platform/program/pilot', headers=ME, json={'shop_ids': [home_shop.id]}).json()
    check('на пробу — «РИФ»', pilot['pilot'] == [home_shop.id])
    check('пробной точке — вторая', http.get('/sync/program', headers=HOME).json()['sha256'] == v2sha)
    check('пробной точке скачивается вторая', http.get('/sync/program/file', headers=HOME).content == v2)
    check('остальным — по-прежнему первая', http.get('/sync/program', headers=SHOP).json()['sha256'] == v1sha)
    listed = http.get('/platform/accounts', headers=ME).json()
    row = next(a for a in listed['accounts'] if a['slug'] == 'koleso')
    check('в «Заказчиках» видно версию точки', row['shops'][0]['version'] == 'последняя', str(row['shops'][0].get('version')))
    released = http.post('/platform/program/release', headers=ME).json()
    check('выпустили всем', released['sha256'] == v2sha and released['next'] is None and released['pilot'] == [])
    check('теперь всем — вторая', http.get('/sync/program', headers=SHOP).json()['sha256'] == v2sha)
    check('и по коду скачивается вторая', open(onboarding.program_path(), 'rb').read() == v2)
    replay = http.post('/platform/program/start', headers=ME).json()
    http.post(f'/platform/program/part?upload={replay["upload"]}&offset=0', headers=ME, content=v1)
    replayed = http.post('/platform/program/finish', headers=ME,
                         params={'upload': replay['upload'], 'size': len(v1), 'sig': old_sig})
    check('старую подписанную версию снова не выпустить (откат)', replayed.status_code == 400
          and 'не новее' in replayed.text, replayed.text)
    upload(http, ME, b'MZ' + b'3' * 10)
    dropped = http.request('DELETE', '/platform/program/next', headers=ME).json()
    check('новую можно убрать, не выпуская', dropped['next'] is None and dropped['sha256'] == v2sha)
    check('выпуск — только владельцу сервера', http.post('/platform/program/release', headers={
        'Authorization': 'Bearer ' + create_staff_token(onboarding.owners(db, account)[0])}).status_code == 404)

    print('\n=== Запуск ===')
    owner = onboarding.owners(db, account)[0]
    THEM = {'Authorization': 'Bearer ' + create_staff_token(owner)}
    data = http.get('/dashboard/launch', headers=THEM).json()
    keys = [step['key'] for step in data['steps']]
    check('на «Лайт» — только общие шаги', keys == ['program', 'price', 'staff'], str(keys))
    check('программа уже выходила на связь', next(s for s in data['steps'] if s['key'] == 'program')['done'])
    check('на «Лайт» кнопки записи нет', data['embed'] is None)
    std = next(p for p in plans.ensure_plans(db) if p.code == 'std')
    plans.set_plan(db, account, std.id)
    plans.credit(db, account, 3000)
    data = http.get('/dashboard/launch', headers=THEM).json()
    keys = [step['key'] for step in data['steps']]
    check('на «Стандарт» — запись, Telegram, оформление', {'site', 'maps', 'telegram', 'brand', 'reviews'} <= set(keys), str(keys))
    check('на «Стандарт» — без мастеров (это «Про»)', 'master' not in keys)
    check('код кнопки с адресом организации', 'koleso.example-tires.ru/z/widget.js' in data['embed']['button']
          and f'data-shop="{shop.slug}"' in data['embed']['button'], str(data['embed']))
    marked = http.post('/dashboard/launch/mark', headers=THEM, json={'key': 'maps'}).json()
    check('«Сделано» отмечается', next(s for s in marked['steps'] if s['key'] == 'maps')['done'])
    bad = http.put('/dashboard/site', headers=THEM, json={'url': 'не сайт'})
    check('кривой адрес сайта — отказ', bad.status_code == 400)
    site = http.put('/dashboard/site', headers=THEM, json={'url': 'https://www.Koleso.ru/kontakty'}).json()
    check('адрес сайта — только имя', site['embed']['site'] == 'koleso.ru')
    check('шаг «кнопка на сайте» готов', next(s for s in site['steps'] if s['key'] == 'site')['done'])

    print('\n=== Окно записи на их сайте ===')
    page = http.get(f'/z/{shop.slug}', headers={'Host': 'koleso.example-tires.ru'})
    policy = page.headers.get('content-security-policy', '')
    check('их сайту разрешено показывать запись', "frame-ancestors 'self' https://koleso.ru https://www.koleso.ru" == policy, policy)
    check('чужой странице — нет', 'content-security-policy' not in
          http.get('/z', headers={'Host': 'lk.example-tires.ru'}).headers)
    widget = http.get('/z/widget.js', headers={'Host': 'koleso.example-tires.ru'})
    check('кнопка отдаётся', widget.status_code == 200 and 'zapis-online' in widget.text
          and 'javascript' in widget.headers.get('content-type', ''))
    plans.set_terms(db, account, extras={})
    plans.set_plan(db, account, plans.lite(db).id)
    from app.services import launch
    launch._frame_cache.clear()
    policy = http.get(f'/z/{shop.slug}', headers={'Host': 'koleso.example-tires.ru'}).headers.get('content-security-policy')
    check('на «Лайт» окно записи не разрешено', not policy, str(policy))
    db.close()

shutil.rmtree(_downloads, ignore_errors=True)
print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for item in _failures:
        print(f'  - {item}')
    sys.exit(1)
print('Все проверки пройдены')
sys.exit(0)
