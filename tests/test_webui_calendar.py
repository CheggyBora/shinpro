"""
Новый вид, раздел «Календарь» (владелец 28.11.2026: все разделы — в новом
оформлении). Действия те же, что в старом экране (ui/calendar_tab.py,
ui/task_dialog.py, ui/car_info.py, ui/task_sections_editor.py):

  · месяц со списком дня (сегодня — с просроченными), неделя и день по
    часам: колонки, «без времени», одновременные записи рядом, «сейчас»;
  · ‹ › и «Сегодня» — на месяц, неделю или день;
  · фильтры по разделам и направлению — запоминаются той же настройкой;
  · задача и комментарий: проверки текстом, владелец по номеру, «Уведомить»
    (только в очередь Telegram — по-настоящему ничего не уходит);
  · «Сделано», перенос (+1 час, завтра, через неделю), правка, удаление;
  · работа у партнёра — своя карточка, здесь не правится;
  · «всё по машине», подсказка номера, разделы задач;
  · без ключа — нет доступа.
"""
import json
import urllib.parse
import urllib.request
import urllib.error
from datetime import timedelta

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('webui_calendar')
_setup.silence_dialogs()

import time as _time
import utils
from datetime import datetime as _datetime, time as _clock
_NOON = _datetime.combine(_datetime.now().date(), _clock(12, 0))
_BEGAN = _time.monotonic()
utils.get_moscow_time = lambda: _NOON + timedelta(seconds=_time.monotonic() - _BEGAN)

from config import init_db, SessionLocal
from models import CalendarTask
from models.calendar import TelegramOutbox
from services import OrderService, directions
from services.calendar_service import CalendarService
from services.partner_service import PartnerService
from services.settings_service import SettingsService

init_db()
db = SessionLocal()
TODAY = _NOON.date()
YESTERDAY = TODAY - timedelta(days=1)
SettingsService(db).set('telegram_recipients', json.dumps([
    {'chat_id': '1001', 'name': 'Иван', 'enabled': True, 'username': 'ivan_shiny'},
    {'chat_id': '1002', 'name': 'Маляр', 'enabled': True, 'username': 'paint_man'}]))
orders = OrderService(db)
first_order = orders.create_order('А123ВВ777', 'R16', 'car', client_name='Пётр Сидоров', client_phone='79991112233')
calendar = CalendarService(db)
party = calendar.save_counterparty(name='Шинсервис', kind='поставщик', telegram='@shin_service')

from webui import server, calendar_api
url = server.start()
base = url.split('/orders')[0]
token = url.split('token=')[1]
changes = []
calendar_api.on_changed = lambda what: changes.append(what)


def call(method, path, body=None, key=token):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={'X-Token': key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b'{}')
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


def task_body(**fields):
    body = {'kind': 'task', 'direction': 'tire', 'due_date': TODAY.isoformat(), 'due_time': '', 'end_time': '',
            'category': 'work', 'title': '', 'note': '', 'plate': '', 'party': '', 'amount': '', 'comment': ''}
    body.update(fields)
    return body


def outbox():
    db.expire_all()
    return db.query(TelegramOutbox).order_by(TelegramOutbox.id).all()


def fresh(task_id):
    db.expire_all()
    return db.query(CalendarTask).filter(CalendarTask.id == task_id).first()


print('=== Страница и доступ ===')
page = urllib.request.urlopen(base + '/calendar').read().decode('utf-8')
check('страница «Календарь» отдаётся', '<title>Календарь' in page and 'calendar.js' in page)
code, nav = call('GET', '/api/pages')
check('в меню «Календарь» ведёт на новый вид',
      any(s['title'] == 'Календарь' and s['path'] == '/calendar' for s in nav['sections']), str(nav)[:300])
code, res = call('GET', '/api/calendar', key='wrong-key')
check('без ключа — нет доступа', code == 403, str(res))

print('\n=== Пустой месяц ===')
code, data = call('GET', '/api/calendar')
check('открывается на месяце, на сегодняшнем дне', code == 200 and data['view'] == 'month'
      and data['day'] == TODAY.isoformat(), str(data)[:200])
check('клетки — целыми неделями с понедельника', len(data['month']['cells']) % 7 == 0
      and data['month']['weekdays'][0] == 'пн', str(len(data['month']['cells'])))
check('список дня пуст, просроченных нет', data['side']['rows'] == [] and data['overdue'] == 0, str(data['side']))
check('мойка выключена — строки направления нет', data['wash'] is False and data['directions'] == [])
check('фильтры: разделы шиномонтажа, «Комментарии», «Все»',
      [f['key'] for f in data['filters']] == ['work', 'storage', 'tires', 'paint', 'note', 'all']
      and all(f['on'] for f in data['filters']), str(data['filters']))

print('\n=== Проверки окна задачи ===')
code, res = call('POST', '/api/calendar/task', task_body())
check('без текста — «Напишите, что за задача»', code == 400 and res['error'] == 'Напишите, что за задача', str(res))
code, res = call('POST', '/api/calendar/task', task_body(kind='note'))
check('пустой комментарий — «Напишите комментарий»', code == 400 and res['error'] == 'Напишите комментарий', str(res))
code, res = call('POST', '/api/calendar/task', task_body(title='Позвонить', due_time='25:00'))
check('время «25:00» — не время', code == 400 and 'не время' in res['error'], str(res))
code, res = call('POST', '/api/calendar/task', task_body(title='Позвонить', due_time='11:00', end_time='10:00'))
check('«до» раньше «с» — ошибка', code == 400 and res['error'] == '«До» должно быть позже «с»', str(res))
code, res = call('POST', '/api/calendar/task', task_body(title='Позвонить', amount='много'))
check('сумма не числом — ошибка', code == 400 and 'Сумма — числом' in res['error'], str(res))
code, res = call('POST', '/api/calendar/task', task_body(title='Позвонить', due_date='32.13.2026'))
check('дата «32.13.2026» — не дата', code == 400 and 'не дата' in res['error'], str(res))
check('ничего не записалось', db.query(CalendarTask).count() == 0)

print('\n=== Окно новой задачи: кого уведомить ===')
code, form = call('GET', '/api/calendar/form')
check('люди из Telegram и отметки по разделу', code == 200 and [p['chat'] for p in form['people']] == ['1001', '1002']
      and set(form['notify_defaults']['work']) == {'1001', '1002'}, str(form)[:300])
check('контрагенты шиномонтажа с ником', form['parties']['tire'][0]['name'] == 'Шинсервис'
      and form['parties']['tire'][0]['telegram'] == 'shin_service', str(form['parties']))

print('\n=== Новая задача ===')
changes.clear()
code, res = call('POST', '/api/calendar/task', task_body(
    title='Заказать шины', due_time='10:00', end_time='11:30', plate='а123вв777', party=party.uid,
    note='Nokian R16 4 шт.\nуточнить цену', amount='18 700', notify=['1001'], personal=False))
check('сохранилась', code == 200 and res['ok'], str(res))
first = fresh(res['id'])
check('поля как в старом окне: номер, владелец, контрагент, сумма',
      first.license_plate == 'А123ВВ777' and first.client_name == 'Пётр Сидоров' and first.client_phone == '79991112233'
      and first.counterparty_uid == party.uid and first.amount == 18700 and first.created_by == 'Цех'
      and first.due_time == '10:00' and first.end_time == '11:30', str(first.__dict__)[:300])
sent = outbox()
check('в очередь Telegram — только отмеченному, контрагенту лично — нет',
      len(sent) == 1 and sent[0].chats == '1001' and sent[0].target is None and 'Заказать шины' in sent[0].text,
      str([(s.chats, s.target) for s in sent]))
check('старое окно узнаёт о правке', changes == ['calendar'], str(changes))

code, res = call('POST', '/api/calendar/task', task_body(title='Привезти комплект', due_time='10:30',
                                                         category='storage', party=party.uid))
second = res['id']
sent = outbox()
check('без отметок «Уведомить» — по разделу; контрагенту с ником — лично',
      len(sent) == 3 and sent[1].chats is None and sent[2].target == 'shin_service', str([(s.chats, s.target) for s in sent]))
code, res = call('POST', '/api/calendar/task', task_body(kind='note', comment='Свет отключат с 15:00\nпредупредить клиентов'))
note_id = res['id']
note = fresh(note_id)
check('комментарий: заголовок — первая строка, целиком в «подробно», в Telegram не уходит',
      note.kind == 'note' and note.title == 'Свет отключат с 15:00' and 'предупредить' in note.note
      and len(outbox()) == 3, note.title)
code, res = call('POST', '/api/calendar/task', task_body(title='Забрать диски из покраски', due_date=YESTERDAY.isoformat(),
                                                         category='paint', notify=[]))
late_id = res['id']
check('пустой список «Уведомить» — никому', len(outbox()) == 3, str(len(outbox())))

print('\n=== Месяц: список сегодняшнего дня ===')
code, data = call('GET', '/api/calendar')
rows = data['side']['rows']
check('сверху — просроченная вчерашняя с датой, потом сегодняшние по времени',
      [r['id'] for r in rows] == [late_id, first.id, second, note_id] and rows[0]['overdue']
      and rows[0]['when'] == YESTERDAY.strftime('%d.%m'), str([(r['id'], r['when']) for r in rows]))
check('строка задачи: время «с–до», раздел, номер, контрагент и сумма',
      rows[1]['when'] == '10:00–11:30' and rows[1]['cat_title'] == 'Рабочая' and rows[1]['plate'] == 'А123ВВ777'
      and 'Шинсервис' in rows[1]['sub'] and '18 700 ₽' in rows[1]['sub'] and 'Пётр Сидоров' in rows[1]['sub'], str(rows[1]))
check('подсказка при наведении — полный текст', 'уточнить цену' in rows[1]['tip'], rows[1]['tip'])
check('время прошло — отмечено, комментарий — без галочки', rows[1]['past'] and rows[3]['note'] and rows[3]['tone'] == 'note')
check('«Просрочено» — как «Календарь (N)» старого меню', data['overdue'] == calendar.overdue_count() == 3,
      str(data['overdue']))
cell = next(c for c in data['month']['cells'] if c['date'] == TODAY.isoformat())
check('в клетке сегодня — до трёх записей и «ещё N»', len(cell['items']) == 3 and cell['more'] == 0
      and cell['items'][0]['short'] == '10:00 Заказать шины' and cell['today'], str(cell)[:300])
code, side = call('GET', f'/api/calendar/day?day={YESTERDAY.isoformat()}')
check('щелчок по вчерашнему дню — его список: задача красная', side['rows'][0]['id'] == late_id
      and side['rows'][0]['late'] and side['rows'][0]['tone'] == 'late', str(side)[:300])

print('\n=== Неделя и день по часам ===')
code, res = call('POST', '/api/calendar/task', task_body(title='Встреча с поставщиком', due_time='10:15', end_time='10:45'))
overlap = res['id']
code, week = call('GET', f'/api/calendar?view=week&day={TODAY.isoformat()}')
cols = week['grid']['columns']
check('неделя — семь колонок с понедельника', len(cols) == 7 and cols[0]['head'].startswith('пн'), str([c['head'] for c in cols]))
today_col = next(c for c in cols if c['today'])
lanes = {i['id']: (i['lane'], i['lanes']) for i in today_col['timed']}
check('одновременные записи — рядом, а не друг на друге', lanes[first.id][1] == 3 and len({v[0] for v in lanes.values()}) == 3,
      str(lanes))
check('«без времени» — комментарий в полосе сверху', [i['id'] for i in today_col['loose']] == [note_id], str(today_col['loose']))
check('часы — по работе точки, «сейчас» отмечено', week['grid']['hours'][0] <= 10 and week['grid']['now'] == 12 * 60,
      str(week['grid']['hours']))
code, day = call('GET', f'/api/calendar?view=day&day={TODAY.isoformat()}')
cols = day['grid']['columns']
check('день — тремя колонками: вчера, выбранный вдвое шире, завтра',
      [c['weight'] for c in cols] == [1, 2, 1] and cols[1]['main'] and cols[0]['side'] == 'prev', str(cols)[:200])
check('просроченная — в «без времени» сегодняшнего дня с датой', cols[1]['loose'][0]['id'] == late_id
      and cols[1]['loose'][0]['short'].startswith(YESTERDAY.strftime('%d.%m')), str(cols[1]['loose']))

print('\n=== ‹ › и «Сегодня» ===')
code, res = call('GET', f'/api/calendar/shift?view=month&day={TODAY.isoformat()}&step=1')
nxt = (TODAY.replace(day=1) + timedelta(days=32)).replace(day=1)
check('месяц вперёд — первое число следующего', res['day'] == nxt.isoformat(), str(res))
code, res = call('GET', f'/api/calendar/shift?view=month&day={nxt.isoformat()}&step=-1')
check('назад в текущий месяц — сегодняшний день', res['day'] == TODAY.isoformat(), str(res))
code, res = call('GET', f'/api/calendar/shift?view=week&day={TODAY.isoformat()}&step=-1')
check('неделя назад — на 7 дней', res['day'] == (TODAY - timedelta(days=7)).isoformat(), str(res))

print('\n=== Фильтры ===')
call('POST', '/api/calendar/filter', {'toggle': 'storage'})
code, data = call('GET', '/api/calendar')
check('только «Хранение»', [r['id'] for r in data['side']['rows']] == [second]
      and [f['key'] for f in data['filters'] if f['on']] == ['storage'], str(data['side']['rows'])[:200])
check('запомнилось той же настройкой, что в старом окне', SettingsService(db).get('calendar_filter') == 'storage')
call('POST', '/api/calendar/filter', {'toggle': 'note'})
code, data = call('GET', '/api/calendar')
check('«Хранение» + «Комментарии»', {r['id'] for r in data['side']['rows']} == {second, note_id})
call('POST', '/api/calendar/filter', {'toggle': 'all'})
code, data = call('GET', '/api/calendar')
check('«Все» — снова всё', len(data['side']['rows']) == 5 and all(f['on'] for f in data['filters']))
code, res = call('POST', '/api/calendar/filter', {'toggle': 'чужой'})
check('неизвестный раздел — ошибка', code == 400, str(res))

print('\n=== Сделано, перенос, правка, удаление ===')
code, res = call('POST', f'/api/calendar/task/{first.id}/done', {'done': True})
row = fresh(first.id)
check('«Сделано» — с отметкой «Цех»', code == 200 and row.done_at is not None and row.done_by == 'Цех', str(res))
code, data = call('GET', '/api/calendar')
done_row = next(r for r in data['side']['rows'] if r['id'] == first.id)
check('в списке — зачёркнута, «сделано · Цех»', done_row['done'] and done_row['tone'] == 'done' and 'сделано · Цех' in done_row['sub'],
      done_row['sub'])
call('POST', f'/api/calendar/task/{first.id}/done', {'done': False})
check('«Вернуть в работу»', fresh(first.id).done_at is None)
code, res = call('POST', f'/api/calendar/task/{note_id}/done', {'done': True})
check('комментарий не отмечают', code == 400 and 'Комментарий не отмечают' in res['error'], str(res))
code, res = call('POST', f'/api/calendar/task/{first.id}/move', {'hours': 1})
row = fresh(first.id)
check('+1 час — длительность сохраняется', row.due_time == '11:00' and row.end_time == '12:30', res.get('message', ''))
code, res = call('POST', f'/api/calendar/task/{late_id}/move', {'days': 1})
check('«Завтра» у вчерашней — от сегодня', fresh(late_id).due_date == TODAY + timedelta(days=1), str(fresh(late_id).due_date))
code, res = call('POST', f'/api/calendar/task/{late_id}/move', {'days': 7})
check('«Через неделю»', fresh(late_id).due_date == TODAY + timedelta(days=8))
code, res = call('POST', f'/api/calendar/task/{late_id}/move', {})
check('перенос без срока — ошибка', code == 400, str(res))

code, card = call('GET', f'/api/calendar/task/{first.id}')
check('окно задачи: поля, владелец, кто создал', card['task']['title'] == 'Заказать шины' and card['task']['owner'].startswith('Пётр Сидоров')
      and card['task']['amount'] == '18700' and card['task']['info'].startswith('создал: Цех')
      and 'notify_defaults' not in card, str(card.get('task'))[:300])
before = len(outbox())
code, res = call('PATCH', f'/api/calendar/task/{first.id}', task_body(
    title='Заказать шины Nokian', due_date=card['task']['due_date'], due_time='11:00', end_time='12:30',
    plate='А123ВВ777', party=party.uid, amount='19000', category='tires'))
row = fresh(first.id)
check('правка: заголовок, раздел, сумма; в Telegram повторно не уходит',
      code == 200 and row.title == 'Заказать шины Nokian' and row.category == 'tires' and row.amount == 19000
      and len(outbox()) == before, str(res))
code, res = call('PATCH', f'/api/calendar/task/{note_id}', task_body(kind='task', title='Предупредить клиентов',
                                                                    note='свет с 15:00'))
check('комментарий сделали задачей — уходит в Telegram по разделу', code == 200 and fresh(note_id).kind == 'task'
      and len(outbox()) == before + 1 and outbox()[-1].chats is None, str(res))
code, res = call('PATCH', f'/api/calendar/task/{note_id}', task_body(kind='task', title='', note=''))
check('правка без текста — ошибка, задача не тронута', code == 400 and fresh(note_id).title == 'Предупредить клиентов', str(res))
code, res = call('POST', f'/api/calendar/task/{overlap}/delete', {})
check('удалить — запись помечена удалённой', code == 200 and fresh(overlap).deleted and res['message'] == 'Задача удалена', str(res))
code, res = call('GET', f'/api/calendar/task/{overlap}')
check('удалённую не открыть', code == 400 and res['error'] == 'Задача не найдена', str(res))

print('\n=== Работа у партнёра ===')
job = PartnerService(db).create_job(party.uid, 'Сварка диска', 3500, 2000, plate='К111КК77')
code, res = call('GET', f'/api/calendar/task/{job.id}')
check('открывается своей карточкой (раздел «Касса»)', code == 200 and res == {'id': job.id, 'partner': True}, str(res))
code, data = call('GET', '/api/calendar')
check('в календаре помечена как работа у партнёра', any(r['id'] == job.id and r['partner'] for r in data['side']['rows']))
code, res = call('PATCH', f'/api/calendar/task/{job.id}', task_body(title='Другое'))
check('правится только в своей карточке', code == 400 and 'работа у партнёра' in res['error'], str(res))
code, res = call('POST', f'/api/calendar/task/{job.id}/delete', {})
check('и не удаляется отсюда', code == 400 and not fresh(job.id).deleted, str(res))

print('\n=== Номер машины и «всё по машине» ===')
code, res = call('GET', '/api/calendar/plates?q=' + urllib.parse.quote('а12'))
check('подсказка номера', res['plates'][:1] == ['А123ВВ777'], str(res))
code, res = call('GET', '/api/calendar/plates?q=' + urllib.parse.quote('Сидоров'))
check('умный поиск — по владельцу', 'А123ВВ777' in res['plates'], str(res))
code, res = call('GET', '/api/calendar/owner?plate=' + urllib.parse.quote('а123вв777'))
check('владелец по номеру', res['plate'] == 'А123ВВ777' and res['owner'].startswith('Пётр Сидоров'), str(res))
code, info = call('GET', '/api/calendar/car?plate=' + urllib.parse.quote('А123ВВ777'))
check('всё по машине: владелец, задачи, наряды', code == 200 and info['owner'][0] == ['Имя', 'Пётр Сидоров']
      and any('Заказать шины Nokian' in t['text'] for t in info['tasks'])
      and info['orders'] and info['orders'][0]['text'].startswith(f'№{first_order.id}') and info['client_id'],
      str(info)[:400])
check('хранения нет — пусто', info['storage'] == [])
code, res = call('GET', '/api/calendar/car?plate=')
check('без номера — «Впишите номер машины»', code == 400 and res['error'] == 'Впишите номер машины', str(res))
code, res = call('GET', f'/api/calendar/photo/{first_order.id}')
check('снимка нет — понятный текст', code == 400 and res['error'] == 'Снимка нет', str(res))

print('\n=== Разделы задач ===')
code, res = call('POST', '/api/calendar/sections', {'title': 'Закупка'})
check('свой раздел — ключ c1', code == 200 and res['key'] == 'c1', str(res))
code, res = call('POST', '/api/calendar/sections', {'title': 'закупка'})
check('то же название — ошибка', code == 400 and 'уже есть' in res['error'], str(res))
code, data = call('GET', '/api/calendar')
check('новый раздел — в фильтре', any(f['key'] == 'c1' and f['title'] == 'Закупка' for f in data['filters']))
code, res = call('POST', '/api/calendar/task', task_body(title='Купить грузики', category='c1', notify=[]))
check('задача в своём разделе', code == 200 and fresh(res['id']).category == 'c1', str(res))
call('POST', '/api/calendar/sections/rename', {'key': 'c1', 'title': 'Закупки'})
code, res = call('POST', '/api/calendar/sections/color', {'key': 'c1'})
code, secs = call('GET', '/api/calendar/sections')
c1 = next(r for r in secs['rows'] if r['key'] == 'c1')
check('переименовали и перекрасили', c1['title'] == 'Закупки' and c1['background'] != '#fce7f3', str(c1))
code, res = call('POST', '/api/calendar/sections/color', {'key': 'work'})
check('у встроенного цвет не меняется', code == 400 and 'только у своих' in res['error'], str(res))
code, res = call('POST', '/api/calendar/sections/hidden', {'key': 'work'})
check('«Рабочую» не скрыть', code == 400 and '«Рабочую» скрыть нельзя' in res['error'], str(res))
call('POST', '/api/calendar/sections/hidden', {'key': 'c1'})
code, secs = call('GET', '/api/calendar/sections')
code, form = call('GET', '/api/calendar/form')
check('скрытый — «скрыт» и не предлагается в новой задаче',
      next(r for r in secs['rows'] if r['key'] == 'c1')['state'] == 'скрыт'
      and all(r['key'] != 'c1' for r in form['categories']['tire']), str(form['categories']['tire']))
grubs = db.query(CalendarTask).filter(CalendarTask.category == 'c1').first()
code, card = call('GET', f'/api/calendar/task/{grubs.id}')
check('у старой задачи скрытый раздел остаётся в окне', any(r['key'] == 'c1' and r['hidden'] for r in card['categories']['tire']),
      str(card['categories']['tire']))

print('\n=== Мойка: направление ===')
directions.set_enabled(db, True, True)
code, data = call('GET', '/api/calendar')
check('мойка включена — строка «Все / Шиномонтаж / Мойка»', [d['key'] for d in data['directions']] == ['all', 'tire', 'wash']
      and data['directions'][0]['on'], str(data['directions']))
check('разделы мойки — в фильтре', any(f['key'] == 'supply' for f in data['filters']))
code, res = call('POST', '/api/calendar/task', task_body(title='Привезти химию', direction=None))
check('новая задача без «Где» — не сохранить', code == 400 and res['error'] == 'Выберите, шиномонтаж это или мойка', str(res))
code, res = call('POST', '/api/calendar/task', task_body(title='Привезти химию', direction='wash', category='supply', notify=[]))
check('задача мойки', code == 200 and fresh(res['id']).direction == 'wash', str(res))
call('POST', '/api/calendar/filter', {'direction': 'wash'})
code, data = call('GET', '/api/calendar')
check('фильтр «Мойка» — только задачи мойки, с меткой', [r['title'] for r in data['side']['rows']] == ['Привезти химию']
      and data['side']['rows'][0]['dir_title'] == 'Мойка', str([r['title'] for r in data['side']['rows']]))
call('POST', '/api/calendar/filter', {'direction': 'all'})

server.stop()
db.close()
finish()
