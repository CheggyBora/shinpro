"""
Сервер для клиента: сборка без исходников и обновления по лицензии (30.11.2026).

  · в сборке нет .py с кодом (только собранный .pyc), нет настроек и тестов;
  · сборка подписана нашим ключом, подделку сервер клиента не примет;
  · по лицензии отдаём, пока сборка не новее «обновлений до»;
  · без лицензии или с чужой — ни сборки, ни программы цеха.
"""
import base64
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)
_db_path = os.path.join(tempfile.gettempdir(), 'tire_client_pkg_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
_downloads = tempfile.mkdtemp(prefix='tire_pkg_dl_')
OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'central-secret-pkg-0123456789abcdef'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-pkg'
os.environ['SERVER_OWNER_PHONE'] = OWNER
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_DOWNLOAD_DIR'] = _downloads
os.environ['SERVER_HOME_HOSTS'] = 'lk.example-tires.ru,admin.example-tires.ru'
os.environ.pop('SERVER_LICENSE_FILE', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Account
from app.security import create_staff_token
from app.services import client_package, license, plan_sign, plans
from app.services.staff_service import StaffService

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


with TestClient(app) as http:
    db = SessionLocal()
    home = db.query(Account).order_by(Account.id).first()
    me = StaffService(db, home.id).ensure_owner(OWNER, 'Владелец')
    ME = {'Authorization': 'Bearer ' + create_staff_token(me), 'Host': 'admin.example-tires.ru'}

    print('\n=== Сборка ===')
    meta = client_package.build(SERVER_DIR)
    check('сборка сделана, подписана', meta.get('sig') and meta.get('sha256') and meta['version'] > 2026000000,
          str({k: meta[k] for k in ('version', 'python', 'size')}))
    check('откуда брать обновления — наш адрес', meta.get('central_url') == 'https://admin.example-tires.ru')
    with tarfile.open(client_package.package_path()) as tar:
        names = tar.getnames()
    code_py = [n for n in names if n.startswith('server/app/') and n.endswith('.py')]
    check('исходников кода в сборке нет', not code_py, str(code_py[:5]))
    check('собранный код есть', 'server/app/main.pyc' in names and 'server/app/services/plans.pyc' in names)
    check('ни настроек, ни тестов, ни базы', not any(n.endswith(('.env', '.db')) or '/tests/' in n for n in names))
    check('страницы, миграции, установщик на месте', 'server/app/web/dashboard.html' in names
          and 'server/deploy/install.sh' in names and 'server/deploy/self_update.sh' in names
          and any(n.startswith('server/migrations/versions/') for n in names))
    check('manage.py — только обёртка', 'server/manage_impl.pyc' in names)
    central = plan_sign.public_key()
    check('подпись — нашим ключом', client_package.signature_ok(meta, central))
    check('подделанную сборку не примут', not client_package.signature_ok(dict(meta, sha256='0' * 64), central))

    # Собранный сервер запускается: распаковать и импортировать его код без исходников
    unpack = tempfile.mkdtemp(prefix='tire_pkg_run_')
    with tarfile.open(client_package.package_path()) as tar:
        tar.extractall(unpack)
    probe = ("import sys; sys.path.insert(0, r'%s'); import app.services.plans as p; "
             "print(len(p.FEATURE_KEYS))") % os.path.join(unpack, 'server')
    import subprocess
    run = subprocess.run([sys.executable, '-c', probe], capture_output=True, text=True,
                         env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
    check('собранный код работает без исходников', run.returncode == 0 and run.stdout.strip().isdigit(),
          (run.stderr or run.stdout)[-300:])

    print('\n=== Выдача по лицензии ===')
    tiers = {p.name: p for p in plans.ensure_plans(db)}
    client_key = base64.b64encode(os.urandom(32)).decode('ascii')
    fresh = http.post('/platform/licenses', headers=ME, json={
        'org': 'Колесо', 'domain': 'koleso.ru', 'plan_id': tiers['Стандарт'].id, 'max_shops': 1,
        'updates_until': '2099-12-31', 'server_key': client_key}).json()
    old = http.post('/platform/licenses', headers=ME, json={
        'org': 'Колесо', 'domain': 'koleso.ru', 'plan_id': tiers['Стандарт'].id, 'max_shops': 1,
        'updates_until': '2020-01-01', 'server_key': client_key}).json()
    info = http.post('/license/package/info', json={'license': fresh['file'], 'have': 0}).json()
    check('по действующей лицензии — есть новее', info.get('newer') is True and info.get('sha256') == meta['sha256'])
    same = http.post('/license/package/info', json={'license': fresh['file'], 'have': meta['version']}).json()
    check('та же версия — не новее', same.get('newer') is False)
    got = http.post('/license/package/file', json={'license': fresh['file']})
    check('сборка скачивается', got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == meta['sha256'])
    late = http.post('/license/package/info', json={'license': old['file']})
    check('срок обновлений кончился — новую не дают', late.status_code == 403 and 'Продлите' in late.text, late.text)
    fake = json.loads(fresh['file'])
    fake['data'] = fake['data'].replace('2099-12-31', '2199-12-31')
    forged = http.post('/license/package/file', json={'license': json.dumps(fake)})
    check('подправленная лицензия — ничего не дают', forged.status_code == 403)
    check('без лицензии — ничего', http.post('/license/package/file', json={'license': 'x'}).status_code == 403)
    check('программы цеха ещё нет — пусто', http.post('/license/program/info', json={'license': fresh['file']}).json() == {})
    check('скачать сборку для установки — только владельцу сервера',
          http.get('/platform/client-package', headers=ME).status_code == 200
          and http.get('/platform/client-package').status_code in (401, 403))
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
