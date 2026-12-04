"""
Аналитика по направлениям и «Скачать в Excel» (решение владельца 04.12.2026).
"""
import io
import os
import sys
import tempfile
import zipfile
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_analytics_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-analytics-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-analytics'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Shop, StaffUser, Task
from app.security import create_staff_token
from app.services.analytics import Analytics
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}


def line(name, total, direction='tire', **more):
    return dict({'service_name': name, 'quantity': 1, 'unit_price': total, 'total': total, 'direction': direction}, **more)


with TestClient(app) as http:
    paid = shop_now().replace(microsecond=0)
    visit = lambda n, total, items, accruals=(), **more: dict({
        'local_id': n, 'visited_at': paid.isoformat(), 'total_amount': total, 'payment_method': 'cash',
        'license_plate': 'А111АА77', 'items': items, 'accruals': list(accruals)}, **more)
    answer = http.post('/sync/push', headers=KEY, json={'visits': [
        visit(1, 4000, [line('Шиномонтаж R17', 3000), line('Комплекс', 1000, 'wash', is_extra=True)],
              [{'employee_local_id': 1, 'amount': 1200, 'direction': 'tire'},
               {'employee_local_id': 1, 'amount': 300, 'direction': 'wash'}]),
        visit(2, 14000, [line('Покраска дисков R17 × 4', 14000)]),
        visit(3, 3000, [line('Сварка диска', 3000)], [{'employee_local_id': 2, 'amount': 300, 'direction': 'tire'}]),
        visit(4, 5000, [line('Хранение шин', 5000)]),
        visit(5, 150, [line('Ароматизатор <&>', 150, 'shop', is_goods=True)],
              refunded_amount=150, refunded_at=paid.isoformat(), refund_type='partial'),
    ], 'settings': {'deposit_total': '7000.0'}, 'cash_orders': [
        {'uid': 'd1', 'kind': 'in', 'number': 2, 'category': 'Пополнение депозита', 'amount': 10000, 'method': 'noncash',
         'created_at': (paid + timedelta(seconds=5)).isoformat()},
        {'uid': 'd2', 'kind': 'out', 'number': 3, 'category': 'Возврат депозита', 'amount': 1000, 'method': 'noncash',
         'created_at': (paid + timedelta(seconds=5)).isoformat()},
        {'uid': 'o1', 'kind': 'out', 'number': 1, 'category': 'Аренда', 'amount': 500, 'method': 'cash',
         'created_at': paid.isoformat()}]})
    check('цех отдал наряды', answer.status_code == 200, answer.text[:300])

    db = SessionLocal()
    shop = db.query(Shop).first()
    for n, kind, title, price in ((2, 'paint', 'Покраска дисков R17 × 4 · А111АА77', 9000), (3, 'work', 'Сварка диска · А111АА77', None)):
        db.add(Task(shop_id=shop.id, uid=f't{n}', title=title, due_date=paid.date(), category='paint', partner_kind=kind,
                    partner_status='work', our_price=1, partner_price=price, order_local_id=n))
    db.commit()

    day = paid.date()
    data = Analytics(db, None, [shop.id]).analytics(day, day)
    rows = {r['key']: r for r in data['rows']}
    check('шесть направлений отдельно', list(rows) == ['tire', 'wash', 'paint', 'partner', 'storage', 'shop'], str(list(rows)))
    check('шиномонтаж — 3000, мойка — 1000', rows['tire']['revenue'] == 3000 and rows['wash']['revenue'] == 1000)
    check('зарплата — по своим направлениям', rows['tire']['salary'] == 1200 and rows['wash']['salary'] == 300
          and rows['partner']['salary'] == 300 and rows['paint']['salary'] == 0, str(rows['partner']))
    check('покраска: отдали 9000, осталось 5000', rows['paint']['partner'] == 9000 and rows['paint']['left'] == 5000,
          str(rows['paint']))
    check('маржа с покраски — 5000', rows['paint']['margin'] == 5000 and rows['tire']['margin'] == 0)
    check('сварка без цены партнёра — видно', rows['partner']['partner_unknown'] == 1, str(rows['partner']))
    check('возврат магазина — в магазине', rows['shop']['refunded'] == 150 and rows['shop']['left'] == 0, str(rows['shop']))
    summary = Analytics(db, None, [shop.id]).summary(day, day)
    check('итоги сходятся со сводкой', data['total']['revenue'] == summary['revenue'] == 26150
          and data['total']['left'] == summary['left'] and summary['partners'] == 9000, f"{data['total']} {summary['left']}")
    check('и по дням', sum(v for k, v in data['days'][0].items() if k not in ('day', 'orders')) == 26000, str(data['days']))

    print('\n=== Excel ===')
    boss = StaffUser(phone='+79990000001', name='Хозяин', role='owner', account_id=shop.account_id, is_active=True)
    clerk = StaffUser(phone='+79990000002', name='Кассир', role='custom', account_id=shop.account_id, is_active=True)
    db.add_all([boss, clerk])
    db.commit()
    auth = lambda who: {'Authorization': 'Bearer ' + create_staff_token(who)}
    answer = http.get('/dashboard/analytics', headers=auth(boss))
    check('допродажи и ордера — тут же', answer.json()['total']['extra'] == 1000
          and answer.json()['cash']['out'] == {'Аренда': 500}, str(answer.json().get('cash')))
    check('пополнение депозита по счёту видно', answer.json()['cash']['noncash_in'] == {'Пополнение депозита': 10000},
          str(answer.json()['cash']))
    total = answer.json()['total']
    check('прибыль — за вычетом аренды, депозиты не считаются', total['expenses'] == {'Аренда': 500} and total['income'] == {}
          and total['profit'] == round(total['left'] - total['fees'] - 500, 2), str(total))
    check('депозиты: внесли, вернули, остаток', answer.json()['deposits'] == {
        'came': 10000, 'spent': 0, 'returned': 1000, 'left': 7000}, str(answer.json().get('deposits')))
    check('раздел открывается', answer.status_code == 200 and len(answer.json()['rows']) == 6, answer.text[:200])
    answer = http.post('/dashboard/partners/t2/price', headers=auth(boss), json={'price': '10 000'})
    check('цену партнёра за покраску вписали в дашборде — маржа 4000', answer.status_code == 200
          and answer.json()['partner_price'] == 10000, answer.text[:200])
    paint = [r for r in http.get('/dashboard/analytics', headers=auth(boss)).json()['rows'] if r['key'] == 'paint'][0]
    check('и в аналитике', paint['margin'] == 4000 and paint['left'] == 4000, str(paint))
    http.post('/dashboard/partners/t2/price', headers=auth(boss), json={'price': '9000'})
    answer = http.get('/dashboard/export', headers=auth(boss))
    check('файл отдаётся', answer.status_code == 200 and '.xlsx' in answer.headers['content-disposition'], answer.text[:200])
    book = zipfile.ZipFile(io.BytesIO(answer.content))
    names = book.read('xl/workbook.xml').decode()
    check('листы: направления, дни, услуги, наряды, сотрудники, касса', all(
        t in names for t in ('По направлениям', 'По дням', 'Услуги', 'Наряды', 'Сотрудники', 'Приход и расход')), names)
    from xml.dom.minidom import parseString
    check('книга — правильный XML', all(parseString(book.read(n)) for n in book.namelist()))
    try:
        from openpyxl import load_workbook
        sheet = load_workbook(io.BytesIO(answer.content))
        check('Excel читает: покраска 14 000, осталось 5 000', [c.value for c in sheet['По направлениям'][4]][:3]
              == ['Покраска', 1, 14000] and sheet['По направлениям'][4][10].value == 5000)
        tail = [[c.value for c in row] for row in sheet['По направлениям'].iter_rows()][-2:]
        check('внизу аренда и прибыль', tail[0][0] == 'Аренда' and tail[0][10] == -500 and tail[1][0] == 'Прибыль', str(tail))
        check('ордер на аренду — в расходе', [c.value for c in sheet['Приход и расход'][2]][3:6] == ['Аренда', None, 500])
    except ImportError:
        pass
    answer = http.get('/dashboard/export?what=cash', headers=auth(boss))
    check('касса — отдельным файлом', zipfile.ZipFile(io.BytesIO(answer.content)).read('xl/workbook.xml').decode().count('<sheet ') == 1)
    answer = http.get('/dashboard/export', headers=auth(clerk))
    check('без прав — не скачать', answer.status_code == 403, str(answer.status_code))
    check('без входа — тоже', http.get('/dashboard/export').status_code in (401, 403))
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
