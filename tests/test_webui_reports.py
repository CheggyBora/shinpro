"""
Новый вид, раздел «Отчёты» (владелец 28.11.2026: все разделы — в новом
оформлении). Те же подразделы и действия, что в старом экране
(ui/statistics_tab.py):

  · период: «По» — рабочий день, день — это смены, открытые в этот день
    (наряд, пробитый после полуночи в открытую смену, — её);
  · Сводка: машины, услуги, средний чек, выручка, маржа, детализация;
  · По нарядам: каждый наряд, состав и разбивка зарплаты, итоги;
  · По мастерам, Контроль, Нормативы времени;
  · «Сохранить в Excel» — файл открытого отчёта, «Открыть» — только свой
    файл; «Отправить в Telegram» без бота — подсказка, где настроить.
"""
import json
import os
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_reports')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import Service, Shift, WorkOrder
from services import OrderService, SalaryService, EmployeeService
from services.shift_service import ShiftService
from services.statistics_service import StatisticsService

init_db()
db = SessionLocal()
# Выгрузки — во временную папку, не в exports рядом с программой
import tempfile
from services.settings_service import SettingsService
EXPORTS = os.path.join(tempfile.gettempdir(), 'tire_shop_test_webui_reports_exports')
os.makedirs(EXPORTS, exist_ok=True)
SettingsService(db).set('export_folder', EXPORTS)
TODAY = _NOON.date()
YESTERDAY = TODAY - timedelta(days=1)
BEFORE = TODAY - timedelta(days=3)

emp = EmployeeService(db)
emp.register_employee(1, name='Иван')
emp.register_employee(2, name='Пётр')
db.add(Service(name='Шиномонтаж', vehicle_type='car', price_r16=1000.0, consumable_cost=100.0))
db.add(Service(name='Балансировка', vehicle_type='car', price_r16=500.0, consumable_cost=0.0))
db.commit()
services = {s.name: s for s in db.query(Service).all()}
orders = OrderService(db)
salary = SalaryService(db)


def paid(plate, names, method='cash', discount=0, cash=None, **client):
    order = orders.create_order(plate, 'R16', 'car', **client)
    for name in names:
        orders.add_service_to_order(order.id, services[name].id)
    if discount:
        orders.update_general_discount(order.id, discount)
    total = orders.calculate_total(order.id)
    salary.process_payment(order.id, method, total, cash_amount=cash)
    return order.id


# Смена 1 — три дня назад: два наряда, одна недостача в кассе
shift1 = ShiftService(db).open_shift(open_posts=2)
SHIFT1 = shift1.id
emp.start_shift(1)
A = paid('А123ВВ777', ['Шиномонтаж'], client_name='Андрей', client_phone='79099018931')  # автоскидка 5%: 950
B = paid('К900ОР99', ['Шиномонтаж', 'Балансировка'], method='card', discount=20)          # 1500 −20% = 1200
ShiftService(db).close_shift(shift1.id)
row = db.get(Shift, shift1.id)
row.start_time = _datetime.combine(BEFORE, _clock(9, 0))
row.end_time = _datetime.combine(BEFORE, _clock(21, 0))
row.cash_diff, row.cash_diff_reason = -200, 'не хватило'
db.commit()

# Смена 2 — открыли вчера вечером и не закрыли: всё, что пробили сегодня,
# — вчерашний рабочий день
shift2 = ShiftService(db).open_shift(open_posts=2)
emp.start_shift(2)
C = paid('М555ММ77', ['Шиномонтаж', 'Балансировка'], method='mixed', cash=500)
D = paid('Е777КХ77', ['Балансировка'])
row = db.get(Shift, shift2.id)
row.start_time = _datetime.combine(YESTERDAY, _clock(20, 0))
db.commit()
ok, text = orders.refund_order(D, reason='клиент передумал')
assert ok, text
# Удалённый (не оплаченный) наряд — в «Контроле»
E = orders.create_order('Т100ТТ77', 'R16', 'car').id
orders.add_service_to_order(E, services['Балансировка'].id)
orders.delete_work_order(E, 'ошибся номером')

ALL = (_datetime.combine(BEFORE, _clock.min), _datetime.combine(TODAY, _clock.max))
stats = StatisticsService(db)
EXPECT = stats.get_sales_statistics(*ALL)
EXPECT_ORDERS = {o['id']: o for o in stats.get_orders_report(*ALL)}
EXPECT_MASTERS = stats.get_masters_report(*ALL)
db.close()

from webui import server
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]


def call(method, path, body=None, key=token):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


ALL_Q = f'from={BEFORE.isoformat()}&to={TODAY.isoformat()}'

print('=== Страница и период ===')
page = urllib.request.urlopen(base + '/reports').read().decode('utf-8')
check('страница «Отчёты» отдаётся', '<title>Отчёты' in page)
code, pages = call('GET', '/api/pages')
check('«Отчёты» в меню — уже в новом виде',
      any(s['title'] == 'Отчёты' and s['path'] == '/reports' for s in pages['sections']), str(pages)[:300])
code, res = call('GET', '/api/reports/period', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
code, period = call('GET', '/api/reports/period')
check('«По» — рабочий день: смена открыта вчера — вчера', code == 200 and period['to'] == YESTERDAY.isoformat(),
      str(period))
check('«С» — месяц назад', period['from'] == (TODAY - timedelta(days=30)).isoformat(), str(period))
code, res = call('GET', '/api/reports/summary?from=2026-02-30&to=2026-03-01')
check('кривая дата — понятная ошибка', code == 400 and 'Дата' in res['error'], str(res))
code, res = call('GET', f'/api/reports/summary?from={TODAY.isoformat()}&to={BEFORE.isoformat()}')
check('«С» позже «По» — понятная ошибка', code == 400 and 'позже' in res['error'], str(res))

print('\n=== Сводка ===')
code, s = call('GET', '/api/reports/summary?' + ALL_Q)
check('машин 4', code == 200 and s['cars'] == 4, str(s)[:300])
check('услуг 6', s['services_count'] == 6, str(s['services_count']))
check('выручка как в сервисе (с вычетом возврата)', s['revenue'] == EXPECT['total_revenue'],
      f"{s['revenue']} vs {EXPECT['total_revenue']}")
check('выручка = 950 + 1200 + 1500 + 500 − 500', s['revenue'] == 3650.0, str(s['revenue']))
check('возврат 500 виден', s['refunds'] == 500.0, str(s['refunds']))
check('маржа и средний чек — как в сервисе',
      s['profit'] == EXPECT['margin'] and s['average_check'] == EXPECT['average_check'],
      f"{s['profit']}/{s['average_check']} vs {EXPECT['margin']}/{EXPECT['average_check']}")
check('расходники 300 (три шиномонтажа)', s['consumables'] == 300.0, str(s['consumables']))
mount = next(r for r in s['services'] if r['name'] == 'Шиномонтаж')
check('детализация: шиномонтаж ×3, расходники 300', mount['count'] == 3 and mount['consumables'] == 300.0,
      str(mount))

print('\n=== День — это смена ===')
code, s = call('GET', f'/api/reports/summary?from={TODAY.isoformat()}&to={TODAY.isoformat()}')
check('сегодня смен не открывали — пусто, хотя пробивали сегодня', s['cars'] == 0, str(s)[:200])
code, s = call('GET', f'/api/reports/summary?from={YESTERDAY.isoformat()}&to={YESTERDAY.isoformat()}')
check('вчерашняя смена — два наряда, пробитые сегодня', s['cars'] == 2, str(s)[:200])
code, s = call('GET', f'/api/reports/summary?from={BEFORE.isoformat()}&to={BEFORE.isoformat()}')
check('смена три дня назад — два наряда, выручка 2150', s['cars'] == 2 and s['revenue'] == 2150.0, str(s)[:200])

print('\n=== По нарядам ===')
code, o = call('GET', '/api/reports/orders?' + ALL_Q)
check('нарядов 4', code == 200 and o['count'] == 4 and len(o['rows']) == 4, str(o)[:200])
check('итог: сумма = выручка 3650', o['sum'] == 3650.0, str(o['sum']))
check('итог маржи — сумма маржи нарядов',
      o['margin'] == round(sum(e['margin'] for e in EXPECT_ORDERS.values()), 2), str(o['margin']))
rows = {r['id']: r for r in o['rows']}
a = rows[A]
check('наряд А: 950, скидка 50, расходники 100, ЗП 340, маржа 610 (расходники не вычитаются)',
      (a['total'], a['discount'], a['consumables'], a['salary_total'], a['margin']) == (950.0, 50.0, 100.0, 340.0, 610.0),
      str(a)[:300])
check('наряд А: клиент и телефон', a['client'] == 'Андрей' and a['phone'] == '+7 (909) 901-89-31', str(a)[:200])
check('наряд А: состав и мастер с именем', len(a['items']) == 1 and a['items'][0]['name'] == 'Шиномонтаж'
      and a['salaries'] and 'Иван' in a['salaries'][0]['name'], str(a['items']) + str(a['salaries']))
check('наряд Б: скидка 20% → 1200, картой', rows[B]['total'] == 1200.0 and rows[B]['payment'] == 'Карта',
      str(rows[B])[:200])
check('наряд В: раздельная оплата словами', 'Наличные' in rows[C]['payment'] and 'карта' in rows[C]['payment'],
      rows[C]['payment'])
check('наряд Г: отметка «возврат», в сумме 0', rows[D]['marks'] == ['возврат'] and rows[D]['net'] == 0.0,
      str(rows[D])[:200])
check('пробит — дата и время', rows[A]['paid'].startswith(TODAY.strftime('%d.%m.%Y')), rows[A]['paid'])

print('\n=== По мастерам ===')
code, m = call('GET', '/api/reports/masters?' + ALL_Q)
names = {r['name']: r for r in m['rows']}
check('два мастера', code == 200 and len(m['rows']) == 2, str(m))
ivan = next(r for n, r in names.items() if 'Иван' in n)
exp_ivan = next(e for e in EXPECT_MASTERS if e['employee_id'] == 1)
check('Иван: машин и начислено — как в сервисе', ivan['orders'] == exp_ivan['orders']
      and ivan['salary'] == exp_ivan['salary'], f'{ivan} vs {exp_ivan}')
check('выручка мастеров в сумме = выручка периода', round(sum(r['revenue'] for r in m['rows']), 2) == 3650.0,
      str([r['revenue'] for r in m['rows']]))

print('\n=== Контроль ===')
code, c = call('GET', '/api/reports/control?' + ALL_Q)
what = [r['what'] for r in c['rows']]
check('скидка 20% выше порога 15%', 'Скидка 20%' in what, str(what))
check('удалённый наряд', 'Удалён наряд' in what, str(what))
check('возврат с причиной', any(r['what'] == 'Возврат' and r['detail'] == 'клиент передумал' for r in c['rows']),
      str(c['rows']))
check('недостача 200 по смене 1', any(r['what'] == 'Недостача' and r['amount'] == -200.0
                                      and r['where'] == f'смена №{SHIFT1}' for r in c['rows']), str(c['rows']))

print('\n=== Нормативы ===')
code, n = call('GET', '/api/reports/norms')
check('нормативы открываются (замеров меньше 5 — пусто)', code == 200 and n['rows'] == [], str(n))

print('\n=== Сохранить в Excel ===')
code, ex = call('POST', '/api/reports/export', {'section': 'orders', 'from': BEFORE.isoformat(),
                                                'to': TODAY.isoformat()})
check('файл сохранён в папку из настроек', code == 200 and os.path.isfile(ex['path'])
      and os.path.dirname(ex['path']) == EXPORTS, str(ex))
with open(ex['path'], encoding='utf-8-sig') as f:
    text = f.read()
check('в файле период, заголовки и все наряды',
      'Период:' in text and 'Сумма без скидки' in text and all(p in text for p in ('А123ВВ777', 'К900ОР99',
                                                                                    'М555ММ77', 'Е777КХ77')),
      text[:300])
code, ex2 = call('POST', '/api/reports/export', {'section': 'summary', 'from': BEFORE.isoformat(),
                                                 'to': TODAY.isoformat()})
with open(ex2['path'], encoding='utf-8-sig') as f:
    text = f.read()
check('сводка — с итоговой строкой', code == 200 and 'ИТОГО' in text and 'Шиномонтаж' in text, text[:300])
for section in ('masters', 'control', 'norms'):
    code, res = call('POST', '/api/reports/export', {'section': section, 'from': BEFORE.isoformat(),
                                                     'to': TODAY.isoformat()})
    check(f'выгрузка «{section}»', code == 200 and os.path.isfile(res['path']), str(res))
code, res = call('POST', '/api/reports/export', {'section': 'чужое', 'from': BEFORE.isoformat(),
                                                 'to': TODAY.isoformat()})
check('непонятный отчёт — понятная ошибка', code == 400, str(res))

import services.export_service as export_service
opened = []
export_service.open_file = lambda path: opened.append(path) or True
code, res = call('POST', f"/api/reports/export/{ex['id']}/open", {})
check('«Открыть» открывает свой файл', code == 200 and opened == [ex['path']], str(res) + str(opened))
code, res = call('POST', '/api/reports/export/999/open', {})
check('чужой номер файла — не открывается', code == 400 and len(opened) == 1, str(res))

print('\n=== Telegram ===')
code, res = call('POST', '/api/reports/telegram', {'section': 'summary', 'from': BEFORE.isoformat(),
                                                   'to': TODAY.isoformat()})
check('бот не настроен — подсказка, а не ошибка', code == 200 and res.get('configured') is False, str(res))

server.stop()
finish()
