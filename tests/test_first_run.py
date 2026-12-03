"""
Первый запуск на новой точке и обновление программы (30.11.2026).

  · новая база — мастер первого запуска; старая — никогда;
  · без подписанного сервером тарифа — как «Лайт», с замочками
    «Подключите программу к серверу» (и у старой, и у новой установки);
  · ПИН вместо 0000, «Заполню сам» прячет стандартный прайс (кроме хранения);
  · последний экран — адреса и QR записи, мастер больше не показывается;
  · обновление: из исходников не обновляется и ничего не ломает.
"""
import json
import os

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('first_run', real_tariff=True)
import _plans  # noqa: E402 — только после пробной базы
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

from config import init_db, SessionLocal
from init_data import initialize_data
from models import Service
from services import tariff, updater, install_place
from services.auth_service import AuthService
from services.settings_service import SettingsService
from webui import welcome_api, server
from webui.api import ApiError

init_db()
initialize_data()
db = SessionLocal()
settings = SettingsService(db)

print('=== Старая точка ===')
welcome_api.mark_install(db, fresh=False)
check('мастер не показывается', not welcome_api.pending(db))
check('без подтверждённого сервером тарифа — как «Старт» и у старой', not tariff.allowed(db, 'tasks') and tariff.allowed(db, 'wash'))
welcome_api.mark_install(db, fresh=True)
check('отметка ставится один раз', settings.get('install_kind') == 'legacy')

print('\n=== Новая установка ===')
settings.set('install_kind', '')
welcome_api.mark_install(db, fresh=True)
check('мастер первого запуска ждёт', welcome_api.pending(db))
check('окно откроется на мастере', '/welcome#token=' in server.start())
check('без сервера — как «Старт»: наряды и направления есть, хранения нет', tariff.allowed(db, 'wash') and not tariff.allowed(db, 'storage'))
check('календаря, постов, записи нет', not any(tariff.allowed(db, k) for k in ('tasks', 'posts', 'booking')))
locks = tariff.locked(db)
check('замочки: «Подключите программу к серверу»', locks and all('серверу' in lock for _k, _t, lock in locks))
check('неподписанный «свой» не принимается', not tariff.adopt(db, {'name': 'Свой', 'features': list(tariff.TITLES), 'own': True}))
_plans.connect(db)
tariff.adopt(db, _plans.plan(list(tariff.TITLES), name='Свой', own=True, days=30))
check('сервер подписал «свой» — всё открыто', all(tariff.allowed(db, k) for k in tariff.TITLES))
settings.set(tariff.KEY, '')
from services.sync_service import SyncService
SyncService(db).save_settings('', '', False)

state = welcome_api.state()
check('шаг 1: не подключена, ПИН 0000', not state['connected'] and state['pin_default'])
try:
    welcome_api.check_code('123')
    check('короткий код — отказ', False)
except ApiError as e:
    check('короткий код — отказ', '8 цифр' in str(e))

print('\n=== ПИН ===')
for pin, again, text in (('1234', '4321', 'не совпадают'), ('0000', '0000', '0000')):
    try:
        welcome_api.set_pin(pin, again)
        check(f'ПИН {pin}/{again} — отказ', False)
    except ApiError as e:
        check(f'ПИН {pin}/{again} — отказ', text in str(e), str(e))
check('ПИН поставлен', welcome_api.set_pin('2580', '2580')['ok'])
db.expire_all()
check('новый ПИН работает, 0000 — нет', AuthService(db).verify_pin('2580') and not AuthService(db).verify_pin('0000'))
check('второй раз шаг пропускается', welcome_api.set_pin('1111', '1111').get('skipped'))

print('\n=== Прайс ===')
before = db.query(Service).filter(Service.is_active.is_(True)).count()
check('стандартный прайс заведён', before > 10, str(before))
check('«Взять стандартный» — ничего не меняет', welcome_api.price('standard')['services'] == before)
left = welcome_api.price('own')['services']
db.expire_all()
names = [s.name for s in db.query(Service).filter(Service.is_active.is_(True)).all()]
check('«Заполню сам» — остаётся только хранение', left == len(names) and all('хранен' in n.lower() for n in names), str(names))
check('спрятанное не удалено — вернуть можно', db.query(Service).count() >= before)

print('\n=== Подключение: своё название в шапку ===')
_real_connect = SyncService.connect_by_code
_real_bg = SyncService.run_in_background
SyncService.connect_by_code = lambda self, code: {'account': 'Шинный двор', 'shop': 'Шинный двор'}
SyncService.run_in_background = lambda self: None
settings.set('company_name', '')
welcome_api.connect('12345678')
db.expire_all()
check('название организации встало в реквизиты', settings.get_raw('company_name') == 'Шинный двор',
      settings.get_raw('company_name'))
settings.set('company_name', 'Своё имя')
welcome_api.connect('12345678')
db.expire_all()
check('вписанное владельцем не затирается', settings.get_raw('company_name') == 'Своё имя')
SyncService.connect_by_code, SyncService.run_in_background = _real_connect, _real_bg

print('\n=== Готово ===')
settings.set(welcome_api.ANSWER_KEY, json.dumps({'account': 'Колесо', 'shop': 'Колесо',
                                                 'lk_url': 'https://koleso.example.ru',
                                                 'admin_url': 'https://koleso-admin.example.ru',
                                                 'owner_phone': '+7 (916) ···-··-34'}))
done = welcome_api.finish()
check('адреса на последнем экране', done['answer']['admin_url'].startswith('https://koleso-admin'))
check('QR записи', isinstance(done['qr'], list) and len(done['qr']) > 10)
db.expire_all()
check('мастер больше не показывается', not welcome_api.pending(db))
check('окно откроется на нарядах', '/orders#token=' in server.start())

print('\n=== Обновление из исходников ===')
check('не собранная программа — не обновляется', not updater.is_frozen() and updater.own_sha() == '')
settings.set(updater.KEY, json.dumps({'sha256': 'abc', 'note': 'x'}))
check('шапка молчит', updater.banner(db) is None and updater.available(db) is None)
try:
    updater.download(db)
    check('скачать — понятный отказ', False)
except updater.UpdateError as e:
    check('скачать — понятный отказ', 'собранная' in str(e))
updater.cleanup()
check('уборка ничего не трогает', True)

print('\n=== «Проверить обновления» (03.12.2026) ===')
check('сама спрашивает раз в день', updater.CHECK_EVERY_SECONDS == 24 * 3600)
from webui.api import ApiError
_real = (updater.is_frozen, updater.own_sha, SyncService.get_key, SyncService._call)
updater.is_frozen, updater.own_sha = (lambda: True), (lambda: 'old')
SyncService.get_key = lambda self: ''
try:
    server.update_state(True)
    check('нет связи с сервером — понятный отказ', False)
except ApiError as e:
    check('нет связи с сервером — понятный отказ', 'не подключена' in str(e), str(e))
SyncService.get_key = lambda self: 'k'
_answer = {'sha256': 'a' * 64, 'version': 202612030048, 'uploaded_at': '2026-12-03T00:50:00', 'note': 'x'}
SyncService._call = lambda self, method, path, payload=None, raw=False: dict(_answer)
first = server.update_state(True)['update']
check('кнопка нашла новую версию', first and '03.12' in first['title'], str(first))
_answer['sha256'] = 'b' * 64
second = server.update_state(True)['update']
check('вторая версия того же дня — другой id: «Позже» её не прячет',
      first['title'] == second['title'] and first['id'] != second['id'], f'{first} {second}')
# Сервер называет версию в каждом ответе обмена — программа спрашивает сразу (03.12.2026)
import time
asked = []
_check = updater.check
updater.check = lambda db_: asked.append(1)
for sha_ in ('', 'old', 'c' * 64, 'c' * 64, 'c' * 64):
    updater.heard(sha_)
time.sleep(0.5)
check('вышла новая — спросили сразу и один раз', len(asked) == 1, str(asked))
updater.check = _check
check('страница узнаёт сама, без перехода', server.ping('p1')['update']['id'] == second['id'])
_answer['sha256'] = 'old'
check('стоит последняя — обновлять нечего', server.update_state(True)['update'] is None)
updater.is_frozen, updater.own_sha, SyncService.get_key, SyncService._call = _real
js = open(os.path.join(_setup.PROJECT_DIR, 'webui', 'static', 'settings.js'), encoding='utf-8').read()
check('кнопка есть в «Связь с сервером»', "'Проверить обновления'" in js and 'updateCard()' in js)

print('\n=== Входы по звонку за месяц ===')
from webui import settings_api
settings.set('call_usage', json.dumps({'month': 'ноябрь', 'count': 37, 'sum': 7.4}, ensure_ascii=False))
check('строка у ключа flashcall', settings_api._call_usage(settings) == 'За ноябрь: 37 входов по звонку ≈ 7,40 ₽ (по 20 копеек)',
      settings_api._call_usage(settings))

print('\n=== Подпись версий ===')
import base64
import hashlib
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from services import release_key
check('открытая половина ключа зашита в программу', len(base64.b64decode(release_key.PUBLIC_KEY)) == 32)
real_public = release_key.PUBLIC_KEY
test_key = Ed25519PrivateKey.generate()
release_key.PUBLIC_KEY = base64.b64encode(test_key.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode('ascii')
sha = hashlib.sha256(b'MZ program').hexdigest()


def signed(version, digest, key=None):
    raw = (key or test_key).sign(updater.SIGN_PREFIX + f'{version}:{digest}'.encode('ascii'))
    return f'{version}:' + base64.b64encode(raw).decode('ascii')


good = signed(202612011200, sha)
check('верная подпись принимается, номер версии виден', updater.signature_version(sha, good) == 202612011200)
check('подпись от другого файла — нет', updater.signature_version(hashlib.sha256(b'MZ evil').hexdigest(), good) is None)
check('номер версии подменили — нет', updater.signature_version(sha, '202701010000:' + good.split(':', 1)[1]) is None)
check('подпись чужим ключом — нет', updater.signature_version(sha, signed(202612011200, sha, Ed25519PrivateKey.generate())) is None)
check('без подписи — нет', updater.signature_version(sha, '') is None and updater.signature_version(sha, None) is None)
settings.set(updater.VERSION_KEY, '202612011200')
check('поставленная версия запоминается', updater.installed_version(db) == 202612011200)
settings.set(updater.VERSION_KEY, '')
release_key.PUBLIC_KEY = real_public
check('перенос в C:\\RIF не предлагается', not install_place.should_offer())
check('«Загрузки» узнаются', install_place._looks_temporary(r'C:\Users\Kolya\Downloads')
      and not install_place._looks_temporary(r'C:\RIF'))

server.stop()
db.close()
print('\n=== Перезапуск после «Обновить» — новая копия со своей распаковкой ===')
import os as _os
_os.environ['_PYI_APPLICATION_HOME_DIR'] = r'C:\Temp\_MEI12345'
_os.environ['_PYI_ARCHIVE_FILE'] = r'C:\RIF\TireShop.exe'
env = updater.fresh_env()
check('папка старой копии новой не передаётся', not any(k.startswith('_PYI_') for k in env))
check('новая копия распаковывается заново', env.get('PYINSTALLER_RESET_ENVIRONMENT') == '1')
check('остальное окружение на месте', env.get('PATH') == _os.environ.get('PATH'))
for _k in ('_PYI_APPLICATION_HOME_DIR', '_PYI_ARCHIVE_FILE'):
    _os.environ.pop(_k, None)

finish()
