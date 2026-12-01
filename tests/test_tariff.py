"""
Тариф точки в программе (решение владельца 30.11.2026).

  · подтверждённого сервером тарифа нет — как «Лайт»;
  · обойти нельзя: без подписи сервера, чужой точки, подправленный,
    просроченный (нет связи > 3 дней), часы назад — как «Лайт»;
  · пришёл тариф из обмена — закрытое прячется: мойка, магазин, склад,
    фото мастеров, календарь с покраской, хранение, партнёры, заказчики,
    Telegram; включённая галочка без тарифа не действует;
  · в настройках — замочек «Есть в тарифе …» и строка тарифа;
  · вернули в тариф — всё снова как было, ничего не потерялось.
"""
import os

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('tariff', real_tariff=True)
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

from config import init_db, SessionLocal
from services import directions, tariff, telegram_outbox
from services.settings_service import SettingsService
from services.stock_service import stock_on
from services.calendar_service import CalendarService
from services.deposit_service import DepositService
from services.partner_service import PartnerService, PartnerError
from services.sync_service import SyncService
import _plans

init_db()
db = SessionLocal()
settings = SettingsService(db)
for key in ('direction_wash', 'direction_shop', 'stock_enabled', 'arrival_photo_tire'):
    settings.set(key, '1')
calendar = CalendarService(db)
party = calendar.save_counterparty(name='ООО Ромашка', is_customer=True, is_executor=True)
db.commit()

ALL = list(tariff.TITLES)
WHERE = {k: ('Стандарт' if k in ('stock', 'booking') else 'Про') for k in ALL}
LITE = _plans.plan(['storage'], name='Лайт', own=False, state='free', state_title='Бесплатный',
                   balance=0.0, until=None, where=WHERE)
PRO = _plans.plan(ALL, name='Про', state='active', state_title='Оплачено', balance=4803.33,
                  until='2026-12-29', where=WHERE)

print('=== Подтверждённого тарифа нет — как «Базовая» без связи ===')
check('календаря, постов, контрагентов, фото нет', not any(tariff.allowed(db, k) for k in
      ('tasks', 'posts', 'partners', 'customers', 'master')) and not directions.photo_on(db, 'tire'))
check('как «Старт»: мойка и магазин есть, склада и хранения нет', all(tariff.allowed(db, k) for k in
      ('wash', 'shop')) and directions.wash_on(db) and not stock_on(db) and not tariff.allowed(db, 'storage'))
check('замочки: «Подключите программу к серверу»',
      all('серверу' in lock for _k, _t, lock in tariff.locked(db))
      and len(tariff.locked(db)) == len(tariff.TITLES) - len(tariff.LITE))

print('\n=== Сервер подписал «Про» ===')
changed = []
directions.ON_CHANGE = lambda: changed.append(1)
_plans.connect(db)
SyncService(db)._adopt_plan(PRO)
check('всё открыто', directions.wash_on(db) and directions.shop_on(db) and stock_on(db)
      and directions.photo_on(db, 'tire') and len(DepositService(db).customers()) == 1)
check('окно перерисовалось', changed == [1])

print('\n=== Пришёл «Лайт» из обмена ===')
SyncService(db)._adopt_plan(LITE)
check('окно перерисовывается', changed == [1, 1])
check('мойки, магазина, склада, фото нет', not directions.wash_on(db) and not directions.shop_on(db)
      and not stock_on(db) and not directions.photo_on(db, 'tire'))
check('направления — только шиномонтаж', directions.enabled(db) == [directions.TIRE])
check('галочки при этом не сброшены', settings.get('direction_wash') == '1' and settings.get('stock_enabled') == '1')
check('заказчиков не предлагаем', DepositService(db).customers() == [])
check('партнёрских услуг нет', PartnerService(db).offerings(party.uid) == [])
try:
    PartnerService(db).create_job(party.uid, 'Покраска', 1000)
    refused = ''
except PartnerError as e:
    refused = str(e)
check('работу партнёру не оформить — понятно почему', 'нет в вашем тарифе' in refused and 'Про' in refused, refused)
check('Telegram не копится', telegram_outbox.queue(db, 'shift', 'тест') is None)
locks = dict((k, l) for k, _t, l in tariff.locked(db))
check('замочек: склад — в «Стандарт», мойка — в «Про»', locks.get('stock') == 'Есть в тарифе «Стандарт»'
      and locks.get('wash') == 'Есть в тарифе «Про»', str(locks))
SyncService(db)._adopt_plan(LITE)
check('тот же тариф второй раз — окно не дёргаем', changed == [1, 1])

from webui import server
nav = server.nav_items()
titles = [s['title'] for s in nav['sections']]
check('в шапке нет календаря и покраски, хранение есть', 'Календарь' not in titles and 'Покраска' not in titles
      and 'Хранение шин' in titles and 'Склад' not in titles, str(titles))

from webui import settings_api
what = settings_api._what(db)
check('в настройках — замочки вместо галочек', what['locks']['wash'] == 'Есть в тарифе «Про»'
      and what['locks']['stock'] == 'Есть в тарифе «Стандарт»', str(what['locks']))
plan = settings_api._plan(db)
check('строка тарифа в «Связи с сервером»', plan['line'].startswith('Тариф «Лайт»')
      and len(plan['locked']) == len(tariff.TITLES) - 1,
      str(plan)[:200])

print('\n=== Перешли на «Про» ===')
SyncService(db)._adopt_plan(PRO)
check('всё вернулось как было', directions.wash_on(db) and directions.shop_on(db) and stock_on(db)
      and directions.photo_on(db, 'tire') and len(DepositService(db).customers()) == 1)
check('окно перерисовалось', changed == [1, 1, 1])
titles = [s['title'] for s in server.nav_items()['sections']]
check('календарь и покраска в шапке', 'Календарь' in titles and 'Покраска' in titles)
plan = settings_api._plan(db)
check('баланс и до какого числа', 'на балансе 4 803,33 ₽' in plan['line'] and 'хватит до 29.12.2026' in plan['line'],
      plan['line'].replace('₽', 'руб.'))
check('мусор из обмена не ломает', SyncService(db)._adopt_plan({'features': 'всё'}) is None
      and tariff.allowed(db, 'wash'))

print('\n=== Обойти нельзя ===')
import json
from datetime import datetime, timedelta
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
SyncService(db)._adopt_plan(LITE)
forged = dict(LITE, features=ALL)
forged['signed'] = dict(LITE['signed'], data=LITE['signed']['data'].replace('["storage"]', json.dumps(ALL)))
check('тариф без подписи сервера не принимается', not tariff.adopt(db, dict(PRO, signed=None))
      and not tariff.allowed(db, 'tasks'))
check('подправленный подписанный тариф — нет', not tariff.adopt(db, forged) and not tariff.allowed(db, 'tasks'))
check('подписанный чужим ключом («свой сервер») — нет',
      not tariff.adopt(db, _plans.plan(ALL, key=Ed25519PrivateKey.generate())) and not tariff.allowed(db, 'tasks'))
check('тариф другой точки — нет',
      not tariff.adopt(db, _plans.plan(ALL, sync_key='other-shop')) and not tariff.allowed(db, 'tasks'))
settings.set(tariff.KEY, json.dumps(dict(PRO, signed=None)))
check('правка базы программы руками — как «Лайт»', not tariff.allowed(db, 'tasks')
      and tariff.state(db)[0] == tariff.NONE)
settings.set(tariff.KEY, json.dumps(forged))
check('подмена подписанных данных в базе — как «Лайт»', not tariff.allowed(db, 'tasks')
      and tariff.state(db)[0] == tariff.BAD)

old = _plans.plan(ALL, name='Про', issued=datetime.now() - timedelta(days=4), where=WHERE)
settings.set(tariff.KEY, json.dumps(old))
check('нет связи больше 3 дней — платное закрыто', not tariff.allowed(db, 'tasks')
      and tariff.state(db)[0] == tariff.EXPIRED and 'Нет связи' in tariff.lock_text(db, 'tasks'))
check('наряды, мойка, магазин при этом работают', tariff.allowed(db, 'wash') and tariff.allowed(db, 'shop'))
check('в настройках так и написано', 'Нет связи' in settings_api._plan(db)['line'])
SyncService(db)._adopt_plan(PRO)
check('связь вернулась — всё открыто', tariff.allowed(db, 'tasks'))

settings.set(tariff.CLOCK_KEY, (datetime.now() + timedelta(days=5)).isoformat())
check('часы перевели назад — платное закрыто', not tariff.allowed(db, 'tasks')
      and tariff.state(db)[0] == tariff.CLOCK)
settings.set(tariff.CLOCK_KEY, datetime.now().isoformat())
future = _plans.plan(ALL, issued=datetime.now() + timedelta(days=3))
settings.set(tariff.KEY, json.dumps(future))
check('тариф «из будущего» при отведённых часах — нет', not tariff.allowed(db, 'tasks'))
SyncService(db)._adopt_plan(PRO)

from services import plan_key
real = plan_key.PUBLIC_KEY
plan_key.PUBLIC_KEY = ''
tariff._verified.clear()
check('программа без ключа сервера ничему не верит', not tariff.allowed(db, 'tasks'))
plan_key.PUBLIC_KEY = real
tariff._verified.clear()

print('\n=== Уровни: покраска отдельно, посты отдельно ===')
from services.live_queue_service import LiveQueueService, ENABLED_KEY
settings.set('direction_tire', '1')
settings.set(ENABLED_KEY, '1')
BASE = ['storage', 'stock', 'paint', 'wash', 'shop', 'booking', 'dashboard', 'cabinet', 'telegram', 'plates', 'branding']
SyncService(db)._adopt_plan(_plans.plan(BASE, name='Базовая', where=WHERE))
titles = [s['title'] for s in server.nav_items()['sections']]
check('Базовая: покраска есть, календаря нет', 'Покраска' in titles and 'Календарь' not in titles, str(titles))
check('Базовая: посты выключены — режим «без постов», галочка не тронута',
      LiveQueueService(db).mode() == 'off' and LiveQueueService(db).no_posts() and settings.get(ENABLED_KEY) == '1')
check('в настройках — замочек у «как принимаем машины»', settings_api._what(db)['locks'].get('posts'))
SyncService(db)._adopt_plan(_plans.plan(BASE + ['posts'], name='Посты', where=WHERE))
check('Посты: посты работают', LiveQueueService(db).mode() == 'on' and not LiveQueueService(db).no_posts())
SyncService(db)._adopt_plan(_plans.plan(BASE + ['posts', 'tasks', 'partners', 'customers'], name='Календарь', where=WHERE))
titles = [s['title'] for s in server.nav_items()['sections']]
check('Календарь: календарь и покраска в шапке', 'Календарь' in titles and 'Покраска' in titles)
check('без связи (нет подписанного тарифа) — как «Старт»: направления, сотрудники и зарплата',
      sorted(tariff.LITE) == ['salary', 'shop', 'staff', 'wash'])

print('\n=== Сервер клиента по лицензии (единоразовая покупка) ===')
import base64 as _b64
from cryptography.hazmat.primitives import serialization as _ser


def _pub(key):
    return _b64.b64encode(key.public_key().public_bytes(_ser.Encoding.Raw, _ser.PublicFormat.Raw)).decode('ascii')


def _license(features, server_key, signer=None):
    data = json.dumps({'v': 1, 'org': 'Колесо', 'domain': 'koleso.ru', 'features': features,
                       'server_key': server_key, 'updates_until': '2027-11-30'},
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    sig = (signer or _plans.KEY).sign(b'tireshop-license:' + data.encode('utf-8'))
    return json.dumps({'data': data, 'sig': _b64.b64encode(sig).decode('ascii')})


client_server = Ed25519PrivateKey.generate()
BOUGHT = BASE + ['posts', 'tasks', 'partners', 'customers']
lic = _license(BOUGHT, _pub(client_server))
by_client = dict(_plans.plan(ALL, name='Лицензия «Календарь»', key=client_server), license=lic)
check('тариф от сервера клиента без лицензии — не принимается',
      not tariff.adopt(db, dict(by_client, license=None)))
SyncService(db)._adopt_plan(by_client)
check('с нашей лицензией — принят', tariff.allowed(db, 'tasks') and tariff.allowed(db, 'posts'))
check('открыто не больше, чем куплено (фото нет, хоть сервер и прислал)', not tariff.allowed(db, 'master'))
settings.set(tariff.KEY, '')
tariff._verified.clear()
fake = dict(by_client, license=_license(ALL, _pub(client_server), signer=Ed25519PrivateKey.generate()))
check('лицензия, подписанная не нами, — нет', not tariff.adopt(db, fake) and not tariff.allowed(db, 'tasks'))
stolen = dict(_plans.plan(ALL, key=Ed25519PrivateKey.generate()), license=lic)
check('чужая лицензия на другом сервере (ключ не тот) — нет', not tariff.adopt(db, stolen)
      and not tariff.allowed(db, 'tasks'))

own = _plans.plan(ALL, name='Свой', own=True, days=30, issued=datetime.now() - timedelta(days=10))
SyncService(db)._adopt_plan(own)
check('«свой» (РИФ) — тариф живёт 30 дней', tariff.allowed(db, 'wash') and tariff.info(db)['own'])

db.close()
finish()
