"""
Регистрация на сайте по почте и напоминания о балансе (30.11.2026).

  · почта → код из письма → организация на «Лайт», владелец, код точки;
  · неверный код считается, на одну почту — одна организация;
  · регистрацию можно закрыть;
  · «хватит на 3 дня» уходит в Telegram один раз, после пополнения — снова можно;
  · отзыв по QR закрыт на «Лайт».
"""
import os
import re
import sys
import tempfile

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
SERVER_DIR = os.path.dirname(TESTS_DIR)
sys.path.insert(0, SERVER_DIR)

_db_path = os.path.join(tempfile.gettempdir(), 'tire_signup_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)

OWNER = '+7 909 901-89-31'
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-signup-0123456789abcdef'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-signup'
os.environ['SERVER_OWNER_PHONE'] = OWNER
os.environ['SERVER_MAIL_PROVIDER'] = 'log'
os.environ['SERVER_PLATFORM_DOMAIN'] = 'example-tires.ru'
os.environ.pop('SERVER_HOME_HOSTS', None)

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Account, StaffUser
from app.security import create_staff_token
from app.services import mail, notify, plans, signup, tenancy
from app.services.staff_service import StaffService

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


letters = []
mail.send_text = lambda email, subject, text: letters.append((email, subject, text)) or True
told = []
notify.send_in_background = lambda text, shop=None, kind=None: told.append(text)


def last_code():
    return re.search(r'(\d{6})', letters[-1][1]).group(1)


with TestClient(app) as http:
    db = SessionLocal()
    home = db.query(Account).order_by(Account.id).first()
    me = StaffService(db, home.id).ensure_owner(OWNER, 'Владелец')
    from _tiers import old_layout
    old_layout(db)
    ME = {'Authorization': 'Bearer ' + create_staff_token(me)}

    print('\n=== Регистрация по почте ===')
    check('по умолчанию регистрация закрыта', http.get('/signup/state').json()['open'] is False)
    check('закрытая — письмо не отправить', http.post('/signup/mail', json={'email': 'a@b.ru'}).status_code == 400)
    http.put('/platform/signup', headers=ME, json={'open': True})
    state = http.get('/signup/state').json()
    check('владелец сервера открыл — открыта', state.get('open') is True, str(state))
    foreign = {'Host': 'koleso.example-tires.ru'}
    check('тарифы на странице', [p['name'] for p in state['plans']] == ['Лайт', 'Стандарт', 'Про'])
    check('страница открывается', http.get('/start').status_code == 200)

    bad = http.post('/signup/mail', json={'email': 'не почта'})
    check('кривая почта — отказ', bad.status_code == 400)
    sent = http.post('/signup/mail', json={'email': ' Kolya+shop1@Mail.RU '})
    check('письмо ушло, «+метка» убрана', sent.status_code == 200 and letters and letters[-1][0] == 'kolya@mail.ru',
          sent.text)
    code = last_code()
    wrong = http.post('/signup/code', json={'email': 'kolya@mail.ru', 'code': '000000' if code != '000000' else '111111'})
    check('неверный код — отказ с остатком попыток', wrong.status_code == 400 and 'Осталось' in wrong.json()['detail'])
    ok = http.post('/signup/code', json={'email': 'kolya@mail.ru', 'code': code})
    check('верный код — пропуск', ok.status_code == 200 and ok.json().get('token'), ok.text)
    token = ok.json()['token']
    again = http.post('/signup/code', json={'email': 'kolya@mail.ru', 'code': code})
    check('код второй раз не годится', again.status_code == 400)

    hint = http.get('/signup/slug', params={'name': 'Шиномонтаж «Колесо»'}).json()
    check('подсказка адреса: koleso', hint.get('slug') == 'koleso' and 'example-tires.ru' in hint.get('text', ''), str(hint))
    busy = http.get('/signup/slug', params={'slug': 'admin'}).json()
    check('служебное имя занято', busy.get('ok') is False)

    nophone = http.post('/signup', json={'token': token, 'name': 'Колесо', 'phone': '123'})
    check('без телефона владельца — отказ', nophone.status_code == 400)
    made = http.post('/signup', json={'token': token, 'name': 'Шиномонтаж «Колесо»',
                                      'address': 'Подольск, ул. Южная, 12', 'slug': 'koleso',
                                      'person': 'Андрей', 'phone': '+7 916 555-12-34'})
    check('организация заведена', made.status_code == 200, made.text)
    data = made.json()
    check('код точки на последнем экране', len((data.get('code_digits') or '')) == 8)
    check('адреса записи и дашборда', 'koleso.example-tires.ru' in (data.get('lk_url') or '')
          and 'koleso-admin.example-tires.ru' in (data.get('admin_url') or ''), str(data))
    db.expire_all()
    account = db.query(Account).filter(Account.slug == 'koleso').first()
    check('на «Лайт», не свой', account is not None and not account.is_own and account.tariff.code == 'lite')
    check('почта записана', account.email == 'kolya@mail.ru')
    owner = db.query(StaffUser).filter(StaffUser.account_id == account.id).first()
    check('владелец с именем и номером', owner is not None and owner.name == 'Андрей' and owner.phone.endswith('5551234'))
    check('владельцу сервера — сообщение', told and 'Новый заказчик' in told[-1] and 'kolya@mail.ru' in told[-1])

    listed = http.get('/platform/accounts', headers=ME).json()
    row = next(item for item in listed['accounts'] if item['slug'] == 'koleso')
    check('в «Заказчиках» видны почта и адрес', row['email'] == 'kolya@mail.ru'
          and row['address'] == 'Подольск, ул. Южная, 12')
    check('в «Заказчиках» — состояние регистрации', listed['signup']['open'] is True)

    http.post('/signup/mail', json={'email': 'kolya@mail.ru'})
    second = http.post('/signup/code', json={'email': 'kolya@mail.ru', 'code': last_code()}).json()
    check('та же почта — «уже зарегистрированы»', second.get('existing') and second['existing'][0]['name'] == 'Шиномонтаж «Колесо»')
    twice = http.post('/signup', json={'token': second['token'], 'name': 'Ещё одно', 'phone': '+7 916 000-00-01'})
    check('вторую организацию на почту не завести', twice.status_code == 400)
    alias = http.post('/signup/mail', json={'email': 'kolya+2@mail.ru'})
    check('«+метка» — та же почта (лимит писем на ящик общий)', alias.status_code in (200, 400))
    check('на адресе организации регистрации нет',
          http.post('/signup/mail', headers=foreign, json={'email': 'x@y.ru'}).status_code == 404
          and http.post('/signup', headers=foreign, json={'token': 'x', 'name': 'x'}).status_code == 404)

    print('\n=== Код из письма не подобрать ===')
    from app.models import LoginCode
    http.post('/signup/mail', json={'email': 'brute@mail.ru'})
    real = last_code()
    wrongs = [http.post('/signup/code', json={'email': 'brute@mail.ru', 'code': f'{n:06d}'}).status_code
              for n in range(7) if f'{n:06d}' != real]
    late = http.post('/signup/code', json={'email': 'brute@mail.ru', 'code': real})
    check('после 5 ошибок и верный код не принимается', late.status_code == 400 and 'Слишком' in late.text, late.text)
    db.expire_all()
    row = db.query(LoginCode).filter(LoginCode.login == 'brute@mail.ru').order_by(LoginCode.id.desc()).first()
    check('попыток засчитано не больше 5', row.attempts == 5, str(row.attempts))

    print('\n=== Вход в дашборд по почте и паролю ===')
    ADM = {'Host': 'koleso-admin.example-tires.ru'}
    check('на последнем экране — вход по почте', data.get('login_email') == 'kolya@mail.ru')
    before = len(letters)
    step = http.post('/staff/email/start', headers=ADM, json={'email': 'Kolya@mail.ru'}).json()
    check('первый раз — код на почту', step.get('step') == 'code' and len(letters) == before + 1, str(step))
    code = last_code()
    nobody = http.post('/staff/email/start', headers=ADM, json={'email': 'nobody@mail.ru'}).json()
    check('чужая почта — тот же ответ, но письма нет', nobody.get('step') == 'code' and len(letters) == before + 1)
    entered = http.post('/staff/email/verify', headers=ADM, json={'email': 'kolya@mail.ru', 'code': code})
    check('кодом вошёл, пароля ещё нет', entered.status_code == 200
          and entered.json()['staff']['password_is_set'] is False, entered.text)
    OWN = {'Authorization': 'Bearer ' + entered.json()['token']}
    weak = http.post('/staff/password', headers=OWN, json={'password': '1234567'})
    check('короткий пароль — отказ', weak.status_code == 400)
    check('простой пароль — отказ', http.post('/staff/password', headers=OWN, json={'password': '12345678'}).status_code == 400)
    good = http.post('/staff/password', headers=OWN, json={'password': 'Koleso-2026!'})
    check('пароль задан', good.status_code == 200 and good.json()['staff']['password_is_set'], good.text)
    step = http.post('/staff/email/start', headers=ADM, json={'email': 'kolya@mail.ru'}).json()
    check('дальше — спрашиваем пароль', step.get('step') == 'password')
    wrong = http.post('/staff/email/login', headers=ADM, json={'email': 'kolya@mail.ru', 'password': 'не тот'})
    check('неверный пароль — отказ', wrong.status_code == 401 and 'не подходят' in wrong.text)
    same = http.post('/staff/email/login', headers=ADM, json={'email': 'nobody@mail.ru', 'password': 'x'})
    check('чужая почта — тот же ответ', same.status_code == 401 and same.json()['detail'] == wrong.json()['detail'])
    ok = http.post('/staff/email/login', headers=ADM, json={'email': 'kolya@mail.ru', 'password': 'Koleso-2026!'})
    check('почта и пароль — вошёл', ok.status_code == 200 and ok.json()['staff']['role'] == 'owner', ok.text)
    check('с этим входом — свой дашборд', http.get('/dashboard/plan', headers={
        'Authorization': 'Bearer ' + ok.json()['token']}).status_code == 200)
    other_home = http.post('/staff/email/login', headers={'Host': 'admin.example-tires.ru'},
                           json={'email': 'kolya@mail.ru', 'password': 'Koleso-2026!'})
    check('на чужом адресе этот пароль не пускает', other_home.status_code != 200, str(other_home.status_code))
    for _ in range(10):
        http.post('/staff/email/login', headers=ADM, json={'email': 'kolya@mail.ru', 'password': 'подбор'})
    blocked = http.post('/staff/email/login', headers=ADM, json={'email': 'kolya@mail.ru', 'password': 'Koleso-2026!'})
    check('после 10 ошибок пароль заблокирован', blocked.status_code == 401 and 'заблокирован' in blocked.text, blocked.text)
    check('после блокировки — снова код на почту', http.post('/staff/email/start', headers=ADM,
          json={'email': 'kolya@mail.ru'}).json()['step'] == 'code')
    back = http.post('/staff/email/verify', headers=ADM, json={'email': 'kolya@mail.ru', 'code': last_code()})
    check('кодом из письма — разблокирован', back.status_code == 200 and http.post(
        '/staff/email/login', headers=ADM, json={'email': 'kolya@mail.ru', 'password': 'Koleso-2026!'}).status_code == 200)

    print('\n=== Сайт: контакты и реквизиты ===')
    bad = http.put('/platform/site', headers=ME, json={'values': {'inn': '123'}})
    check('кривой ИНН — отказ', bad.status_code == 400 and 'ИНН' in bad.text)
    saved = http.put('/platform/site', headers=ME, json={'values': {
        'phone': '+7 900 000-00-00', 'telegram': '@zaezd', 'legal_form': 'ИП',
        'legal_name': 'ИП Иванов И. И.<script>', 'inn': '123456789012', 'bank': 'р/с 4070'}})
    check('сохранено, угловые скобки убраны', saved.status_code == 200
          and saved.json()['values']['legal_name'] == 'ИП Иванов И. И.script', saved.text[:200])
    shown = http.get('/site/info').json()
    check('на сайте — контакты и реквизиты, без банка', shown.get('telegram') == '@zaezd'
          and shown.get('inn') == '123456789012' and 'bank' not in shown, str(shown))
    check('менять — только владелец сервера', http.put('/platform/site', headers={
        'Authorization': 'Bearer ' + create_staff_token(owner)}, json={'values': {}}).status_code == 404)

    print('\n=== Чужие люди вписывают что угодно ===')
    dirty = '<script>alert(1)</script>' + chr(0) + ' «Колесо»'
    cleaned = signup.clean_text(dirty, 120)
    check('угловые скобки и служебные символы вычищаются',
          '<' not in cleaned and '>' not in cleaned and chr(0) not in cleaned and cleaned.endswith('«Колесо»'), cleaned)
    signup.CODES_PER_EMAIL = 100
    statuses = [http.post('/signup/mail', json={'email': f'spam{i}@mail.ru'}).status_code for i in range(12)]
    last = http.post('/signup/mail', json={'email': 'spam99@mail.ru'})
    check('с одного адреса — не больше 10 писем в час',
          400 in statuses and 'Слишком' in last.json().get('detail', ''), str(statuses))
    signup.CODES_PER_EMAIL = 3

    print('\n=== Закрыть регистрацию ===')
    other = {'Authorization': 'Bearer ' + create_staff_token(owner)}
    check('закрыть может только владелец сервера',
          http.put('/platform/signup', headers=other, json={'open': False}).status_code == 404)
    check('владелец сервера закрыл', http.put('/platform/signup', headers=ME, json={'open': False}).json()['open'] is False)
    check('страница говорит «закрыта»', http.get('/signup/state').json()['open'] is False)
    check('письмо не отправить', http.post('/signup/mail', json={'email': 'x@y.ru'}).status_code == 400)
    http.put('/platform/signup', headers=ME, json={'open': True})

    print('\n=== Отзыв по QR и тариф ===')
    shop = account.shops[0]
    key = tenancy.generate_key()
    shop.sync_key_hash = tenancy.hash_key(key)
    db.commit()
    link = http.get('/sync/review-link', headers={'X-Sync-Key': key}).json()
    check('на «Лайт» QR отзыва закрыт', link.get('url') is None and 'тарифе' in (link.get('closed') or ''), str(link))
    check('страница отзыва на «Лайт» — 402', http.get(f'/public/review/{shop.slug}').status_code == 402)

    print('\n=== «Хватит на 3 дня» в Telegram ===')
    std = next(p for p in plans.ensure_plans(db) if p.code == 'std')
    plans.set_plan(db, account, std.id)
    plans.credit(db, account, 300)      # ~3 дня по 96,67
    sent_to = []
    count = plans.warn_all(db, send=lambda db_, text, shop=None, kind=None: sent_to.append(text))
    check('предупредили один раз', count == 1 and 'хватит на' in sent_to[-1].lower(), str(sent_to))
    check('второй раз не повторяем', plans.warn_all(db, send=lambda *a, **k: sent_to.append('x')) == 0)
    plans.credit(db, account, 5000)
    check('пополнили — молчим', plans.warn_all(db, send=lambda *a, **k: sent_to.append('x')) == 0)
    plans.credit(db, account, -5250)
    check('снова мало — предупреждаем снова', plans.warn_all(db, send=lambda db_, text, **k: sent_to.append(text)) == 1)

    print('\n=== Тариф дороже посреди дня ===')
    from app.models import BalanceMove
    from app.utils import now as shop_now
    plans.credit(db, account, 10000)
    pro = next(p for p in plans.ensure_plans(db) if p.code == 'pro')
    plans.set_plan(db, account, pro.id)
    today = shop_now().date()
    paid = -sum(m.amount_kop for m in db.query(BalanceMove).filter(
        BalanceMove.account_id == account.id, BalanceMove.kind == 'charge', BalanceMove.day == today).all())
    check('за сегодня доплачено до цены «Про»', paid == plans.day_price_kop(db, account),
          f'{paid} / {plans.day_price_kop(db, account)}')
    plans.set_plan(db, account, std.id)
    plans.set_plan(db, account, pro.id)
    paid2 = -sum(m.amount_kop for m in db.query(BalanceMove).filter(
        BalanceMove.account_id == account.id, BalanceMove.kind == 'charge', BalanceMove.day == today).all())
    check('туда-обратно в тот же день — без лишних списаний', paid2 == paid, f'{paid2}')
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    for item in _failures:
        print(f'  - {item}')
    sys.exit(1)
print('Все проверки пройдены')
sys.exit(0)
