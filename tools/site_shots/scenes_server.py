"""
Сервер: дашборд, регистрация, кабинет мастера и клиента, страницы записи,
очереди, отзыва — и картинки сообщений Telegram.

Настоящий сервер (server/app) на временной базе и свободном порту,
организация «Заезд» с точкой наполнена так, как её наполняет программа
цеха (обмен /sync/push). Вход — токены, выданные прямо в процессе:
звонков, кодов и паролей нет. Наружу ничего не уходит: Telegram подменён.
"""
import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from datetime import timedelta

import cdp

# На снимках адреса — как на боевом сервере (zaezd.app), а не пробные
POLISH = r'''(() => {
  const fix = (t) => t.replace(/zaezd\.localhost(:\d+)?/g, 'zaezd.app').replace(/http:\/\/([a-z0-9.-]*zaezd\.app)/g, 'https://$1')
                      .replace(/(moy-servis\.ru):\d+/g, '$1');
  const w = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let n; while ((n = w.nextNode())) { if (/zaezd\.localhost|moy-servis\.ru:\d/.test(n.nodeValue)) n.nodeValue = fix(n.nodeValue); }
  document.querySelectorAll('input, textarea').forEach((i) => { if (/zaezd\.localhost/.test(i.value)) i.value = fix(i.value); });
})()'''
_image = cdp.Browser.image


def _polished(self, clip=None):
    try:
        self.js(POLISH)
    except Exception:
        pass
    return _image(self, clip)


cdp.Browser.image = _polished

KIND = 'server'
WINDOW = (1440, 900)
RESOLVE = 'MAP *.zaezd.localhost 127.0.0.1, MAP zaezd.localhost 127.0.0.1, MAP *.moy-servis.ru 127.0.0.1'
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SERVER = os.path.join(ROOT, 'server')
SYNC = 'zaezd-demo-sync-key-0123456789'
_tmp = tempfile.mkdtemp(prefix='zaezd_server_shots_')
_srv = None
CTX = {}


def _port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


def pin_hash(pin):
    return hashlib.sha256(f'tire-master-pin:{pin}'.encode('utf-8')).hexdigest()


def _env():
    db = os.path.join(_tmp, 'server.db')
    os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + db.replace(os.sep, '/')
    os.environ['SERVER_SECRET_KEY'] = 'site-shots-only-0123456789abcdef0123'
    os.environ['SERVER_SYNC_KEY'] = SYNC
    os.environ['SERVER_SHOP_NAME'] = 'Платформа'
    os.environ['SERVER_MAIL_PROVIDER'] = 'log'
    os.environ['SERVER_PHOTO_DIR'] = os.path.join(_tmp, 'photos')
    os.environ['SERVER_PLATFORM_DOMAIN'] = 'zaezd.localhost'
    os.environ['SERVER_PLATFORM_SITE'] = '1'
    os.environ.pop('SERVER_HOME_HOSTS', None)
    os.environ['SERVER_PUSH_PUBLIC_KEY'] = 'BDemoPublicKeyForScreenshotsOnly0000000000000000000000000000000000000000000000000000000'
    os.environ['SERVER_PUSH_PRIVATE_KEY'] = 'demo-private-key-screenshots-only'
    os.environ.pop('SERVER_OWNER_PHONE', None)
    sys.path.insert(0, SERVER)
    os.chdir(SERVER)


def start():
    global _srv
    _env()
    import uvicorn
    from datetime import datetime, time as clock
    import app.utils as utils
    began, base = time.monotonic(), datetime.combine(datetime.now().date(), clock(12, 40))
    utils.now = lambda: base + timedelta(seconds=time.monotonic() - began)
    from app.services import telegram
    sent = CTX.setdefault('sent', [])
    telegram.send_message = lambda account, chat_id, text, buttons=None, **k: sent.append(('message', chat_id, text, buttons))
    telegram.send_photo = lambda account, chat_id, data, caption=None, **k: sent.append(('photo', chat_id, caption))
    telegram.send_video = lambda account, chat_id, data, caption=None, **k: sent.append(('video', chat_id, caption))
    # Как на боевом сервере: номер читается (там стоит onnxruntime), звонок
    # для входа «выдаётся» без настоящего сервиса звонков
    from app.services import plates, callcheck
    plates.recognize = lambda data: ('А123ВС77', 0.97)
    callcheck.available = lambda db=None, shop=None: True
    callcheck.start = lambda phone, db=None, shop=None: ('demo-call', '+7 900 000-00-99', 120)
    callcheck.status = lambda check_id, db=None, shop=None: callcheck.PENDING
    from app.main import app
    port = _port()
    _srv = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    threading.Thread(target=_srv.run, daemon=True).start()
    import httpx
    for _ in range(100):
        try:
            httpx.get(f'http://127.0.0.1:{port}/health', timeout=1)
            break
        except Exception:
            time.sleep(0.2)
    CTX['port'] = port
    import server_pics
    CTX['pics'] = server_pics.make_all(os.path.join(_tmp, 'pics'))
    seed(port)
    return f'http://zaezd.localhost:{port}', '', CTX


def stop():
    if _srv is not None:
        _srv.should_exit = True
    time.sleep(0.5)
    shutil.rmtree(_tmp, ignore_errors=True)


# ----------------------------------------------------------------------
# Наполнение
# ----------------------------------------------------------------------

SETTINGS = {
    'shop_name': 'Заезд', 'shop_phone': '+7 900 000-00-00', 'shop_address': 'Москва, ул. Примерная, 1',
    'direction_wash': '1', 'direction_tire': '1', 'arrival_photo_tire': '1',
    'storage_photo_enabled': '1', 'storage_photo_client': '1', 'wash_booking_enabled': '1',
    'booking_enabled': '1', 'live_queue_enabled': '1', 'booking_posts': '2', 'arrival_photo_wash': '1',
}


def NOW():
    from app.utils import now
    return now().replace(second=0, microsecond=0)


QUEUE = None


def seed(port):
    global QUEUE
    QUEUE = {'cars_in_work': 2, 'cars_waiting': 1, 'open_posts': 2, 'shift_is_open': True, 'cars': [
            {'local_id': 501, 'license_plate': 'А123ВС77', 'state': 'work', 'masters': '1', 'car': 'Kia Rio',
             'client_name': 'Сергей Петров', 'wheel_diameter': 'R16', 'post': 1,
             'services': 'Съем+Установка\nБалансировка', 'started_at': (NOW() - timedelta(minutes=15)).isoformat(),
             'planned_minutes': 40},
            {'local_id': 502, 'license_plate': 'Х500ХХ77', 'state': 'work', 'masters': '2', 'car': 'Hyundai Creta',
             'client_name': 'Ольга Смирнова', 'wheel_diameter': 'R17', 'post': 2,
             'services': 'Съем+Установка', 'started_at': (NOW() - timedelta(minutes=25)).isoformat(),
             'planned_minutes': 30},
            {'local_id': 503, 'license_plate': 'В200ВВ77', 'state': 'waiting', 'masters': '1',
             'car': 'Skoda Octavia', 'client_name': 'Алексей Иванов', 'wheel_diameter': 'R16',
             'services': 'Ремонт прокола'},
        ]}

    import httpx
    from app.database import SessionLocal
    from app.models import Account, Shop, StaffUser, Client
    from app.security import create_staff_token, create_token
    from app.utils import now as shop_now

    now = shop_now().replace(second=0, microsecond=0)
    CTX['now'] = now

    # Первая организация — хозяин сервера (сайт, регистрация); «Заезд» —
    # обычный заказчик на «Про» с деньгами на балансе: так в дашборде
    # есть «Запуск» и «Тариф», и нет разделов хозяина сервера
    from app.services import tenancy, plans
    db = SessionLocal()
    account, shop, sync = tenancy.create_account(db, 'Заезд', 'Заезд', slug='moy-servis', own=False)
    shop.last_sync_at = now
    pro = max(plans.ensure_plans(db), key=lambda p: p.price_month or 0)
    plans.set_plan(db, account, pro.id)
    plans.credit(db, account, 20000, note='пробная точка')
    owner = StaffUser(account_id=account.id, phone='79000000001', name='Андрей', role='owner',
                      phone_verified_at=now)
    db.add(owner)
    db.commit()
    CTX.update(account_id=account.id, shop_id=shop.id, slug=account.slug, shop_slug=shop.slug,
               staff_token=create_staff_token(owner), sync=sync, owner_id=owner.id)
    db.close()
    key = {'X-Sync-Key': sync}
    http = httpx.Client(base_url=f'http://127.0.0.1:{port}', headers=key, timeout=30)

    names = [(1, 'Иван'), (2, 'Пётр'), (3, 'Анна'), (4, 'Мария')]
    clients = [(1, '79161234567', 'Сергей Петров', 'А123ВС77', 'R16'),
               (2, '79035554567', 'Ольга Смирнова', 'Х500ХХ77', 'R17'),
               (3, '79267778899', 'Алексей Иванов', 'В200ВВ77', 'R16'),
               (4, '79851112233', 'Наталья Орлова', 'К555КК77', 'R18'),
               (5, '79094445566', 'Дмитрий Козлов', 'М777ММ77', 'R17')]
    visits = []
    vid = 100
    for day in range(0, 28):
        for k in range(3 + day % 3):
            vid += 1
            c = clients[(day + k) % len(clients)]
            when = (now - timedelta(days=day)).replace(hour=10 + k * 2, minute=15)
            if when > now:
                when = now - timedelta(minutes=30 + k * 20)
            wash = (k % 3 == 2)
            total = 1700 + 300 * ((day + k) % 4) if not wash else 2100
            method = 'cash' if k % 2 else 'card'
            items = ([{'service_name': 'Комплексная мойка', 'unit_price': 2100, 'total': 2100, 'direction': 'wash'}]
                     if wash else
                     [{'service_name': 'Съем+Установка', 'unit_price': 1200, 'total': 1200},
                      {'service_name': 'Балансировка', 'unit_price': total - 1200, 'total': total - 1200}])
            visits.append({
                'local_id': vid, 'client_local_id': c[0], 'license_plate': c[3], 'visited_at': when.isoformat(),
                'opened_at': (when - timedelta(minutes=45)).isoformat(), 'total_amount': total,
                'services': '\n'.join(i['service_name'] for i in items),
                'recommendations': 'Через сезон поменять задние шины' if vid % 7 == 0 else None,
                'payment_method': method, 'cash_amount': total if method == 'cash' else 0,
                'consumables_amount': 120, 'salary_base': total, 'wheel_diameter': c[4],
                'directions': 'wash' if wash else 'tire', 'wash_class': 'sedan' if wash else None,
                'started_at': (when - timedelta(minutes=40)).isoformat(), 'finished_at': when.isoformat(),
                'planned_minutes': 40, 'items': items,
                'accruals': [{'employee_local_id': (3 if wash else 1 + k % 2), 'amount': round(total * 0.4),
                              'accrued_at': when.isoformat(), 'direction': 'wash' if wash else 'tire'}],
            })
    payload = {
        'settings': SETTINGS,
        'employees': [{'local_id': n, 'name': name, 'pin_hash': pin_hash('2580')} for n, name in names],
        'clients': [{'local_id': c[0], 'phone': c[1], 'name': c[2]} for c in clients],
        'cars': [{'local_id': c[0], 'license_plate': c[3], 'client_local_id': c[0], 'vehicle_type': 'car',
                  'wheel_diameter': c[4]} for c in clients],
        'visits': visits,
        'services': [
            {'local_id': 11, 'name': 'Съем+Установка', 'prices': {'R16': 1200, 'R17': 1400, 'R18': 1600}},
            {'local_id': 12, 'name': 'Балансировка', 'prices': {'R16': 800, 'R17': 900, 'R18': 1000}},
            {'local_id': 13, 'name': 'Ремонт прокола', 'prices': {'R16': 600, 'R17': 700, 'R18': 800}},
            {'local_id': 14, 'name': 'Замена вентиля', 'prices': {'R16': 200, 'R17': 200, 'R18': 250}},
            {'local_id': 16, 'name': 'Замена шины', 'prices': {'R16': 650, 'R17': 700, 'R18': 800}},
            {'local_id': 15, 'name': 'Правка диска', 'prices': {'R16': 1500, 'R17': 1800, 'R18': 2200}},
            {'local_id': 21, 'name': 'Комплексная мойка', 'direction': 'wash', 'prices': {'sedan': 2100}},
        ],
        'shifts': [{'local_id': 1, 'started_at': now.replace(hour=9, minute=0).isoformat(), 'status': 'open',
                    'open_posts': 2, 'cash_start': 5000}],
        'queue': QUEUE,
    }
    r = http.post('/sync/push', json=payload)
    assert r.status_code == 200, r.text[:500]
    CTX['http'] = http
    seed_more(http, now)
    db = SessionLocal()
    me = db.query(Client).filter(Client.phone == '79161234567').first()
    me.telegram_chat_id = '2001'
    db.commit()
    CTX['client_id'] = me.id
    CTX['client_token'] = create_token(CTX['client_id'])
    db.close()


def seed_more(http, now):
    from app.database import SessionLocal
    from app.models import Account, StaffUser, TelegramChat
    from app.services import reviews

    # Касса: ордера и закрытые смены с пересчётом
    shifts, orders = [], []
    for back in range(1, 6):
        day = now - timedelta(days=back)
        expected = 14200 + back * 700
        counted = expected - (300 if back == 2 else 0) + (100 if back == 4 else 0)
        shifts.append({'local_id': 10 + back, 'started_at': day.replace(hour=9, minute=0).isoformat(),
                       'ended_at': day.replace(hour=21, minute=5).isoformat(), 'status': 'closed', 'open_posts': 2,
                       'cash_start': 5000, 'cash_expected': expected, 'cash_counted': counted,
                       'cash_diff': counted - expected,
                       'cash_diff_reason': 'сдача клиенту, не пробили' if back == 2 else None})
    shifts.append({'local_id': 1, 'started_at': now.replace(hour=9, minute=0).isoformat(), 'status': 'open',
                   'open_posts': 2, 'cash_start': 5000, 'cash_expected': 12400})
    n = 0
    for back, kind, cat, amount, note, who in (
            (0, 'out', 'Вода', 1000, 'Кулер, 2 бутыли', 2), (0, 'out', 'Хозтовары', 650, 'Перчатки, ветошь', 1),
            (1, 'out', 'Расходники', 3200, 'Грузики, жгуты', 1), (1, 'in', 'Размен', 5000, 'Из сейфа', None),
            (2, 'out', 'Аванс', 3000, 'Аванс Петру', 2), (3, 'out', 'Вода', 1000, '', 3),
            (4, 'out', 'Инкассация', 20000, 'Сдал владельцу', None), (6, 'out', 'Расходники', 2450, 'Герметик', 1)):
        n += 1
        at = (now - timedelta(days=back)).replace(hour=11 + n % 6, minute=10)
        orders.append({'uid': f'demo-cash-{n}', 'kind': kind, 'number': n, 'category': cat, 'amount': amount,
                       'method': 'cash', 'note': note, 'employee_local_id': who,
                       'shift_local_id': 1 if back == 0 else 10 + back, 'created_at': at.isoformat(),
                       'changed_at': at.isoformat()})
    # Контроль: большая скидка, возврат, удалённый наряд — сегодня
    today = now.replace(minute=0)
    control = [
        {'local_id': 901, 'client_local_id': 4, 'license_plate': 'К555КК77',
         'visited_at': (today - timedelta(hours=2)).isoformat(),
         'total_amount': 2080, 'general_discount': 20, 'services': 'Съем+Установка\nБалансировка',
         'payment_method': 'card', 'cash_amount': 0, 'salary_base': 2080, 'directions': 'tire',
         'items': [{'service_name': 'Съем+Установка', 'unit_price': 1600, 'discount_percent': 20, 'total': 1280},
                   {'service_name': 'Балансировка', 'unit_price': 1000, 'discount_percent': 20, 'total': 800}]},
        {'local_id': 902, 'client_local_id': 5, 'license_plate': 'М777ММ77',
         'visited_at': (today - timedelta(hours=3)).isoformat(),
         'total_amount': 1400, 'services': 'Съем+Установка', 'payment_method': 'cash', 'cash_amount': 1400,
         'refunded_amount': 1400, 'refunded_at': (today - timedelta(hours=1)).isoformat(), 'refund_type': 'refund',
         'refund_reason': 'Клиент передумал, колёса не меняли', 'directions': 'tire',
         'items': [{'service_name': 'Съем+Установка', 'unit_price': 1400, 'total': 1400}]},
        {'local_id': 903, 'license_plate': 'Т404ТТ77', 'visited_at': (today - timedelta(hours=4)).isoformat(),
         'total_amount': 800, 'services': 'Балансировка', 'is_deleted': True, 'directions': 'tire',
         'items': [{'service_name': 'Балансировка', 'unit_price': 800, 'total': 800}]},
    ]
    storage = [
        {'local_id': 41, 'client_local_id': 1, 'license_plate': 'А123ВС77', 'storage_type': 'Шины с дисками',
         'wheel_type': 'Литые', 'diameter': 'R16', 'brand': 'Michelin X-Ice', 'status': 'stored',
         'accepted_at': (now - timedelta(days=40)).isoformat(), 'expires_at': (now + timedelta(days=140)).isoformat()},
        {'local_id': 42, 'client_local_id': 2, 'license_plate': 'Х500ХХ77', 'storage_type': 'Шины',
         'diameter': 'R17', 'brand': 'Nokian Hakkapeliitta', 'status': 'stored',
         'accepted_at': (now - timedelta(days=12)).isoformat(), 'expires_at': (now + timedelta(days=170)).isoformat()},
        {'local_id': 43, 'client_local_id': 4, 'license_plate': 'К555КК77', 'storage_type': 'Шины с дисками',
         'wheel_type': 'Литые', 'diameter': 'R18', 'brand': 'Pirelli Ice Zero', 'status': 'stored',
         'accepted_at': (now - timedelta(days=2)).isoformat(), 'expires_at': (now + timedelta(days=180)).isoformat()},
    ]
    r = http.post('/sync/push', json={'shifts': shifts, 'cash_orders': orders, 'visits': control,
                                      'storage': storage, 'settings': SETTINGS})
    assert r.status_code == 200 and not r.json().get('cash_rejected'), r.text[:400]

    # Записи на сегодня и завтра — лента записи, кабинет клиента
    for hh, plate, name, phone in ((11, 'Е001КХ77', 'Олег Новиков', '79990001122'),
                                   (16, 'Н222НН77', 'Ирина Белова', '79990003344')):
        r = http.post('/sync/appointments', json={'scheduled_at': now.replace(hour=hh, minute=0).isoformat(),
                                                  'duration_minutes': 60, 'license_plate': plate,
                                                  'client_name': name, 'client_phone': phone, 'direction': 'tire'})
        assert r.status_code == 200, r.text[:200]
    tomorrow = now.replace(hour=14, minute=30)
    r = http.post('/sync/appointments', json={'scheduled_at': tomorrow.isoformat(), 'duration_minutes': 60,
                                              'license_plate': 'А123ВС77', 'client_name': 'Сергей Петров',
                                              'client_phone': '79161234567', 'wheels_assembled': True,
                                              'direction': 'tire'})
    assert r.status_code == 200, r.text[:200]

    db = SessionLocal()
    account = db.get(Account, CTX['account_id'])
    reviews.set_links(db, account, [{'title': 'Яндекс Карты', 'url': 'yandex.ru/maps/org/zaezd'},
                                    {'title': '2ГИС', 'url': '2gis.ru/moscow/firm/zaezd'},
                                    {'title': 'Отзыв на сайте', 'url': 'zaezd-demo.ru/otzyvy'}])
    account.telegram_bot_token = '000000:demo-token-not-real'
    account.telegram_bot_username = 'zaezd_servis_bot'
    account.brand_color = '#2563eb'
    account.logo = open(CTX['pics']['logo'], 'rb').read()
    account.logo_type = 'image/png'
    account.logo_at = now
    for chat, uname, name in (('1001', 'andrey_zaezd', 'Андрей'), ('1002', 'irina_admin', 'Ирина'),
                              ('1003', 'pavel_svarka', 'Павел · сварка')):
        db.add(TelegramChat(account_id=account.id, chat_id=chat, username=uname, name=name))
    db.add(StaffUser(account_id=account.id, phone='79000000002', name='Ирина Соколова', role='admin',
                     phone_verified_at=now - timedelta(days=3)))
    db.commit()

    # Обложки нарядов — снимок машины с телефона
    from app.models import Shop, AccountDomain
    from app.services import photos, tenancy
    shop = db.get(Shop, CTX['shop_id'])
    car = open(CTX['pics']['car'], 'rb').read()
    for local in (101, 102):
        photos.save(db, shop, car, 'image/jpeg', order_local_id=local, plate='А123ВС77',
                    author='Иван', kind='cover', employee_local_id=1)
    # Адреса: наши — работают, плюс свой домен дашборда
    tenancy.add_domain(db, account, 'admin.moy-servis.ru', role='admin')
    for row in db.query(AccountDomain).filter(AccountDomain.account_id == account.id).all():
        row.status, row.note = 'active', None
    db.commit()
    tenancy.forget_hosts()
    db.close()

    # Вчерашний наряд с «Предложить оставить отзыв» и советом мастера
    visit = {'local_id': 950, 'client_local_id': 1, 'license_plate': 'А123ВС77',
             'visited_at': (now - timedelta(hours=3)).isoformat(), 'total_amount': 2000,
             'services': 'Съем+Установка\nБалансировка', 'ask_review': True,
             'recommendations': 'Задние шины — остаток 3 мм, к следующему сезону заменить',
             'payment_method': 'card', 'cash_amount': 0, 'salary_base': 2000, 'directions': 'tire',
             'items': [{'service_name': 'Съем+Установка', 'unit_price': 1200, 'total': 1200},
                       {'service_name': 'Балансировка', 'unit_price': 800, 'total': 800}]}
    r = http.post('/sync/push', json={'visits': [visit]})
    assert r.status_code == 200, r.text[:300]
    from app.models import Visit, Appointment, Client
    from app.services import signup
    db = SessionLocal()
    signup.set_open(db, True)
    me = db.query(Client).filter(Client.phone == '79161234567').first()
    row = db.query(Visit).filter(Visit.local_id == 950).first()
    row.review_planned_at = now - timedelta(hours=2)
    for a in db.query(Appointment).filter(Appointment.license_plate == 'А123ВС77').all():
        a.client_id = me.id
    db.commit()
    db.close()



# ----------------------------------------------------------------------
# Помощники для сцен
# ----------------------------------------------------------------------

def host(kind):
    """Адреса пробной организации: lk — запись и кабинет, admin — дашборд."""
    port = CTX['port']
    return {'lk': f'http://{CTX["slug"]}.zaezd.localhost:{port}',
            'admin': f'http://{CTX["slug"]}-admin.zaezd.localhost:{port}',
            'site': f'http://zaezd.localhost:{port}',
            'setup': f'http://setup.zaezd.localhost:{port}',
            'own': f'http://admin.moy-servis.ru:{port}'}[kind]


def desk(s, w=1440, h=900):
    s.b.size(w, h, 1.5)


def phone(s, h=844):
    s.b.size(390, h, 3, mobile=True)


def fresh(s, url):
    """Чистая вкладка: без токенов и кук прошлых сцен."""
    s.b.send('Network.enable')
    s.b.send('Network.clearBrowserCookies')
    s.b.go(url, 0.4)
    s.b.js('try { localStorage.clear(); sessionStorage.clear(); } catch (e) {}')


def admin(s, section=None, wait=2.0, base='admin'):
    url = host(base) + '/d'
    fresh(s, url)
    s.b.js(f'localStorage.setItem("staffToken", {json.dumps(CTX["staff_token"])})')
    s.b.go(url, wait)
    if section:
        tab(s, section)
    return s


def tab(s, key, wait=1.6):
    s.b.until(f'document.querySelector(\'#tabs button[data-key="{key}"]\')', 8)
    s.b.js(f'document.querySelector(\'#tabs button[data-key="{key}"]\').click()', wait)
    s.b.js('window.scrollTo(0, 0)', 0.2)


def visible(s, sel):
    return s.b.js(f'(() => {{ const e = document.querySelector({json.dumps(sel)}); '
                  f'return !!e && !e.hidden && e.offsetParent !== null; }})()')


def upload(s, selector, path):
    """Положить файл в <input type=file> — как будто выбрали на телефоне."""
    root = s.b.send('DOM.getDocument', {'depth': 0})['root']['nodeId']
    node = s.b.send('DOM.querySelector', {'nodeId': root, 'selector': selector})['nodeId']
    if not node:
        raise RuntimeError(f'нет поля файла {selector}')
    s.b.send('DOM.setFileInputFiles', {'nodeId': node, 'files': [os.path.abspath(path)]})


def box(s, *selectors, pad=16):
    """Общий прямоугольник нескольких элементов (CSS-пиксели окна)."""
    rs = [s.b.rect(x) for x in selectors]
    rs = [r for r in rs if r]
    if not rs:
        raise RuntimeError(f'нет на экране: {selectors}')
    x0 = max(0, min(r['x'] for r in rs) - pad)
    y0 = max(0, min(r['y'] for r in rs) - pad)
    x1 = min(s.b.width, max(r['x'] + r['w'] for r in rs) + pad)
    y1 = min(s.b.height, max(r['y'] + r['h'] for r in rs) + pad)
    return (x0, y0, x1 - x0, y1 - y0)


def top(s, sel, margin=12):
    """Прокрутить так, чтобы элемент был у верхнего края."""
    # Плавная прокрутка сдвигала экран между снимком и замером кружков
    s.b.js(f'(() => {{ document.documentElement.style.scrollBehavior = "auto"; '
           f'document.body.style.scrollBehavior = "auto"; '
           f'const e = document.querySelector({json.dumps(sel)}); '
           f'window.scrollTo({{top: e.getBoundingClientRect().top + window.scrollY - {margin}, behavior: "instant"}}); }})()', 0.5)


def phones(s, frames):
    """
    Несколько экранов телефона в одной картинке. frames — список функций,
    каждая готовит экран и возвращает селекторы для кружков (или []).
    Возвращает (картинка, кружки в процентах от неё).
    """
    shots, spots = [], []
    for prepare in frames:
        sels = prepare() or []
        # Страница сама обновляется и двигает блоки: снимок годен, только
        # если места кружков до и после него совпали
        for _ in range(8):
            rects = [s.b.rect(x) if x else None for x in sels]
            shot = s.b.image()
            after = [s.b.rect(x) if x else None for x in sels]
            if all((a or {}).get('y') == (b or {}).get('y') for a, b in zip(rects, after)):
                break
            s.b.js('0', 0.7)
        shots.append(shot)
        spots.append(after)
    canvas = cdp.phone_frame(shots)
    # Та же раскладка, что в cdp.phone_frame: рамка 22, промежуток 60
    pad, gap = 22, 60
    fw = [im.width + pad * 2 for im in shots]
    fh = max(im.height for im in shots) + pad * 2
    x = (canvas.width - (sum(fw) + gap * (len(fw) - 1))) // 2
    dots = []
    for im, w, rects in zip(shots, fw, spots):
        y = (canvas.height - (im.height + pad * 2)) // 2
        for r in rects:
            if not r:
                dots.append(None)
                continue
            # Слева от надписи, у края экрана телефона — текст не закрываем
            cx = max(r['x'] - 12, 8)
            cy = r['y'] + min(r['h'], 36) / 2
            px, py = x + pad + cx * s.b.scale, y + pad + cy * s.b.scale
            dots.append([round(px / canvas.width * 100, 1), round(py / canvas.height * 100, 1)])
        x += w + gap
    return canvas, dots


def bar(img, url):
    """Строка адреса браузера над снимком — чтобы был виден свой домен."""
    from PIL import Image, ImageDraw, ImageFont
    h = round(img.width * 0.045)
    out = Image.new('RGB', (img.width, img.height + h), (236, 238, 242))
    out.paste(img, (0, h))
    d = ImageDraw.Draw(out)
    r = h * 0.22
    for i, c in enumerate(((237, 106, 94), (245, 191, 79), (98, 197, 84))):
        cx = h * 0.6 + i * h * 0.55
        d.ellipse((cx - r, h / 2 - r, cx + r, h / 2 + r), fill=c)
    x0 = h * 2.6
    d.rounded_rectangle((x0, h * 0.2, img.width * 0.7, h * 0.8), h * 0.3, fill=(255, 255, 255))
    f = ImageFont.truetype(r'C:\Windows\Fonts\segoeui.ttf', round(h * 0.38))
    d.text((x0 + h * 0.9, h / 2), url, font=f, fill=(40, 44, 52), anchor='lm')
    d.text((x0 + h * 0.35, h / 2), '🔒', font=ImageFont.truetype(r'C:\Windows\Fonts\seguiemj.ttf', round(h * 0.34)),
           fill=(60, 60, 60), anchor='lm', embedded_color=True)
    return out, h


# ----------------------------------------------------------------------
# Дашборд
# ----------------------------------------------------------------------

def dashboard_summary(s):
    phone(s)
    admin(s, 'summary')
    s.b.js('[...document.querySelectorAll("#period button")].find(b => b.textContent.trim() === "Сегодня")?.click()', 1.8)

    def first():
        s.b.js('window.scrollTo(0, 0)', 0.4)
        return ['#tabs button[data-key="summary"]', '#period', '#dirSwitch']

    def second():
        top(s, '#view .card:last-child', 90)
        return []

    def third():
        tab(s, 'orders')
        return ['.cover-sm']

    img, dots = phones(s, [first, second, third])
    desk(s)
    # Кружки: «Разделы», «Период», «Шиномонтаж | Мойка», «Наряд с фото»
    return img, dots


def dashboard_login(s):
    phone(s)
    fresh(s, host('admin') + '/d')
    s.b.go(host('admin') + '/d', 1.5)

    def first():
        s.b.js('(() => { const i = document.querySelector("#screenLogin input[type=tel], #screenLogin input");'
               ' i.focus(); i.value = "+7 900 000-00-01"; i.dispatchEvent(new Event("input", {bubbles: true})); })()', 0.5)
        return []

    def second():
        s.b.js('[...document.querySelectorAll("#screenLogin button")].find(b => b.offsetParent && /Продолжить/.test(b.textContent))?.click()', 2.0)
        return []

    img, _ = phones(s, [first, second])
    desk(s)
    return img


def dashboard_access(s):
    desk(s, 1440, 1300)
    admin(s, 'staff')
    s.b.js('[...document.querySelectorAll("#view .row, #view [data-staff], #view button")]'
           '.find(e => e.textContent.includes("Ирина"))?.click()', 1.5)
    s.b.until('document.getElementById("fPerms")', 6)
    s.b.js('document.getElementById("sheetBody").scrollTop = 0', 0.4)
    r = s.b.rect('#sheetBody')
    perms = s.b.rect('#fPerms')
    h = min(r['h'], (perms['y'] - r['y']) + 330)
    img = s.b.image((r['x'], r['y'], r['w'], h))
    desk(s)
    return img


def dashboard_cash(s):
    desk(s, 1440, 1100)
    admin(s, 'cash')
    img = s.b.image(box(s, '#view > .card:nth-child(1)', '#view > .card:nth-child(3)', pad=14))
    desk(s)
    return img


def dashboard_brand_reviews(s):
    desk(s, 1440, 1300)
    admin(s, 'brand')
    s.b.js('document.getElementById("botCard").style.display = "none"', 0.3)
    img = s.b.image(box(s, '#view > .card:nth-child(1)', '#reviewCard, #view > .card:nth-child(3)', pad=14))
    desk(s)
    return img


def dashboard_brand_bot(s):
    admin(s, 'brand')
    img = s.b.image(box(s, '#botCard', pad=40))
    return img


def dashboard_launch_widget(s):
    desk(s, 1440, 1200)
    admin(s, 'launch')
    s.b.js('(() => { const i = [...document.querySelectorAll("#view input")].find(x => x.placeholder === "koleso.ru");'
           ' if (i) { i.value = "moy-servis.ru"; } })()', 0.3)
    left = s.b.image(box(s, '#view > .card:nth-child(2)', pad=14))
    # Пример чужого сайта с настоящей кнопкой записи (widget.js с нашего адреса)
    desk(s, 1000, 620)
    page = ('<!doctype html><meta charset=utf-8><title>Шинный сервис</title><style>'
            'body{margin:0;font:16px/1.5 Segoe UI,Arial;color:#1d2430;background:#f6f4ef}'
            'header{display:flex;justify-content:space-between;padding:22px 36px;background:#fff;border-bottom:1px solid #e6e1d6}'
            'b{font-size:22px}nav a{margin-left:22px;color:#556}main{padding:60px 36px}h1{font-size:40px;margin:0 0 12px}'
            '.c{display:grid;grid-template-columns:1fr 1fr 1fr;gap:16px;margin-top:34px}.c div{background:#fff;border-radius:14px;padding:22px;height:90px}'
            '</style><header><b>moy-servis.ru</b><nav><a>Услуги</a><a>Цены</a><a>Контакты</a></nav></header>'
            '<main><h1>Шиномонтаж у дома</h1><p>Сезонная замена, хранение, ремонт дисков.</p>'
            '<div class=c><div>Шиномонтаж</div><div>Хранение</div><div>Правка дисков</div></div></main>'
            f'<script src="{host("lk")}/z/widget.js" data-shop="{CTX["shop_slug"]}" async></script>')
    path = os.path.join(_tmp, 'example.html')
    open(path, 'w', encoding='utf-8').write(page)
    s.b.go('file:///' + path.replace(os.sep, '/'), 2.5)
    right = s.b.image()
    desk(s)
    from PIL import Image
    left = left.resize((right.width, round(left.height * right.width / left.width)), Image.LANCZOS)
    out = Image.new('RGB', (right.width, right.height + left.height + 30), (240, 242, 246))
    out.paste(right, (0, 0))
    out.paste(left, (0, right.height + 30))
    return out


def server_own_dashboard(s):
    desk(s, 1440, 860)
    admin(s, 'points', base='own')
    v = s.b.rect('#view')
    img = s.b.image((0, 0, s.b.width, min(s.b.height, v['y'] + v['h'] + 70)))
    dots = []
    for sel in ('#view', '#tabs'):
        r = s.b.rect(sel)
        dots.append(r)
    out, h = bar(img, 'admin.moy-servis.ru/d')
    sx = img.width / s.b.width
    spots = [[round((out.width * 0.2) / out.width * 100, 1), round(h / 2 / out.height * 100, 1)]]
    for r in dots:
        if r:
            spots.append([round((r['x'] + 30) * sx / out.width * 100, 1),
                          round((h + (r['y'] + 20) * sx) / out.height * 100, 1)])
        else:
            spots.append(None)
    # «Ваш адрес», «Ваши данные» (точки), «Те же функции» (разделы)
    return out, spots


# ----------------------------------------------------------------------
# Сайт: регистрация и скачивание
# ----------------------------------------------------------------------

def site_start_register(s):
    from PIL import Image
    desk(s, 1100, 760)
    fresh(s, host('site') + '/start')
    s.b.go(host('site') + '/start', 1.5)
    a = s.b.image()
    s.b.js('(() => { const i = document.querySelector("input[type=email], input[name=email], #email");'
           ' i.value = "hello@moy-servis.ru"; i.dispatchEvent(new Event("input", {bubbles: true})); })()', 0.3)
    s.b.js('[...document.querySelectorAll("button")].find(b => /код|Дальше|Продолжить|Получить/i.test(b.textContent) && b.offsetParent)?.click()', 2.0)
    b = s.b.image()
    desk(s)
    out = Image.new('RGB', (a.width * 2 + 40, a.height), (240, 242, 246))
    out.paste(a, (0, 0))
    out.paste(b, (a.width + 40, 0))
    return out


def site_setup_download(s):
    desk(s, 1100, 760)
    fresh(s, host('setup') + '/setup')
    s.b.go(host('setup') + '/setup', 1.5)
    h = s.b.js('Math.max(...[...document.body.querySelectorAll("*")].map(e => e.getBoundingClientRect().bottom))')
    img = s.b.image((0, 0, s.b.width, min(s.b.height, h + 40)))
    desk(s)
    return img


# ----------------------------------------------------------------------
# Кабинет мастера
# ----------------------------------------------------------------------

def master_login(s):
    link = CTX['http'].post('/sync/master-link').json()['link']
    fresh(s, host('lk') + '/m')
    s.b.go(f'{host("lk")}/m/k/{link}', 2.0)
    if visible(s, '#doConnect'):
        s.b.click('#doConnect', 1.5)
    if visible(s, '#homeDone'):
        s.b.click('#homeDone', 1.0)
    if visible(s, '#people'):
        s.b.js('[...document.querySelectorAll("#people button, #people [data-id]")].find(b => b.textContent.includes("Иван"))?.click()', 0.6)
        s.b.fill('#pin', '2580')
        s.b.click('#doLogin', 1.5)
    s.b.until('!document.getElementById("screenCars").hidden', 8)
    time.sleep(0.8)


def master_cars(s):
    phone(s)
    master_login(s)
    img, _ = phones(s, [lambda: []])
    return img


def _open_car(s, plate='А123ВС77'):
    s.b.js(f'[...document.querySelectorAll("#cars [data-open]")]'
           f'.find(b => (b.closest(".car, .card, li, div") || b).textContent.includes({json.dumps(plate)}))?.click()', 1.5)
    s.b.until('!document.getElementById("screenOrder").hidden', 8)


def master_order_send(s):
    phone(s)
    master_login(s)
    _open_car(s)
    s.b.js('(() => { const t = document.getElementById("oText"); t.value = "Грыжа на боковине — ездить опасно";'
           ' t.dispatchEvent(new Event("input", {bubbles: true})); })()')
    s.b.js('(() => { const w = document.getElementById("oWheel"); const o = [...w.options].find(x => /задн.*лев/i.test(x.text));'
           ' if (o) { w.value = o.value; w.dispatchEvent(new Event("change", {bubbles: true})); } })()')
    upload(s, '#oPhoto', CTX['pics']['bulge'])
    s.b.until('!document.getElementById("oResult").hidden || document.querySelector("#oSent img, #oSent .item")', 12)
    time.sleep(1.2)
    # «Фото и Видео», «Подпись одним касанием», «Что уже ушло клиенту», «Предложить работу»
    return phones(s, [lambda: s.b.js('window.scrollTo(0, 0)', 0.3) or
                      ['label:has(#oPhoto)', '#oChips', '#oSent', '#oOffer']])


def master_offer(s):
    phone(s)
    master_login(s)
    _open_car(s)
    s.b.click('#oOffer', 1.2)
    s.b.until('!document.getElementById("screenOffer").hidden', 6)
    s.b.fill('#fSearch', 'шин')
    time.sleep(0.6)
    s.b.js('[...document.querySelectorAll("#fServices button, #fServices label, #fServices .item")]'
           '.find(b => b.textContent.includes("Замена шины"))?.click()', 0.6)
    s.b.fill('#fComment', 'Грыжа на боковине — ездить опасно, шину лучше заменить')
    img, _ = phones(s, [lambda: []])
    s.b.click('#fSend', 2.0)
    return img


def client_offer(s):
    from app.database import SessionLocal
    from app.models import WorkOffer
    db = SessionLocal()
    offer = db.query(WorkOffer).order_by(WorkOffer.id.desc()).first()
    token = offer.token if offer is not None else None
    db.close()
    if not token:
        raise RuntimeError('предложения нет — сначала master-offer')
    phone(s)
    fresh(s, host('lk') + '/o/' + token)
    s.b.go(host('lk') + '/o/' + token, 2.0)
    img, _ = phones(s, [lambda: []])
    return img


def phone_master_arrival(s):
    phone(s)
    master_login(s)
    upload(s, 'input[data-arrival]', CTX['pics']['car'])
    s.b.until('!document.getElementById("screenArrival").hidden', 8)
    s.b.until('!document.getElementById("arrKnown").hidden || !document.getElementById("arrBooked").hidden', 10)
    time.sleep(1.0)
    img, dots = phones(s, [lambda: ['#arrPhoto', '#arrBox', '#arrKnown', '#arrCreate']])
    return img, dots


def phone_master_storage(s):
    phone(s)
    master_login(s)
    s.b.js('[...document.querySelectorAll("#tabs button")].find(b => b.textContent.includes("Хранение"))?.click()', 1.5)
    s.b.until('document.querySelector("#stList [data-set]")', 8)
    s.b.js('[...document.querySelectorAll("#stList [data-set]")].find(b => b.textContent.includes("А123ВС77"))?.click()', 1.5)
    s.b.until('!document.getElementById("screenStoreSet").hidden', 8)

    def shoot(wheel_index, pic, mark):
        upload(s, f'#ssWheels input[data-wheel]', pic)
        s.b.until('!document.getElementById("screenStorePhoto").hidden', 10)
        time.sleep(0.6)
        s.b.js(f'[...document.querySelectorAll("#spMarks button")].find(b => b.textContent.includes({json.dumps(mark)}))?.click()', 0.4)

    shoot(0, CTX['pics']['wheel1'], 'Без повреждений')
    s.b.click('#spSave', 1.5)
    s.b.until('!document.getElementById("screenStoreSet").hidden', 8)
    shoot(1, CTX['pics']['wheel2'], 'Царапин')
    s.b.click('#spSave', 1.5)
    s.b.until('!document.getElementById("screenStoreSet").hidden', 8)
    time.sleep(1.0)

    def sheet():
        return ['#ssInfo', '#ssWheels', None]

    def marks():
        s.b.js('document.querySelectorAll("#ssWheels [data-photo]")[1].click()', 1.2)
        return [None, None, '#spMarks']

    img, dots = phones(s, [sheet, marks])
    # «Комплекты», «Четыре колеса», «Отметка»
    return img, [dots[0], dots[1], dots[5]]


# ----------------------------------------------------------------------
# Клиент: запись, очередь, кабинет, отзыв
# ----------------------------------------------------------------------

def booking(s, token=None):
    url = f'{host("lk")}/z/{CTX["shop_slug"]}'
    fresh(s, url)
    if token:
        s.b.js(f'localStorage.setItem("clientToken", {json.dumps(token)})')
    s.b.go(url, 2.0)


def site_booking_slots(s):
    phone(s)
    booking(s)
    s.b.click('#goQuick', 1.2)
    if visible(s, '#dirTire'):
        s.b.click('#dirTire', 0.6)
    if visible(s, '#plate'):
        s.b.fill('#plate', 'В200ВВ77')
    if visible(s, '#wAssembled'):
        s.b.click('#wAssembled', 0.6)
    s.b.js('(() => { const d = document.getElementById("bookDiameter"); if (!d) return;'
           ' if (d.tagName === "SELECT") { d.value = "R17"; d.dispatchEvent(new Event("change", {bubbles: true})); }'
           ' else { [...d.querySelectorAll("button")].find(b => b.textContent.trim() === "R17")?.click(); } })()', 1.0)
    s.b.js('document.querySelectorAll("#days button")[1]?.click()', 1.2)
    img, _ = phones(s, [lambda: top(s, '#wheelsField', 70) or []])
    return img


def cabinet_login(s):
    phone(s)
    booking(s)
    s.b.click('#goCabinet', 1.0)
    first = s.b.image()
    s.b.fill('#lPhone', '+7 916 123-45-67')
    s.b.click('#lNext', 2.0)
    s.b.until('!document.getElementById("stepCall").hidden', 6)
    time.sleep(0.8)
    second = s.b.image()
    return cdp.phone_frame([first, second])


def cabinet_open(s):
    phone(s)
    booking(s, CTX['client_token'])
    if visible(s, '#goCabinet'):
        s.b.click('#goCabinet', 1.8)
    s.b.until('!document.getElementById("screenBook").hidden', 8)
    s.b.until('!document.getElementById("mineCard").hidden', 8)
    time.sleep(1.5)


def cabinet_home(s):
    cabinet_open(s)

    def first():
        s.b.js('window.scrollTo(0, 0)', 0.3)
        return ['#mineCard', None, None, None]

    def second():
        s.b.click('#dirTire', 1.2)
        top(s, '#storageCard', 70)
        return [None, '#storageCard', None, None]

    def third():
        # Блоки «Из цеха» и «Вы у нас были» приходят с сервера не сразу
        # (фото «Из цеха» есть, если перед этим сняты экраны мастера —
        # снимайте группу целиком)
        s.b.until('!document.querySelector("#mediaCard").hidden && !document.querySelector("#historyCard").hidden', 20)
        # Фото догружаются и сдвигают блоки — сначала дождаться их
        s.b.js('document.querySelector("#mediaCard")?.scrollIntoView()', 0.3)
        s.b.until('[...document.images].every((i) => i.complete)', 10)
        s.b.js('0', 0.8)
        top(s, '#mediaCard', 70)
        # Видео грузится дольше фото и тоже двигает блоки
        s.b.js('0', 2.5)
        top(s, '#mediaCard', 70)
        return [None, None, '#historyCard', '#mediaCard']

    img, dots = phones(s, [first, second, third])
    # «Ваши записи», «Ваши шины на хранении», «Вы у нас были», «Из цеха»
    return img, [dots[0], dots[5], dots[10], dots[11]]


def cabinet_reminders(s):
    cabinet_open(s)
    top(s, '#tgCard', 60)
    return phones(s, [lambda: ['#tgRow', '#pushRow', None]])


def cabinet_storage_order(s):
    cabinet_open(s)
    s.b.click('#dirTire', 1.2)

    def first():
        s.b.js('document.querySelector("#storageList .row-pick")?.click()', 2.0)
        top(s, '#storageCard', 70)
        return []

    def second():
        top(s, '#whenCard', 70)
        return []

    img, _ = phones(s, [first])
    return img


def cabinet_review_card(s):
    cabinet_open(s)
    top(s, '#reviewCard', 60)
    img, _ = phones(s, [lambda: []])
    return img


def review_page(s):
    phone(s)
    url = f'{host("lk")}/otzyv/{CTX["shop_slug"]}'
    fresh(s, url)
    s.b.go(url, 1.8)
    img, _ = phones(s, [lambda: []])
    return img


def live_queue_phone(s):
    phone(s)
    http = CTX['http']
    path = http.get('/sync/live/qr').json()['path']
    http.post('/sync/push', json={'queue': QUEUE})          # цех на связи
    url = host('lk') + path
    fresh(s, url)
    s.b.go(url, 2.0)
    s.b.fill('#plate', 'Е777КХ77')
    s.b.fill('#phone', '+7 999 555-12-34')
    s.b.js('(() => { const d = document.getElementById("diameter"); d.value = "R17"; d.dispatchEvent(new Event("change", {bubbles: true})); })()', 0.2)
    s.b.js('document.getElementById("wAssembled")?.click()', 0.3)
    s.b.click('#joinButton', 2.0)
    from app.database import SessionLocal
    from app.models.live import LiveTicket
    db = SessionLocal()
    ticket = db.query(LiveTicket).order_by(LiveTicket.id.desc()).first()
    tid = ticket.id
    db.close()
    eta = CTX['now'].replace(hour=13, minute=20)
    http.post('/sync/live', json={'entries': [{'server_id': tid, 'local_id': 77, 'state': 'waiting', 'place': 3,
                                               'eta_at': eta.isoformat(), 'post_number': None}]})

    def waiting():
        s.b.go(url, 2.5)
        return ['#waitPlace', None, None]

    def called():
        http.post('/sync/live', json={'entries': [{'server_id': tid, 'local_id': 77, 'state': 'called', 'place': 1,
                                                   'eta_at': eta.isoformat(), 'post_number': 2}]})
        s.b.go(url, 2.5)
        return [None, '#calledPost', None]

    img, dots = phones(s, [waiting, called])
    # «Место в очереди», «Проезжайте на пост», «Сообщение» (кружка нет — это Telegram)
    return img, [dots[0], dots[4], None]


# ----------------------------------------------------------------------
# Telegram — картинки «как в Telegram», тексты из кода
# ----------------------------------------------------------------------

TG_CSS = ('body{margin:0;font:15px/1.35 -apple-system,Segoe UI,Roboto,Arial;background:#cfe3c6;'
          'background-image:radial-gradient(#bcd6b0 1px,transparent 1px);background-size:18px 18px;min-height:100vh}'
          '.top{position:sticky;top:0;display:flex;align-items:center;gap:10px;padding:10px 14px;background:#fff;border-bottom:1px solid #ddd}'
          '.av{width:38px;height:38px;border-radius:50%;background:#0e1116;color:#ffcd00;display:flex;align-items:center;justify-content:center;font:700 18px Arial}'
          '.nm b{display:block;font-size:16px}.nm span{color:#7b8794;font-size:13px}'
          '.feed{padding:12px 10px 20px;display:flex;flex-direction:column;gap:8px}'
          '.day{align-self:center;background:rgba(0,0,0,.22);color:#fff;font-size:12px;padding:3px 10px;border-radius:12px;margin:6px 0}'
          '.m{background:#fff;border-radius:14px 14px 14px 4px;padding:8px 11px 6px;max-width:84%;white-space:pre-wrap;box-shadow:0 1px 1px rgba(0,0,0,.12)}'
          '.m.me{align-self:flex-end;background:#e3fdd1;border-radius:14px 14px 4px 14px}'
          '.m img{display:block;width:100%;border-radius:10px;margin:-2px 0 6px}'
          '.t{display:block;text-align:right;color:#8a9aa6;font-size:11px;margin-top:2px}'
          '.kb{display:grid;grid-template-columns:1fr 1fr;gap:4px;max-width:84%;margin-top:-4px}'
          '.kb a{background:rgba(70,110,90,.45);color:#fff;text-align:center;padding:9px 4px;border-radius:9px;font-weight:600;font-size:14px}'
          '.kb a.one{grid-column:1/3}')


def tg_page(s, title, sub, items, height=844):
    """items: ('day', текст) | ('in', текст, время[, картинка]) | ('me', текст, время) | ('kb', [кнопки])."""
    import base64
    import html as H
    feed = []
    for it in items:
        if it[0] == 'day':
            feed.append(f'<div class=day>{H.escape(it[1])}</div>')
        elif it[0] == 'kb':
            feed.append('<div class=kb>' + ''.join(
                f'<a class="{"one" if len(it[1]) == 1 else ""}">{H.escape(b)}</a>' for b in it[1]) + '</div>')
        else:
            pic = ''
            if len(it) > 3 and it[3]:
                data = base64.b64encode(open(it[3], 'rb').read()).decode()
                pic = f'<img src="data:image/jpeg;base64,{data}">'
            body = H.escape(it[1]).replace('&lt;b&gt;', '<b>').replace('&lt;/b&gt;', '</b>')
            feed.append(f'<div class="m {"me" if it[0] == "me" else ""}">{pic}{body}<span class=t>{it[2]}</span></div>')
    page = (f'<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><style>{TG_CSS}</style>'
            f'<div class=top><div class=av>З</div><div class=nm><b>{H.escape(title)}</b><span>{H.escape(sub)}</span></div></div>'
            f'<div class=feed>{"".join(feed)}</div>')
    path = os.path.join(_tmp, 'tg.html')
    open(path, 'w', encoding='utf-8').write(page)
    phone(s, height)
    s.b.go('file:///' + path.replace(os.sep, '/'), 0.8)
    need = s.b.js('document.documentElement.scrollHeight')
    phone(s, max(560, min(height, need + 8)))
    s.b.go('file:///' + path.replace(os.sep, '/'), 0.6)
    s.b.js('window.scrollTo(0, document.body.scrollHeight)', 0.3)
    img = cdp.phone_frame([s.b.image()])
    phone(s)
    return img


def _when(text_day, hh, mm):
    return f'{hh:02d}:{mm:02d}'


def phone_client_telegram(s):
    # Клиенту от бота: записали, напомнили, готово — тексты app/services/notices.py
    from types import SimpleNamespace
    from app.services import notices
    now = CTX['now']
    appt = SimpleNamespace(scheduled_at=now.replace(hour=14, minute=30), duration_minutes=60,
                           license_plate='А123ВС77')
    shop = 'Заезд'
    items = [('day', (now - timedelta(days=2)).strftime('%d.%m')),
             ('in', notices.booked_text(shop, appt), '19:12'),
             ('day', (now - timedelta(days=1)).strftime('%d.%m')),
             ('in', notices.reminder_text(shop, appt), '18:00'),
             ('day', 'Сегодня'),
             ('in', notices.arrive_text(shop, appt), '14:00'),
             ('in', notices.ready_text(shop, 'А123ВС77'), '15:22')]
    return tg_page(s, 'Заезд', 'бот', items)


def phone_partner_chat(s):
    # Партнёру: заявка с фото и кнопками — тексты app/services/partners.py (send_job и ответы)
    from types import SimpleNamespace
    from app.services import partners as P
    task = SimpleNamespace(title='Сварка диска', note='Трещина по закраине, заднее левое',
                           license_plate='А123ВС77', partner_status=P.ST_AGREE, id=1)
    text = (f'<b>Заявка: {P._escape(task.title)}</b>'
            + (f'\n{P._escape(task.note)}' if task.note else '')
            + (f'\nМашина {P._escape(task.license_plate)}' if task.license_plate else '')
            + f'\nОт: {P._escape("Заезд")}'
            + ('\n\nКогда сможете и сколько?' if task.partner_status == P.ST_AGREE else ''))
    buttons = [b['text'] for row in P._buttons(task) for b in row]
    items = [('day', 'Сегодня'),
             ('in', '', '12:41', CTX['pics']['wheel2']),
             ('in', text, '12:41'),
             ('kb', buttons),
             ('me', 'Назначить цену', '12:47'),
             ('in', f'Напишите цену за «{P._escape(task.title)}» числом, например 2000', '12:47'),
             ('me', '2500', '12:48'),
             ('in', f'Цена {P.money(2500)} отправлена. Ждём подтверждения.', '12:48')]
    return tg_page(s, 'Заезд', 'бот шиномонтажа', items)


def phone_telegram_shift_report(s):
    # Сводка по смене — текст той же функцией, что в программе цеха
    import subprocess
    out = subprocess.run([sys.executable, os.path.join(HERE, 'shift_report_text.py')],
                         capture_output=True, timeout=180, cwd=ROOT)
    text = out.stdout.decode('utf-8').replace(chr(13), '').strip()
    text = text[text.index('<b>Смена'):]
    return tg_page(s, 'Заезд', 'бот', [('day', 'Сегодня'), ('in', text, '21:05')], height=1060)


SCENES = {
    'dashboard-summary': dashboard_summary,
    'dashboard-login': dashboard_login,
    'dashboard-access': dashboard_access,
    'dashboard-cash': dashboard_cash,
    'dashboard-brand-reviews': dashboard_brand_reviews,
    'dashboard-brand-bot': dashboard_brand_bot,
    'dashboard-launch-widget': dashboard_launch_widget,
    'server-own-dashboard': server_own_dashboard,
    'site-start-register': site_start_register,
    'site-setup-download': site_setup_download,
    'master-cars': master_cars,
    'phone-master-arrival': phone_master_arrival,
    'master-order-send': master_order_send,
    'master-offer': master_offer,
    'client-offer': client_offer,
    'phone-master-storage': phone_master_storage,
    'site-booking-slots': site_booking_slots,
    'cabinet-login': cabinet_login,
    'cabinet-home': cabinet_home,
    'cabinet-reminders': cabinet_reminders,
    'cabinet-storage-order': cabinet_storage_order,
    'cabinet-review-card': cabinet_review_card,
    'review-page': review_page,
    'live-queue-phone': live_queue_phone,
    'phone-client-telegram': phone_client_telegram,
    'phone-partner-chat': phone_partner_chat,
    'phone-telegram-shift-report': phone_telegram_shift_report,
}

