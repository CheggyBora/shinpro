"""
Пробная точка «Заезд» для снимков программы: временная база, машины,
клиенты, наряды, смена. Своя база пользователя не трогается — всё во
временном файле (как в проверках, tests/_setup.py).

    base = demo_program.start(extra_seeds)   # → адрес страницы «Наряды» с ключом

Часы программы стоят на 12:40 сегодняшнего дня — снимки одинаковые.
"""
import os
import sys
import time as _time
from datetime import datetime, time as clock, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TESTS = os.path.join(ROOT, 'tests')
NOW = datetime.combine(datetime.now().date(), clock(12, 40))
CTX = {}          # общее для групп снимков: id нарядов, услуг, людей


def _prepare(name):
    sys.path.insert(0, TESTS)
    sys.path.insert(0, ROOT)
    os.chdir(TESTS)
    import _setup
    _setup.use_temp_db(f'site_shots_{name}')
    _setup.silence_dialogs()
    # Ничего не печатаем и не открываем на компьютере
    os.startfile = lambda *a, **k: None
    import utils
    began = _time.monotonic()
    utils.get_moscow_time = lambda: NOW + timedelta(seconds=_time.monotonic() - began)


def seed_base(db):
    from models import Service
    from services import EmployeeService, OrderService, directions
    from services.settings_service import SettingsService
    from services.shift_service import ShiftService
    from services.client_service import ClientService
    from utils import as_naive, get_moscow_time

    st = SettingsService(db)
    for key, value in {
        'company_name': 'Заезд', 'company_slogan': 'Шиномонтаж и мойка',
        'company_legal_name': 'ООО «Заезд»', 'company_inn': '7700000000',
        'company_address': 'г. Москва, ул. Примерная, д. 1', 'company_phone': '+7 900 000-00-00',
        'company_email': 'hello@zaezd.app', 'first_run': 'done',
    }.items():
        st.set(key, value)
    directions.set_enabled(db, True, True)
    ShiftService(db).open_shift(open_posts=2)
    staff = EmployeeService(db)
    people = {}
    for n, name in ((1, 'Иван'), (2, 'Пётр'), (3, 'Анна'), (4, 'Мария')):
        people[name] = staff.register_employee(n, name=name)
        staff.start_shift(n)

    def svc(name, **kw):
        s = db.query(Service).filter_by(name=name).first()
        if s is None:
            s = Service(name=name, vehicle_type='car', **kw)
            db.add(s)
        else:
            for k, v in kw.items():
                setattr(s, k, v)
        return s

    mount = svc('Съем+Установка', price_r16=1200, price_r17=1400, duration_minutes=20)
    balance = svc('Балансировка', price_r16=800, price_r17=900, duration_minutes=20)
    tire = svc('Шиномонтаж', price_r16=1000, price_r17=1200, duration_minutes=20)
    db.commit()

    clients = ClientService(db)
    orders = OrderService(db)
    now = as_naive(get_moscow_time())

    def job(plate, diameter, name, phone, items, masters, ago=None):
        o = orders.create_order(plate, diameter, 'car', client_name=name, client_phone=phone)
        for s_ in items:
            orders.add_service_to_order(o.id, s_.id)
        orders.set_order_masters(o.id, masters)
        orders.save_order_composition(o.id)
        if ago is not None:
            o.started_at = now - timedelta(minutes=ago)
        db.commit()
        return o

    ids = [p.id for p in people.values()]
    CTX.update(people={k: v.id for k, v in people.items()}, services={
        'mount': mount.id, 'balance': balance.id, 'tire': tire.id})
    main = job('А123ВС77', 'R16', 'Сергей Петров', '+79161234567', (mount, balance, tire), [ids[0]], 15)
    job('Х500ХХ77', 'R17', 'Ольга Смирнова', '+79035554567', (mount, balance), [ids[1]], 40)
    job('В200ВВ77', 'R16', 'Алексей Иванов', '+79267778899', (mount,), [ids[0]])
    CTX['order'] = main.id
    return CTX


def start(name='base', seeds=()):
    """Подготовить базу (база + свои наполнения групп) и запустить программу."""
    _prepare(name)
    from config import init_db, SessionLocal
    init_db()
    db = SessionLocal()
    try:
        seed_base(db)
        for seed in seeds:
            seed(db, CTX)
    finally:
        db.close()
    from webui import server
    url = server.start()
    base, token = url.split('/orders')[0].split('/welcome')[0], url.split('#token=')[1]
    return base, token
