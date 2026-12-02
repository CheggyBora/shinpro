"""
Быстрые кнопки (02.12.2026): «Забрать на покраску» из наряда — номер и
размер подставлены, количество кнопками; «Отправить» — задача в своём
разделе на сегодня и Telegram тем, кто отмечен у раздела. Кнопки свои:
добавить, убрать, раздел, что спрашивать, текст.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('quick_buttons')

from config import init_db, SessionLocal
from models import CalendarTask, TelegramOutbox
from services import OrderService, quick_buttons, telegram_outbox
from webui import orders_api
from webui.api import ApiError

init_db()
db = SessionLocal()

print('=== Готовые кнопки ===')
buttons = quick_buttons.all_buttons(db)
check('для начала — «Забрать на покраску» (хранение делает сама приёмка)',
      [b['title'] for b in buttons] == ['Забрать на покраску'], str(buttons))
paint = buttons[0]
check('текст: всё указали', quick_buttons.render(paint, {'plate': 'А123ВС77', 'size': 'R17', 'qty': '4'})
      == 'Забрать на покраску: А123ВС77, R17 — 4 шт.')
check('текст: размера нет — пропал вместе с запятой',
      quick_buttons.render(paint, {'plate': 'А123ВС77', 'qty': '2'}) == 'Забрать на покраску: А123ВС77 — 2 шт.')
check('текст: ничего — только название', quick_buttons.render(paint, {}) == 'Забрать на покраску',
      quick_buttons.render(paint, {}))

print('\n=== Из наряда: номер и размер подставлены ===')
order = OrderService(db).create_order('А123ВС77', 'R17', 'car', create_client=False)
data = orders_api.quick_list('tire', order.id)
check('кнопка видна в шиномонтаже', [b['id'] for b in data['buttons']] == ['paint'])
check('из наряда: номер и R17', data['prefill'] == {'plate': 'А123ВС77', 'size': 'R17'}, str(data['prefill']))
check('машины в цеху — для календаря', [c['plate'] for c in data['cars']] == ['А123ВС77'])

print('\n=== Отправить ===')
from services.settings_service import SettingsService
from services.telegram_service import TelegramService, Recipient as TelegramRecipient
tg = TelegramService(db)
tg.save_recipients([TelegramRecipient(chat_id='501', name='Маляр'), TelegramRecipient(chat_id='502', name='Хозяин')])
telegram_outbox.set_route(db, telegram_outbox.task_kind('paint'), ['501']) if hasattr(telegram_outbox, 'set_route') \
    else SettingsService(db).set(telegram_outbox.ROUTE_KEY.format(kind='task_paint'), '501')
res = orders_api.quick_fire({'id': 'paint', 'plate': 'а123вс77', 'size': 'R17', 'qty': '4', 'note': 'левый с бордюром'})
db.expire_all()
task = db.query(CalendarTask).order_by(CalendarTask.id.desc()).first()
check('задача в «Покраске» на сегодня', task.category == 'paint' and task.title == 'Забрать на покраску: А123ВС77, R17 — 4 шт.'
      and task.license_plate == 'А123ВС77' and task.note == 'левый с бордюром', f'{task.category} {task.title} {task.note}')
row = db.query(TelegramOutbox).order_by(TelegramOutbox.id.desc()).first()
check('в Telegram — разделу «Покраска»', row is not None and row.kind == 'task_paint' and 'Забрать на покраску' in row.text,
      row.kind if row else None)
check('ответ: куда и сколько получателей', 'Покраска' in res['message'] and '1 получателю' in res['message'], res['message'])
for body, text in (({'id': 'nope'}, 'нет'), ({'id': 'paint', 'qty': 'много'}, 'числом')):
    try:
        orders_api.quick_fire(body)
        check(f'отказ: {text}', False)
    except ApiError as e:
        check(f'отказ: {text}', text in str(e), str(e))

print('\n=== Свои кнопки ===')
for rows, text in (([{'title': '', 'section': 'paint'}], 'нет названия'),
                   ([{'title': 'X', 'section': 'nope'}], 'раздел'),
                   ([{'title': f'К{i}', 'section': 'paint'} for i in range(13)], 'не больше')):
    try:
        quick_buttons.save(db, rows)
        check(f'отказ: {text}', False)
    except quick_buttons.QuickError as e:
        check(f'отказ: {text}', text in str(e), str(e))
saved = quick_buttons.save(db, [{'id': 'paint', 'title': 'На покраску', 'section': 'paint', 'ask': ['plate', 'qty', 'junk'],
                                 'text': 'Покраска {номер} × {количество}'},
                                {'title': 'Купить вентили', 'section': 'tires', 'ask': ['qty'], 'text': 'Купить вентили: {количество} шт.'}])
check('сохранено: порядок, лишнее отброшено, новой — свой номер', [b['title'] for b in saved] == ['На покраску', 'Купить вентили']
      and saved[0]['ask'] == ['plate', 'qty'] and saved[1]['id'], str(saved))
check('в наряде — уже свои', [b['title'] for b in orders_api.quick_list('tire', order.id)['buttons']] == ['На покраску', 'Купить вентили'])
check('кнопки шиномонтажа в мойке не видны', orders_api.quick_list('wash')['buttons'] == [])
quick_buttons.save(db, [])
check('убрали все — пусто', orders_api.quick_list('tire')['buttons'] == [])

db.close()
finish()
