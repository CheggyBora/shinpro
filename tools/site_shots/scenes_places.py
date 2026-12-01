"""
Хранение шин, прайс, склад, график постов, покраска, календарь, запись.

    .venv/Scripts/python.exe tools/site_shots/run.py places [id ...]
"""
import json
import os
import time
from datetime import datetime, timedelta

KIND = 'program'
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# Наполнение
# ---------------------------------------------------------------------------

def _wheel_photo(label, mark, seed):
    """Простое правдоподобное «фото» колеса: диск, шина, тень, подпись не нужна."""
    import io
    import random
    from PIL import Image, ImageDraw, ImageFilter
    rnd = random.Random(seed)
    w, h = 900, 900
    bg = (rnd.randint(150, 175), rnd.randint(150, 170), rnd.randint(145, 160))
    img = Image.new('RGB', (w, h), bg)
    d = ImageDraw.Draw(img)
    # пол — плитка
    for y in range(0, h, 120):
        d.line((0, y + rnd.randint(-3, 3), w, y), fill=tuple(c - 18 for c in bg), width=3)
    for x in range(0, w, 160):
        d.line((x, 0, x + rnd.randint(-6, 6), h), fill=tuple(c - 14 for c in bg), width=3)
    cx, cy = w // 2 + rnd.randint(-30, 30), h // 2 + rnd.randint(-20, 20)
    shadow = Image.new('L', (w, h), 0)
    ImageDraw.Draw(shadow).ellipse((cx - 360, cy - 330, cx + 380, cy + 400), fill=120)
    img.paste((40, 40, 40), (0, 0), shadow.filter(ImageFilter.GaussianBlur(30)))
    d = ImageDraw.Draw(img)
    d.ellipse((cx - 360, cy - 360, cx + 360, cy + 360), fill=(28, 29, 31))
    for r in range(300, 360, 14):                      # протектор
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(45, 46, 49), width=4)
    d.ellipse((cx - 250, cy - 250, cx + 250, cy + 250), fill=(176, 180, 186))
    d.ellipse((cx - 232, cy - 232, cx + 232, cy + 232), fill=(150, 154, 160))
    import math
    for i in range(5):                                  # спицы
        a = i * 2 * math.pi / 5 + rnd.random() * 0.2
        pts = []
        for da, rr in ((-0.18, 60), (-0.08, 228), (0.08, 228), (0.18, 60)):
            pts.append((cx + rr * math.cos(a + da), cy + rr * math.sin(a + da)))
        d.polygon(pts, fill=(196, 200, 206))
    for i in range(5):
        a = i * 2 * math.pi / 5 + math.pi / 5
        d.ellipse((cx + 40 * math.cos(a) - 9, cy + 40 * math.sin(a) - 9, cx + 40 * math.cos(a) + 9,
                   cy + 40 * math.sin(a) + 9), fill=(90, 92, 96))
    d.ellipse((cx - 32, cy - 32, cx + 32, cy + 32), fill=(70, 72, 76))
    if mark and mark != 'Без повреждений':
        a = rnd.random() * math.pi * 2
        x, y = cx + 238 * math.cos(a), cy + 238 * math.sin(a)
        d.arc((cx - 240, cy - 240, cx + 240, cy + 240), math.degrees(a) - 9, math.degrees(a) + 9,
              fill=(110, 104, 98), width=9)
        d.ellipse((x - 4, y - 4, x + 4, y + 4), fill=(90, 85, 80))
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    out = io.BytesIO()
    img.save(out, 'JPEG', quality=86)
    return out.getvalue()


def _fake_storage_photos():
    """
    «Фото при сдаче» приходят с сервера (кабинет мастера). Сервера здесь
    нет — отдаём программе снимки, как отдал бы сервер.
    """
    from services import sync_service
    from webui import storage_api
    wheels = [('Переднее левое', 'Без повреждений', '', 'Иван', '10:12'),
              ('Переднее правое', 'Царапина на диске', 'на спице, мелкая', 'Иван', '10:13'),
              ('Заднее левое', 'Без повреждений', '', 'Иван', '10:14'),
              ('Заднее правое', 'Бордюрка', 'по внешнему краю', 'Иван', '10:15')]
    day = datetime.now().strftime('%Y-%m-%d')
    found = {'photos': [{'id': i + 1, 'wheel_title': w, 'mark': m, 'comment': c, 'author': a,
                         'created_at': f'{day}T{t}:00'} for i, (w, m, c, a, t) in enumerate(wheels)]}
    files = {i + 1: _wheel_photo(w, m, i) for i, (w, m, *_rest) in enumerate(wheels)}
    cls = sync_service.SyncService
    original = storage_api.photos

    def photos(storage_id):
        saved = (cls.is_enabled, cls.storage_photos, cls.storage_photo_file)
        cls.is_enabled = lambda self: True
        cls.storage_photos = lambda self, sid: found
        cls.storage_photo_file = lambda self, pid: files[int(pid)]
        try:
            return original(storage_id)
        finally:
            cls.is_enabled, cls.storage_photos, cls.storage_photo_file = saved

    storage_api.photos = photos


def seed_places(db, ctx):
    from models import Service, TireStorage
    from services import EmployeeService, OrderService
    from services.settings_service import SettingsService
    from services.tire_storage_service import TireStorageService
    from services.calendar_service import CalendarService
    from services.stock_service import StockService
    from services.live_queue_service import LiveQueueService
    from services.wash_timing import WashTiming, TireTiming
    from services.appointment_service import AppointmentService
    from utils import as_naive, get_moscow_time

    # Как при настоящем запуске программы (main.py): услуга «Хранение шин»,
    # цены хранения, настройки по умолчанию
    from init_data import initialize_data
    initialize_data()
    st = SettingsService(db)
    now = as_naive(get_moscow_time())
    today = now.date()

    # --- Хранение ------------------------------------------------------------
    # Прайс шиномонтажа — по всем размерам (в основе только R16/R17)
    ladders = {'mount': (1000, 1000, 1100, 1200, 1400, 1600, 1800, 2000, 2200, 2500, 2800, 3000),
               'tire': (800, 800, 900, 1000, 1200, 1400, 1600, 1800, 2000, 2300, 2600, 2800),
               'balance': (600, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1500, 1700, 1900)}
    for key, prices in ladders.items():
        svc = db.get(Service, ctx['services'][key])
        for r, price in zip(range(13, 25), prices):
            setattr(svc, f'price_r{r}', price)
    db.commit()
    st.set('storage_photo_enabled', '1')
    storage = TireStorageService(db)
    sets = [
        # номер, клиент, телефон, тип, R, диски, марка, износ, принят дней назад
        ('Е321КХ77', 'Марина Соколова', '+79154441122', 'Шины с дисками', 'R17', 'Литые', 'Michelin X-Ice North 4', '6 мм', 175),
        ('О808ОО197', 'Дмитрий Орлов', '+79267003344', 'Шины', 'R16', None, 'Nokian Hakkapeliitta 10', '7 мм', 40),
        ('Т515ТМ77', 'Игорь Белов', '+79031237788', 'Шины с дисками', 'R18', 'Литые', 'Continental IceContact 3', '5 мм', 186),
        ('Р909РУ750', 'Анна Ковалёва', '+79859990011', 'Шины', 'R15', None, 'Pirelli Ice Zero', '8 мм', 20),
        ('С123СК77', 'Павел Никитин', '+79162225566', 'Шины с дисками', 'R19', 'Литые', 'Bridgestone Blizzak', '6 мм', 12),
        ('М404МВ799', 'Олег Зайцев', '+79094448899', 'Шины', 'R17', None, 'Yokohama iceGUARD', '4 мм', 200),
    ]
    rows = []
    for plate, name, phone, kind, r, wheel, brand, wear, ago in sets:
        row = storage.accept_storage(plate, '77 12 345678', kind, r, brand, 'нет', wear,
                                     wheel_type=wheel, client_name=name, client_phone=phone, vehicle_type='car')
        row.accepted_date = now - timedelta(days=ago)
        row.expires_at = storage.deadline_for(row.accepted_date)
        rows.append(row)
    rows[-1].status = 'released'
    rows[-1].released_date = now - timedelta(days=3)
    db.commit()
    cal = CalendarService(db)
    cal.storage_from_warehouse(rows[0], (today + timedelta(days=1)).isoformat(), '10:00', 'Запись на перекидку')
    cal.storage_from_warehouse(rows[1], today.isoformat(), '15:00', 'Клиент приедет после обеда')
    ctx['storage'] = [r.id for r in rows]
    _fake_storage_photos()

    # --- Мойка: прайс ----------------------------------------------------------
    wash_rows = [
        # имя, группа, цвет, цены (седан, кросс, джип, минивэн), минуты
        ('Комплексная мойка', 'Мойка', '#2563eb', (1500, 1800, 2100, 2300), (50, 60, 70, 75)),
        ('Мойка кузова, 2 фазы', 'Мойка', '#0f766e', (900, 1100, 1300, 1400), (30, 35, 40, 45)),
        ('Уборка салона', 'Мойка', '#15803d', (1200, 1400, 1700, 1900), (30, 40, 45, 50)),
        ('Полировка кузова', 'Детейлинг', '#b45309', (8000, 9500, 11000, 12000), (240, 270, 300, 320)),
        ('Керамика, 1 слой', 'Детейлинг', '#7c3aed', (15000, 18000, 21000, 23000), (300, 330, 360, 380)),
        ('Химчистка салона', 'Детейлинг', '#be185d', (9000, 11000, 13000, 15000), (240, 270, 300, 330)),
    ]
    for name, group, color, prices, minutes in wash_rows:
        svc = db.query(Service).filter_by(name=name, direction='wash').first()
        if svc is None:
            svc = Service(name=name, direction='wash', vehicle_type='car')
            db.add(svc)
        svc.group_name, svc.color, svc.is_active, svc.is_deleted = group, color, True, False
        svc.price_sedan, svc.price_crossover, svc.price_jeep, svc.price_minivan = prices
        svc.minutes_sedan, svc.minutes_crossover, svc.minutes_jeep, svc.minutes_minivan = minutes
    db.commit()
    keep = {r[0] for r in wash_rows}
    for svc in db.query(Service).filter_by(direction='wash').all():
        if svc.name not in keep and not svc.is_goods:
            svc.is_active, svc.is_deleted = False, True
    db.commit()

    # --- Склад ----------------------------------------------------------------
    stock = StockService(db)
    stock.set_enabled(True)
    items = {}
    for name, direction, kind, unit, qty, minimum, price, purchase in (
            ('Грузик 10 г', 'tire', 'material', 'шт', 36, 100, 5, 2),
            ('Грузик самоклеящийся 5 г', 'tire', 'material', 'шт', 420, 200, 4, 1.5),
            ('Вентиль TR414', 'tire', 'material', 'шт', 85, 40, 60, 18),
            ('Жгут для ремонта', 'tire', 'material', 'шт', 64, 30, 50, 12),
            ('Монтажная паста', 'tire', 'material', 'кг', 3.5, 1, 450, 220),
            ('Шина Nokian Hakkapeliitta 10 205/55 R16', 'tire', 'goods', 'шт', 8, 4, 9800, 7600),
            ('Колпачок на вентиль, хром', 'tire', 'goods', 'шт', 120, 20, 50, 9),
            ('Автошампунь двухфазный', 'wash', 'material', 'л', -2, 10, 0, 310),
            ('Воск горячий', 'wash', 'material', 'л', 14, 5, 0, 640),
            ('Ароматизатор «Ёлочка»', 'wash', 'goods', 'шт', 46, 10, 150, 45),
    ):
        items[name] = stock.save_item(name=name, direction=direction, kind=kind, unit=unit, quantity=qty,
                                      min_quantity=minimum, price=price, purchase_price=purchase)
    stock.set_material(ctx['services']['balance'], items['Грузик 10 г'].id, 4)
    stock.set_material(ctx['services']['mount'], items['Монтажная паста'].id, 0.02)
    stock.set_material(ctx['services']['tire'], items['Вентиль TR414'].id, 4)
    ctx['stock_grain'] = items['Грузик 10 г'].id

    # --- Посты и график -------------------------------------------------------
    st.set('wash_posts', '3')
    st.set('order_base_minutes', '10')
    wash, tire = WashTiming(db), TireTiming(db)
    for p in (1, 2, 3):
        wash.set_hours(p, '09:00', '21:00')
        tire.set_hours(p, '09:00', '21:00')
    from models import WorkOrder
    orders = OrderService(db)
    open_orders = db.query(WorkOrder).filter(WorkOrder.status != 'paid').order_by(WorkOrder.id).all()
    # А123ВС77 — пост 1, делают; Х500ХХ77 — пост 2, делают; В200ВВ77 — ждёт пост 1
    for order, post in zip(open_orders, (1, 2, 1)):
        order.post_number = post
    db.commit()
    people = ctx['people']
    q = lambda n: db.query(Service).filter_by(name=n, direction='wash').first()

    def wash_job(plate, post, ago, washers, names, klass='sedan'):
        o = orders.create_order(plate, '', 'car', create_client=False, directions=['wash'], wash_class=klass)
        o.wash_post_number = post
        db.commit()
        for n in names:
            orders.add_service_to_order(o.id, q(n).id)
        orders.set_wash_masters(o.id, washers)
        if ago is not None:
            o.wash_started_at = now - timedelta(minutes=ago)
        db.commit()
        return o

    wash_job('К555КК77', 1, 20, [people['Анна']], ['Мойка кузова, 2 фазы', 'Уборка салона'])
    wash_job('М777ММ77', 2, 95, [people['Мария']], ['Комплексная мойка'], 'crossover')
    wash_job('Н246НЕ77', 1, None, [people['Анна']], ['Мойка кузова, 2 фазы'])
    done = wash_job('Р150РА77', 3, 150, [people['Мария']], ['Мойка кузова, 2 фазы'])
    done.wash_done_at = now - timedelta(minutes=110)
    db.commit()
    ctx['wash_order'] = done.id

    # Записи на сегодня — шиномонтаж (лента записи и график)
    booking = AppointmentService(db)
    for hh, mm, plate, name, phone, mins in ((9, 0, 'Е001КХ77', 'Олег', '+79260001122', 60),
                                            (10, 0, 'К313КС77', 'Елена', '+79160009911', 60),
                                            (10, 0, 'Н222НН77', 'Ирина', '+79160002233', 60),
                                            (14, 0, 'С333СС77', 'Павел', '+79030003344', 60),
                                            (15, 0, 'Т444ТТ77', 'Светлана', '+79850004455', 60),
                                            (15, 0, 'Х612ХА77', 'Артём', '+79250007788', 60),
                                            (16, 0, 'У717УК77', 'Роман', '+79150005566', 60),
                                            (18, 0, 'А900АР77', 'Виктор', '+79260006677', 60)):
        booking.create(now.replace(hour=hh, minute=mm), mins, client_name=name, client_phone=phone,
                       license_plate=plate, create_client=False, direction='tire')
    booking.create(now.replace(hour=16, minute=0), 60, license_plate='А100АА77', client_name='Юрий',
                   create_client=False, direction='wash', wash_class='sedan')

    # Живая очередь
    live = LiveQueueService(db)
    live.set_mode('on')
    live.add('К100КК77', '+79990001122', 'R16', True, source='qr', joined_at=now - timedelta(minutes=24))
    live.add('М200ММ77', '+79990003344', 'R17', False, source='qr', joined_at=now - timedelta(minutes=17))
    live.add('В350ВО77', None, 'R15', True, source='shop', joined_at=now - timedelta(minutes=6))

    # --- Календарь ------------------------------------------------------------
    from models.calendar import WORK, STORAGE, PAINT, KIND_NOTE
    first = today.replace(day=1)
    tasks = [
        (WORK, -2, '10:00', 'Позвонить поставщику грузиков', None, None),
        (STORAGE, 0, '15:00', 'Выдать комплект Т515ТМ77', 'Т515ТМ77', None),
        (PAINT, 1, '12:00', 'Покраска R17, 4 колеса — графит', 'О808ОО197', 14000),
        (WORK, 1, '09:00', 'Приедет проверка огнетушителей', None, None),
        (STORAGE, 3, '11:00', 'Перекидка Е321КХ77', 'Е321КХ77', None),
        (PAINT, 5, None, 'Забрать диски у маляра', None, None),
        (WORK, 7, '18:00', 'Инвентаризация склада', None, None),
        (PAINT, -5, None, 'Покраска R16, 2 колеса', 'Р909РУ750', 6000),
        (WORK, 9, None, 'Заказать пакеты для шин', None, None),
        (STORAGE, 12, '10:00', 'Отвезти 6 комплектов на склад', None, None),
        (WORK, -8, '10:00', 'Проверить компрессор', None, None),
        (PAINT, 14, None, 'Покраска R18, 4 колеса — чёрный мат', 'С123СК77', 16000),
    ]
    made = []
    for cat, delta, tm, title, plate, amount in tasks:
        day = today + timedelta(days=delta)
        made.append(cal.create(title, day.isoformat(), category=cat, due_time=tm, license_plate=plate,
                               amount=amount, created_by='Администратор'))
    for t in made:
        if (t.due_date < today and t.title != 'Позвонить поставщику грузиков'):
            cal.set_done(t, True, by='Иван')
    cal.create('Дмитрий в отпуске до пятницы', today.isoformat(), kind=KIND_NOTE)
    ctx['first_day'] = first.isoformat()

    # Telegram: кому писать (бот не нужен — окно только показывает людей)
    st.set('telegram_recipients', json.dumps([
        {'chat_id': '100001', 'name': 'Владелец', 'enabled': True, 'username': 'zaezd_owner'},
        {'chat_id': '100002', 'name': 'Маляр Дмитрий', 'enabled': True, 'username': 'dmitry_paint'},
        {'chat_id': '100003', 'name': 'Склад, Сергей', 'enabled': True, 'username': 'sklad_sergey'},
    ], ensure_ascii=False))


SEEDS = [seed_places]


# ---------------------------------------------------------------------------
# Помощники
# ---------------------------------------------------------------------------

def go(s, where, wait=2.0, **params):
    extra = ''.join(f'&{k}={v}' for k, v in params.items())
    s.b.go('about:blank', 0.1)          # смена одного #… страницу не перезагружает
    s.b.go(f'{s.base}/{where}#token={s.token}&theme=light{extra}', wait)


def modal(s, pad=16, wait=0.8):
    s.b.until('!document.getElementById("modal").hidden')
    time.sleep(wait)
    s.b.js('document.activeElement && document.activeElement.blur()')
    return s.grab('#modal .modal', pad=pad)


def db_set(key, value):
    from config import SessionLocal
    from services.settings_service import SettingsService
    db = SessionLocal()
    try:
        SettingsService(db).set(key, value)
    finally:
        db.close()


def no_toast(s):
    s.b.js('document.getElementById("toast") && (document.getElementById("toast").hidden = true)')


# ---------------------------------------------------------------------------
# Хранение
# ---------------------------------------------------------------------------

def fill_accept(s):
    go(s, 'storage', tab='accept')
    s.b.until('document.querySelectorAll("#fDiameter option").length > 3')
    b = s.b
    b.fill('#fPlate', 'А123ВС77')
    b.fill('#fLicense', '77 05 123456')
    b.fill('#fName', 'Сергей Петров')
    b.fill('#fPhone', '+7 916 123-45-67')
    b.js('document.getElementById("fType").value = "Шины с дисками"; '
         'document.getElementById("fType").dispatchEvent(new Event("change"))')
    b.js('document.getElementById("fDiameter").value = "R17"; '
         'document.getElementById("fDiameter").dispatchEvent(new Event("change"))')
    b.js('document.getElementById("fWheel").value = "Литые"')
    b.fill('#fBrand', 'Michelin X-Ice North 4')
    b.fill('#fWear', '6 мм')
    b.fill('#fDamage', 'нет')
    b.fill('#fComments', 'в пакетах, болты в багажнике')
    b.js('document.activeElement && document.activeElement.blur()')
    time.sleep(0.4)


def to_bottom(s, selector, pad=24):
    r = s.b.rect(selector)
    return (0, 0, s.b.width, min(s.b.height, r['y'] + r['h'] + pad))


def storage_accept_form(s):
    fill_accept(s)
    return s.grab(to_bottom(s, '#acceptForm'), callouts=('#fName', '#fType', '#fPrice', '.sg-paybtn'))


def storage_accept_pay(s):
    fill_accept(s)
    s.b.click('.sg-paybtn')
    return modal(s)


def storage_accept_done(s):
    fill_accept(s)
    s.b.click('.sg-paybtn')
    s.b.until('!document.getElementById("modal").hidden')
    time.sleep(0.5)
    s.b.click('#modalBody .btn.accent')
    try:
        s.b.until('document.getElementById("modalTitle").textContent.includes("принят")')
    except TimeoutError:
        raise RuntimeError('нет окна «принят»: ' + str(s.b.js('document.getElementById("toast").textContent')))
    no_toast(s)
    return modal(s)


def release_page(s, select=None):
    go(s, 'storage', tab='release')
    s.b.until('document.querySelectorAll("#rows tr").length > 2')
    if select:
        s.b.js(f'''[...document.querySelectorAll("#rows tr")].find(t => t.textContent.includes("{select}")).click()''',
               0.3)


def storage_release_list(s):
    release_page(s, 'С123СК77')
    return s.grab(callouts=('#query', '#rows tr:nth-child(2)', '#transitBtn', '#releaseBtn'))


def storage_transit(s):
    release_page(s)
    s.b.click('#transitBtn')
    s.b.until('document.querySelectorAll("#modalBody tbody tr").length >= 2')
    s.b.js('document.querySelector("#modalBody tbody tr").click()', 0.4)
    return modal(s)


def storage_call_dialog(s):
    release_page(s)
    sid = s.ctx['storage'][4]
    go(s, 'storage', tab='release', call=sid)
    return modal(s)


def storage_photos_view(s):
    release_page(s, 'Е321КХ77')
    s.b.click('#photoBtn')
    s.b.until('document.querySelectorAll("#modalBody img").length >= 4')
    time.sleep(0.8)
    return modal(s)


# ---------------------------------------------------------------------------
# Прайс
# ---------------------------------------------------------------------------

def price_login(s, mode='tire'):
    go(s, 'price', mode=mode)
    if s.b.js('!document.getElementById("loginPage").hidden'):
        s.b.fill('#pin', '0000')
        s.b.js('document.getElementById("loginForm").requestSubmit()')
    s.b.until('!document.getElementById("mainPage").hidden')
    time.sleep(1.0)
    s.b.js('document.getElementById("pinWarn").hidden = true')


def price_storage_prices(s):
    price_login(s, 'tire')
    s.b.fill('#st-storage_price_r17', '5500')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.3)
    return s.grab(callouts=('.pr-storage h2', '#st-storage_price_r17', '#saveBtn'))


def price_wash_editor(s):
    db_set('wash_title', '')
    price_login(s, 'wash')
    s.b.js('''(() => { const tr = [...document.querySelectorAll("#washRows tr")]
              .find(t => t.textContent.includes("Комплексная мойка"));
              tr.click(); tr.dispatchEvent(new MouseEvent("dblclick", {bubbles: true})); })()''', 0.6)
    s.b.until('!document.getElementById("modal").hidden')
    time.sleep(0.5)
    s.b.js('document.activeElement && document.activeElement.blur()')
    return s.grab('#modal .modal', pad=16, callouts=('.pr-wgrid > span:nth-child(4)', '.pr-wgrid input', '.pr-swatches'))


def price_wash_groups(s):
    db_set('wash_title', 'Детейлинг')
    try:
        price_login(s, 'wash')
        s.b.js('''[...document.querySelectorAll("#washRows tr")].find(t => t.textContent.includes("Полировка")).click()''', 0.3)
        s.b.click('#washGroup')
        s.b.until('!document.getElementById("modal").hidden')
        time.sleep(0.5)
        s.b.js('document.activeElement && document.activeElement.blur()')
        return s.grab(callouts=('#mode button[data-dir="wash"]', '#washRows .pr-tag', '#washGroup'))
    finally:
        db_set('wash_title', '')


# ---------------------------------------------------------------------------
# Склад
# ---------------------------------------------------------------------------

def stock_list(s):
    go(s, 'stock')
    s.b.until('document.querySelectorAll("#rows tr").length > 3')
    time.sleep(0.5)
    return s.grab(callouts=('#rows tr:nth-child(3)', '#rows tr.low, #rows tr.neg, #rows tr[class]', '#receiveBtn',
                            '#recipesBtn'))


def stock_materials(s):
    go(s, 'stock', open=f'recipes-{s.ctx["services"]["balance"]}', rdir='tire')
    s.b.until('document.querySelectorAll("#modalBody .sk-rtable tbody tr").length >= 1')
    return modal(s)


def stock_receive(s):
    go(s, 'stock', open=f'receive-{s.ctx["stock_grain"]}')
    s.b.until('!document.getElementById("modal").hidden')
    s.b.js('''(() => { const f = document.querySelectorAll("#modalBody input.sk-num");
              f[0].value = "500"; f[1].value = "2"; })()''')
    s.b.fill('#modalBody input[placeholder="поставщик, накладная"]', 'ООО «ШинТорг», накладная 1482')
    return modal(s)


# ---------------------------------------------------------------------------
# График постов, покраска
# ---------------------------------------------------------------------------

def timeline_board(s):
    go(s, 'timeline', wait=2.5)
    s.b.until('document.querySelectorAll("#board *").length > 20')
    time.sleep(0.6)
    s.b.js('''document.querySelectorAll(".tl-card").forEach((c) => {
      if (c.textContent.includes("Х500ХХ77")) c.dataset.shot = "main";
      if (c.textContent.includes("К555КК77")) c.dataset.shot = "other"; })''')
    return s.grab(to_bottom(s, '.tl-legend', 16), callouts=('.tl-lab', '.tl-card[data-shot=main]', '.tl-now',
                                                             '.tl-card[data-shot=other]'))


def paint_calculator(s):
    go(s, 'paint', d=17, w=4, o='1', plate='Х500ХХ77', wait=2.5)
    time.sleep(0.6)
    return s.grab(callouts=('#sizes', '#options', '#lines', '#orderBtn'))


def paint_prices(s):
    go(s, 'paint', open='prices', wait=2.5)
    return modal(s)


# ---------------------------------------------------------------------------
# Календарь, запись
# ---------------------------------------------------------------------------

def calendar_month(s):
    go(s, 'calendar', view='month', wait=2.5)
    time.sleep(0.5)
    return s.grab(callouts=('#views', '.cl-f.cat', '.cl-cell:not(.today) .cl-it', '.cl-row.note'))


def calendar_task_dialog(s):
    go(s, 'calendar', view='month', open='task', wait=2.5)
    s.b.until('!document.getElementById("modal").hidden')
    b = s.b
    inside = 'document.getElementById("modalBody")'
    b.click('Шиномонтаж', within=inside, wait=0.3)
    b.click('Покраска', within=inside, wait=0.3)
    tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%d')
    b.fill('#modalBody input[aria-label="Дата"]', tomorrow)
    b.fill('#modalBody input[aria-label="Время с"]', '10:00')
    b.fill('#modalBody input[aria-label="Время до"]', '11:00')
    b.fill('#modalBody .cl-carrow input', 'А123ВС77')
    b.fill('#modalBody input[aria-label="Что сделать"]', 'Забрать диски у маляра')
    b.fill('#modalBody input[aria-label="Сумма"]', '14000')
    # Уведомить — только маляра
    b.js('''[...document.querySelectorAll("#modalBody .cl-checkline")].forEach((l) => {
      const box = l.querySelector("input"); const want = l.textContent.includes("Маляр");
      if (box.checked !== want) box.click(); })''', 0.3)
    b.js('document.querySelector("#modalBody .plate-list, #modalBody [role=listbox]") && '
         'document.querySelectorAll("#modalBody [role=listbox]").forEach(x => x.hidden = true)')
    return modal(s)


def booking_tape(s):
    from config import SessionLocal
    from services.live_queue_service import LiveQueueService
    db = SessionLocal()
    try:
        LiveQueueService(db).set_mode('off')
    finally:
        db.close()
    try:
        from webui import booking_api
        booking_api.set_posts('tire', datetime.now().strftime('%Y-%m-%d'), 1, 2)
        go(s, 'booking', page='day', mode='tire', wait=2.5)
        s.b.until('document.querySelectorAll("#gridBody .bk-card").length >= 3')
        time.sleep(0.5)
        return s.grab(callouts=('#gridBody .bk-card', '#postsWord', '#gridBody .bk-card:nth-of-type(2)', '#bookBtn'))
    finally:
        db = SessionLocal()
        try:
            LiveQueueService(db).set_mode('on')
        finally:
            db.close()


def booking_queue_panel(s):
    go(s, 'booking', page='queue', mode='tire', wait=2.5)
    s.b.until('document.querySelectorAll("#queueRows tr").length >= 2')
    s.b.js('document.querySelector("#queueRows tr").click()', 0.4)
    return s.grab('.bk-q', pad=8)


def queue_qr_poster(s):
    """Настоящая табличка программы (PDF A4) — открыта во встроенном просмотрщике."""
    import tempfile
    from config import SessionLocal
    from services.queue_poster_service import QueuePosterService
    db = SessionLocal()
    try:
        poster = QueuePosterService(db)
        poster.out_dir = tempfile.mkdtemp(prefix='zaezd_poster_')
        path = poster.make('https://zaezd.zaezd.app/z/zaezd/q?k=Qm7xR2', 'Заезд')
    finally:
        db.close()
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
    # Просмотрщик PDF берёт размер настоящего окна — отдельный Edge под лист A4
    import cdp
    viewer = cdp.Browser(1000, 1420, scale=1)
    try:
        viewer.send('Emulation.clearDeviceMetricsOverride')
        viewer.go('file:///' + path.replace(os.sep, '/') + '#toolbar=0&view=Fit', 4)
        shot = viewer.image()
    finally:
        viewer.close()
    # Лист — светлая часть снимка; вокруг серое поле просмотрщика
    from PIL import ImageChops
    field = Image.new('RGB', shot.size, shot.getpixel((3, 3)))
    diff = ImageOps.grayscale(ImageChops.difference(shot, field)).point(lambda v: 255 if v > 12 else 0)
    sheet = shot.crop(diff.getbbox())
    h = 1500
    sheet = sheet.resize((round(sheet.width * h / sheet.height), h), Image.LANCZOS)
    canvas = Image.new('RGB', (2000, 1700), (233, 231, 225))
    x, y = (canvas.width - sheet.width) // 2, (canvas.height - sheet.height) // 2
    shadow = Image.new('L', canvas.size, 0)
    ImageDraw.Draw(shadow).rectangle((x + 8, y + 14, x + sheet.width + 8, y + sheet.height + 14), fill=110)
    canvas.paste((60, 60, 60), (0, 0), shadow.filter(ImageFilter.GaussianBlur(18)))
    canvas.paste(sheet, (x, y))
    return canvas


SCENES = {
    'storage-accept-form': storage_accept_form,
    'storage-accept-pay': storage_accept_pay,
    'storage-accept-done': storage_accept_done,
    'storage-release-list': storage_release_list,
    'storage-transit': storage_transit,
    'storage-call-dialog': storage_call_dialog,
    'storage-photos-view': storage_photos_view,
    'price-storage-prices': price_storage_prices,
    'price-wash-editor': price_wash_editor,
    'price-wash-groups': price_wash_groups,
    'stock-list': stock_list,
    'stock-materials': stock_materials,
    'stock-receive': stock_receive,
    'timeline-board': timeline_board,
    'paint-calculator': paint_calculator,
    'paint-prices': paint_prices,
    'calendar-month': calendar_month,
    'calendar-task-dialog': calendar_task_dialog,
    'booking-tape': booking_tape,
    'booking-queue-panel': booking_queue_panel,
    'queue-qr-poster': queue_qr_poster,
}
