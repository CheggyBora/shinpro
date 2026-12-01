"""Проверка раскладки «Наряды» и ленты записи на экране цеха РИФа (1280×1024)."""
KIND = 'program'
WINDOW = (1280, 1024)

NAMES = ['Правка литого диска', 'Runflat', 'Оптимизация балансировки', 'Замена вентиля', 'Подкачка/проверка давления',
         'Установка датчика давления', 'Ремонт кордовой заплаткой', 'Герметик обода', 'Шлифовка бортов диска',
         'Шлифовка ступицы', 'Обработка смазкой', 'Косметический ремонт шины', 'Ремонт жгутом', 'Ремонт латкой',
         'Мойка колёс', 'Хранение шин', 'Азот', 'Грибок', 'Вулканизация', 'Правка стального диска', 'Аргон',
         'Покраска диска', 'Снятие секреток', 'Пакеты для шин', 'Балансировка грузовая', 'Чернение резины']


def seed(db, ctx):
    from models import Service
    for i, name in enumerate(NAMES):
        db.add(Service(name=name, vehicle_type='car', price_r16=300 + 50 * i, duration_minutes=10))
    db.commit()
    from services.appointment_service import AppointmentService
    from utils import as_naive, get_moscow_time
    now = as_naive(get_moscow_time())
    svc = AppointmentService(db)
    for hh, plate, name, phone, comment in ((10, 'Е001КХ77', 'Олег', '+79161112233', 'R17, 4 колеса'),
                                            (13, 'Н222НН77', 'Ирина', '+79035554433', ''),
                                            (15, 'С333СС77', '', '+79267778800', 'шумит колесо')):
        a = svc.create(now.replace(hour=hh, minute=0), 60, client_name=name, license_plate=plate,
                       client_phone=phone, create_client=False, direction='tire')
        a.comment = comment or None
    db.commit()


SEEDS = [seed]


def opened(s):
    s.page('orders', 2.5)
    s.b.click('#tabs button, #tabs [role=tab]', 1.5)
    return s.grab()


def booking(s):
    s.page('booking', 3)
    return s.grab()


def booking_form(s):
    s.page('booking', 3)
    s.b.js("document.getElementById('gridBody').dispatchEvent(new MouseEvent('dblclick', {bubbles: true, "
           "clientY: document.getElementById('gridBody').getBoundingClientRect().top + "
           "document.getElementById('gridBody').getBoundingClientRect().height * (15.4 / 24)}))", 1.5)
    print('время в форме:', s.b.js("document.querySelector('.modal select[aria-label=\"Время\"]').value"),
          '· варианты:', s.b.js("[...document.querySelectorAll('.modal select[aria-label=\"Время\"] option')].slice(8, 12).map(o => o.value).join(' ')"))
    return s.grab()


SCENES = {'_layout-open': opened, '_layout-booking': booking, '_layout-form': booking_form}
