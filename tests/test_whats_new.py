"""
«Что нового» (19.12.2026): список функций по выпускам и строка после
обновления. Проверяем и сами тексты: названная в них кнопка есть в
программе, ссылка «Открыть» ведёт в существующий раздел.
"""
import glob
import os
import re

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('whats_new')

from config import init_db, SessionLocal
from services import directions, tariff, whats_new
from services.settings_service import SettingsService
from webui import news_api, server, settings_api, welcome_api

init_db()
db = SessionLocal()
settings = SettingsService(db)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

print('=== Список составлен верно ===')
keys = [r['key'] for r in whats_new.RELEASES]
items = [i for r in whats_new.RELEASES for i in r['items']]
check('свежие сверху, даты не повторяются', keys == sorted(set(keys), reverse=True), str(keys))
check('у ключа вид даты', all(re.fullmatch(r'\d{4}-\d\d-\d\d(-\d)?', k) for k in keys))
check('номера функций не повторяются', len({i['id'] for i in items}) == len(items))
check('у каждой — зачем и куда нажимать', all(i['why'] and i['steps'] for i in items))
check('тарифы и выключатели — известные', all(i.get('need') in {None, *tariff.TITLES} and i.get('off') in {None, *whats_new.OFF}
                                              for i in items))
blocks = {(b[0], b[1]) for b in settings_api.BLOCKS}
bad = []
for i in items:
    if not i.get('open'):
        continue
    _title, path, extra = i['open']
    q = dict(x.split('=') for x in extra.split('&') if x)
    if path not in server.PAGES or (path == '/settings' and (
            q.get('page') not in settings_api.PAGE_TITLES or ('block' in q and (q['page'], q['block']) not in blocks))):
        bad.append(i['id'])
check('«Открыть» ведёт в существующий раздел', not bad, str(bad))

print('\n=== Названные кнопки в программе есть ===')
code = ''
for mask in ('webui/static/*.js', 'webui/static/*.html', 'webui/*.py', 'services/*.py', 'server/app/web/*.html'):
    for name in glob.glob(os.path.join(ROOT, mask)):
        if os.path.basename(name) != 'whats_new.py':
            with open(name, encoding='utf-8') as f:
                code += f.read()
# Свои названия классов — примеры, а не кнопки; «Нарядах», «Настройках» — падежи
example = {'Бизнес', 'Мотоцикл', 'Нарядах', 'Настройках', 'Календаре', 'Выдаче с хранения', 'Что нового', 'Вышла новая версия'}
missing = {label for i in items for text in i['steps'] for label in re.findall('«([^»]+)»', text)
           if label not in example and label not in code}
check('каждое название в кавычках найдено', not missing, str(sorted(missing)))

print('\n=== Строка после обновления ===')
first = whats_new.strip(db)
check('обновились впервые — только последний выпуск',
      first['titles'] == [i['title'] for i in whats_new.RELEASES[0]['items'] if i.get('dir') != 'wash'], str(first))
check('строка приходит в шапку', server.nav_items()['news'] == first)
shown = news_api.ROUTES[0][2](None, None, None)['releases']
check('на странице — все выпуски, новый отмечен один', [r['key'] for r in shown] == keys and [r['fresh'] for r in shown].count(True) == 1)
check('дата — по-человечески', shown[0]['date'] == '.'.join(reversed(keys[0][:10].split('-'))), shown[0]['date'])
news_api.seen()
db.expire_all()
check('«Понятно» — строки нет', whats_new.strip(db) is None and server.nav_items()['news'] is None)
check('и отметки «Новое» нет, список остался', not any(r['fresh'] for r in whats_new.page(db)['releases']) and len(whats_new.page(db)['releases']) == len(keys))
settings.set(whats_new.KEY, keys[2])
check('пропустили два выпуска — в строке оба', len(whats_new.strip(db)['titles']) == sum(len(r['items']) for r in whats_new.RELEASES[:2]))

print('\n=== Чего нет на точке ===')
by_id = lambda: {i['id']: i for r in whats_new.page(db)['releases'] for i in r['items']}
real = tariff.allowed
tariff.allowed = lambda _db, key: key != 'storage'
locked = by_id()['storage-sum']
check('нет в тарифе — замочек вместо кнопки', locked['lock'] and locked['open'] is None, str(locked['lock']))
tariff.allowed = lambda _db, key: True
check('выключено — так и написано, кнопка ведёт включить', by_id()['storage-photo']['off'] == 'Сейчас выключено' and by_id()['storage-photo']['open'])
settings.set('storage_photo_enabled', '1')
check('включили — пометки нет', by_id()['storage-photo']['off'] == '')
tariff.allowed = real
was = directions.tire_on
directions.tire_on = lambda _db: False
check('только мойка — функций шиномонтажа нет', not any(i in by_id() for i in ('storage-sum', 'paint', 'tire-sizes')) and 'packages' in by_id())
directions.tire_on = was

print('\n=== Новая точка ===')
settings.set(whats_new.KEY, '')
settings.set(welcome_api.INSTALL_KEY, '')
welcome_api.mark_install(db, fresh=True)
check('поставили впервые — «обновилась» не пишем', whats_new.strip(db) is None)

finish()
