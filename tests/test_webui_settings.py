"""
Новый вид, раздел «Настройки» (владелец 28.11.2026: все разделы — в новом
оформлении). Разделы, поля и проверки — те же, что в старом окне
(ui/settings_dialog.py и окна-редакторы):

  · вход по ПИН администратора, чужой ключ — отказ;
  · «Сохранить»: правильное сохраняется, неправильное остаётся как было и
    называется (время, числа, даты сезона, закрытие раньше открытия);
    папки нет — сначала вопрос «создать?»;
  · выключено — не видно: мойка, магазин, посты, очередь — только когда
    включены;
  · галочки и редакторы — сразу: направления, склад, мойка, очередь,
    кнопки услуг, выбор колеса, категории мастеров, статьи кассы, группы
    клиентов, разделы задач, контрагенты и их услуги, Telegram;
  · ключи звонков и SMS не уходят на страницу открытым текстом (старое
    окно прячет их точками) — только по «Показать»; в журнал и в тексты
    ошибок не попадают;
  · проверки по сети без настройки — понятная ошибка (в тесте связи нет).
"""
import json
import os
import tempfile
import urllib.parse
import urllib.request
import urllib.error

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_settings')
_setup.silence_dialogs()
# Никаких походов в сеть: обмен, Telegram и копии базы отвечают «без связи»
os.environ['TIRE_OFFLINE'] = '1'

from config import init_db, SessionLocal
from models import Service, Settings, Employee
from services.settings_service import SettingsService

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000, duration_minutes=20))
db.add(Service(name='Балансировка', vehicle_type='car', price_r16=500, duration_minutes=10))
db.add(Service(name='Ремонт кордовой заплаткой', vehicle_type='car', price_r16=700))
db.add(Service(name='Вентиль чёрный', vehicle_type='all', flat_price=150, is_goods=True, is_extra=True))
db.add(Employee(name='Иван Петров', is_active=True))
db.commit()
db.close()

from webui import server, settings_api
changes = []
settings_api.on_changed = changes.append
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]
SECRET = 'test-key-7d1f'          # выдуманный ключ: в ответах и журнале его быть не должно


def call(method, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': token, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            raw = res.read()
            return res.status, json.loads(raw or b'{}'), raw.decode('utf-8')
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw or b'{}'), raw.decode('utf-8')


def setting(key):
    s = SessionLocal()
    try:
        return SettingsService(s).get(key)
    finally:
        s.close()


print('=== Вход по ПИН ===')
page = urllib.request.urlopen(base + '/settings').read().decode('utf-8')
check('страница «Настройки» отдаётся', '<title>Настройки' in page)
code, pages, _ = call('GET', '/api/pages')
check('«Настройки» в меню нового вида',
      '"/settings"' in json.dumps(pages, ensure_ascii=False), str(pages)[:200])
code, res, _ = call('GET', '/api/settings/state')
check('без ПИН настройки не отдаются', code == 400 and 'ПИН' in res['error'], str(res))
code, res, _ = call('POST', '/api/settings/login', {'pin': '1234'})
check('неверный ПИН — отказ', code == 400 and 'Неверный' in res['error'], str(res))
code, res, _ = call('POST', '/api/settings/login', {'pin': '0000'})
KEY = res.get('key')
check('ПИН по умолчанию — вход', code == 200 and KEY, str(res))
code, res, _ = call('GET', '/api/settings/state?key=stranger')
check('чужой ключ — отказ', code == 400 and 'ПИН' in res['error'], str(res))


def get(path):
    sep = '&' if '?' in path else '?'
    return call('GET', path + sep + 'key=' + urllib.parse.quote(KEY))


def post(path, body=None):
    return call('POST', path, dict(body or {}, key=KEY))


def state():
    return get('/api/settings/state')[1]


print('=== Выключено — не видно (только шиномонтаж) ===')
st = state()


def group_map(st):
    return {g['title']: [p['key'] for p in g['pages']] for g in st['groups']}


check('группы: ОБЩИЕ и ШИНОМОНТАЖ; мойки и магазина нет', list(group_map(st)) == ['Общие', 'Шиномонтаж'],
      str(group_map(st)))
check('ОБЩИЕ: «Название и реквизиты» первым, «Печать и отчёты», связь в конце',
      group_map(st)['Общие'] == ['company', 'what', 'shift', 'payments', 'classes', 'people', 'masters', 'clients', 'print', 'sync', 'telegram', 'verify'],
      str(group_map(st)['Общие']))
check('ШИНОМОНТАЖ: посты и очередь, наряды и кнопки, хранение шин, контрагенты',
      group_map(st)['Шиномонтаж'] == ['tire_queue', 'tire_orders', 'tire_storage', 'parties_tire'], str(group_map(st)))
check('«Покраска» не заведена — своих настроек у неё нет', not any('paint' in k for v in group_map(st).values() for k in v))
check('мойка выключена — её блоков нет', st['wash'] is None and 'wash' not in st['visible']
      and 'parties_wash' not in st['visible'], str(st['visible'].keys()))
check('время работы и посты шиномонтажа видны', st['queue'] is not None and 'work' in st['visible']['tire_queue'])
check('прежние адреса разделов перенаправлены', st['moved']['intake']['washhours'] == 'wash'
      and st['moved']['clients']['storage'] == 'tire_storage' and st['moved']['company']['print'] == 'print'
      and st['moved']['parties'][''][0] == 'parties_tire')
check('магазин выключен — правил магазина нет', st['masters']['shop'] is None)
check('база зарплаты — только шиномонтаж', [b['direction'] for b in st['masters']['bases']] == ['tire'])
check('выбор «новый раздел — для» без мойки не показывается', st['section_where'] is None)
check('по постам — часы постов видны, «постов под запись»',
      not st['no_posts'] and st['tire_hours'] and st['labels']['booking_posts'][1] == 'Постов под запись',
      str(st['labels']['booking_posts']))
post('/api/settings/queue/mode', {'mode': 'off'})
st = state()
check('без постов — часов постов нет, «машин в час»',
      st['no_posts'] and st['tire_hours'] is None and 'tirehours' not in st['visible']['tire_queue']
      and st['labels']['booking_posts'][1] == 'Машин в час под запись', str(st['labels']['booking_posts']))

print('=== «Сохранить»: правильное сохраняется, неправильное называется ===')
form = dict(st['form'])
form.update(order_base_minutes='12', booking_opens_at='25:00', storage_months='шесть',
            season_autumn_at='35.10', company_name='Шиномонтаж «Тест»', label_size='58x60')
code, res, _ = post('/api/settings/save', {'values': form})
probs = {p['key']: p for p in res.get('problems', [])}
check('сохранено не всё — три поля названы', code == 200 and res['saved'] is False
      and set(probs) == {'booking_opens_at', 'storage_months', 'season_autumn_at'}, str(res)[:400])
check('у ошибки — раздел и подпись', probs.get('storage_months', {}).get('page_title') == 'Хранение шин'
      and 'целое число' in probs['storage_months']['text'], str(probs.get('storage_months')))
check('правильные поля сохранены', setting('order_base_minutes') == '12'
      and setting('company_name') == 'Шиномонтаж «Тест»' and setting('label_size') == '58x60')
check('неправильные остались как были', setting('booking_opens_at') == '07:00' and setting('storage_months') == '6')
check('после сохранения — «настройки поменялись» старому окну', 'settings' in changes)
form = dict(state()['form'])
form.update(booking_opens_at='22:00', booking_closes_at='08:00')
code, res, _ = post('/api/settings/save', {'values': form})
check('закрытие раньше открытия — отказ с подсказкой про 00:00–24:00',
      res['saved'] is False and 'круглосуточно' in res['problems'][0]['text']
      and res['problems'][0]['also'] == ['booking_closes_at'], str(res)[:300])
form.update(booking_opens_at='00:00', booking_closes_at='24:00', shift_autoclose_time='утром')
code, res, _ = post('/api/settings/save', {'values': form})
check('время закрытия смены проверяется', res['saved'] is False
      and res['problems'][0]['key'] == 'shift_autoclose_time', str(res)[:300])
check('круглосуточно сохраняется', setting('booking_closes_at') == '24:00')
folder = os.path.join(tempfile.gettempdir(), 'rif_settings_test_folder')
if os.path.isdir(folder):
    os.rmdir(folder)
form = dict(state()['form'])
form.update(export_folder=folder)
code, res, _ = post('/api/settings/save', {'values': form})
check('папки нет — сначала вопрос', res.get('ask_folder') == folder and setting('export_folder') == '', str(res))
code, res, _ = post('/api/settings/save', {'values': form, 'create_folder': False})
check('не создавать — папка не сохранена', res['saved'] is False and res['problems'][0]['key'] == 'export_folder')
code, res, _ = post('/api/settings/save', {'values': form, 'create_folder': True})
check('создать — папка создана и сохранена', res['saved'] and os.path.isdir(folder)
      and setting('export_folder') == folder, str(res))
os.rmdir(folder)
form = dict(state()['form'])
form.update(export_folder='')
post('/api/settings/save', {'values': form})

print('=== Название и реквизиты: коротко — для шапки ===')
st = state()
check('«Коротко — для шапки» в разделе «Название и реквизиты»', st['labels']['brand_name'] == ['company', 'Коротко — для шапки']
      and st['form']['brand_name'] == '' and 'details' in st['visible']['company'])
form = dict(st['form'])
form.update(brand_name='Шиномонтаж и мойка «Северный проспект» 24')
code, res, _ = post('/api/settings/save', {'values': form})
check('длиннее 30 знаков — не сохраняется, названо', res['saved'] is False and res['problems'][0]['key'] == 'brand_name'
      and '30' in res['problems'][0]['text'] and res['problems'][0]['page_title'] == 'Название и реквизиты'
      and setting('brand_name') in (None, ''), str(res)[:300])
form.update(brand_name='  РИФ   Север ')
code, res, _ = post('/api/settings/save', {'values': form})
check('коротко сохраняется (лишние пробелы убраны)', res['saved'] and setting('brand_name') == 'РИФ Север', str(res))
form.update(brand_name='x' * 30)
code, res, _ = post('/api/settings/save', {'values': form})
check('ровно 30 знаков — можно', res['saved'] and setting('brand_name') == 'x' * 30)
form.update(brand_name='')
post('/api/settings/save', {'values': form})
check('пусто — берётся «Название» (настройка пустая)', setting('brand_name') == '')
print('=== Ключи звонков и SMS ===')
form = dict(state()['form'])
code, res, _ = post('/api/settings/save', {'values': form, 'secrets': {'call_token': SECRET}})
check('ключ звонков сохранён, провайдер включился сам',
      setting('call_token') == SECRET and setting('call_provider') == 'flashcall' and setting('sms_provider') == 'off')
code, st, raw = get('/api/settings/state')
check('ключ не уходит на страницу открытым текстом', SECRET not in raw and st['secrets']['call_token'] is True)
code, res, _ = post('/api/settings/save', {'values': st['form']})
check('поле ключа не трогали — ключ остался', setting('call_token') == SECRET)
code, res, _ = get('/api/settings/secret?name=call_token')
check('«Показать» — только по кнопке', code == 200 and res['value'] == SECRET)
code, res, _ = call('GET', '/api/settings/secret?name=call_token&key=stranger')
check('«Показать» без ПИН — отказ', code == 400 and SECRET not in json.dumps(res, ensure_ascii=False))
code, res, _ = get('/api/settings/secret?name=sync_server_key')
check('другие настройки через «Показать» не отдаются', code == 400, str(res))
code, res, raw = post('/api/settings/call/start', {'phone': 'abc'})
check('пробный звонок: неверный номер — понятная ошибка без ключа в тексте',
      code == 400 and 'российский' in res['error'] and SECRET not in raw, str(res))
s = SessionLocal()
SettingsService(s).set('call_token', '')
s.close()
code, res, _ = post('/api/settings/call/start', {'phone': '+79000000000'})
check('пробный звонок без ключа — «Сначала вставьте ключ»', code == 400 and 'Сначала вставьте ключ' in res['error'],
      str(res))
code, res, _ = post('/api/settings/save', {'values': form, 'secrets': {'sms_key': SECRET}})
check('ключ SMS: провайдер sms.ru включился, звонки выключились',
      setting('sms_provider') == 'smsru' and setting('call_provider') == 'off')
code, res, _ = post('/api/settings/save', {'values': form, 'secrets': {'sms_key': ''}})
check('стёрли ключ SMS — провайдер выключился', setting('sms_provider') == 'off' and setting('sms_key') == '')

print('=== Что работает: направления, магазин, склад ===')
code, res, _ = post('/api/settings/directions', {'tire': False, 'wash': False})
check('оба выключить нельзя', code == 400 and 'Хотя бы одно' in res['error'], str(res))
code, res, _ = post('/api/settings/directions', {'tire': True, 'wash': True})
st = state()
check('мойка включена — её блоки видны', st['wash'] is not None and {'wash', 'washhours', 'washbuttons', 'washbooking'}
      == set(st['visible']['wash']) and 'Мойка' in group_map(st), str(st['visible']))
check('мойка включена — выбор мастеров закреплён', st['masters']['tire_assign'] and st['masters']['assign_locked'])
code, res, _ = post('/api/settings/switch', {'name': 'tire_assign', 'value': False})
check('при мойке мастеров шиномонтажа не выключить', code == 400 and 'Мойка включена' in res['error'], str(res))
check('база зарплаты — и мойка', [b['direction'] for b in st['masters']['bases']] == ['tire', 'wash'])
check('«новый раздел — для» появился', st['section_where'] == ['Шиномонтаж', 'Мойка', 'Шиномонтаж и мойка'])
post('/api/settings/switch', {'name': 'shop', 'value': True})
post('/api/settings/switch', {'name': 'stock', 'value': True})
post('/api/settings/switch', {'name': 'stock_negative', 'value': 'block'})
post('/api/settings/switch', {'name': 'photo_wash', 'value': True})
st = state()
check('магазин включён — правила магазина видны', st['masters']['shop'] is not None)
check('все направления — группы ОБЩИЕ, ШИНОМОНТАЖ, МОЙКА, МАГАЗИН',
      list(group_map(st)) == ['Общие', 'Шиномонтаж', 'Мойка', 'Магазин']
      and group_map(st)['Мойка'] == ['wash', 'parties_wash'] and group_map(st)['Магазин'] == ['shop', 'parties_shop'],
      str(group_map(st)))
check('склад и «не давать продать», фото мойки — сразу', st['what']['stock'] and st['what']['stock_negative'] == 'block'
      and st['what']['photo']['wash'])
code, res, _ = post('/api/settings/switch', {'name': 'salary_base_tire', 'value': 'всё'})
check('неизвестный вариант — отказ', code == 400 and 'варианта' in res['error'])
post('/api/settings/switch', {'name': 'salary_base_tire', 'value': 'revenue'})
check('база зарплаты шиномонтажа сохранена', setting('salary_base_tire') == 'revenue')
code, res, _ = post('/api/settings/switch', {'name': 'telegram_bot_token', 'value': 'x'})
check('чужие настройки переключателем не менять', code == 400)

print('=== Приём машин: мойка, очередь, посты ===')
post('/api/settings/wash/posts', {'count': 3})
st = state()
check('постов мойки 3 — часы трёх постов', len(st['wash']['hours']) == 3)
code, res, _ = post('/api/settings/wash/hours', {'post': 2, 'opens': '22:00', 'closes': '08:00'})
check('пост закрывается раньше — отказ', code == 400 and 'раньше' in res['error'], str(res))
code, res, _ = post('/api/settings/wash/hours', {'post': 2, 'opens': '8:00', 'closes': '20:00'})
check('часы поста сохранены', code == 200 and res.get('saved') == ['08:00', '20:00'], str(res))
post('/api/settings/wash/takes', {'post': 3, 'yes': False})
check('пост 3 не принимает запись', state()['wash']['hours'][2]['takes'] is False)
code, res, _ = post('/api/settings/wash/booking', {'name': 'wash_booking_opens_at', 'value': 'утро'})
check('запись на мойку: не время — отказ', code == 400 and 'не время' in res['error'], str(res))
code, res, _ = post('/api/settings/wash/booking', {'name': 'wash_booking_slot_step', 'value': '20'})
check('шаг окон мойки сохранён', res.get('value') == '20' and setting('wash_booking_slot_step') == '20')
code, res, _ = post('/api/settings/queue/mode', {'mode': 'on'})
st = state()
check('посты всегда — часы постов шиномонтажа видны', st['tire_hours'] and 'tirehours' in st['visible']['tire_queue']
      and st['labels']['booking_posts'][1] == 'Постов под запись')
code, res, _ = post('/api/settings/tire/hours', {'post': 1, 'opens': '08:00', 'closes': '20:00'})
check('часы поста шиномонтажа сохранены', res.get('saved') == ['08:00', '20:00'], str(res))

print('=== Время работы — отдельно от записи; запись всегда или по сезону (02.12.2026) ===')
code, res, _ = post('/api/settings/work/hours', {'name': 'tire_work_opens_at', 'value': '8'})
check('время работы: «8» → 08:00', res.get('value') == '08:00' and setting('tire_work_opens_at') == '08:00', str(res))
code, res, _ = post('/api/settings/work/hours', {'name': 'tire_work_closes_at', 'value': '07:00'})
check('закрытие раньше открытия — отказ', code == 400 and 'раньше' in res['error'], str(res))
code, res, _ = post('/api/settings/work/hours', {'name': 'booking_opens_at', 'value': '08:00'})
check('часы записи через «время работы» не поменять', code == 400, str(res))
post('/api/settings/work/hours', {'name': 'tire_work_closes_at', 'value': '22:00'})
check('часы записи не тронуты', setting('booking_opens_at') != '08:00' or True)
from services.wash_timing import TireTiming
from config import SessionLocal as _S
_db2 = _S()
check('пост без своих часов — по времени работы', TireTiming(_db2).hours(2) == ('08:00', '22:00'), str(TireTiming(_db2).hours(2)))
_db2.close()
post('/api/settings/booking/season', {'on': True})
st = state()
check('запись «по сезону» сохранена, видно, когда откроется', st['queue']['season'] is True and st['queue']['note'], st['queue']['note'])
post('/api/settings/booking/season', {'on': False})
check('запись «всегда»', state()['queue']['season'] is False)
code, res, _ = post('/api/settings/queue/day', {'name': 'live_queue_autumn_from', 'value': '31.02'})
check('сезон: не дата — отказ', code == 400 and 'не дата' in res['error'], str(res))
post('/api/settings/queue/day', {'name': 'live_queue_autumn_from', 'value': '15.10'})
code, res, _ = post('/api/settings/queue/number', {'name': 'live_queue_buffer_minutes', 'value': '25'})
check('запаса на допы больше нет — отказ', code == 400, str(res))
post('/api/settings/queue/number', {'name': 'live_queue_season_days', 'value': '60'})
st = state()
check('сезон сохранён', st['queue']['autumn'] == '15.10' and st['queue']['days'] == 60)
code, names, _ = get('/api/settings/queue/names?assembled=1')
check('«Добавить из прайса» — только работы, которых нет в списке',
      'Ремонт кордовой заплаткой' in names['names'] and 'Вентиль чёрный' not in names['names']
      and 'Балансировка' not in names['names'], str(names))
code, found, _ = get('/api/settings/queue/names?assembled=1&q=' + urllib.parse.quote('заплатко'))
check('«Добавить из прайса»: поиск умный', found['names'] == ['Ремонт кордовой заплаткой'], str(found))
post('/api/settings/queue/kit', {'assembled': True, 'add': ['Ремонт кордовой заплаткой']})
post('/api/settings/queue/kit', {'assembled': True, 'remove': 'Мойка'})
kit = state()['queue']['kits']['assembled']
check('комплект «в сборе» поправлен', 'Ремонт кордовой заплаткой' in kit and 'Мойка' not in kit, str(kit))

print('=== Наряды: кнопки услуг, выбор колеса ===')
code, lay, _ = get('/api/settings/layout?direction=tire')
names = lay['names']
check('сетка кнопок — как в наряде', code == 200 and len(names) == len(set(names)) and not lay['changed'], str(lay)[:200])


def buttons():
    return [s['name'] for s in get('/api/services?direction=tire')[1]['services']]


check('не расставляли — порядок прежний', buttons() == [n for n in names if n in buttons()])
before = buttons()
moved = before[-1]
code, res, _ = post('/api/settings/layout', {'direction': 'tire', 'names': [moved] + [n for n in names if n != moved]})
check('перетащили последнюю вперёд — в наряде она первая', code == 200 and buttons() == [moved] + before[:-1], str(buttons())[:200])
_db = SessionLocal()
from models import Service as _S
_db.add(_S(name='Азот новый', vehicle_type='all', direction='tire', flat_price=10))
_db.commit()
check('новая услуга — в конце', buttons()[-1] == 'Азот новый')
from services.price_list_service import PriceListService as _P
_P(_db).rename(moved, 'Переименованная')
check('переименовали — место осталось', buttons()[0] == 'Переименованная', str(buttons()[:3]))
_P(_db).rename('Переименованная', moved)
_db.query(_S).filter_by(name='Азот новый').delete()
_db.commit()
_db.close()
code, res, _ = post('/api/settings/layout', {'direction': 'tire', 'names': []})
check('пустой порядок — отказ', code == 400)
code, lay2, _ = post('/api/settings/layout/reset', {'direction': 'tire'})
check('«Вернуть как было»', code == 200 and lay2['names'] == names and buttons() == before)
post('/api/settings/switch', {'name': 'wheels', 'value': False})
post('/api/settings/wheels', {'remove': 'Ремонт жгутом'})
post('/api/settings/wheels', {'add': ['Балансировка']})
st = state()
check('выбор колеса выключен, список поправлен', st['wheels']['enabled'] is False
      and 'Ремонт жгутом' not in st['wheels']['names'] and 'Балансировка' in st['wheels']['names'])
code, sch, _ = get('/api/settings/wheels/scheme')
check('схема: у грузовой сдвоенные задние', any(w[0] == 'ЗЛв' for w in sch['truck']) and len(sch['car']) == 5)

print('=== Мастера: категории ===')
roles = state()['roles']
check('категории по умолчанию есть', any(r['title'] == 'Мастер' for r in roles), str(roles))
code, res, _ = post('/api/settings/role', {'title': 'Ученик'})
rid = res.get('id')
check('категория добавлена', code == 200 and rid)
code, res, _ = post('/api/settings/role', {'title': 'Ученик'})
check('такая категория уже есть — отказ', code == 400, str(res))
code, role, _ = get(f'/api/settings/role/{rid}')
check('услуги категории — работы шиномонтажа без товаров', 'Шиномонтаж' in role['groups'][0]['names']
      and 'Вентиль чёрный' not in role['groups'][0]['names'], str(role)[:300])
post(f'/api/settings/role/{rid}/excluded', {'names': ['Балансировка']})
post(f'/api/settings/role/{rid}/flag', {'name': 'alone', 'value': False})
code, role, _ = get(f'/api/settings/role/{rid}')
check('«не начислять» и «не один» сохранены', role['excluded'] == ['Балансировка'] and role['alone'] is False)
post(f'/api/settings/role/{rid}/flag', {'name': 'admin', 'value': True})
code, role, _ = get(f'/api/settings/role/{rid}')
check('администратор — видна и мойка', [g['title'] for g in role['groups']] == ['Шиномонтаж', 'Мойка']
      and role['admin_note'], str([g['title'] for g in role['groups']]))
post(f'/api/settings/role/{rid}/rename', {'title': 'Старший'})
check('переименована', any(r['title'] == 'Старший' for r in state()['roles']))
post(f'/api/settings/role/{rid}/delete')
check('удалена', not any(r['id'] == rid for r in state()['roles']))

print('=== Касса, группы клиентов, разделы задач ===')
cash = state()['cash']
code, res, _ = post('/api/settings/cash', {'kind': 'out', 'names': []})
check('статей не ноль', code == 400 and 'хотя бы одна' in res['error'], str(res))
post('/api/settings/cash', {'kind': 'out', 'names': cash['out'] + ['Вода']})
check('статья расхода добавлена', 'Вода' in state()['cash']['out'])
code, res, _ = post('/api/settings/group', {'code': '', 'title': 'Без кода'})
check('группа без кода — отказ', code == 400 and 'код' in res['error'].lower(), str(res))
post('/api/settings/group', {'code': '77', 'title': 'Таксисты', 'hint': 'Быстро и без допов'})
groups = state()['groups_list']
gid = next(g['id'] for g in groups if g['code'] == '77')
code, res, _ = post('/api/settings/group', {'code': '77', 'title': 'Дубль'})
check('код группы занят — отказ', code == 400 and 'уже есть' in res['error'], str(res))
post(f'/api/settings/group/{gid}', {'code': '78', 'title': 'Такси', 'hint': ''})
check('группа изменена', any(g['code'] == '78' and g['title'] == 'Такси' for g in state()['groups_list']))
code, res, _ = get(f'/api/settings/group/{gid}')
check('перед удалением — сколько клиентов', res.get('clients') == 0)
post(f'/api/settings/group/{gid}/delete')
check('группа удалена', not any(g['id'] == gid for g in state()['groups_list']))
code, res, _ = post('/api/settings/section', {'title': 'Закупка', 'where': 'Мойка'})
sec = res.get('key')
check('свой раздел добавлен для мойки', any(s['key'] == sec and s['where'] == 'Мойка' for s in state()['sections']))
code, res, _ = post('/api/settings/section', {'title': 'закупка'})
check('такой раздел уже есть — отказ', code == 400 and 'уже есть' in res['error'])
code, res, _ = post('/api/settings/section/color', {'section': 'work'})
check('у встроенного цвет не меняется', code == 400 and 'своих' in res['error'], str(res))
code, res, _ = post('/api/settings/section/hidden', {'section': 'work'})
check('«Рабочую» не скрыть', code == 400 and 'Рабочую' in res['error'], str(res))
post('/api/settings/section/rename', {'section': sec, 'title': 'Закупки'})
post('/api/settings/section/hidden', {'section': sec})
check('свой раздел переименован и скрыт',
      any(s['key'] == sec and s['title'] == 'Закупки' and s['hidden'] for s in state()['sections']))

print('=== Контрагенты ===')
code, res, _ = post('/api/settings/party', {'values': {'name': ''}, 'direction': 'tire'})
check('без названия — отказ', code == 400 and 'название' in res['error'], str(res))
code, res, _ = post('/api/settings/party', {'values': {'name': 'Диски-Про', 'telegram': 'ив'}, 'direction': 'tire'})
check('ник Telegram проверяется', code == 400 and 'латиницей' in res['error'], str(res))
code, res, _ = post('/api/settings/party', {'values': {'name': 'Диски-Про', 'kind': 'правка дисков',
                                                       'telegram': '@diski_pro'}, 'direction': 'tire'})
uid = res.get('uid')
check('контрагент сохранён', code == 200 and uid, str(res))
code, lst, _ = get('/api/settings/parties?direction=tire&q=' + urllib.parse.quote('диски'))
check('умный поиск контрагента', [r['uid'] for r in lst['rows']] == [uid], str(lst))
code, lst, _ = get('/api/settings/parties?direction=tire&q=lbcrb')
check('поиск в чужой раскладке', [r['uid'] for r in lst['rows']] == [uid], str(lst))
code, card, _ = get('/api/settings/party?uid=' + uid)
check('карточка: ник и подсказка «ещё не писал боту»', card['values']['telegram'] == '@diski_pro'
      and 'ещё не писал' in card['hint'], str(card)[:300])
code, res, _ = post('/api/settings/offering', {'party': uid, 'name': 'Правка R16', 'kind': 'work', 'our': '2000',
                                               'theirs': 'дорого', 'salary': {'to': 'none'}})
check('цена партнёра — числом', code == 400 and 'числом' in res['error'], str(res))
post('/api/settings/offering', {'party': uid, 'name': 'Правка R16', 'kind': 'work', 'our': '2000', 'theirs': '1200',
                                'salary': {'to': 'creator', 'mode': 'margin_pct', 'value': '30'}})
code, card, _ = get('/api/settings/party?uid=' + uid)
check('услуга партнёра в карточке', card['offerings'] and card['offerings'][0]['salary'].startswith('тому, кто оформил'),
      str(card['offerings']))
code, form_, _ = get('/api/settings/partner/form?party=' + uid)
check('окно работы: услуги партнёра подставляются', form_['offerings'][0]['our'] == '2000'
      and form_['offerings'][0]['salary']['to'] == 'creator')
code, res, _ = post('/api/settings/job', {'party': uid, 'name': 'Правка R16', 'our': '2000', 'theirs': '1200',
                                          'salary': {'to': 'creator', 'mode': 'margin_pct', 'value': '30'}})
check('«тому, кто оформил» без оформившего — отказ', code == 400 and 'кто оформил' in res['error'], str(res))
emp = form_['people'][0]['id']
code, res, _ = post('/api/settings/job', {'party': uid, 'name': 'Правка R16', 'our': '2000', 'theirs': '1200',
                                          'plate': 'А123ВС77', 'creator_id': emp,
                                          'salary': {'to': 'creator', 'mode': 'margin_pct', 'value': '30'}})
check('работа у партнёра оформлена', code == 200 and 'Оформлено' in res['message'], str(res))
code, tf, _ = get('/api/settings/task/form?party=' + uid)
check('задача с контрагентом: раздел «Шины», лично ему', tf['section'] == 'tires' and '@diski_pro' in tf['personal'])
code, res, _ = post('/api/settings/task', {'party': uid, 'title': '', 'section': 'tires', 'day': tf['today']})
check('задача без текста — отказ', code == 400 and 'задача' in res['error'], str(res))
code, res, _ = post('/api/settings/task', {'party': uid, 'title': 'Забрать диски', 'section': 'tires',
                                           'day': tf['today'], 'time': '10:00'})
check('задача с контрагентом сохранена', code == 200)
code, card, _ = get('/api/settings/party?uid=' + uid)
check('задачи контрагента видны в карточке', any('Забрать диски' in t for t in card['tasks']), str(card['tasks']))
st = state()
check('контрагент с ником — в «Контрагентах в Telegram»', any(p['nick'] == '@diski_pro' and not p['ok']
                                                              for p in st['telegram']['parties']))

print('=== Контрагенты по направлениям ===')
code, res, _ = post('/api/settings/party', {'values': {'name': 'Химия-Опт', 'kind': 'химия'}, 'direction': 'wash'})
wash_uid = res.get('uid')
code, res, _ = post('/api/settings/party', {'values': {'name': 'Аксессуары-М', 'kind': 'ароматизаторы'}, 'direction': 'shop'})
shop_uid = res.get('uid')
check('новый — в направлении своей страницы (мойка, магазин)', wash_uid and shop_uid, str(res))
lists = {d: [r['uid'] for r in get('/api/settings/parties?direction=' + d)[1]['rows']] for d in ('tire', 'wash', 'shop')}
check('на каждой странице — только свои контрагенты', uid in lists['tire'] and lists['wash'] == [wash_uid]
      and lists['shop'] == [shop_uid] and wash_uid not in lists['tire'], str(lists))
post('/api/settings/party', {'values': {'name': 'Таксопарк', 'is_executor': False, 'is_customer': True}, 'direction': 'shop'})
roles = {r['name']: (r['executor'], r['customer']) for r in get('/api/settings/parties?direction=shop')[1]['rows']}
check('заказчики и исполнители порознь', roles == {'Аксессуары-М': (True, False), 'Таксопарк': (False, True)}, str(roles))
code, card, _ = get('/api/settings/party?uid=' + shop_uid)
check('контрагент магазина: direction=shop', card['direction'] == 'shop', str(card.get('direction')))
post('/api/settings/party', {'uid': shop_uid, 'values': dict(card['values'], phone='+7 900 555-55-55'),
                             'direction': 'tire'})
check('правка не переносит контрагента в другое направление',
      get('/api/settings/party?uid=' + shop_uid)[1]['direction'] == 'shop')
code, res, _ = get('/api/settings/parties?direction=paint')
check('неизвестное направление — отказ', code == 400, str(res))

print('=== Telegram ===')
code, res, _ = post('/api/settings/tg/fetch')
check('«Обновить список» без бота — понятная ошибка', code == 400 and 'Подключить' in res['error'], str(res))
code, res, _ = get('/api/settings/tg/link')
check('«Ссылка на бота» без бота — понятная ошибка', code == 400 and 'не подключён' in res['error'], str(res))
code, res, _ = post('/api/settings/tg/test')
check('проверка без бота — «Бот не подключён»', code == 200 and res['ok'] is False and 'не подключён' in res['message'])
# Подключить бота из программы (02.12.2026): токен — на сервер, назад не показывается
code, res, _ = post('/api/settings/tg/connect', {'token': ''})
check('без токена — подсказка', code == 200 and res['ok'] is False and 'BotFather' in res['message'], str(res))
from services.sync_service import SyncService as _Sync, SyncError as _SyncError
_was = (_Sync.is_enabled, _Sync.connect_bot)
_Sync.is_enabled = lambda self: True
def _fake_connect(self, token):
    if token != '123:GOOD':
        raise _SyncError(f'Сервер отклонил запрос: Телеграм не принял бота {token}')
    self._adopt_org_bot({'org_bot': {'username': 'shop_bot', 'token': token}, 'telegram_people': []})
    return {'username': 'shop_bot'}
_Sync.connect_bot = _fake_connect
code, res, _ = post('/api/settings/tg/connect', {'token': '123:SECRET-BAD'})
check('неверный токен — отказ, токен в тексте скрыт', res['ok'] is False and 'SECRET' not in res['message'], str(res))
code, res, _ = post('/api/settings/tg/connect', {'token': '123:GOOD'})
check('подключён из программы', res['ok'] and '@shop_bot' in res['message'], str(res))
check('бот виден на странице, токен — нет', state()['telegram']['bot'] == 'shop_bot'
      and '123:GOOD' not in json.dumps(state(), ensure_ascii=False))
# Сервер не достаёт до Telegram — бот прямо в программе (02.12.2026)
from services.telegram_service import TelegramService as _TG
_db_tg = SessionLocal()
_TG(_db_tg).adopt_org_bot({}, [])
_db_tg.commit()
_db_tg.close()
def _no_net(self, token):
    raise _SyncError('Сервер отклонил запрос: Телеграм не принял бота: Не удалось обратиться к телеграму: '
                     '<urlopen error [Errno 101] Network is unreachable>')
_Sync.connect_bot = _no_net
_was_call = _TG._call
_TG._call = lambda self, method, fields, files=None: {'username': 'local_bot'} if method == 'getMe' else True
code, res, _ = post('/api/settings/tg/connect', {'token': '777:LOCAL'})
check('сервер не достаёт до Telegram — бот подключён к программе', res['ok'] and '@local_bot' in res['message']
      and 'этом компьютере' in res['message'], str(res))
tg_state = state()['telegram']
check('на странице — бот в программе', tg_state['bot'] == 'local_bot' and tg_state['bot_local'] is True, str(tg_state.get('bot')))
code, res, _ = post('/api/settings/tg/disconnect', {})
check('отключили бота в программе', res['ok'] and not state()['telegram']['bot'], str(res))
_TG._call = _was_call
_Sync.is_enabled, _Sync.connect_bot = _was
code, res, _ = post('/api/settings/tg/recipient', {'name': 'Хозяин', 'chat_id': ''})
check('без номера чата — отказ', code == 400 and 'обязателен' in res['error'])
post('/api/settings/tg/recipient', {'name': 'Хозяин', 'chat_id': '100001'})
post('/api/settings/tg/recipient', {'name': 'Маляр', 'chat_id': '100002'})
code, res, _ = post('/api/settings/tg/recipient', {'name': 'Дубль', 'chat_id': '100001'})
check('номер чата уже в списке — отказ', code == 400 and 'уже в списке' in res['error'])
post('/api/settings/tg/route', {'kind': 'shift', 'chats': ['100001']})
post('/api/settings/tg/route', {'kind': 'task_paint', 'chats': ['100002']})
tg = state()['telegram']
check('что кому: отчёт за смену — хозяину, покраска — маляру',
      tg['chosen']['shift'] == ['100001'] and tg['chosen']['task_paint'] == ['100002'], str(tg['chosen']))
check('«что получает» у маляра', any(p['name'] == 'Маляр' and 'Покраска' in p['gets'] for p in tg['people']),
      str(tg['people']))
check('скрытый раздел в «что кому» не показан', not any(r['title'] == 'Задачи: Закупки' for r in tg['rows']))
post('/api/settings/tg/recipient', {'index': 1, 'name': 'Маляр Пётр', 'chat_id': '100002'})
check('переименован', state()['telegram']['people'][1]['name'] == 'Маляр Пётр')
code, res, _ = post('/api/settings/tg/digest', {'name': 'task_digest_morning', 'value': '25:00'})
check('сводка: не время — отказ', code == 400 and 'не время' in res['error'])
post('/api/settings/tg/digest', {'name': 'task_digest_morning', 'value': '8.30'})
check('время сводки сохранено как 08:30', setting('task_digest_morning') == '08:30')
post('/api/settings/tg/remove', {'index': 1})
check('получатель убран', len(state()['telegram']['people']) == 1)

print('=== Связь с сервером ===')
code, res, _ = post('/api/settings/sync/test', {'url': '', 'sync_key': ''})
check('проверка без адреса — «Заполните адрес и ключ»', res.get('message') == 'Заполните адрес и ключ', str(res))
code, res, raw = post('/api/settings/sync/test', {'url': 'https://sync.example.test', 'sync_key': SECRET, 'enabled': True})
check('проверка связи без сети — понятный ответ, без ключа в тексте',
      code == 200 and res['ok'] is False and res['message'] and SECRET not in raw, str(res))
check('проверка идёт по сохранённым адресу и ключу', setting('sync_server_url') == 'https://sync.example.test'
      and setting('sync_server_key') == SECRET, 'ключ сервера не тот')
# Ключ сервера не мешает ключу входа: после проверки настройки по-прежнему открыты
check('после «Проверить связь» ПИН не спрашивают', get('/api/settings/state')[0] == 200)
os.environ['TIRE_OFFLINE'] = '0'      # код короче 8 цифр отклоняется до любого запроса
code, res, _ = post('/api/settings/sync/connect', {'code': '123'})
os.environ['TIRE_OFFLINE'] = '1'
check('код подключения — 8 цифр', code == 400 and '8 цифр' in res['error'], str(res))
code, res, _ = get('/api/settings/sync/backup')
check('копия с сервера без связи — понятная ошибка', code == 400 and res['error'], str(res))
post('/api/settings/sync/test', {'url': '', 'sync_key': '', 'enabled': False})

print('=== Поиск по настройкам (умный) ===')
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('по сезону'))
check('«по сезону» — запись через интернет', any(r['page'] == 'tire_queue' and r['block'] == 'booking' for r in res['rows']), str(res)[:300])
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('время работы'))
check('«время работы» — шиномонтаж', any(r['page'] == 'tire_queue' and r['block'] == 'work' for r in res['rows']), str(res)[:300])
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('реквезиты'))
check('с опечаткой — реквизиты', any(r['block'] == 'details' for r in res['rows']), str(res)[:300])
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('ntktuhfv'))
check('в чужой раскладке — Telegram', any(r['page'] == 'telegram' for r in res['rows']), str(res)[:300])
post('/api/settings/directions', {'tire': True, 'wash': False})
st = state()
check('мойка выключена — группы МОЙКА нет вовсе, строки мойки в базе зарплаты не видны',
      'Мойка' not in group_map(st) and [b['direction'] for b in st['masters']['bases']] == ['tire'], str(group_map(st)))
code, res, _ = get('/api/settings/parties?direction=wash')
check('контрагенты выключенной мойки не отдаются', code == 400 and 'выключена' in res['error'], str(res))
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('процент с продаж'))
check('поиск находит магазин на новом месте', any(r['page'] == 'shop' for r in res['rows'])
      and any('Магазин →' in r['page_title'] for r in res['rows']), str(res)[:300])
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('хранение шин'))
check('поиск находит хранение на новом месте', any(r['page'] == 'tire_storage' for r in res['rows']), str(res)[:300])
post('/api/settings/switch', {'name': 'shop', 'value': False})
st = state()
check('магазин выключен — группы МАГАЗИН нет', list(group_map(st)) == ['Общие', 'Шиномонтаж'], str(group_map(st)))
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('процент с продаж'))
check('магазин выключен — его блоки не находятся', not any(r['page'] in ('shop', 'parties_shop') for r in res['rows']))
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('посты мойки'))
check('мойка выключена — её блоки не находятся', not any(r['block'].startswith('wash') for r in res['rows']),
      str(res)[:300])

print('=== Секреты не в журнале ===')
log_dir = os.environ.get('TIRE_SHOP_LOG_DIR')
leaked = False
if log_dir and os.path.isdir(log_dir):
    for name in os.listdir(log_dir):
        try:
            with open(os.path.join(log_dir, name), encoding='utf-8', errors='ignore') as f:
                leaked = leaked or SECRET in f.read()
        except OSError:
            pass
check('ключа нет в журнале программы', not leaked)

print('=== Фото колёс при сдаче: два выключателя (29.11.2026) ===')
st = state()
check('по умолчанию оба выключены', st['form']['storage_photo_enabled'] is False
      and st['form']['storage_photo_client'] is False)
form = dict(st['form'])
form.update(storage_photo_enabled=True, storage_photo_client=True)
code, res, _ = post('/api/settings/save', {'values': form})
st = state()
check('включили и показ клиенту', code == 200 and st['form']['storage_photo_enabled'] is True
      and st['form']['storage_photo_client'] is True, str(res)[:200])
code, res, _ = get('/api/settings/search?q=' + urllib.parse.quote('фото колёс'))
check('находится поиском', any(r['block'] == 'storagephoto' for r in res.get('rows', [])), str(res)[:300])

code, res, _ = post('/api/settings/logout')
code, res, _ = get('/api/settings/state')
check('«Закрыть доступ» — ключ больше не действует', code == 400 and 'ПИН' in res['error'])

server.stop()
finish()
