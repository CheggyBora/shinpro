"""
Тарифы и баланс (решение владельца 30.11.2026).

  · свой шиномонтаж — всё открыто, ничего не списывается;
  · новый заказчик — «Лайт»: платного нет ни в дашборде, ни в записи;
  · начислили деньги — каждый день списывается цена ÷ 30 за точку,
    второй раз за день не списывается;
  · деньги кончились — отсрочка, потом как «Лайт», списания встают;
  · функции сверх тарифа, своя цена, правка тарифа — сразу у всех;
  · программа цеха узнаёт тариф из ответа на обмен.
"""
import os
import sys
import tempfile
from datetime import timedelta

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_plans_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-plans-0123456789abcdef'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-plans'
os.environ['SERVER_OWNER_PHONE'] = OWNER
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ.pop('SERVER_PLATFORM_DOMAIN', None)
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Account, BalanceMove, Shop
from app.security import create_staff_token
from app.services import onboarding, plans, tenancy
from app.services.staff_service import StaffService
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


def bearer(staff):
    return {'Authorization': 'Bearer ' + create_staff_token(staff)}


TODAY = shop_now().date()

with TestClient(app) as http:
    db = SessionLocal()
    home = db.query(Account).order_by(Account.id).first()
    me = StaffService(db, home.id).ensure_owner(OWNER, 'Владелец')
    from _tiers import old_layout
    old_layout(db)
    ME = bearer(me)

    print('\n=== Свой шиномонтаж ===')
    check('свой: всё открыто', home.is_own and plans.features(db, home) == plans.FEATURE_KEYS)
    check('свой: ничего не списывается', plans.charge(db, home) == 0 and home.balance_kop == 0)
    answer = http.post('/sync/push', headers={'X-Sync-Key': 'test-sync-plans'}, json={})
    plan = answer.json().get('plan') or {}
    check('программа своего цеха получает «Свой» и всё открыто', answer.status_code == 200
          and plan.get('own') is True and len(plan.get('features', [])) == len(plans.FEATURE_KEYS),
          str(plan)[:200])

    print('\n=== Новый заказчик — «Лайт» ===')
    koleso, shop, _code = onboarding.create_customer(db, 'Колесо', '+7 916 000-00-12', slug='koleso')
    owner = StaffService(db, koleso.id).ensure_owner('+7 916 000-00-12', 'Андрей')
    OW = bearer(owner)
    check('тариф «Лайт», не свой', not koleso.is_own and plans.plan_of(db, koleso).code == 'lite')
    check('открыто только хранение', plans.features(db, koleso) == ['storage'], str(plans.features(db, koleso)))
    stats = http.get('/dashboard/summary', headers=OW)
    check('статистики в дашборде нет — понятно почему', stats.status_code == 402
          and 'Дашборд со статистикой' in stats.json()['detail'] and 'Стандарт' in stats.json()['detail'],
          stats.text[:200])
    check('список точек открыт', http.get('/dashboard/shops', headers=OW).status_code == 200)
    check('«Точки» открыты', http.get('/dashboard/points', headers=OW).status_code == 200)
    mine = http.get('/dashboard/plan', headers=OW).json()
    check('«Тариф» в дашборде: Лайт, можно сменить', mine['plan']['code'] == 'lite' and mine['can_change']
          and len(mine['catalog']['plans']) == 3, str(mine)[:300])
    check('склад закрыт', http.get('/dashboard/stock', headers=OW).status_code == 402)
    shop = db.get(Shop, shop.id)
    shop.booking_enabled = True
    shop.last_sync_at = shop_now()
    db.commit()
    booking = http.get('/public/info?shop=' + shop.slug)
    check('запись на «Лайт» закрыта', booking.status_code == 402, booking.text[:200])

    print('\n=== Сменил на «Стандарт» без денег ===')
    std = [p for p in mine['catalog']['plans'] if p['code'] == 'std'][0]
    switched = http.post('/dashboard/plan', headers=OW, json={'plan_id': std['id']})
    check('тариф сменился', switched.status_code == 200 and switched.json()['plan']['code'] == 'std',
          switched.text[:200])
    db.refresh(koleso)
    check('денег нет — сразу как «Лайт», без отсрочки', plans.state(db, koleso) == plans.FALLEN
          and plans.features(db, koleso) == ['storage'])
    check('админ тариф не меняет', http.post('/dashboard/plan', headers=ME, json={'plan_id': std['id']})
          .status_code == 400)

    print('\n=== Начислили деньги ===')
    paid = http.post(f'/platform/accounts/{koleso.id}/credit', headers=ME,
                     json={'amount': '2 900', 'note': 'перевод на карту'})
    check('начислено', paid.status_code == 200, paid.text[:200])
    db.expire_all()
    koleso = db.get(Account, koleso.id)
    money = plans.money(db, koleso)
    check('сегодня сразу списано 96,67 руб.', koleso.balance_kop == 290000 - 9667, koleso.balance_kop)
    check('хватит на 28 дней', money['days_left'] == 28 and money['state'] == plans.ACTIVE, str(money))
    check('открыт Стандарт', 'dashboard' in plans.features(db, koleso) and 'wash' not in plans.features(db, koleso))
    check('статистика открылась', http.get('/dashboard/summary', headers=OW).status_code == 200)
    check('запись открылась', http.get('/public/info?shop=' + shop.slug).status_code == 200)
    check('второй раз за день не списывается', plans.charge(db, koleso) == 0 and koleso.balance_kop == 280333)
    plans.charge(db, koleso, TODAY + timedelta(days=3))
    check('за 3 следующих дня — 3 списания', koleso.balance_kop == 280333 - 3 * 9667,
          koleso.balance_kop)
    kinds = [m.kind for m in db.query(BalanceMove).filter(BalanceMove.account_id == koleso.id)]
    check('в истории: начисление и 4 списания', kinds.count('credit') == 1 and kinds.count('charge') == 4, kinds)
    listed = http.get('/platform/accounts', headers=ME).json()
    row = [a for a in listed['accounts'] if a['id'] == koleso.id][0]
    check('в «Заказчиках» видно тариф, баланс и до какого числа', row['tariff']['plan']['code'] == 'std'
          and row['tariff']['money']['balance'] == round((280333 - 3 * 9667) / 100, 2)
          and row['tariff']['money']['until'], str(row['tariff']['money']))
    check('чужие «Заказчиков» не видят', http.get('/platform/accounts', headers=OW).status_code == 404)

    print('\n=== Деньги кончились ===')
    plans.charge(db, koleso, TODAY + timedelta(days=29))
    check('ушли в минус — отсрочка, всё работает', koleso.balance_kop <= 0
          and plans.state(db, koleso) == plans.GRACE and 'dashboard' in plans.features(db, koleso),
          (koleso.balance_kop, plans.state(db, koleso)))
    koleso.funds_out_at = shop_now() - timedelta(days=plans.GRACE_DAYS + 1)
    db.commit()
    check('отсрочка прошла — как «Лайт»', plans.state(db, koleso) == plans.FALLEN
          and plans.features(db, koleso) == ['storage'])
    before = koleso.balance_kop
    check('пока на «Лайт» — не списывается', plans.charge(db, koleso, TODAY + timedelta(days=40)) == 0
          and koleso.balance_kop == before)
    check('статистика снова закрыта', http.get('/dashboard/summary', headers=OW).status_code == 402)
    plans.credit(db, koleso, 1000, note='ещё перевод')
    check('начислили — открылось сразу', plans.state(db, koleso) == plans.ACTIVE
          and koleso.funds_out_at is None and 'dashboard' in plans.features(db, koleso))
    check('ноль не начислить', http.post(f'/platform/accounts/{koleso.id}/credit', headers=ME,
                                          json={'amount': '0'}).status_code == 400)

    print('\n=== Сверх тарифа, своя цена, правка тарифа ===')
    plans.set_terms(db, koleso, extras={'wash': '', 'shop': (TODAY - timedelta(days=1)).isoformat()})
    check('мойка в подарок — открыта, магазин с прошедшим сроком — нет',
          'wash' in plans.features(db, koleso) and 'shop' not in plans.features(db, koleso))
    plans.set_terms(db, koleso, price_override=1500)
    check('своя цена: 50 руб. в день', plans.day_price_kop(db, koleso) == 5000)
    plans.set_terms(db, koleso, clear_price=True)
    std_plan = plans.plan_of(db, koleso)
    saved = http.put(f'/platform/plans/{std_plan.id}', headers=ME,
                     json={'features': plans.split(std_plan.features) + ['master']})
    db.expire_all()
    koleso = db.get(Account, koleso.id)
    check('добавили в Стандарт кабинет мастера — открылся сразу', saved.status_code == 200
          and 'master' in plans.features(db, koleso), saved.text[:200])
    check('чужой тариф не правит', http.put(f'/platform/plans/{std_plan.id}', headers=OW,
                                            json={'price_month': 1}).status_code == 404)

    print('\n=== Точки и цена ===')
    pro = db.query(plans.Plan).filter(plans.Plan.code == 'pro').first()
    plans.set_plan(db, koleso, pro.id)
    onboarding.add_point(db, koleso, 'Колесо на Мира')
    db.refresh(koleso)
    check('«Про», 2 точки: вторая со скидкой 30% — (4 900 + 3 430) / 30',
          plans.month_price(db, koleso) == 4900 + 3430
          and plans.day_price_kop(db, koleso) == round((4900 + 3430) * 100 / 30))

    print('\n=== Скидки (01.12.2026): следующие точки и оплата за период ===')
    check('по умолчанию: точка −30%, 3 мес −5%, полгода −10%, год −20%',
          plans.discounts(db) == {'next_shop': 30, 'm3': 5, 'm6': 10, 'm12': 20}, str(plans.discounts(db)))
    r = http.put('/platform/discounts', headers=ME, json={'next_shop': '50', 'm3': '0', 'm6': '10', 'm12': '25'})
    check('владелец сервера меняет скидки', r.status_code == 200 and r.json()['values']['m12'] == 25, r.text[:200])
    check('вторая точка теперь −50%', plans.month_price(db, koleso) == 4900 + 2450)
    check('скидка больше 90% не принимается',
          http.put('/platform/discounts', headers=ME, json={'next_shop': '95'}).status_code == 400)
    check('буквы вместо процента не принимаются',
          http.put('/platform/discounts', headers=ME, json={'m3': 'много'}).status_code == 400)
    check('чужой (не владелец сервера) скидки не правит',
          http.put('/platform/discounts', headers=OW, json={'next_shop': '0'}).status_code in (403, 404))
    offers = {o['months']: o for o in plans.period_offers(db, koleso)}
    month = 4900 + 2450
    check('за 3 месяца без скидки, если 0%', offers[3]['pay'] == offers[3]['credit'] == month * 3)
    check('за год: платит −25%, на баланс — полный год',
          offers[12]['credit'] == month * 12 and offers[12]['pay'] == round(month * 12 * 0.75), str(offers[12]))
    before = koleso.balance_kop
    moves_before = db.query(BalanceMove).filter(BalanceMove.account_id == koleso.id).count()
    r = http.post(f'/platform/accounts/{koleso.id}/prepay', headers=ME, json={'months': 12, 'note': 'перевод'})
    check('оплата за год проведена', r.status_code == 200, r.text[:200])
    db.expire_all()
    rows = db.query(BalanceMove).filter(BalanceMove.account_id == koleso.id) \
        .order_by(BalanceMove.id).all()[moves_before:]
    paid = [x for x in rows if x.kind == 'credit']
    gift = [x for x in rows if x.kind == 'gift']
    check('две строки: оплата и скидка', len(paid) == 1 and len(gift) == 1
          and paid[0].amount_kop == offers[12]['pay'] * 100
          and gift[0].amount_kop == (offers[12]['credit'] - offers[12]['pay']) * 100
          and 'за год' in paid[0].note and '25%' in gift[0].note, str([(x.kind, x.amount_kop, x.note) for x in rows]))
    charged = sum(-x.amount_kop for x in rows if x.kind == 'charge')
    check('на баланс встал полный год (за вычетом сегодняшнего дня)',
          koleso.balance_kop == before + offers[12]['credit'] * 100 - charged)
    check('за 2 месяца — нельзя', http.post(f'/platform/accounts/{koleso.id}/prepay', headers=ME,
                                           json={'months': 2}).status_code == 400)
    check('заказчик видит цены за периоды в «Тарифе»',
          [o['months'] for o in http.get('/dashboard/plan', headers=OW).json()['money']['offers']] == [1, 3, 6, 12])
    check('на сайте видны скидки', http.get('/signup/state').json().get('discounts', {}).get('m12') == 25)
    http.put('/platform/discounts', headers=ME, json={'next_shop': '30', 'm3': '5', 'm6': '10', 'm12': '20'})
    try:
        plans.set_plan(db, koleso, std_plan.id)
        moved_back = True
    except plans.PlanError as e:
        moved_back = False
        reason = str(e)
    check('на Стандарт с двумя точками не перейти', not moved_back and 'не больше 1' in reason)

    print('\n=== Программа цеха узнаёт тариф ===')
    shop = db.get(Shop, shop.id)
    shop.sync_key_hash = tenancy.hash_key('koleso-key')
    db.commit()
    answer = http.post('/sync/push', headers={'X-Sync-Key': 'koleso-key'}, json={})
    plan = answer.json().get('plan') or {}
    check('в ответе на обмен: тариф, функции, баланс', answer.status_code == 200 and plan.get('name') == 'Про'
          and 'wash' in plan['features'] and plan['own'] is False and plan['balance'] is not None
          and plan['where'].get('wash'), str(plan)[:300])

    # Подпись сервера (30.11.2026): программа верит только ей
    import base64, hashlib, json as _json
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    signed = plan.get('signed') or {}
    public = http.get('/sync/plan-key').json()['key']
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public)).verify(
            base64.b64decode(signed['sig']), b'tireshop-plan:' + signed['data'].encode('utf-8'))
        sign_ok = True
    except Exception:
        sign_ok = False
    data = _json.loads(signed.get('data') or '{}')
    check('тариф подписан ключом сервера', sign_ok)
    check('в подписи — функции, точка и срок 3 дня', sorted(data.get('features', [])) == sorted(plan['features'])
          and data.get('key') == hashlib.sha256(b'koleso-key').hexdigest()
          and data.get('valid_until', '') > data.get('issued_at', 'z'), str(data)[:200])
    check('ключ проверки один и тот же', http.get('/sync/plan-key').json()['key'] == public)
    calls = answer.json().get('calls') or {}
    check('входы по звонку за месяц — в ответе на обмен', calls.get('count') == 0 and calls.get('month'), str(calls))

    print('\n=== Закрыт вручную ===')
    http.post(f'/platform/accounts/{koleso.id}/block', headers=ME, json={'reason': 'тест'})
    db.expire_all()
    koleso = db.get(Account, koleso.id)
    check('закрыт — ничего не открыто', plans.features(db, koleso) == [])
    answer = http.post('/sync/push', headers={'X-Sync-Key': 'koleso-key'}, json={})
    check('обмен с цехом всё равно идёт', answer.status_code == 200)

    print('\n=== Текст «как пополнить» ===')
    put = http.put('/platform/topup', headers=ME, json={'text': 'Перевод на карту 2200…, в комментарии — название'})
    http.post(f'/platform/accounts/{koleso.id}/unblock', headers=ME)
    check('заказчик видит, как пополнить', put.status_code == 200
          and 'Перевод на карту' in http.get('/dashboard/plan', headers=OW).json()['topup'])
    db.close()

finish()
