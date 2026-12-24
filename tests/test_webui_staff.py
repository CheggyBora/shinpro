"""
Новый вид, раздел «Сотрудники» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/employees_tab.py и
его окна):

  · смена: открыть (посты, наличные в кассе — обязательно), закрыть только
    с пересчётом кассы; не сошлось — нужна причина; итоги по людям;
  · кто на смене: «Начать / Закончить смену» по номеру, без смены — нельзя;
    съёмщик один не стоит; зарплата за смену с разбором по нарядам;
  · новый сотрудник, имя, категория, ставка, ПИН и права телефона — только
    из «Настроек», с ключом входа по ПИН (владелец 03.12.2026);
  · зарплата за период по сменам, выдача (аванс — отдельным «да»), история
    и отмена выплаты, ведомость в файл;
  · посты мойки на день;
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


KEY = call('POST', '/api/settings/login', {'pin': '0000'})[1]['key']


def admin(path, body=None):
    """Правка сотрудника — из «Настроек», с ключом входа по ПИН."""
    return call('POST', '/api/people' + path, {'key': KEY, **(body or {})})


def cards():
    return call('GET', f'/api/people/cards?key={KEY}')[1]


def people():
    return {p['id']: p for p in cards()['employees']}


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
      [r['title'] for r in cards()['roles']][:3] == ['Мастер', 'Сезонный мастер', 'Сезонный съёмщик']
      and any(r['is_admin'] for r in cards()['roles']), str(cards()['roles']))
check('период зарплаты — месяц до сегодня', data['period']['to'] == _NOON.date().isoformat(), str(data['period']))

print('\n=== Новый сотрудник ===')
roles = {r['title']: r['id'] for r in cards()['roles']}
code, res = call('POST', '/api/people', {'id': 1, 'name': 'Иван'})
check('из цеха сотрудника не завести — нужен ПИН настроек', code == 400 and res['error'] == 'Введите ПИН администратора', str(res))
for path in ('1/rate', '1/role', '1/name', '1/phone-pin', '1/orders', '1/partners', '1/calendar', '1/remove', 'salary-visible'):
    code, res = call('POST', '/api/people/' + path, {'key': 'wrong'})
    check(f'из цеха нельзя: {path}', code == 400 and res['error'] == 'Введите ПИН администратора', str(res))
code, res = admin('', {'id': 'abc', 'name': 'Иван'})
check('номер буквами — «числом»', code == 400 and 'числом' in res['error'], str(res))
code, res = admin('', {'id': 1, 'name': 'Иван', 'role_id': roles['Мастер']})
check('мастер заведён', code == 200 and res['message'] == 'Сотрудник 1 зарегистрирован', str(res))
code, res = admin('', {'id': 1, 'name': 'Ещё'})
check('тот же номер — «уже существует»', code == 400 and 'уже существует' in res['error'], str(res))
code, res = admin('', {'id': 2, 'name': 'Пётр', 'role_id': roles['Сезонный съёмщик']})
check('съёмщик заведён', code == 200, str(res))
code, res = admin('', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': ''})
check('администратор без процента — «Укажите процент»', code == 400 and 'процент' in res['error'], str(res))
code, res = admin('', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': '150'})
check('процент больше 100 — нельзя', code == 400 and '100' in res['error'], str(res))
code, res = admin('', {'id': 3, 'name': 'Анна', 'admin': True, 'admin_percent': '5,5'})
check('администратор с 5,5% от выручки', code == 200 and '5.5% от выручки' in res['message'], str(res))
rows = people()
shop = call('GET', '/api/people')[1]['employees'][0]
check('в цеху — только имя и категория', set(shop) == {'id', 'name', 'title', 'place', 'role'}, str(shop))
check('в карточке: имя, категория, ставка, ПИН, дата',
      rows[1]['role'] == 'Мастер' and rows[1]['percent'] == '40.0' and not rows[1]['pin']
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
code, res = admin('/1/name', {'name': '  Иван Петров '})
check('имя поправлено', code == 200 and people()[1]['name'] == 'Иван Петров', str(res))
code, res = admin('/99/name', {'name': 'X'})
check('имя чужому — «не найден»', code == 400 and 'не найден' in res['error'], str(res))

code, res = admin('/2/role', {'role_id': roles['Мастер']})
check('категория сменена', code == 200 and people()[2]['role'] == 'Мастер', str(res))

rates = people()[3]['rates']
check('ставки администратора: шиномонтаж и админ', [c['key'] for c in rates] == ['tire', 'admin']
      and rates[1]['value'] == '5.5', str(rates))
code, res = admin('/1/rate', {'direction': 'tire', 'percent': '120'})
check('ставка 120% — нельзя', code == 400 and '100' in res['error'], str(res))
code, res = admin('/1/rate', {'direction': 'admin', 'percent': '10'})
check('ставка админа у мастера — не бывает', code == 400 and 'ставку' in res['error'], str(res))
code, res = admin('/1/rate', {'direction': 'tire', 'percent': '45,5'})
check('ставка 45,5%', code == 200 and people()[1]['percent'] == '45.5', str(res))

code, res = admin('/1/phone-pin', {'phone_pin': '1111'})
check('простой ПИН телефона — нельзя', code == 400 and 'простой' in res['error'], str(res))
code, res = admin('/1/phone-pin', {'phone_pin': '12'})
check('ПИН не из 4 цифр — нельзя', code == 400 and '4 цифры' in res['error'], str(res))
code, res = admin('/1/phone-pin', {'phone_pin': '4826'})
check('ПИН телефона задан', code == 200 and res['message'].startswith('ПИН задан') and people()[1]['pin'], str(res))
check('первый ПИН сразу включает наряды с телефона', people()[1]['orders'] and 'включены' in res['message'], str(res))
admin('/1/orders', {'on': False})
admin('/1/phone-pin', {'phone_pin': '4827'})
check('выключили — смена ПИН не включает обратно', not people()[1]['orders'])
code, res = admin('/1/phone-pin', {'phone_pin': ''})
check('пусто — ПИН снят', code == 200 and res['message'].startswith('ПИН снят') and not people()[1]['pin'], str(res))

code, res = admin('/1/partners', {'on': True})
check('согласует с партнёрами', code == 200 and people()[1]['partners'], str(res))
code, res = admin('/salary-visible', {'on': True})
check('заработок в телефоне включён', code == 200 and cards()['salary_visible'], str(res))

print('\n=== Минимум за смену в карточке ===')
check('выключатель снят — полей минимума нет', cards()['minimum_on'] is False)
from services.settings_service import SettingsService as _Settings
_Settings(db).set('shift_minimum', '1')
check('включили — поля видны', cards()['minimum_on'] is True)
code, res = admin('/1/minimum', {'amount': '5000'})
check('минимум 5 000 — час 208,33', code == 200 and '5 000 ₽ (час — 208,33 ₽)' in res['message'] and people()[1]['min_pay'] == '5000', str(res))
code, res = admin('/1/minimum', {'people': '2'})
check('условие «не больше 2»', code == 200 and people()[1]['min_people'] == '2', str(res))
code, res = admin('/1/minimum', {'amount': 'много'})
check('не число — ошибка', code == 400 and 'числом' in res['error'], str(res))
code, res = admin('/1/minimum', {'amount': ''})
check('пусто — только сделка', code == 200 and people()[1]['min_pay'] == '' and 'только сделка' in res['message'], str(res))
_Settings(db).set('shift_minimum', '0')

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
check('смена открыта — к выдаче 0, 1 200 в «Открытая смена»', row['balance'] == '0 ₽' and row['left'] == ''
      and row['shift'] == '1 200 ₽', str(row))
# Наряд с зарплатой — как будто из вчерашней, уже закрытой смены: её можно выдавать.
# Касса смены его не касается (он без денег в ней), потом вернём наряд на место
from models import WorkOrder, SalaryTransaction
past = Shift(status='closed', start_time=_NOON - timedelta(days=1), end_time=_NOON - timedelta(hours=20))
db.add(past)
db.flush()
paid_ids = [t.work_order_id for t in db.query(SalaryTransaction).filter(SalaryTransaction.employee_id == 1).all()]
was = {o.id: o.shift_id for o in db.query(WorkOrder).filter(WorkOrder.id.in_(paid_ids)).all()}
for order_id in was:
    db.get(WorkOrder, order_id).shift_id = past.id
db.commit()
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

print('\n=== Корректировка ===')
code, res = call('POST', '/api/people/correction', {'employee_id': 1, 'sign': 'plus', 'amount': '300', 'reason': '', 'pin': '0000'})
check('без причины — «Напишите причину»', code == 400 and 'причину' in res['error'], str(res))
code, res = call('POST', '/api/people/correction', {'employee_id': 1, 'sign': 'minus', 'amount': '300', 'reason': 'x', 'pin': '1'})
check('неверный PIN — нельзя', code == 400 and res['error'] == 'Неверный PIN-код', str(res))
code, res = call('POST', '/api/people/correction', {'employee_id': 1, 'sign': 'plus', 'amount': '300,50',
                                                    'reason': 'выдали дважды', 'pin': '0000'})
check('«Добавить 300,50» — проведено', code == 200 and res['ok'] and '+300,50 ₽' in res['message'], str(res))
code, d = call('GET', '/api/people/payout')
row = next(r for r in d['rows'] if r['id'] == 1)
check('в окне выдачи: колонка «Корректировка» +300,50, к выдаче выросло', row['correction'] == '+300,50 ₽'
      and row['left'] == '500.5', str(row))
code, hist = call('GET', '/api/people/payouts')
fix = hist['rows'][0]
check('в истории: «Корректировка» со знаком и причиной', fix['method'] == 'Корректировка' and fix['amount'] == '+300,50 ₽'
      and fix['comment'] == 'выдали дважды' and '«Корректировка»' in fix['question'], str(fix))
code, res = call('POST', '/api/people/statement', {'from': today, 'to': today})
sheet = open(res['path'], encoding='utf-8-sig', errors='replace').read() if code == 200 else ''
check('в ведомости колонка и строка с причиной', 'Корректировка' in sheet and 'выдали дважды' in sheet, sheet[:400])
code, rep = call('GET', f'/api/reports/control?from={today}&to={today}')
check('в «Контроле» строка «Корректировка зарплаты»',
      any(r['what'] == 'Корректировка зарплаты' and 'выдали дважды' in r['detail'] for r in rep.get('rows', [])), str(rep)[:300])
code, res = call('POST', f"/api/people/payouts/{fix['id']}/cancel", {'pin': '0000'})
code, d = call('GET', '/api/people/payout')
row = next(r for r in d['rows'] if r['id'] == 1)
check('отменили — корректировки нет', code == 200 and row['correction'] == '', str(row))
for order_id, shift_id in was.items():
    db.get(WorkOrder, order_id).shift_id = shift_id
db.delete(past)
db.commit()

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
data = cards()
check('куда заводим: направления, оба, администратор',
      [p['key'] for p in data['places']] == ['tire', 'wash', 'both', 'admin'], str(data['places']))
by_title = {r['title']: r for r in data['roles']}
check('мойщик и детейлер есть, они — на мойке', by_title['Мойщик']['place'] == 'wash'
      and by_title['Детейлер']['place'] == 'wash' and by_title['Мастер']['place'] == 'tire', str(data['roles']))
check('заведённые раньше работают там же', people()[1]['place'] in ('tire', 'both'), str(people()[1]))
code, res = admin('', {'id': 41, 'name': 'Мария', 'place': 'wash', 'role_id': by_title['Мойщик']['id']})
code, res = admin('', {'id': 42, 'name': 'Олег', 'place': 'tire', 'role_id': by_title['Мастер']['id']})
check('у мойщика — только ставка мойки', people()[41]['percent'] == 'мойка 30.0' and people()[41]['place'] == 'wash', str(people()[41]))
check('у мастера — только шиномонтажа', people()[42]['percent'] == '40.0' and people()[42]['place'] == 'tire', str(people()[42]))
check('ставка одна', [c['key'] for c in people()[41]['rates']] == ['wash'], str(people()[41]))
code, res = admin('', {'id': 43, 'name': 'Ольга', 'place': 'admin', 'admin_percent': '5'})
check('администратор — отдельно', people()[43]['place'] == 'admin' and people()[43]['role'] == 'Администратор', str(res))
for who, here in ((41, {'tire': False, 'wash': True}), (42, {'tire': True, 'wash': False}), (43, {'tire': True, 'wash': True})):
    for d, want in here.items():
        code, res = call('GET', f'/api/staff?direction={d}')
        check(f'№{who} на «{d}»: {want}', next(p for p in res['people'] if p['id'] == who)['here'] is want)
code, res = admin('/42/role', {'role_id': by_title['Мастер']['id'], 'place': 'both'})
check('мастер работает и там, и там — обе ставки', people()[42]['percent'] == '40.0 / мойка 30.0', str(people()[42]))
code, res = admin('/42/role', {'role_id': by_title['Детейлер']['id']})
check('сменили категорию — сменилось и место', people()[42]['place'] == 'wash', str(people()[42]))
db.expire_all()
for n in (41, 42, 43):
    db.delete(db.get(Employee, n))
db.commit()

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
code, res = admin(f'/{target}/remove')
check('убрали', code == 200 and 'убран' in res['message'], str(res))
code, data = call('GET', '/api/people')
check('пропал из списка, «Убранные (1)»', target not in {p['id'] for p in data['employees']}
      and cards()['removed'] == 1)
code, res = admin('', {'id': target, 'name': 'Новый'})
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
code, removed = call('GET', f'/api/people/removed?key={KEY}')
check('в «Убранных» он есть', any(p['id'] == target for p in removed['people']), str(removed))
code, res = admin(f'/{target}/restore')
code, data = call('GET', '/api/people')
check('вернули — снова в списке', code == 200 and target in {p['id'] for p in data['employees']}
      and cards()['removed'] == 0, str(res))
if data['on_shift']:
    busy = data['on_shift'][0]['id']
    code, res = admin(f'/{busy}/remove')
    check('того, кто на смене, убрать нельзя', code == 400 and 'на смене' in res['error'], str(res))

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/people', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
code, res = call('POST', '/api/people', {'id': 50, 'key': KEY}, key='')
db.expire_all()
check('без ключа сотрудника не завести', code == 403 and db.get(Employee, 50) is None, str(res))
code, res = call('POST', '/api/people/shift/close', {'counted': '7900'}, key='x')
db.expire_all()
check('без ключа смену не закрыть', code == 403
      and db.query(Shift).filter(Shift.status == 'open').count() == 1, str(res))

server.stop()
db.close()
finish()
