"""
Лицензия для сервера клиента — единоразовая покупка (30.11.2026).

  · наш сервер выписывает лицензию: организация, домен, уровень, точки,
    обновления до, ключ сервера клиента;
  · сервер клиента по лицензии: функции — из лицензии, списаний нет,
    регистрации и новых заказчиков нет, точек — сколько в лицензии;
  · в обмене — тариф, подписанный ключом сервера клиента, и лицензия;
  · подделанная лицензия, чужой домен, чужой сервер — не действует.

«Два сервера» в одном процессе: меняем SERVER_SECRET_KEY и путь к
лицензии — ключ подписи выводится из секрета.
"""
import base64
import json
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
_db_path = os.path.join(tempfile.gettempdir(), 'tire_license_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'central-secret-0123456789abcdef'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-license'
os.environ['SERVER_OWNER_PHONE'] = OWNER
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PLATFORM_DOMAIN'] = 'example-tires.ru'
os.environ.pop('SERVER_LICENSE_FILE', None)

from fastapi.testclient import TestClient
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from app.main import app
from app.config import settings
from app.database import SessionLocal
from app.models import Account
from app.security import create_staff_token
from app.services import license, onboarding, plan_sign, plans, signup
from app.services.staff_service import StaffService

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


def key_of(secret):
    old = settings.SECRET_KEY
    settings.SECRET_KEY = secret
    try:
        return plan_sign.public_key()
    finally:
        settings.SECRET_KEY = old


CENTRAL_SECRET = 'central-secret-0123456789abcdef'
CLIENT_SECRET = 'client-secret-of-koleso-server-0123'
central_pub = key_of(CENTRAL_SECRET)
client_pub = key_of(CLIENT_SECRET)
tmp = tempfile.mkdtemp(prefix='tire_license_')
central_file = os.path.join(tmp, 'central_key.pub')
open(central_file, 'w').write(central_pub)
license.CENTRAL_KEY_FILE = central_file
LIC_PATH = os.path.join(tmp, 'license.json')

with TestClient(app) as http:
    db = SessionLocal()
    home = db.query(Account).order_by(Account.id).first()
    me = StaffService(db, home.id).ensure_owner(OWNER, 'Владелец')
    ME = {'Authorization': 'Bearer ' + create_staff_token(me)}
    tiers = {p.name: p for p in plans.ensure_plans(db)}

    print('\n=== Наш сервер выписывает лицензию ===')
    bad = http.post('/platform/licenses', headers=ME, json={
        'org': 'Колесо', 'domain': 'koleso.ru', 'plan_id': tiers['Бизнес'].id,
        'max_shops': 2, 'updates_until': '2027-11-30', 'server_key': 'не ключ'})
    check('кривой ключ сервера — отказ', bad.status_code == 400 and 'manage.py plan-key' in bad.text)
    made = http.post('/platform/licenses', headers=ME, json={
        'org': 'Шиномонтаж «Колесо»', 'domain': 'https://www.Koleso.ru/', 'plan_id': tiers['Бизнес'].id,
        'max_shops': 2, 'updates_until': '2027-11-30', 'server_key': client_pub})
    check('лицензия выписана', made.status_code == 200, made.text)
    lic = made.json()
    check('домен — только имя', lic['domain'] == 'koleso.ru')
    payload = license.verify(lic['file'], central_pub)
    check('подписана нашим ключом', payload is not None and payload['server_key'] == client_pub
          and 'stock' in payload['features'] and 'tasks' not in payload['features'], str(payload)[:200])
    check('в списке выписанных', http.get('/platform/licenses', headers=ME).json()['licenses'][0]['id'] == lic['id'])
    other = {'Authorization': 'Bearer ' + create_staff_token(
        StaffService(db, home.id).add(me, '+7 916 111-22-33', 'Админ', 'admin'))}
    check('выписывать — только владелец сервера',
          http.get('/platform/licenses', headers=other).status_code == 404)

    print('\n=== Сервер клиента по лицензии ===')
    settings.SECRET_KEY = CLIENT_SECRET
    settings.PLATFORM_DOMAIN = 'koleso.ru'
    settings.LICENSE_FILE = LIC_PATH
    try:
        license.install(os.path.join(tmp, 'нет.json'))
        check('без файла — понятный отказ', False)
    except OSError:
        check('без файла — понятный отказ', True)
    src = os.path.join(tmp, 'from_dashboard.json')
    open(src, 'w', encoding='utf-8').write(lic['file'])
    installed = license.install(src)
    check('лицензия встала', installed and installed['org'] == 'Шиномонтаж «Колесо»')
    db.expire_all()
    home = db.get(Account, home.id)
    feats = set(plans.features(db, home))
    check('открыто — из лицензии', 'stock' in feats and 'posts' in feats and 'tasks' not in feats, str(sorted(feats)))
    check('списаний нет', plans.state(db, home) == plans.OWN and plans.charge(db, home) == 0)
    check('регистрации нет', signup.is_open(db) is False)
    try:
        onboarding.create_customer(db, 'Ещё', '+7 916 000-00-09')
        check('новых заказчиков не завести', False)
    except onboarding.OnboardingError as e:
        check('новых заказчиков не завести', 'лицензии' in str(e))
    onboarding.add_point(db, home, 'Вторая точка')
    try:
        onboarding.add_point(db, home, 'Третья точка')
        check('точек — не больше, чем в лицензии', False)
    except onboarding.OnboardingError as e:
        check('точек — не больше, чем в лицензии', 'лицензии' in str(e), str(e))

    answer = http.post('/sync/push', headers={'X-Sync-Key': 'test-sync-license'}, json={})
    plan = answer.json().get('plan') or {}
    signed = plan.get('signed') or {}
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(client_pub)).verify(
            base64.b64decode(signed['sig']), b'tireshop-plan:' + signed['data'].encode('utf-8'))
        by_client = True
    except Exception:
        by_client = False
    check('тариф подписан ключом сервера клиента', by_client)
    check('в обмене — лицензия для программы', license.verify(plan.get('license'), central_pub) is not None)
    check('в обмене — название лицензии', plan.get('name') == 'Лицензия «Бизнес»', plan.get('name'))

    print('\n=== Обойти нельзя ===')
    data = json.loads(lic['file'])
    forged = dict(data, data=data['data'].replace('"stock"', '"stock","tasks"'))
    open(LIC_PATH, 'w', encoding='utf-8').write(json.dumps(forged))
    license._cache['key'] = None
    check('подправленная лицензия — не действует', license.current() is None
          and 'не наша' in (license.problem() or ''))
    check('и тогда — как «Старт»', 'stock' not in plans.features(db, home)
          and 'wash' in plans.features(db, home))
    open(LIC_PATH, 'w', encoding='utf-8').write(lic['file'])
    settings.PLATFORM_DOMAIN = 'shina.ru'
    license._cache['key'] = None
    check('на чужом домене — не действует', license.current() is None and 'домена' in (license.problem() or ''))
    settings.PLATFORM_DOMAIN = 'koleso.ru'
    settings.SECRET_KEY = 'another-server-secret-0123456789'
    license._cache['key'] = None
    check('на другом сервере (другой ключ) — не действует', license.current() is None
          and 'другого сервера' in (license.problem() or ''))
    settings.SECRET_KEY = CLIENT_SECRET
    license._cache['key'] = None
    check('на своём — снова действует', license.current() is not None)
    check('сервер по лицензии сам лицензии не выписывает', http.post('/platform/licenses', headers=ME, json={
        'org': 'x', 'domain': 'x.ru', 'plan_id': 1, 'updates_until': '2027-01-01',
        'server_key': client_pub}).status_code in (401, 403, 404))

    settings.LICENSE_FILE = ''
    settings.SECRET_KEY = CENTRAL_SECRET
    settings.PLATFORM_DOMAIN = 'example-tires.ru'
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for item in _failures:
        print(f'  - {item}')
    sys.exit(1)
print('Все проверки пройдены')
sys.exit(0)
