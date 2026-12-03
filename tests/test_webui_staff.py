"""
Новый вид, раздел «Сотрудники» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/employees_tab.py и
его окна):

  · смена: открыть (посты, наличные в кассе — обязательно), закрыть только
    с пересчётом кассы; не сошлось — нужна причина; итоги по людям;
  · кто на смене: «Начать / Закончить смену» по номеру, без смены — нельзя;
    съёмщик один не стоит; зарплата за смену с разбором по нарядам;
  · новый сотрудник: номер, имя, категория, администратор с процентом;
  · правки: имя, категория и ставка (по PIN), ПИН для телефона, партнёры,
    «мастера видят свой заработок» (по PIN);
  · зарплата за период по сменам, выдача (аванс — отдельным «да»), история
    и отмена выплаты, ведомость в файл;
  · посты мойки на день; категории мастеров;
  · без ключа — нет доступа; страница и пункт меню.
"""
import json
import os
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_staff')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Employee, SalaryPayout, Shift
from models.cash import CashOrder
from services import OrderService, SalaryService, directions
from services.employee_role_service import EmployeeRoleService
from services.live_queue_service import LiveQueueService
from services.settings_service import SettingsService
from services.wash_timing import WashTiming

init_db()
db = SessionLocal()
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=2000))
db.add(Service(name='Правка диска', vehicle_type='car', price_r16=1000))
db.commit()
LiveQueueService(db).set_mode('on')   # с постами: при открытии спрашиваем их число
# Выгрузки — во временную папку, не в exports рядом с программой
import tempfile
EXPORTS = os.path.join(tempfile.gettempdir(), 'tire_shop_test_webui_staff_exports')
os.makedirs(EXPORTS, exist_ok=True)
SettingsService(db).set('export_folder', EXPORTS)

from webui import server, staff_api
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]
changes = []
staff_api.on_changed = changes.append


def call(method, path, body=None, key=token):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def people():
    return {p['id']: p for p in call('GET', '/api/people')[1]['employees']}


print('=== Страница и меню ===')
page = urllib.request.urlopen(base + '/staff').read().decode('utf-8')
check('страница «Сотрудники» отдаётся', '<title>Сотрудники' in page)
# «Зарплата за смену» играет свою запись владельца (03.12.2026)
sound = urllib.request.urlopen(base + '/salary.mp3')
check('звук «Зарплата!» отдаётся как mp3', sound.headers['Content-Type'] == 'audio/mpeg' and len(sound.read()) > 10000)
js = urllib.request.urlopen(base + '/staff.js').read().decode('utf-8')
check('«Зарплата за смену» играет звук', "playSound('salary.mp3'" in js)
code, nav = call('GET', '/api/pages')
check('в меню «Сотрудники» ведёт на новый вид',
      any(s['title'] == 'Сотрудники' and s['path'] == '/staff' for s in nav['sections']), str(nav)[:300])
code, board = call('GET', '/api/staff')
check('«кто на смене» для нарядов (/api/staff) не перекрыт', code == 200 and 'people' in board, str(board)[:200])

print('\n=== Пусто, смена не открыта ===')
code, data = call('GET', '/api/people')
check('смены нет — «Смена не открыта», никого', code == 200 and not data['shift']['open']
      and data['shift']['text'] == 'Смена не открыта' and data['employees'] == [] and data['on_shift'] == [], str(data)[:300])
check('категории для нового: Мастер, съёмщик, Администратор',
      [r['title'] for r in data['roles']][:3] == ['Мастер', 'Сезонный мастер', 'Сезонный съёмщик']
      and any(r['is_admin'] for r in data['roles']), str(data['roles']))
check('период зарплаты — месяц до сегодня', data['period']['to'] == _NOON.date().isoformat(), str(data['period']))

print('\n=== Новый сотрудник ===')
roles = {r['title']: r['id'] for r in data['roles']}
code, res = call('POST', '/api/people', {'id': 'abc', 'name': 'Иван'})
check('номер буквами — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/people', {'id': 1, 'name': 'Иван', 'role_id': roles['Мастер']})
check('мастер заведён', code == 200 and res['message'] == 'Сотрудник 1 зарегистрирован', str(res))
code, res = call('POST', '/api/people', {'id': 1, 'name': 'Ещё'})
check('тот же номер — «уже существует»', code == 400 and 'уже существует' in res['error'], str(res))
code, res = call('POST', '/api/people', {'id': 2, 'name': 'Пётр', 'role_id': roles['Сезонный съёмщик']})
check('съёмщик заведён', code == 200, str(res))
code, res = call('POST', '/api/people', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': ''})
check('администратор без процента — «Укажите процент»', code == 400 and 'процент' in res['error'], str(res))
code, res = call('POST', '/api/people', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': '150'})
check('процент больше 100 — нельзя', code == 400 and '100' in res['error'], str(res))
code, res = call('POST', '/api/people', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': '5,5'})
check('администратор с 5,5% от выручки', code == 200 and '5.5% от выручки' in res['message'], str(res))
rows = people()
check('в списке: имя, категория, ставка, телефон, дата',
      rows[1]['role'] == 'Мастер' and rows[1]['percent'] == '40.0' and rows[1]['phone'] == '—'
      and rows[2]['role'] == 'Сезонный съёмщик' and rows[3]['role'] == 'Администратор'
      and 'админ 5.5 со всего' in rows[3]['percent'] and rows[1]['created'] == _NOON.strftime('%d.%m.%Y'), str(rows))
check('о правках узнаёт основное окно', 'staff' in changes, str(changes))

print('\n=== Кто на смене: без открытой смены нельзя ===')
code, res = call('POST', '/api/people/work/start', {'id': 1})
check('«Начать смену» без смены — «Сначала откройте смену»', code == 400 and 'откройте смену' in res['error'], str(res))
code, res = call('GET', '/api/people/shift/salary')
check('зарплата за смену без смены — «Нет открытой смены»', code == 400 and res['error'] == 'Нет открытой смены', str(res))
code, res = call('GET', '/api/people/shift/close')
check('закрыть без смены — «Нет открытой смены»', code == 400 and res['error'] == 'Нет открытой смены', str(res))

print('\n=== Открыть смену ===')
code, form = call('GET', '/api/people/shift/open')
check('окно открытия: посты по умолчанию, касса пустая (прошлой смены не было)',
      code == 200 and [p['key'] for p in form['posts']] == ['tire'] and form['cash'] == '' and form['hint'] is None, str(form))
code, res = call('POST', '/api/people/shift/open', {'posts': 2, 'cash': ''})
check('без наличных — не открыть', code == 400 and 'наличных' in res['error'], str(res))
code, res = call('POST', '/api/people/shift/open', {'posts': 2, 'cash': 'много'})
check('наличные буквами — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/people/shift/open', {'posts': 0, 'cash': '5000'})
check('ноль постов — нельзя', code == 400 and 'от 1 до 20' in res['error'], str(res))
code, res = call('POST', '/api/people/shift/open', {'posts': 3, 'cash': '5 000'})
check('смена открыта: постов 3, в кассе 5 000', code == 200 and res['message'].endswith('открыта')
      and 'Постов: 3' in res['lines'] and 'В кассе: 5 000 ₽' in res['lines'], str(res))
code, res = call('POST', '/api/people/shift/open', {'posts': 3, 'cash': '5000'})
check('вторую не открыть', code == 400 and 'Уже есть открытая смена' in res['error'], str(res))
code, data = call('GET', '/api/people')
check('статус: «Смена открыта … · постов: 3»', data['shift']['open'] and data['shift']['text'].startswith('Смена открыта: ')
      and data['shift']['text'].endswith('· постов: 3') and '(работает 0ч 0м)' in data['shift']['text'], data['shift']['text'])
SHIFT = data['shift']['id']

print('\n=== Начать и закончить смену ===')
code, res = call('POST', '/api/people/work/start', {'id': 2})
check('съёмщик один не встаёт — «Сначала на смену встаёт мастер»', code == 400 and 'мастер' in res['error'], str(res))
code, res = call('POST', '/api/people/work/start', {'id': 1})
check('мастер начал смену', code == 200 and res['message'] == 'Смена начата для сотрудника 1', str(res))
code, res = call('POST', '/api/people/work/start', {'id': 1})
check('второй раз — «уже есть открытая смена»', code == 400 and 'уже есть' in res['error'], str(res))
code, res = call('POST', '/api/people/work/start', {'id': 2})
check('теперь съёмщик встаёт', code == 200, str(res))
code, res = call('POST', '/api/people/work/start', {'id': 99})
check('чужой номер — «не найден»', code == 400 and 'не найден' in res['error'], str(res))
code, res = call('POST', '/api/people/work/start', {'id': ''})
check('пустой номер — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/people/work/end', {'id': 1})
check('последний мастер не уходит, пока съёмщик на смене', code == 400 and 'без мастера' in res['error'], str(res))
code, data = call('GET', '/api/people')
check('на смене двое, с 12:00', [p['id'] for p in data['on_shift']] == [1, 2]
      and data['on_shift'][0]['since'] == '12:00' and data['on_shift'][0]['title'] == 'Иван (№1)', str(data['on_shift']))

print('\n=== Наряды: зарплата за смену ===')
orders, salary_service = OrderService(db), SalaryService(db)
for plate, svc in (('А100АА77', 1), ('В200ВВ77', 2)):
    o = orders.create_order(plate, 'R16', 'car', create_client=False)
    orders.add_service_to_order(o.id, svc)
    orders.set_order_masters(o.id, [1])
    salary_service.process_payment(o.id, 'cash', orders.calculate_total(o.id))
code, r = call('GET', '/api/people/shift/salary')
ivan = next(p for p in r['people'] if p['title'] == 'Иван (№1)')
check('за смену: Иван — 2 наряда, 1 200 ₽; итог', code == 200 and ivan['count'] == 2 and ivan['salary'] == '1 200 ₽'
      and ivan['orders'][0]['plate'] == 'А100АА77' and r['total'] == 'Всего начислено: 1 200 ₽'
      and r['info'].startswith('Смена: '), str(r))
check('звук «Зарплата!» по умолчанию включён', r.get('sound') is True)
_db_snd = SessionLocal()
SettingsService(_db_snd).set('salary_sound', '0')
_db_snd.close()
check('выключили — звука нет', call('GET', '/api/people/shift/salary')[1].get('sound') is False)
_db_snd = SessionLocal()
SettingsService(_db_snd).set('salary_sound', '1')
_db_snd.close()

print('\n=== Правки сотрудника ===')
code, res = call('POST', '/api/people/1/name', {'name': '  Иван Петров '})
check('имя поправлено', code == 200 and people()[1]['name'] == 'Иван Петров', str(res))
code, res = call('POST', '/api/people/99/name', {'name': 'X'})
check('имя чужому — «не найден»', code == 400 and 'не найден' in res['error'], str(res))

code, form = call('GET', '/api/people/2/role')
check('окно категории: текущая и пояснения', form['current'] == roles['Сезонный съёмщик']
      and any('один на смене не стоит' in r['note'] for r in form['roles'])
      and any(r['note'] == 'начисляется со всех услуг' for r in form['roles']), str(form))
code, res = call('POST', '/api/people/2/role', {'role_id': roles['Мастер'], 'pin': '1111'})
check('категория с неверным PIN — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', '/api/people/2/role', {'role_id': roles['Мастер'], 'pin': ''})
check('категория без PIN — «Введите PIN»', code == 400 and 'PIN' in res['error'], str(res))
code, res = call('POST', '/api/people/2/role', {'role_id': roles['Мастер'], 'pin': '0000'})
check('категория сменена по PIN', code == 200 and people()[2]['role'] == 'Мастер', str(res))

code, form = call('GET', '/api/people/3/rate')
check('ставки администратора: шиномонтаж и админ', [c['key'] for c in form['choices']] == ['tire', 'admin']
      and form['choices'][1]['value'] == '5.5', str(form))
code, res = call('POST', '/api/people/1/rate', {'direction': 'tire', 'percent': '45', 'pin': '9999'})
check('ставка с неверным PIN — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', '/api/people/1/rate', {'direction': 'tire', 'percent': '120', 'pin': '0000'})
check('ставка 120% — нельзя', code == 400 and '100' in res['error'], str(res))
code, res = call('POST', '/api/people/1/rate', {'direction': 'admin', 'percent': '10', 'pin': '0000'})
check('ставка админа у мастера — не бывает', code == 400 and 'ставку' in res['error'], str(res))
code, res = call('POST', '/api/people/1/rate', {'direction': 'tire', 'percent': '45,5', 'pin': '0000'})
check('ставка 45,5% по PIN', code == 200 and people()[1]['percent'] == '45.5', str(res))

code, res = call('POST', '/api/people/1/phone-pin', {'phone_pin': '1111', 'pin': '0000'})
check('простой ПИН телефона — нельзя', code == 400 and 'простой' in res['error'], str(res))
code, res = call('POST', '/api/people/1/phone-pin', {'phone_pin': '12', 'pin': '0000'})
check('ПИН не из 4 цифр — нельзя', code == 400 and '4 цифры' in res['error'], str(res))
code, res = call('POST', '/api/people/1/phone-pin', {'phone_pin': '4826', 'pin': '1'})
check('ПИН телефона с неверным админским — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', '/api/people/1/phone-pin', {'phone_pin': '4826', 'pin': '0000'})
check('ПИН телефона задан', code == 200 and res['message'].startswith('ПИН задан') and people()[1]['phone'] == 'ПИН есть', str(res))
code, res = call('POST', '/api/people/1/phone-pin', {'phone_pin': '', 'pin': '0000'})
check('пусто — ПИН снят', code == 200 and res['message'].startswith('ПИН снят') and people()[1]['phone'] == '—', str(res))

code, info = call('GET', '/api/people/1/partners')
check('партнёры: вопрос «согласовывать?»', info['on'] and 'согласовывать работы с партнёрами' in info['question'], str(info))
code, res = call('POST', '/api/people/1/partners', {'on': True})
check('согласует с партнёрами — в списке «· партнёры»', code == 200 and people()[1]['phone'] == '— · партнёры', str(res))
code, info = call('GET', '/api/people/1/partners')
check('второй раз — «больше не согласовывает?»', not info['on'] and 'больше не согласовывает' in info['question'], str(info))

code, res = call('POST', '/api/people/salary-visible', {'on': True, 'pin': '1'})
db.expire_all()
check('заработок в телефоне: неверный PIN — не включили', code == 400 and res['error'] == 'Неверный PIN-код'
      and SettingsService(db).get('master_salary_visible', '0') == '0', str(res))
code, res = call('POST', '/api/people/salary-visible', {'on': True, 'pin': '0000'})
check('заработок в телефоне включён по PIN', code == 200 and call('GET', '/api/people')[1]['salary_visible'], str(res))

print('\n=== Зарплата за период ===')
today = _NOON.date().isoformat()
code, r = call('GET', f'/api/people/1/salary?from={today}&to={today}')
check('за сегодня: одна строка, 1 200 ₽', code == 200 and r['rows'] == [{'day': _NOON.strftime('%d.%m.%Y'), 'amount': 1200.0}]
      and r['total'] == 1200.0 and r['title'] == 'Иван Петров (№1)', str(r))
code, r = call('GET', f'/api/people/1/salary?from=2026-13-01&to={today}')
check('кривая дата — ошибка текстом', code == 400 and 'дата' in r['error'], str(r))
code, r = call('GET', f'/api/people/1/salary?from={today}&to=2000-01-01')
check('«С» позже «По» — подсказка', code == 400 and 'позже' in r['error'], str(r))

print('\n=== Выдача зарплаты ===')
code, d = call('GET', '/api/people/payout')
row = next(r for r in d['rows'] if r['id'] == 1)
check('к выдаче Ивану 1 200, подставится 1200', row['balance'] == '1 200 ₽' and row['left'] == '1200', str(row))
code, res = call('POST', '/api/people/payout', {'employee_id': 1, 'amount': '500', 'method': 'cash', 'pin': '1'})
check('выдача с неверным PIN — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', '/api/people/payout', {'employee_id': 1, 'amount': '0', 'method': 'cash', 'pin': '0000'})
check('ноль — «больше нуля»', code == 400 and 'больше нуля' in res['error'], str(res))
code, res = call('POST', '/api/people/payout', {'employee_id': None, 'amount': '10', 'method': 'cash', 'pin': '0000'})
check('без сотрудника — «Выберите сотрудника»', code == 400 and res['error'] == 'Выберите сотрудника', str(res))
code, res = call('POST', '/api/people/payout', {'employee_id': 1, 'amount': '1 500', 'method': 'cash', 'pin': '0000'})
db.expire_all()
check('больше остатка — вопрос про аванс, ничего не выдано', code == 200 and res.get('advance')
      and 'аванс' in res['question'].lower() and db.query(SalaryPayout).count() == 0, str(res))
code, res = call('POST', '/api/people/payout', {'employee_id': 1, 'amount': '1500', 'method': 'cash', 'pin': '0000',
                                                'advance': True, 'comment': 'до пятницы'})
db.expire_all()
check('аванс после «да» — выдан, ордер в кассе', code == 200 and res['ok']
      and db.query(SalaryPayout).count() == 1 and db.query(CashOrder).filter(CashOrder.payout_id.isnot(None)).count() == 1,
      str(res))
code, d = call('GET', '/api/people/payout')
row = next(r for r in d['rows'] if r['id'] == 1)
check('остаток −300 — долг, нечего подставлять', row['negative'] and row['left'] == '' and row['balance'] == '-300 ₽', str(row))

code, hist = call('GET', '/api/people/payouts')
check('история: когда, кому, сумма, наличные, цех', len(hist['rows']) == 1 and hist['rows'][0]['who'] == 'Иван Петров (№1)'
      and hist['rows'][0]['amount'] == '1 500 ₽' and hist['rows'][0]['method'] == 'Наличные'
      and hist['rows'][0]['source'] == 'цех' and 'остаток вернётся' in hist['rows'][0]['question'], str(hist))
PAY = hist['rows'][0]['id']
code, res = call('POST', f'/api/people/payouts/{PAY}/cancel', {'pin': ''})
check('отмена без PIN — «Введите PIN»', code == 400 and 'PIN' in res['error'], str(res))
code, res = call('POST', f'/api/people/payouts/{PAY}/cancel', {'pin': '5'})
check('отмена с неверным PIN — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', f'/api/people/payouts/{PAY}/cancel', {'pin': '0000'})
code2, hist = call('GET', '/api/people/payouts')
check('выплата отменена, в истории пусто', code == 200 and hist['rows'] == [], str(res))
code, res = call('POST', f'/api/people/payouts/{PAY}/cancel', {'pin': '0000'})
check('второй раз — «не найдена»', code == 400 and 'не найдена' in res['error'], str(res))
code, res = call('POST', '/api/people/payout', {'employee_id': 1, 'amount': '1000', 'method': 'card', 'pin': '0000'})
check('на карту 1 000 — выдано', code == 200 and res['ok'], str(res))

print('\n=== Ведомость ===')
code, res = call('POST', '/api/people/statement', {'from': '2001-01-01', 'to': '2001-01-31'})
check('пустой период — «ни начислений, ни выплат»', code == 400 and 'ни начислений' in res['error'], str(res))
code, res = call('POST', '/api/people/statement', {'from': today, 'to': today})
ok = code == 200 and os.path.isfile(res.get('path', ''))
text = open(res['path'], encoding='utf-8-sig', errors='replace').read() if ok else ''
check('ведомость сохранена в файл: заголовок, Иван, ИТОГО', ok and 'Ведомость по зарплате' in text
      and 'Иван Петров (№1)' in text and 'ИТОГО' in text
      and os.path.dirname(res['path']) == EXPORTS, str(res))
import services.export_service as export_service
opened = []
export_service.open_file = lambda path: opened.append(path) or True
code, res2 = call('POST', f"/api/people/statement/{res['id']}/open", {})
check('«Открыть» — открывает тот же файл', code == 200 and opened == [res['path']], str(res2))
code, res = call('POST', '/api/people/statement/999/open', {})
check('открыть несуществующую — «не найден»', code == 400 and 'не найден' in res['error'], str(res))

print('\n=== Посты на сегодня ===')
directions.set_enabled(db, True, True)
code, d = call('GET', '/api/people/posts')
wash = next(g for g in d['groups'] if g['key'] == 'wash')
check('посты мойки: оба свободны, часы', code == 200 and len(wash['posts']) == 2 and not wash['posts'][0]['busy']
      and wash['posts'][0]['text'].startswith('свободен · работает') and 'заболел' in d['reasons'], str(d))
code, res = call('POST', '/api/people/posts/2/block', {'direction': 'wash', 'reason': 'заболел'})
code, d = call('GET', '/api/people/posts')
wash = next(g for g in d['groups'] if g['key'] == 'wash')
db.expire_all()
check('пост 2 закрыт на день — «Открыть пост»', code == 200 and wash['posts'][1]['blocked']
      and wash['posts'][1]['text'] == 'закрыт до конца дня · заболел' and WashTiming(db).is_blocked(2), str(wash))
code, res = call('POST', '/api/people/posts/9/block', {'direction': 'wash', 'reason': 'ремонт'})
check('несуществующий пост — ошибка', code == 400 and 'нет' in res['error'], str(res))
code, res = call('POST', '/api/people/posts/2/unblock', {'direction': 'wash'})
db.expire_all()
check('пост 2 открыт снова', code == 200 and not WashTiming(db).is_blocked(2), str(res))
code, data = call('GET', '/api/people')
check('с мойкой — видна ставка «мойка»', 'мойка 30.0' in people()[3]['percent'], str(people()[3]))

print('\n=== Шиномонтаж, мойка, администратор ===')
code, data = call('GET', '/api/people')
check('куда заводим: направления, оба, администратор',
      [p['key'] for p in data['places']] == ['tire', 'wash', 'both', 'admin'], str(data['places']))
by_title = {r['title']: r for r in data['roles']}
check('мойщик и детейлер есть, они — на мойке', by_title['Мойщик']['place'] == 'wash'
      and by_title['Детейлер']['place'] == 'wash' and by_title['Мастер']['place'] == 'tire', str(data['roles']))
check('заведённые раньше работают там же', people()[1]['place'] in ('tire', 'both'), str(people()[1]))
code, res = call('POST', '/api/people', {'id': 41, 'name': 'Мария', 'place': 'wash', 'role_id': by_title['Мойщик']['id']})
code, res = call('POST', '/api/people', {'id': 42, 'name': 'Олег', 'place': 'tire', 'role_id': by_title['Мастер']['id']})
check('у мойщика — только ставка мойки', people()[41]['percent'] == 'мойка 30.0' and people()[41]['place'] == 'wash', str(people()[41]))
check('у мастера — только шиномонтажа', people()[42]['percent'] == '40.0' and people()[42]['place'] == 'tire', str(people()[42]))
code, res = call('GET', '/api/people/41/rate')
check('в окне ставки — одна', [c['key'] for c in res['choices']] == ['wash'], str(res))
code, res = call('POST', '/api/people', {'id': 43, 'name': 'Ольга', 'place': 'admin', 'admin_percent': '5'})
check('администратор — отдельно', people()[43]['place'] == 'admin' and people()[43]['role'] == 'Администратор', str(res))
for who, here in ((41, {'tire': False, 'wash': True}), (42, {'tire': True, 'wash': False}), (43, {'tire': True, 'wash': True})):
    for d, want in here.items():
        code, res = call('GET', f'/api/staff?direction={d}')
        check(f'№{who} на «{d}»: {want}', next(p for p in res['people'] if p['id'] == who)['here'] is want)
code, res = call('POST', '/api/people/42/role', {'role_id': by_title['Мастер']['id'], 'place': 'both', 'pin': '0000'})
check('мастер работает и там, и там — обе ставки', people()[42]['percent'] == '40.0 / мойка 30.0', str(people()[42]))
code, res = call('POST', '/api/people/42/role', {'role_id': by_title['Детейлер']['id'], 'pin': '0000'})
check('сменили категорию — сменилось и место', people()[42]['place'] == 'wash', str(people()[42]))
db.expire_all()
for n in (41, 42, 43):
    db.delete(db.get(Employee, n))
db.commit()

print('\n=== Категории мастеров ===')
code, d = call('GET', '/api/people/roles')
check('список категорий', code == 200 and len(d['roles']) >= 4, str(d))
code, res = call('POST', '/api/people/roles', {'title': ''})
check('без названия — нельзя', code == 400 and 'название' in res['error'], str(res))
code, res = call('POST', '/api/people/roles', {'title': 'Ученик'})
check('категория «Ученик» добавлена', code == 200, str(res))
PUPIL = res['id']
code, res = call('POST', '/api/people/roles', {'title': 'Ученик'})
check('вторая такая же — «уже есть»', code == 400 and 'уже есть' in res['error'], str(res))
code, card = call('GET', f'/api/people/roles/{PUPIL}')
names = [n['name'] for g in card['groups'] for n in g['names']]
check('карточка: услуги шиномонтажа галочками', card['can_work_alone'] and not card['is_admin']
      and names == ['Правка диска', 'Шиномонтаж'], str(card))
code, res = call('PATCH', f'/api/people/roles/{PUPIL}', {'excluded': ['Правка диска', 'Казино'],
                                                         'can_work_alone': False, 'title': 'Ученик мастера'})
db.expire_all()
role = EmployeeRoleService(db).get(PUPIL)
check('сохранено сразу: не начислять «Правку», один не стоит, переименована',
      code == 200 and role.excluded == {'Правка диска'} and role.can_work_alone is False and role.title == 'Ученик мастера', str(res))
code, res = call('POST', '/api/people/2/role', {'role_id': PUPIL, 'pin': '0000'})
code, card = call('GET', f'/api/people/roles/{PUPIL}')
check('в категории один сотрудник — спросим при удалении', card['employees'] == 1, str(card))
code, res = call('DELETE', f'/api/people/roles/{PUPIL}')
check('категория удалена, сотрудник — обычный мастер', code == 200 and people()[2]['role'] == 'Мастер', str(res))
code, res = call('GET', '/api/people/roles/9999')
check('чужая категория — «не найдена»', code == 400 and 'не найдена' in res['error'], str(res))

print('\n=== Закрыть смену: пересчёт кассы обязателен ===')
code2, res = call('POST', '/api/people/work/end', {'id': 2})
code, form = call('GET', '/api/people/shift/close')
check('окно закрытия: должно быть 5 000 + 3 000 наличными', code == 200 and form['expected'] == 8000
      and form['expected_text'] == '8 000 ₽' and form['question'].startswith('Закрыть текущую смену?'), str(form))
code, res = call('POST', '/api/people/shift/close', {'counted': '', 'reason': ''})
db.expire_all()
check('без пересчёта — не закрыть', code == 400 and 'пересчитали' in res['error']
      and db.get(Shift, SHIFT).status == 'open', str(res))
code, res = call('POST', '/api/people/shift/close', {'counted': '7900', 'reason': ''})
db.expire_all()
check('не сошлось без причины — не закрыть', code == 400 and 'причину' in res['error']
      and db.get(Shift, SHIFT).status == 'open', str(res))
code, res = call('POST', '/api/people/shift/close', {'counted': '7 900', 'reason': 'сдача'})
db.expire_all()
shift = db.get(Shift, SHIFT)
check('закрыта: период, недостача 100, начисления', code == 200 and shift.status == 'closed'
      and shift.cash_counted == 7900 and shift.cash_diff == -100 and 'недостача 100 ₽' in res['cash']
      and res['cash_tone'] == 'bad' and res['total'] == 'Всего начислено: 1 200 ₽' and ' — ' in res['period'], str(res))
code, data = call('GET', '/api/people')
check('после закрытия — «Смена не открыта»', not data['shift']['open'], str(data['shift']))
code, form = call('GET', '/api/people/shift/open')
check('новая смена: подсказка «было 7 900»', form['cash'] == '7900' and '7 900' in form['hint'], str(form))
LiveQueueService(db).set_mode('off')
code, form = call('GET', '/api/people/shift/open')
check('без постов — шиномонтаж не спрашиваем, мойку — да', [p['key'] for p in form['posts']] == ['wash'], str(form))
code, res = call('POST', '/api/people/shift/open', {'cash': '7900'})
check('без постов — открылась без вопроса о постах', code == 200 and not any('Шиномонтаж' in l for l in res['lines']), str(res))
code, data = call('GET', '/api/people')
check('без постов — в статусе только мойка', 'шиномонтаж' not in data['shift']['text'] and 'мойка — постов' in data['shift']['text'], data['shift']['text'])

print('\n=== Убрать сотрудника и вернуть (29.11.2026) ===')
code, data = call('GET', '/api/people')
target = next(p['id'] for p in data['employees'] if p['id'] not in {s['id'] for s in data['on_shift']})
code, res = call('POST', f'/api/people/{target}/remove', {'pin': '1111'})
check('убрать с неверным PIN — нельзя', code == 400 and 'PIN' in res['error'], str(res))
code, res = call('POST', f'/api/people/{target}/remove', {'pin': '0000'})
check('убрали по PIN', code == 200 and 'убран' in res['message'], str(res))
code, data = call('GET', '/api/people')
check('пропал из списка, «Убранные (1)»', target not in {p['id'] for p in data['employees']}
      and data['removed'] == 1, str(data['removed']))
code, res = call('POST', '/api/people', {'id': target, 'name': 'Новый'})
check('его номер новому не даётся — подсказка вернуть', code == 400 and 'Убранные' in res['error'], str(res))
db.expire_all()
from services import EmployeeService as _ES
try:
    _ES(db).start_shift(target)
    started = True
except ValueError as e:
    started = 'убран' not in str(e)
db.rollback()
check('убранный не встаёт на смену', not started)
code, removed = call('GET', '/api/people/removed')
check('в «Убранных» он есть', any(p['id'] == target for p in removed['people']), str(removed))
code, res = call('POST', f'/api/people/{target}/restore', {'pin': '0000'})
code, data = call('GET', '/api/people')
check('вернули — снова в списке', code == 200 and target in {p['id'] for p in data['employees']}
      and data['removed'] == 0, str(res))
if data['on_shift']:
    busy = data['on_shift'][0]['id']
    code, res = call('POST', f'/api/people/{busy}/remove', {'pin': '0000'})
    check('того, кто на смене, убрать нельзя', code == 400 and 'на смене' in res['error'], str(res))

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/people', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
code, res = call('POST', '/api/people', {'id': 50}, key='')
db.expire_all()
check('без ключа сотрудника не завести', code == 403 and db.get(Employee, 50) is None, str(res))
code, res = call('POST', '/api/people/shift/close', {'counted': '7900'}, key='x')
db.expire_all()
check('без ключа смену не закрыть', code == 403
      and db.query(Shift).filter(Shift.status == 'open').count() == 1, str(res))

server.stop()
db.close()
finish()
