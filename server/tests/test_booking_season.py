"""
Запись шиномонтажа «по сезону» (решение владельца 02.12.2026): вне сезона
кабинет её не предлагает и не принимает; «всегда» — как раньше. Мойка от
сезона шиномонтажа не зависит. Даты сезона присылает цех.
"""
import os
import sys
import tempfile
from datetime import date

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS_DIR))

_db_path = os.path.join(tempfile.gettempdir(), 'tire_booking_season_test.db')
if os.path.exists(_db_path):
    os.remove(_db_path)
os.environ['SERVER_DATABASE_URL'] = 'sqlite:///' + _db_path.replace(os.sep, '/')
os.environ['SERVER_SECRET_KEY'] = 'test-secret-key-booking-season'
os.environ['SERVER_SYNC_KEY'] = 'test-sync-booking-season'
os.environ['SERVER_MAIL_PROVIDER'] = 'log'

from fastapi.testclient import TestClient

from app.main import app
from app.database import SessionLocal
from app.models import Shop
from app.services import shop_settings
from app.services.booking_service import service_for, BookingError

_failures = []


def check(name, condition, detail=''):
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f' -- {detail}' if detail else ''))
    if not condition:
        _failures.append(name)


KEY = {'X-Sync-Key': os.environ['SERVER_SYNC_KEY']}

with TestClient(app) as http:
    http.post('/sync/push', headers=KEY, json={'settings': {'booking_enabled': '1'}})
    db = SessionLocal()
    shop = db.query(Shop).first()
    check('по умолчанию — запись всегда', shop_settings.booking_in_season(db, shop, date(2027, 1, 15)))
    db.close()

    http.post('/sync/push', headers=KEY, json={'settings': {
        'booking_season': '1', 'live_queue_autumn_from': '01.10', 'live_queue_spring_from': '01.04',
        'live_queue_season_days': '45'}})
    db = SessionLocal()
    shop = db.query(Shop).first()
    check('по сезону: 2 октября — да', shop_settings.booking_in_season(db, shop, date(2026, 10, 2)))
    check('по сезону: 20 ноября — нет', not shop_settings.booking_in_season(db, shop, date(2026, 11, 20)))
    check('по сезону: 20 апреля — да', shop_settings.booking_in_season(db, shop, date(2027, 4, 20)))
    shop_settings.set_value(db, 'live_queue_autumn_from', '15.12', shop=shop)
    check('сезон через Новый год', shop_settings.booking_in_season(db, shop, date(2027, 1, 10)))
    shop_settings.set_value(db, 'live_queue_autumn_from', '01.10', shop=shop)
    out_of_season = not shop_settings.booking_in_season(db, shop)
    if out_of_season:
        try:
            service_for(db, shop, 'tire')
            check('вне сезона — запись на шиномонтаж закрыта', False)
        except BookingError as e:
            check('вне сезона — запись на шиномонтаж закрыта', 'сезон' in str(e), str(e))
        check('и кабинет её не предлагает', not shop_settings.tire_booking_on(db, shop))
    shop_settings.set_value(db, 'booking_season', '0', shop=shop)
    check('«всегда» — снова открыта', shop_settings.tire_booking_on(db, shop) is True)

    print('\n=== Строго на целый час, не раньше чем за 2 часа (02.12.2026) ===')
    from datetime import datetime, timedelta
    service = service_for(db, shop, 'tire')
    now = datetime.combine(date.today(), datetime.min.time()).replace(hour=10, minute=15)
    for at, text in ((now.replace(hour=12, minute=0), 'не раньше чем за 2'),
                     (now.replace(hour=13, minute=30), 'целый час'),
                     (now.replace(hour=9, minute=0), 'прошло')):
        try:
            service.check_time(at, now)
            check(f'отказ: {text}', False)
        except BookingError as e:
            check(f'отказ: {text}', text in str(e), str(e))
    try:
        service.check_time(now.replace(hour=13, minute=0), now)
        check('13:00 при сейчас 10:15 — можно', True)
    except BookingError as e:
        check('13:00 при сейчас 10:15 — можно', False, str(e))
    check('шаг окон шиномонтажа — всегда час', service.slot_step() == 60)
    slots = [s['at'] for s in service.free_slots(date.today(), 60, now=now)]
    check('сегодня окна — с 13:00 и только на целый час', slots and slots[0] >= now + timedelta(hours=2)
          and all(s.minute == 0 for s in slots), str([s.strftime('%H:%M') for s in slots[:3]]))
    db.close()

print('-' * 60)
if _failures:
    print(f'ПРОВАЛЕНО ПРОВЕРОК: {len(_failures)}')
    sys.exit(1)
print('Все проверки пройдены')
