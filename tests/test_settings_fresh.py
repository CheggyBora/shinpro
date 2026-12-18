"""
Настройки на новой точке: «Сохранить» срабатывает сразу (новый вид).

На свежей базе часы записи и даты сезона брались из базы с пустой
строкой вместо значения по умолчанию — поля открывались пустыми, и
«Сохранить» отказывал «Время «» непонятно». Вместе с ним не сохранялся
ключ звонков, и вход в дашборд по звонку не включался (30.10.2026).

Решение владельца 30.10.2026 после этого:
  · ошибка в одном поле не останавливает сохранение остальных — сказано,
    что и где не сохранилось;
  · удачный пробный звонок сохраняет ключ сам, без «Сохранить»;
  · закрытие записи раньше открытия (и одинаковые часы) не сохраняется,
    круглые сутки — 00:00–24:00 — сохраняются;
  · выключатель записи сохраняется в обе стороны.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('settings_fresh')

from config import init_db, SessionLocal
from services.settings_service import SettingsService
from services.sync_service import SyncService
from webui import settings_api as api

init_db()
api._nudge = lambda reason: None
KEY = api.login('0000')['key']


def settings():
    return SettingsService(SessionLocal())


form = api._form(SessionLocal())
check('часы записи — по умолчанию', form['booking_opens_at'] == '07:00' and form['booking_closes_at'] == '24:00',
      f"{form['booking_opens_at']} {form['booking_closes_at']}")
check('даты сезона — по умолчанию', form['season_autumn_at'] == '01.10', form['season_autumn_at'])

res = api.save(KEY, form, {'call_token': 'KEY-FROM-FLASHCALL'})
check('сохранилось без ошибок', res.get('saved') is True, str(res))
check('ключ звонков записан, звонок включён', settings().get('call_token') == 'KEY-FROM-FLASHCALL'
      and settings().get('call_provider') == 'flashcall')
sent = SyncService(SessionLocal()).collect_push()['settings']
check('ключ уходит на сервер', sent['call_provider'] == 'flashcall' and sent['call_token'] == 'KEY-FROM-FLASHCALL')

print('\n=== Ошибка в одном поле ===')
res = api.save(KEY, {**form, 'booking_opens_at': '', 'booking_posts': '5'}, {'call_token': 'SECOND-KEY'})
check('ключ всё равно сохранён', settings().get('call_token') == 'SECOND-KEY')
check('и другое правильное поле', settings().get('booking_posts') == '5')
check('неправильное осталось как было', settings().get('booking_opens_at') == '07:00')
check('сказано, что и где не сохранилось', res.get('saved') is False and 'остальное сохранено' in res['message']
      and [p['key'] for p in res['problems']] == ['booking_opens_at'], str(res))
res = api.save(KEY, {'booking_opens_at': '08:00'})
check('поправили — сохранилось', res.get('saved') is True and settings().get('booking_opens_at') == '08:00', str(res))

print('\n=== Часы записи ===')
for opens, closes, name in (('20:00', '09:00', 'закрытие раньше открытия'), ('09:00', '09:00', 'одинаковые часы')):
    res = api.save(KEY, {'booking_opens_at': opens, 'booking_closes_at': closes})
    check(f'{name} — не сохранено, сказано', res.get('saved') is False
          and 'раньше открытия' in res['problems'][0]['text'] and settings().get('booking_opens_at') == '08:00', str(res))
res = api.save(KEY, {'booking_opens_at': '00:00', 'booking_closes_at': '24:00'})
check('круглые сутки сохраняются', settings().get('booking_opens_at') == '00:00'
      and settings().get('booking_closes_at') == '24:00', str(res))

print('\n=== Выключатель записи ===')
check('по умолчанию запись включена', api._form(SessionLocal())['booking_enabled'] is True)
api.save(KEY, {'booking_enabled': False})
check('выключили — сохранилось', settings().get('booking_enabled') == '0')
api.save(KEY, {'booking_enabled': True})
check('и включается обратно', settings().get('booking_enabled') == '1')

print('\n=== Пробный звонок сохраняет ключ ===')
from services import flashcall
flashcall.get_phone = lambda token, phone: ('c1', '+74950000001', 60)
flashcall.status = lambda token, check_id: (flashcall.CONFIRMED, '+79099018931')
SettingsService(SessionLocal()).set('call_provider', 'off')
started = api.call_start(KEY, 'CHECKED-KEY', '+7 909 901-89-31')
check('номер для звонка выдан', started['dial'] == '+74950000001', str(started))
res = api.call_poll(KEY, started['check'])
check('«всё работает, ключ сохранён»', res['state'] == 'ok' and 'Ключ сохранён' in res['message'], str(res))
check('ключ записан без «Сохранить»', settings().get('call_token') == 'CHECKED-KEY'
      and settings().get('call_provider') == 'flashcall')

print('\n=== Telegram: отчёт за смену и проверка без бота ===')
from services.telegram_service import TelegramService, Recipient
db = SessionLocal()
TelegramService(db).save_recipients([Recipient('-100500', 'Владелец'), Recipient('-100600', 'Бухгалтер', enabled=False)])
db.close()
api.tg_route(KEY, 'shift', ['-100500', '-100600'])
people = TelegramService(SessionLocal()).get_recipients()
check('галочка «Отчёт за смену» включает получателя', [p.enabled for p in people] == [True, True],
      str([(p.chat_id, p.enabled) for p in people]))
res = api.tg_test(KEY)
check('бота нет — сказано, где подключить (дашборд)', res['ok'] is False and 'дашборд' in res['message'], str(res))
finish()
