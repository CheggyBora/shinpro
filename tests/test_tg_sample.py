"""
«Пробная рассылка» (решение владельца 02.12.2026): каждому отмеченному в
«Что кому отправлять» — по примеру каждого его сообщения, тем же
оформлением, что настоящие; помечены «Пример». Телеграм в тесте подменён.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('tg_sample')

from config import init_db, SessionLocal
from services import telegram_outbox
from services.settings_service import SettingsService
from services.telegram_service import TelegramService, Recipient
from webui import settings_api

init_db()
db = SessionLocal()
SettingsService(db).ensure_defaults()
tg = TelegramService(db)
sent = []
TelegramService._call = lambda self, method, fields, files=None: (
    sent.append((fields.get('chat_id'), fields.get('text'))) or True) if method == 'sendMessage' else {'username': 'rif_bot'}
tg.connect_local('123:TEST')
tg.save_recipients([Recipient('501', 'Хозяин', enabled=True), Recipient('502', 'Маляр', enabled=True)])
telegram_outbox.set_route(db, 'shift', ['501'])
telegram_outbox.set_route(db, 'task_paint', ['502'])
telegram_outbox.set_route(db, 'storage', ['501'])
db.commit()
key = settings_api.login('0000')['key']

# Старое сообщение, которому некого слать, очередь не держит
telegram_outbox.queue(db, 'task_supply', 'старое без получателей')

res = settings_api.tg_sample(key)
check('ушло', res['ok'], res['message'])
to_owner = [t for c, t in sent if c == '501']
to_painter = [t for c, t in sent if c == '502']
check('хозяину — отчёт за смену и хранение', any('Отчёт за смену' in t for t in to_owner)
      and any('Отвезти на склад' in t for t in to_owner), str([t[:40] for t in to_owner]))
check('маляру — задача покраски', any('Забрать на покраску' in t for t in to_painter), str([t[:40] for t in to_painter]))
check('всё помечено «Пример»', sent and all('Пример' in t for c, t in sent if 'старое' not in t))
check('маляру выручку не шлём', not any('Отчёт за смену' in t for t in to_painter))
db.close()
finish()
