"""
Главная организация сервера — «Заезд», а не РИФ (02.12.2026).

  · manage.py platform-home заводит «Заезд» и переносит настройки продажи;
  · после смены настроек «Заказчики» — только в дашборде «Заезда»
    (admin.ДОМЕН), у РИФа их больше нет;
  · РИФ ничего не теряет: его адреса со времён установки, логотип,
    схема площадки, дашборд и вход остаются;
  · tire-domains заводит admin.ДОМЕН, а прежние адреса РИФа не трогает.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_platform_home_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace('\\', '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-key-for-platform-home'
os.environ['SERVER_SYNC_KEY'] = ''
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_CORS_ORIGINS'] = 'https://lk.rif-test.ru,https://admin.rif-test.ru'
os.environ['SERVER_PLATFORM_DOMAIN'] = 'zaezd-test.ru'
os.environ['SERVER_PLATFORM_SITE'] = '1'
for name in ('SERVER_HOME_HOSTS', 'SERVER_HOME_ACCOUNT', 'SERVER_PARKING_ACCOUNT', 'SERVER_OWNER_PHONE'):
    os.environ.pop(name, None)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Account, StaffUser  # noqa: E402
from app.services import branding, onboarding, plans, platform_home, tenancy  # noqa: E402
from app.services.staff_service import StaffService  # noqa: E402

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


def host(name):
    return {'Host': name}


RIF_ADMIN, RIF_LK = host('admin.rif-test.ru'), host('lk.rif-test.ru')
Z_ADMIN, SITE = host('admin.zaezd-test.ru'), host('zaezd-test.ru')


def login(client, headers, phone, pin):
    answer = client.post('/staff/login', json={'phone': phone, 'pin': pin}, headers=headers)
    return {**headers, 'Authorization': f"Bearer {answer.json().get('token')}"}


with TestClient(app) as client:
    db = SessionLocal()
    rif, rif_shop, _key = tenancy.create_account(db, 'Шиномонтаж «РИФ»', 'РИФ', own=False)
    me = StaffService(db, rif.id).ensure_owner(OWNER, 'Владелец')
    me.is_platform_owner = True
    db.commit()
    StaffService(db, rif.id).set_pin(me, '2580')
    rif_auth = login(client, RIF_ADMIN, OWNER, '2580')

    print('=== До переноса: главная — РИФ ===')
    check('«Заказчики» в дашборде РИФа', client.get('/platform/me', headers=rif_auth).status_code == 200)
    answer = client.put('/platform/discounts', headers=rif_auth,
                        json={'next_shop': '25', 'm3': '5', 'm6': '10', 'm12': '20'})
    check('скидки заданы у РИФа', answer.status_code == 200, answer.text[:200])

    print('\n=== Перенос (manage.py platform-home) ===')
    report = platform_home.move(db, 'Заезд', 'zaezd')
    print('   ' + '\n   '.join(report))
    db.expire_all()
    zaezd = db.query(Account).filter(Account.slug == 'zaezd').first()
    check('«Заезд» заведён', zaezd is not None and zaezd.is_own)
    z_shop = zaezd.shops[0]
    check('у точки «Заезда» нет ключа обмена и записи',
          z_shop.sync_key_hash is None and not z_shop.booking_enabled)
    db.refresh(rif)
    check('РИФ — «свой»', rif.is_own)
    check('логотип РИФа записан в организацию', bool(rif.logo))
    db.refresh(me)
    check('права владельца сервера с РИФа сняты', not me.is_platform_owner)
    check('повторный запуск ничего не ломает', platform_home.move(db, 'Заезд', 'zaezd') != [] )

    # Настройки сервера, как в .env после переноса
    os.environ['SERVER_HOME_ACCOUNT'] = 'zaezd'
    os.environ['SERVER_PARKING_ACCOUNT'] = rif.slug
    old_hosts = settings.HOME_HOSTS
    settings.HOME_HOSTS = ['admin.zaezd-test.ru']
    tenancy.forget_hosts()
    check('повторный запуск после смены: «уже главная»',
          'уже главная' in platform_home.move(db, 'Заезд', 'zaezd')[0])

    print('\n=== Адреса ===')
    check('admin.rif-test.ru — дашборд РИФа', tenancy._host_target(db, 'admin.rif-test.ru') == (rif.id, 'admin'))
    check('lk.rif-test.ru — запись РИФа', tenancy._host_target(db, 'lk.rif-test.ru') == (rif.id, 'lk'))
    check('admin.zaezd-test.ru — дашборд «Заезда»',
          tenancy._host_target(db, 'admin.zaezd-test.ru') == (zaezd.id, 'admin'))
    places = onboarding.addresses(db, rif)
    check('РИФу показываются прежние адреса',
          places.get('lk') == 'https://lk.rif-test.ru' and places.get('admin') == 'https://admin.rif-test.ru',
          str(places))
    plan = tenancy.domains_plan(db)
    names = [row[0] for row in plan]
    check('tire-domains заводит admin.zaezd-test.ru', ('admin.zaezd-test.ru', 'admin', False) in plan, str(plan))
    check('прежние адреса РИФа tire-domains не трогает',
          'lk.rif-test.ru' not in names and 'admin.rif-test.ru' not in names, str(names))

    print('\n=== РИФ после переноса ===')
    rif_auth = login(client, RIF_ADMIN, OWNER, '2580')
    check('вход в дашборд РИФа по-прежнему', client.get('/staff/me', headers=rif_auth).status_code == 200)
    check('«Заказчиков» у РИФа больше нет', client.get('/platform/me', headers=rif_auth).status_code == 404)
    check('логотип РИФа отдаётся', branding.logo_of(db, rif) is not None)
    check('схема площадки — точкам РИФа', branding._has_parking(db, rif))
    check('у «Заезда» схемы нет', not branding._has_parking(db, zaezd))
    check('страница записи РИФа открывается', client.get('/z', headers=RIF_LK).status_code == 200)

    print('\n=== «Заезд» — главная ===')
    StaffService(db, zaezd.id).ensure_owner(OWNER, 'Владелец')   # так при запуске сервера
    from app.main import _mark_platform_owner
    _mark_platform_owner(db, zaezd.id)
    owner = db.query(StaffUser).filter(StaffUser.account_id == zaezd.id).first()
    StaffService(db, zaezd.id).set_pin(owner, '1470')
    z_auth = login(client, Z_ADMIN, OWNER, '1470')
    check('«Заказчики» — в дашборде «Заезда»', client.get('/platform/me', headers=z_auth).status_code == 200)
    answer = client.get('/platform/accounts', headers=z_auth)
    rows = answer.json().get('accounts', []) if answer.status_code == 200 else []
    check('РИФ в списке заказчиков, «свой»',
          any(row['slug'] == rif.slug and row['tariff']['is_own'] for row in rows), answer.text[:300])
    check('скидки переехали в «Заезд»', plans.discounts(db)['next_shop'] == 25, str(plans.discounts(db)))
    state = client.get('/signup/state', headers=SITE)
    check('сайт и регистрация работают', state.status_code == 200, state.text[:200])
    answer = client.post(f'/platform/accounts/{zaezd.id}/block', headers=z_auth, json={'reason': 'x'})
    check('свою организацию закрыть нельзя', answer.status_code == 400)

    print('\n=== Админка «Заезда» ===')
    page = client.get('/d', headers=Z_ADMIN).text
    check('на admin.ДОМЕН — админка «Заезда»', 'class="zadmin"' in page and 'Заезд — админка' in page)
    check('у РИФа — обычный дашборд', 'class="zadmin"' not in client.get('/d', headers=RIF_ADMIN).text)
    answer = client.get('/platform/summary?days=30', headers=z_auth)
    body = answer.json() if answer.status_code == 200 else {}
    check('сводка: клиенты без самого «Заезда»', body.get('clients') == 1, answer.text[:300])
    check('сводка: уровни и подключения', 'tiers' in body and 'shops' in body and 'attention' in body)
    check('сводку сотрудникам РИФа не видно',
          client.get('/platform/summary', headers=rif_auth).status_code == 404)

    settings.HOME_HOSTS = old_hosts
    for name in ('SERVER_HOME_ACCOUNT', 'SERVER_PARKING_ACCOUNT'):
        os.environ.pop(name, None)
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for item in _failures:
        print(f'  - {item}')
    sys.exit(1)
print('Все проверки пройдены')
