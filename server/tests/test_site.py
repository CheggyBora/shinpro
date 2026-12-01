"""
Сайт программы «Заезд» на корне домена (01.12.2026).

  · главная, страницы функций, цены, карта сайта — только на адресе сайта;
  · у организаций и на чужих адресах на тех же путях — «нет такой страницы»;
  · занятые адреса сервера (/health, /z, /signup/state) не перехвачены;
  · файлы — только из папки сайта, наружу не выбраться;
  · tire-domains получает для сайта свои правила nginx (site.inc).
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_site_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-site-0123456789abcdef'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PLATFORM_DOMAIN'] = 'zaezd-test.ru'
os.environ['SERVER_PLATFORM_SITE'] = '1'
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.database import SessionLocal, init_db  # noqa: E402
from app.api import site  # noqa: E402

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


init_db()
client = TestClient(app)
SITE = {'host': 'zaezd-test.ru'}
WWW = {'host': 'www.zaezd-test.ru'}
ORG = {'host': 'koleso.zaezd-test.ru'}
OTHER = {'host': 'example.com'}

built = os.path.isfile(os.path.join(site.SITE_DIR, 'index.html'))
check('сайт собран (tools/site_build.py)', built)

print('=== Страницы на адресе сайта ===')
r = client.get('/', headers=SITE)
check('главная', r.status_code == 200 and 'Сервис для' in r.text, str(r.status_code))
check('главная и на www', client.get('/', headers=WWW).status_code == 200)
for path in ('/ceny', '/funkcii', '/skachat', '/kontakty', '/vhod', '/oferta', '/konfidencialnost',
             '/shinomontazh', '/moyka-deteyling', '/f/naryady', '/f/foto-klientu'):
    r = client.get(path, headers=SITE)
    check(f'страница {path}', r.status_code == 200 and '<title>' in r.text, str(r.status_code))
r = client.get('/f/net-takoy', headers=SITE)
check('нет такой функции — страница 404 в стиле сайта', r.status_code == 404 and 'трасса обрывается' in r.text)
check('/index и /404 напрямую не открываются', client.get('/index', headers=SITE).status_code == 404
      and client.get('/404', headers=SITE).status_code == 404)
r = client.get('/s/site.css', headers=SITE)
check('стиль сайта', r.status_code == 200 and r.headers['content-type'].startswith('text/css'))
check('знак сайта', client.get('/s/icon.svg', headers=SITE).status_code == 200)
for bad in ('/s/../features.json', '/s/..%2Ffeatures.json', '/s/shots/../../index.html', '/s/shots/steps/../../../features.json', '/s/site.py',
            '/s/%2e%2e/features.json'):
    check(f'из папки не выбраться: {bad}', client.get(bad, headers=SITE).status_code == 404)
check('тексты страниц (features.json) не отдаются', client.get('/features.json', headers=SITE).status_code == 404)
r = client.get('/sitemap.xml', headers=SITE)
check('карта сайта с функциями и регистрацией', r.status_code == 200 and 'https://zaezd-test.ru/f/naryady' in r.text
      and 'https://zaezd-test.ru/start' in r.text)
check('robots.txt с картой сайта', 'Sitemap: https://zaezd-test.ru/sitemap.xml' in client.get('/robots.txt', headers=SITE).text)

print('\n=== Занятые адреса сервера не перехвачены ===')
check('/health', client.get('/health', headers=SITE).json().get('ok') is True)
r = client.get('/signup/state', headers=SITE)
check('/signup/state — цены для сайта', r.status_code == 200 and [p['name'] for p in r.json()['plans']]
      == ['Старт', 'Стандарт', 'Бизнес', 'Про'], r.text[:200])
check('/site/info — контакты', client.get('/site/info', headers=SITE).status_code == 200)
check('/start — регистрация', client.get('/start', headers=SITE).status_code == 200)

print('\n=== У организаций и на чужих адресах сайта нет ===')
for headers in (ORG, OTHER):
    for path in ('/', '/ceny', '/f/naryady', '/s/site.css', '/sitemap.xml', '/robots.txt'):
        check(f'{headers["host"]}{path} — нет', client.get(path, headers=headers).status_code == 404)

print('\n=== tire-domains: правила nginx для сайта ===')
from app.services import tenancy  # noqa: E402
from app.models import Account  # noqa: E402
db = SessionLocal()
if not db.query(Account).count():
    db.add(Account(name='Заезд', slug='zaezd'))
    db.commit()
plan = {name: role for name, role, _own in tenancy.domains_plan(db)}
check('корень домена и www — правила сайта', plan.get('zaezd-test.ru') == 'site' and plan.get('www.zaezd-test.ru') == 'site',
      str(plan))
check('setup. — как раньше, правила записи', plan.get('setup.zaezd-test.ru') == 'lk', str(plan))
row = tenancy.ensure_domain_row(db, 'zaezd-test.ru', 'site')
check('в базе у адреса сайта роль setup, а не «site»', row is not None and row.role == 'setup', getattr(row, 'role', None))
db.close()
inc = open(os.path.join(SERVER_DIR, 'deploy', 'nginx-orgs-site.inc'), encoding='utf-8').read()
check('site.inc: поисковикам не запрещено', 'noindex' not in inc)
check('site.inc: дашборд и служебное закрыты', all(x in inc for x in ('location = /d', '/staff/', '/dashboard/', '/platform/')))
sh = open(os.path.join(SERVER_DIR, 'deploy', 'domains.sh'), encoding='utf-8').read()
check('domains.sh принимает роль site', 'lk|admin|site)' in sh)
up = open(os.path.join(SERVER_DIR, 'deploy', 'update.sh'), encoding='utf-8').read()
check('update.sh ставит site.inc', 'nginx-orgs-site.inc' in up)

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
sys.exit(0)
