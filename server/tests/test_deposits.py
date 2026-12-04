"""
Депозиты заказчиков в дашборде: пополнить по счёту, история, обмен с цехом
(решение владельца 04.12.2026).
"""
import os
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_deposits_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-deposits-0123456789'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-deposits'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Counterparty, Shop, StaffUser
from app.security import create_staff_token
from app.services import tenancy
from app.utils import now as shop_now

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}


with TestClient(app) as http:
    db = SessionLocal()
    shop = db.query(Shop).first()
    boss = StaffUser(account_id=shop.account_id, phone='+79990000001', name='Андрей', role='owner')
    clerk = StaffUser(account_id=shop.account_id, phone='+79990000002', name='Ольга', role='admin')
    db.add_all([boss, clerk,
                Counterparty(shop_id=shop.id, uid='rom', name='Ромашка', is_customer=True, discount_percent=10),
                Counterparty(shop_id=shop.id, uid='svar', name='Сварка', is_customer=False)])
    db.commit()
    auth = lambda who: {'Authorization': f'Bearer {create_staff_token(who)}'}
    at = shop_now().replace(microsecond=0)
    move = lambda n, kind, amount, text: {'uid': f'm{n}', 'counterparty_uid': 'rom', 'local_id': n, 'kind': kind, 'amount': amount,
                                          'method': None, 'text': text, 'created_at': at.isoformat()}
    http.post('/sync/deposits', headers=KEY, json={'moves': [move(1, 'topup', 10000, 'Пополнение · наличными'),
                                                             move(2, 'order', -3000, 'Наряд №52 · А123ВВ77')], 'full': True})
    data = http.get('/dashboard/deposits', headers=auth(boss)).json()
    check('заказчик и остаток', [(r['name'], r['balance']) for r in data['rows']] == [('Ромашка', 7000)] and data['total'] == 7000
          and data['can_edit'], str(data))
    path = f'/dashboard/deposits/{shop.id}/rom'
    check('администратор смотрит, но не пополняет', http.get(path, headers=auth(clerk)).json()['can_edit'] is False
          and http.post(path, headers=auth(clerk), json={'amount': 5}).status_code == 403)
    check('без входа — нельзя', http.get(path).status_code in (401, 403))
    answer = http.post(path, headers=auth(boss), json={'kind': 'topup', 'amount': '5 000', 'note': 'по счёту №14'}).json()
    check('пополнили — ждёт программу, в остатке уже видно', answer['balance'] == 12000 and answer['waiting']
          and answer['moves'][0]['text'] == 'Пополнение · безнал (по счёту №14)', str(answer)[:300])
    for body in ({'amount': 'много'}, {'amount': 0}, {'kind': 'withdraw', 'amount': 99999}):
        check(f'отказ: {body}', http.post(path, headers=auth(boss), json=body).status_code == 400)
    check('не заказчику не пополнить', http.post(f'/dashboard/deposits/{shop.id}/svar', headers=auth(boss), json={'amount': 5}).status_code == 400)
    check('программу будит сразу', http.get('/sync/desk?wait=10&payouts=1&commands=0', headers=KEY).json().get('payouts') is True)
    todo = http.get('/sync/deposits', headers=KEY).json()
    check('программе — что провести и что уже знаем', todo['last_id'] == 2 and todo['count'] == 2 and len(todo['pending']) == 1
          and todo['pending'][0]['amount'] == 5000 and todo['pending'][0]['author'] == 'Андрей', str(todo))
    done = dict(move(3, 'topup', 5000, 'Пополнение · безнал (по счёту №14 · дашборд: Андрей)'), uid=todo['pending'][0]['uid'])
    http.post('/sync/deposits', headers=KEY, json={'moves': [done]})
    card = http.get(path, headers=auth(boss)).json()
    check('провела — пометка ушла, деньги не задвоились', card['balance'] == 12000 and not card['waiting'] and len(card['moves']) == 3, str(card)[:300])
    http.post(path, headers=auth(boss), json={'kind': 'withdraw', 'amount': 2000})
    bad = http.get('/sync/deposits', headers=KEY).json()['pending'][0]['uid']
    http.post('/sync/deposits', headers=KEY, json={'refused': [{'uid': bad, 'reason': 'Заказчик не найден'}]})
    card = http.get(path, headers=auth(boss)).json()
    check('не приняла — причина видна, в остаток не входит', card['balance'] == 12000
          and any(m['refused'] == 'Заказчик не найден' for m in card['moves']), str(card)[:300])
    http.post('/sync/deposits', headers=KEY, json={'moves': [move(1, 'topup', 10000, 'Пополнение')], 'full': True})
    check('базу цеха подняли из копии — лишнего нет', http.get(path, headers=auth(boss)).json()['balance'] == 10000)
    _account, other, _key = tenancy.create_account(db, 'Чужие', 'Чужая точка', slug='chuzhie', own=False)
    check('чужую точку не открыть', http.get(f'/dashboard/deposits/{other.id}/rom', headers=auth(boss)).status_code == 404)
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
