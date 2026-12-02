"""
Живой очереди больше нет (решение владельца 02.12.2026): старое «Посты и
очередь всегда / по сезону / без постов» один раз переводится в два
выключателя — посты (вкл/выкл) и запись (всегда / по сезону). Время работы
берётся из прежних часов записи и дальше живёт отдельно от них.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('posts_migration')

from config import init_db, SessionLocal
from init_data import migrate_posts_mode
from models import Settings
from services.live_queue_service import LiveQueueService
from services.settings_service import SettingsService

init_db()


def fresh(raw, booking=('08:00', '22:00'), wash=('09:00', '20:00')):
    db = SessionLocal()
    db.query(Settings).delete()
    db.commit()
    s = SettingsService(db)
    if raw is not None:
        s.set('live_queue_enabled', raw)
    s.set('booking_opens_at', booking[0])
    s.set('booking_closes_at', booking[1])
    s.set('wash_booking_opens_at', wash[0])
    s.set('wash_booking_closes_at', wash[1])
    migrate_posts_mode(db)
    return db


for raw, posts, season, title in (('1', True, False, '«всегда» → посты, запись всегда'),
                                  ('season', True, True, '«по сезону» → посты, запись по сезону'),
                                  ('0', False, False, '«без постов» → постов нет')):
    db = fresh(raw)
    q = LiveQueueService(db)
    check(title, q.enabled() is posts and q.booking_season() is season, f'{q.enabled()} {q.booking_season()}')
    db.close()

db = fresh('1')
s = SettingsService(db)
check('время работы — из прежних часов записи', (s.get('tire_work_opens_at'), s.get('tire_work_closes_at'))
      == ('08:00', '22:00') and (s.get('wash_work_opens_at'), s.get('wash_work_closes_at')) == ('09:00', '20:00'))
s.set('booking_opens_at', '10:00')
s.set('tire_posts_enabled', '0')
migrate_posts_mode(db)
check('второй раз не переводит: правки владельца целы', s.get('tire_work_opens_at') == '08:00'
      and s.get('tire_posts_enabled') == '0')
check('живой очереди нет: серверу «не ведётся»', LiveQueueService.live_queue_on() is False)
from services.sync_service import SyncService
pushed = SyncService(db)._collect_settings()
check('серверу: очередь выключена, сезон записи и даты', pushed.get('live_queue_enabled') == '0'
      and 'booking_season' in pushed and pushed.get('live_queue_autumn_from'), str({k: pushed.get(k) for k in (
          'live_queue_enabled', 'booking_season', 'live_queue_autumn_from')}))
db.close()
finish()
