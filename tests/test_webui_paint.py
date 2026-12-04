"""
Новый вид, раздел «Покраска» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/paint_tab.py):

  · калькулятор: размеры R13–R24, 1–5 колёс, дополнения — счёт строками
    и итог считает PaintService; неверный выбор — ошибка текстом;
  · машина: подсказка номера, владелец, размер дисков машины;
  · «Оформить покраску»: без номера и с кривой датой — нельзя; задача
    «Покраска» в календаре и сообщение в Telegram;
  · «Изменить цены»: базовая по размерам, цена дополнения, «за колесо /
    за заказ», «показывать»; меньше нуля и буквами — нельзя;
  · «Через партнёра…»: без контрагентов — подсказка; работа у партнёра
    с ценой и дополнениями пометкой, наряд заводится сам;
  · без ключа — нет доступа.
"""
import json
import os
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_paint')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import CalendarTask, Employee, PaintOption, WorkOrder
from models.calendar import TelegramOutbox, PAINT
from services import ClientService, EmployeeService, OrderService
from services.calendar_service import CalendarService
from services.partner_service import ST_AGREE, KIND_PAINT

init_db()
db = SessionLocal()
staff = EmployeeService(db)
staff.register_employee(1, name='Иван')
db.commit()
clients = ClientService(db)
anna, _ = clients.get_or_create('Анна Семёнова', '+79099018931')
db.commit()
clients.attach_car('А111АА77', anna.id)
clients.update_car('А111АА77', wheel_diameter='R18')
OrderService(db).create_order('В222ВВ77', 'R16', 'car', create_client=False)

from webui import server, paint_api
changes = []
paint_api.on_changed = changes.append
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


def quote(d, w, ids=()):
    return call('GET', f'/api/paint/quote?d={d}&w={w}&o=' + ','.join(str(i) for i in ids))


print('=== Страница и меню ===')
page = urllib.request.urlopen(base + '/paint').read().decode('utf-8')
check('страница «Покраска» отдаётся', '<title>Покраска' in page and 'paint.js' in page)
code, nav = call('GET', '/api/pages')
check('в меню «Покраска» ведёт на новый вид, только шиномонтаж',
      any(s['title'] == 'Покраска' and s['path'] == '/paint' and s['tire_only'] for s in nav['sections']),
      str(nav)[:300])

print('\n=== Калькулятор ===')
code, form = call('GET', '/api/paint')
check('размеры R13–R24, по умолчанию R17 и 4 колеса',
      code == 200 and form['sizes'] == list(range(13, 25)) and form['diameter'] == 17
      and form['wheels_default'] == 4 and form['wheels'][3] == [4, '4 (комплект)'], str(form)[:300])
check('«Готово к» — через пять дней', form['ready'] == (_NOON.date() + timedelta(days=5)).isoformat(), form['ready'])
opts = {o['name']: o for o in form['options']}
check('дополнения с ценой и «за колесо»', len(opts) == 6 and opts['Алмазная проточка']['price'] == '2 500 ₽'
      and opts['Алмазная проточка']['how'] == 'за колесо' and opts['Алмазная проточка']['note'], str(opts)[:300])
DIAMOND, SAND = opts['Алмазная проточка']['id'], opts['Пескоструйная обработка']['id']

code, q = quote(17, 4)
check('R17 × 4: одна строка, 14 000 ₽', code == 200 and q['lines'] == [
    {'title': 'Базовая покраска, R17 × 4', 'total': '14 000 ₽'}] and q['total'] == '14 000 ₽', str(q))
code, q = quote(17, 4, [DIAMOND, SAND])
check('с проточкой и пескоструем — 28 000 ₽', q['total'] == '28 000 ₽' and len(q['lines']) == 3
      and q['lines'][1] == {'title': 'Алмазная проточка × 4', 'total': '10 000 ₽'}, str(q))
check('счёт для переписки — строками',
      q['text'] == 'Покраска дисков\nБазовая покраска, R17 × 4 — 14000 ₽\nАлмазная проточка × 4 — 10000 ₽\n'
                   'Пескоструйная обработка × 4 — 4000 ₽\nИтого: 28000 ₽', q['text'])
check('для партнёра: название и дополнения', q['name'] == 'Покраска дисков R17 × 4' and q['sum'] == '28000'
      and q['extras'] == ['Алмазная проточка', 'Пескоструйная обработка'], str(q))
code, q = quote(15, 1)
check('одно колесо — без «× 1»', q['lines'][0]['title'] == 'Базовая покраска, R15' and q['total'] == '3 000 ₽', str(q))
code, res = quote(99, 4)
check('нет такого размера — «Выберите размер диска»', code == 400 and res['error'] == 'Выберите размер диска', str(res))
code, res = quote(17, 9)
check('9 колёс — ошибка текстом', code == 400 and 'от 1 до 5' in res['error'], str(res))
code, res = call('GET', '/api/paint/quote?d=abc&w=4')
check('размер буквами — «числом»', code == 400 and 'числом' in res['error'], str(res))

print('\n=== Своя цена: косметический ремонт (04.12.2026) ===')
COSM = next(o for o in form['options'] if o['name'].startswith('Косметический'))
check('у косметики — своя цена', COSM['free'] and COSM['how'] == 'своя цена', str(COSM))
code, q = quote(17, 4, [COSM['id']])
check('не вписали — счёт просит цену', q['total'] == '14 000 ₽' and q['lines'][1]['total'] == 'впишите цену'
      and q['need'].startswith('Впишите цену: Косметический'), str(q))
code, q = call('GET', f"/api/paint/quote?d=17&w=4&o={COSM['id']},{DIAMOND}&p=" + urllib.parse.quote(f"{COSM['id']}:2 500;{DIAMOND}:1"))
check('вписали 2 500 — в счёте столько и есть, на колёса не умножается, твёрдая цена не меняется',
      q['total'] == '26 500 ₽' and not q['need'] and {'title': COSM['name'], 'total': '2 500 ₽'} in q['lines'], str(q))
code, res = call('POST', '/api/paint/order', {'plate': 'А111АА77', 'diameter': 18, 'wheels': 4, 'options': [COSM['id']],
                                              'ready': '2026-12-04'})
check('без цены не оформить', code == 400 and 'Впишите цену' in res['error'], str(res))
code, res = call('POST', f"/api/paint/options/{COSM['id']}", {'free': False, 'per_wheel': True})
check('можно вернуть твёрдую', code == 200 and 'за колесо' in res['message'] and quote(17, 4, [COSM['id']])[1]['total'] == '20 000 ₽', str(res))
code, res = call('POST', f"/api/paint/options/{COSM['id']}", {'free': True})
check('и снова свою', 'своя цена' in res['message'], str(res))

print('\n=== Машина ===')
code, res = call('GET', '/api/paint/plates?q=' + urllib.parse.quote('а111'))
check('подсказка номера', code == 200 and 'А111АА77' in res['plates'], str(res))
code, res = call('GET', '/api/paint/car?plate=' + urllib.parse.quote('а111аа77'))
check('знакомая машина: владелец и размер R18', res['plate'] == 'А111АА77' and res['owner'] == 'Анна Семёнова · '
      + utils.format_phone('+79099018931') and res['diameter'] == 18 and res['name'] == 'Анна Семёнова', str(res))
code, res = call('GET', '/api/paint/car?plate=' + urllib.parse.quote('Х999ХХ99'))
check('новая машина — так и написано', res['owner'] == 'новая машина' and res['diameter'] is None, str(res))
code, res = call('GET', '/api/paint/car?plate=' + urllib.parse.quote('В222ВВ77'))
check('машина из наряда без владельца: «новая машина», размер R16 из наряда',
      res['owner'] == 'новая машина' and res['diameter'] == 16, str(res))

print('\n=== Оформить покраску ===')
order = {'plate': '', 'diameter': 18, 'wheels': 4, 'options': [DIAMOND], 'ready': '2026-12-04'}
code, res = call('POST', '/api/paint/order', order)
check('без номера — «Впишите номер машины»', code == 400 and res['error'] == 'Впишите номер машины', str(res))
code, res = call('POST', '/api/paint/order', dict(order, plate='А111АА77', ready='завтра'))
check('кривая дата — ошибка текстом', code == 400 and 'не дата' in res['error'], str(res))
code, res = call('POST', '/api/paint/order', dict(order, plate='а111аа77'))
check('оформлено: наряд, задача и Telegram', code == 200 and res['message'].startswith('Оформлено: наряд №'), str(res))
PAINTED = res['id']
db.expire_all()
task = db.query(CalendarTask).filter(CalendarTask.category == PAINT).one()
check('задача «Покраска» к дате, с суммой и клиентом',
      task.title == 'Покраска дисков R18 × 4 · А111АА77' and task.due_date.isoformat() == '2026-12-04'
      and task.amount == 4 * 3500 + 4 * 2500 and task.note == 'Алмазная проточка'
      and task.client_name == 'Анна Семёнова' and task.created_by == 'Цех', str(task.__dict__)[:300])
sent = db.query(TelegramOutbox).filter(TelegramOutbox.kind == 'paint').one()
check('сообщение в Telegram — как в старом экране',
      sent.text.startswith('<b>Покраска дисков</b>\nА111АА77 · Анна Семёнова')
      and '\nR18 × 4 · Алмазная проточка\nСумма: 24 000 ₽ · готово к 04.12' in sent.text, sent.text)
check('сообщили главному окну', 'paint' in changes, str(changes))

print('\n=== Изменить цены ===')
code, prices = call('GET', '/api/paint/prices')
check('базовые цены по размерам и все дополнения', len(prices['sizes']) == 12
      and prices['sizes'][4] == {'diameter': 17, 'price': '3500'} and len(prices['options']) == 6
      and all(o['active'] for o in prices['options']), str(prices)[:300])
code, res = call('POST', '/api/paint/prices/base', {'diameter': 17, 'price': '3 600'})
check('R17 → 3 600 ₽', code == 200 and res['price'] == '3600' and 'R17' in res['message'], str(res))
code, q = quote(17, 4)
check('калькулятор считает по новой цене', q['total'] == '14 400 ₽', str(q))
code, res = call('POST', '/api/paint/prices/base', {'diameter': 17, 'price': '-5'})
check('меньше нуля — нельзя', code == 400 and 'меньше нуля' in res['error'], str(res))
code, res = call('POST', '/api/paint/prices/base', {'diameter': 17, 'price': 'дорого'})
check('буквами — нельзя', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', '/api/paint/prices/base', {'diameter': 30, 'price': '100'})
check('чужой размер — нельзя', code == 400 and 'размера нет' in res['error'], str(res))
code, res = call('POST', f'/api/paint/options/{DIAMOND}', {'price': '2700,5'})
check('цена дополнения с запятой', code == 200 and res['price'] == '2700', str(res))
code, res = call('POST', f'/api/paint/options/{SAND}', {'per_wheel': False})
code, q = quote(17, 4, [SAND])
check('«за заказ» — одна штука, без «× 4»', q['lines'][1] == {'title': 'Пескоструйная обработка', 'total': '1 000 ₽'}, str(q))
code, res = call('POST', f'/api/paint/options/{SAND}', {'active': False})
check('скрыли — понятное сообщение', code == 200 and 'скрыто' in res['message'], str(res))
code, form = call('GET', '/api/paint')
check('скрытого нет в калькуляторе', SAND not in [o['id'] for o in form['options']], str(form['options']))
code, q = quote(17, 4, [SAND])
check('скрытое в счёт не попадает', len(q['lines']) == 1, str(q))
code, prices = call('GET', '/api/paint/prices')
check('в ценах скрытое осталось — не удалено', any(o['id'] == SAND and not o['active'] for o in prices['options']))
db.expire_all()
check('в базе дополнение на месте', db.get(PaintOption, SAND) is not None)
code, res = call('POST', '/api/paint/options/9999', {'price': '1'})
check('чужое дополнение — «не найдено»', code == 400 and 'не найдено' in res['error'], str(res))
code, res = call('POST', f'/api/paint/options/{DIAMOND}', {})
check('пустая правка — ошибка текстом', code == 400 and res['error'] == 'Нечего сохранять', str(res))

print('\n=== Через партнёра ===')
code, f = call('GET', '/api/paint/partner/form')
check('контрагентов нет — подсказка', code == 200 and not f['parties'] and 'Исполнителей нет' in f['message'], str(f))
painter = CalendarService(db).save_counterparty(name='Колор Диск', kind='покраска дисков')
code, f = call('GET', '/api/paint/partner/form')
check('партнёр в списке, «Иван» — оформил', f['parties'][0]['uid'] == painter.uid and f['creator'] == 1
      and KIND_PAINT in f['needs_client'], str(f)[:300])
job = {'party': painter.uid, 'name': 'Покраска дисков R18 × 4', 'kind': 'paint', 'plate': 'а111аа77',
       'client': 'Анна Семёнова', 'phone': '+79099018931', 'our': '24000', 'theirs': '', 'needs_client': True,
       'creator_id': 1, 'note': 'Алмазная проточка', 'salary': {'to': 'none'}}
code, res = call('POST', '/api/paint/partner/job', dict(job, party=''))
check('без партнёра — «Выберите партнёра»', code == 400 and res['error'] == 'Выберите партнёра', str(res))
code, res = call('POST', '/api/paint/partner/job', dict(job, our=''))
check('без цены клиенту — ошибка текстом', code == 400 and 'цену клиенту' in res['error'], str(res))
code, res = call('POST', '/api/paint/partner/job', dict(job, salary={'to': 'creator', 'mode': 'margin_pct', 'value': '10'},
                                                        creator_id=None))
check('«оформившему», а кто оформил не выбран — нельзя', code == 400 and 'кто оформил' in res['error'], str(res))
code, res = call('POST', '/api/paint/partner/job', job)
check('оформлено: наряд и что дальше', code == 200 and 'наряд №' in res['message']
      and 'карточке работы' in res['message'], str(res))
db.expire_all()
work = db.get(CalendarTask, res['id'])
check('работа у партнёра: покраска, согласование, пометка — дополнения',
      work.partner_kind == KIND_PAINT and work.partner_status == ST_AGREE and work.our_price == 24000
      and work.note == 'Алмазная проточка' and work.license_plate == 'А111АА77', str(work.__dict__)[:300])
check('наряд завёлся сам', work.order_id == res['order_id'] and db.get(WorkOrder, work.order_id) is not None)
code, card = call('GET', f'/api/cash/partners/{res["id"]}')
check('карточка работы открывается в «Кассе»', code == 200 and card['status_title'] == 'Согласование с партнёром', str(card))

print('\n=== Оформленные: сколько отдали партнёру (04.12.2026) ===')
code, d = call('GET', '/api/paint/done')
row = next((r for r in d['rows'] if r['id'] == PAINTED), None)
check('обе покраски в списке, без цены партнёра — две', code == 200 and len(d['rows']) == 2 and d['empty'] == 2, str(d))
check('наряд есть, цена клиенту — с калькулятора', row and row['order_id'] and row['our'] == '24 000 ₽' and not row['paid']
      and row['party'] == '' and row['theirs'] == '', str(row))
from services.salary_service import SalaryService
order_row = db.get(WorkOrder, row['order_id'])
check('наряд пробивается и без цены партнёра', SalaryService(db).unpriced_partners(order_row.id) == [])
code, res = call('POST', f'/api/paint/done/{PAINTED}', {'price': 'много'})
check('не число — ошибка текстом', code == 400 and 'числом' in res['error'], str(res))
code, res = call('POST', f'/api/paint/done/{PAINTED}', {'price': '15 000'})
check('вписали 15 000 — нам осталось 9 000', code == 200 and res['price'] == '15000' and res['margin'] == '9 000 ₽', str(res))
code, card = call('GET', f'/api/cash/partners/{PAINTED}')
check('карточка: партнёр не указан, зарплата — никому', card['party'] == '' and card['salary']['to'] == 'none', str(card)[:300])
code, res = call('POST', f'/api/cash/partners/{PAINTED}/rule', {'party': painter.uid, 'salary': {'to': 'people', 'mode': 'margin_pct',
                                                                                              'value': '10', 'people': [1]}})
code, card = call('GET', f'/api/cash/partners/{PAINTED}')
check('вписали партнёра и зарплату', card['party'] == painter.uid and card['salary']['people'] == [1]
      and card['salary']['value'] == '10', str(res) + str(card)[:300])
code, res = call('POST', f'/api/cash/partners/{PAINTED}/rule', {'party': painter.uid, 'salary': {'to': 'people', 'mode': 'margin_pct'}})
check('без «сколько» — ошибка текстом', code == 400 and 'сколько' in res['error'], str(res))
code, res = call('POST', f'/api/cash/partners/{PAINTED}/rule', {'party': painter.uid, 'salary': {'to': 'none'}})
check('вернули «никому»', code == 200, str(res))

print('\n=== Процент администратора с покраски — по настройке ===')
from services import directions
check('по умолчанию: с покраски нет, с других работ партнёров да',
      not directions.admin_paint_on(db) and directions.admin_partner_on(db))
from models import Employee
boss = Employee(name='Админ', admin_percent=10.0)
db.add(boss)
db.commit()
salary = SalaryService(db)
salary.order_admins = lambda order: {'tire': boss, 'wash': None, 'shop': None}
db.refresh(order_row)
check('с покраски администратору не идёт', salary.distribute(order_row)[0].get(boss.id) is None)
directions.set_admin_paint_on(db, True)
check('включили — 10% с 24 000', (salary.distribute(order_row)[0].get(boss.id) or {}).get('amount') == 2400.0,
      str(salary.distribute(order_row)))
directions.set_admin_paint_on(db, False)

print('\n=== Защита ключом ===')
code, res = call('GET', '/api/paint', key='wrong')
check('без ключа — нет доступа', code == 403, str(res))
code, res = call('POST', '/api/paint/order', dict(order, plate='К777КК77'), key='')
db.expire_all()
check('покраску без ключа не оформить', code == 403
      and db.query(CalendarTask).filter(CalendarTask.license_plate == 'К777КК77').count() == 0, str(res))
code, res = call('POST', '/api/paint/prices/base', {'diameter': 17, 'price': '1'}, key='x')
check('цены без ключа не поменять', code == 403, str(res))

print('\n=== + Дополнение и Удалить (29.11.2026) ===')
code, res = call('POST', '/api/paint/options', {'name': 'Полировка', 'price': '900', 'per_wheel': True,
                                                 'note': 'До блеска'})
check('добавили «Полировка» 900 ₽ за колесо', code == 200 and 'Полировка' in res['message'], str(res))
NEW_OPT = res.get('id')
code, data = call('GET', '/api/paint')
check('новое дополнение — в калькуляторе', any(o['id'] == NEW_OPT for o in data['options']), str(data['options'])[:300])
code, res = call('POST', '/api/paint/options', {'name': 'полировка', 'price': '100'})
check('такое уже есть — понятная ошибка', code == 400 and 'уже есть' in res['error'], str(res))
code, res = call('POST', '/api/paint/options', {'name': '', 'price': '100'})
check('без названия — нельзя', code == 400 and 'Впишите' in res['error'], str(res))
code, res = call('POST', '/api/paint/options', {'name': 'Чернение', 'price': 'много'})
check('цена буквами — понятная ошибка', code == 400 and 'числом' in res['error'], str(res))
code, res = call('DELETE', f'/api/paint/options/{NEW_OPT}')
code, data = call('GET', '/api/paint/prices')
check('удалили — пропало из цен', code == 200 and all(o['id'] != NEW_OPT for o in data['options']), str(res))
code, res = call('DELETE', '/api/paint/options/99999')
check('нет такого — понятная ошибка', code == 400 and 'не найдено' in res['error'], str(res))

server.stop()
db.close()
finish()
