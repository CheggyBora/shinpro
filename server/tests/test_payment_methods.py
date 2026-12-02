"""
Свои способы оплаты (решение владельца 02.12.2026).

  · цех присылает pay_name, pay_fee, pay_ref — сервер хранит (обрезает,
    комиссия не меньше нуля); старая программа их не шлёт — всё как было;
  · в сводке выручка по способам: наличные, безнал по названию (у старых
    нарядов — «Карта»), с депозита; комиссия банка и «чистыми» после неё;
  · прежние цифры «наличные» и «карта» не меняются;
  · в списке и карточке наряда — название способа, комиссия, номер операции.
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_payment_methods_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-payment-methods-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-payment-methods'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Visit  # noqa: E402
from app.services.dashboard_service import DashboardService  # noqa: E402
from app.utils import now as shop_now  # noqa: E402

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}

with TestClient(app) as http:
    paid = shop_now().replace(microsecond=0)
    visit = dict(visited_at=paid.isoformat())
    answer = http.post('/sync/push', headers=KEY, json={'visits': [
        # Старая программа: полей нет
        dict(visit, local_id=1, total_amount=1000.0, payment_method='card'),
        dict(visit, local_id=2, total_amount=2000.0, payment_method='cash', pay_name='Наличные'),
        dict(visit, local_id=3, total_amount=3000.0, payment_method='card', pay_name='СБП',
             pay_fee=21.0, pay_ref='A-77'),
        dict(visit, local_id=4, total_amount=5000.0, payment_method='mixed', cash_amount=1000.0,
             pay_name='Терминал Альфа', pay_fee=72.0),
        dict(visit, local_id=5, total_amount=500.0, payment_method='card', pay_name='  ' + 'Х' * 90,
             pay_fee=-5, pay_ref='Н' * 90),
        dict(visit, local_id=6, total_amount=4000.0, payment_method='deposit', deposit_amount=3000.0,
             cash_amount=0.0, pay_name='СБП', pay_fee=7.0)]})
    check('цех отдал наряды', answer.status_code == 200, answer.text[:200])

    db = SessionLocal()
    rows = {row.local_id: row for row in db.query(Visit).all()}
    check('старая программа — полей нет', rows[1].pay_name is None and rows[1].pay_fee is None
          and rows[1].pay_ref is None)
    check('название, комиссия, номер операции сохранены',
          rows[3].pay_name == 'СБП' and rows[3].pay_fee == 21.0 and rows[3].pay_ref == 'A-77',
          f'{rows[3].pay_name} {rows[3].pay_fee} {rows[3].pay_ref}')
    check('длинное обрезано до 60, комиссия не в минус',
          len(rows[5].pay_name) == 60 and len(rows[5].pay_ref) == 60 and not rows[5].pay_fee,
          f'{len(rows[5].pay_name)} {len(rows[5].pay_ref)} {rows[5].pay_fee}')

    service = DashboardService(db)
    summary = service.summary(paid.date(), paid.date())
    check('прежние цифры: наличные 2000 + 1000', summary['cash'] == 3000.0, str(summary['cash']))
    check('прежние цифры: карта 1000 + 3000 + 4000 + 500 + 1000',
          summary['card'] == 9500.0, str(summary['card']))
    methods = {row['name']: row['amount'] for row in summary['by_method']}
    check('наличные отдельно и первыми', summary['by_method'][0]['name'] == 'Наличные'
          and methods['Наличные'] == 3000.0, str(summary['by_method']))
    check('старый наряд без названия — «Карта»', methods.get('Карта') == 1000.0, str(methods))
    check('СБП: 3000 + остаток депозита 1000', methods.get('СБП') == 4000.0, str(methods))
    check('раздельная: безнал — по названию', methods.get('Терминал Альфа') == 4000.0, str(methods))
    check('с депозита — отдельно', methods.get('С депозита') == 3000.0, str(methods))
    total = round(sum(methods.values()), 2)
    check('по способам сходится с выручкой', total == summary['revenue'], f'{total} {summary["revenue"]}')
    check('комиссия банка 21 + 72 + 7', summary['fees'] == 100.0, str(summary['fees']))
    check('чистыми после комиссии', summary['after_fees'] == round(summary['net_revenue'] - 100.0, 2),
          f'{summary["after_fees"]} {summary["net_revenue"]}')

    row = [r for r in service.orders(paid.date(), paid.date()) if r['local_id'] == 3][0]
    check('в списке — название способа', row['pay_name'] == 'СБП' and row['pay_fee'] == 21.0, str(row))
    card = service.order_card(3)
    check('в карточке — комиссия и номер операции', card['pay_fee'] == 21.0 and card['pay_ref'] == 'A-77')
    old = service.order_card(1)
    check('карточка старого наряда — без новых полей', old['pay_name'] is None and old['pay_fee'] is None)
    db.close()

    print('\n=== Частями: ППР + карта + наличные (02.12.2026) ===')
    answer = http.post('/sync/push', headers=KEY, json={'visits': [
        dict(visit, local_id=7, total_amount=10000.0, payment_method='mixed', cash_amount=2000.0,
             pay_name='ППР + СБП', pay_fee=121.0, pay_parts=[
                 {'name': 'ППР', 'kind': 'card', 'amount': 5000, 'fee': 100},
                 {'name': 'СБП', 'kind': 'sbp', 'amount': 3000, 'fee': 21},
                 {'name': 'Наличные', 'kind': 'cash', 'amount': 2000, 'fee': 0}]),
        dict(visit, local_id=8, total_amount=1000.0, payment_method='card', pay_name='ППР',
             pay_parts=[{'name': 'ППР', 'kind': 'card', 'amount': 1000}])]})
    check('цех отдал наряд частями', answer.status_code == 200, answer.text[:200])
    db = SessionLocal()
    service = DashboardService(db)
    summary = service.summary(paid.date(), paid.date())
    methods = {row['name']: row['amount'] for row in summary['by_method']}
    check('ППР отдельно: 5000 + 1000', methods.get('ППР') == 6000.0, str(methods))
    check('СБП: прежние 4000 + часть 3000', methods.get('СБП') == 7000.0, str(methods))
    check('наличная часть — к наличным: 3000 + 2000', methods.get('Наличные') == 5000.0, str(methods))
    check('по способам по-прежнему сходится с выручкой', round(sum(methods.values()), 2) == summary['revenue'],
          f'{round(sum(methods.values()), 2)} {summary["revenue"]}')
    card = service.order_card(7)
    check('в карточке — части', [p['name'] for p in card['pay_parts']] == ['ППР', 'СБП', 'Наличные'], str(card['pay_parts']))
    check('одна часть — это не «частями»', service.order_card(8)['pay_parts'] is None)
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
