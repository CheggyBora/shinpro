"""
Уровни тарифов по умолчанию (владелец 01.12.2026), каждый включает предыдущий:
  Старт (0) — наряды: создать, услуги, сумма, оплата, история; касса и смены
  Стандарт — + наряд по фото с распознаванием номера, назначение сотрудников,
             хранение шин, онлайн-запись, дашборд
  Бизнес — + склад, зарплата, посты, покраска, Telegram, кабинет клиента
  Про — всё: контрагенты, календарь, фото и видео клиенту, свой домен
Направления (шиномонтаж, мойка/детейлинг, магазин) — на любом уровне.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))
_db_path = os.path.join(tempfile.gettempdir(), 'tire_tiers_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-tiers-0123456789abcdef'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from app.database import SessionLocal, init_db
from app.services import plans

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


init_db()
db = SessionLocal()
rows = plans.ensure_plans(db)
names = [p.name for p in rows]
check('четыре уровня по порядку', names == ['Старт', 'Стандарт', 'Бизнес', 'Про'], str(names))
check('цены 0 / 990 / 2490 / 3990', [p.price_month for p in rows] == [0, 990, 2490, 3990])
have = [set(plans.split(p.features)) for p in rows]
check('каждый включает предыдущий', all(have[i] <= have[i + 1] for i in range(3)))
check('Старт: сотрудники и зарплата есть; клиентов, склада, выдачи, фото нет', {'staff', 'salary'} <= have[0]
      and not have[0] & {'stock', 'payouts', 'clients', 'plates'})
check('направления — на любом уровне', all({'wash', 'shop'} <= h for h in have))
check('Стандарт: клиенты, фото с номером, хранение, запись, дашборд',
      have[1] - have[0] == {'clients', 'plates', 'storage', 'booking', 'dashboard'}, str(have[1] - have[0]))
check('Бизнес: склад, выдача зарплаты, посты, покраска, Telegram, кабинет',
      have[2] - have[1] == {'stock', 'payouts', 'posts', 'paint', 'telegram', 'cabinet'}, str(have[2] - have[1]))
check('Про — всё', have[3] == set(plans.FEATURE_KEYS)
      and have[3] - have[2] == {'tasks', 'partners', 'customers', 'master', 'branding'}, str(have[3] - have[2]))
check('Старт и Стандарт — одна точка, дальше — без ограничений',
      [p.max_shops for p in rows] == [1, 1, None, None])
db.close()
print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
sys.exit(0)
