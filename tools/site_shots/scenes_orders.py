"""
Наряды: открытый наряд, окна наряда, оплата, магазин, «Всё по машине».

    .venv/Scripts/python.exe tools/site_shots/run.py orders [id ...]
"""
import json
import os
import time
from datetime import timedelta

KIND = 'program'
UPDATE = {'on': False}          # полоска «Вышла новая версия» — только на своём снимке
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# Картинки для пробной точки: машина (обложка наряда) и товары магазина —
# нарисованы, не чужие фото. Рисует тот же невидимый Edge.
# ---------------------------------------------------------------------------

CAR = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 600" width="800" height="600">
<defs><linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#cfd8e3"/><stop offset=".55" stop-color="#e9edf2"/><stop offset=".56" stop-color="#9aa1a9"/><stop offset="1" stop-color="#6f767e"/></linearGradient>
<linearGradient id="body" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/></linearGradient>
<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3b4654"/><stop offset="1" stop-color="#1c232c"/></linearGradient></defs>
<rect width="800" height="600" fill="url(#sky)"/>
<rect x="0" y="300" width="800" height="12" fill="#b9bec4"/>
<rect x="40" y="120" width="140" height="190" fill="#c4ccd6"/><rect x="620" y="90" width="160" height="220" fill="#bcc5cf"/>
<ellipse cx="400" cy="520" rx="300" ry="26" fill="#3d4247" opacity=".55"/>
<path d="M150 470 L150 380 Q150 340 190 330 L250 250 Q262 232 290 230 L510 230 Q538 232 550 250 L610 330 Q650 340 650 380 L650 470 Z" fill="url(#body)"/>
<path d="M262 322 L298 258 Q304 248 318 248 L482 248 Q496 248 502 258 L538 322 Z" fill="url(#glass)"/>
<rect x="170" y="352" width="110" height="34" rx="14" fill="#f4f1e6"/><rect x="520" y="352" width="110" height="34" rx="14" fill="#f4f1e6"/>
<rect x="300" y="350" width="200" height="40" rx="10" fill="#222830"/>
<g stroke="#3a424c" stroke-width="3">{grill}</g>
<rect x="160" y="465" width="80" height="50" rx="10" fill="#1b1f24"/><rect x="560" y="465" width="80" height="50" rx="10" fill="#1b1f24"/>
<rect x="150" y="430" width="500" height="44" rx="12" fill="{c2}"/>
<g transform="translate(318 410)"><rect width="164" height="38" rx="5" fill="#fff" stroke="#111" stroke-width="3"/>
<text x="62" y="28" font-family="Arial, sans-serif" font-size="24" font-weight="700" text-anchor="middle" fill="#111">{plate}</text>
<line x1="126" y1="3" x2="126" y2="35" stroke="#111" stroke-width="2"/>
<text x="145" y="19" font-family="Arial" font-size="13" font-weight="700" text-anchor="middle" fill="#111">{region}</text>
<text x="145" y="32" font-family="Arial" font-size="8" text-anchor="middle" fill="#111">RUS</text></g>
</svg>'''

GOODS = {
    'tire': '''<circle cx="200" cy="150" r="118" fill="#1f2328"/><circle cx="200" cy="150" r="70" fill="#d7dbe0"/>
<circle cx="200" cy="150" r="22" fill="#9aa2ab"/>{tread}''',
    'can': '''<rect x="130" y="60" width="140" height="190" rx="18" fill="#2f7fd8"/><rect x="215" y="35" width="40" height="40" rx="8" fill="#1d5aa3"/>
<rect x="150" y="120" width="100" height="80" rx="8" fill="#fff"/><text x="200" y="158" font-family="Arial" font-size="22" font-weight="700" text-anchor="middle" fill="#1d5aa3">−20°</text>
<text x="200" y="185" font-family="Arial" font-size="15" text-anchor="middle" fill="#1d5aa3">4 л</text>''',
    'brush': '''<rect x="80" y="135" width="190" height="30" rx="15" fill="#2b2f36"/><rect x="250" y="95" width="70" height="110" rx="10" fill="#f2b01e"/>
<g stroke="#e19a00" stroke-width="5">{bristle}</g>''',
    'valve': '''<rect x="170" y="70" width="60" height="120" rx="10" fill="#22262b"/><rect x="185" y="40" width="30" height="40" rx="5" fill="#b9c0c8"/>
<ellipse cx="200" cy="200" rx="60" ry="22" fill="#22262b"/>''',
    'spray': '''<rect x="150" y="80" width="100" height="180" rx="20" fill="#e8492f"/><rect x="175" y="45" width="50" height="45" rx="6" fill="#2b2f36"/>
<rect x="165" y="140" width="70" height="60" rx="6" fill="#fff"/><text x="200" y="176" font-family="Arial" font-size="15" font-weight="700" text-anchor="middle" fill="#e8492f">ГЕРМ</text>''',
    'fresh': '''<path d="M200 40 L270 150 L240 150 L300 240 L100 240 L160 150 L130 150 Z" fill="#2f9e58"/><rect x="190" y="240" width="20" height="30" fill="#7a5233"/>''',
}


def _draw(svg_inner_or_full, path, size=(800, 600), full=False):
    """Отрисовать SVG невидимым Edge и сохранить jpg."""
    import cdp
    w, h = size
    svg = svg_inner_or_full if full else (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 300" width="{w}" height="{h}">'
        f'<rect width="400" height="300" fill="#f3f1ec"/>{svg_inner_or_full}</svg>')
    html = f'<html><body style="margin:0">{svg}</body></html>'
    tmp = path + '.html'
    open(tmp, 'w', encoding='utf-8').write(html)
    b = cdp.Browser(w, h, scale=1)
    try:
        b.go('file:///' + tmp.replace('\\', '/'), 0.4)
        b.image((0, 0, w, h)).save(path, 'JPEG', quality=88)
    finally:
        b.close()
        os.remove(tmp)
    return path


def car_photo(path, plate, region='77', colors=('#f4f6f8', '#c9cfd6')):
    grill = ''.join(f'<line x1="{310 + i * 18}" y1="356" x2="{310 + i * 18}" y2="384"/>' for i in range(11))
    return _draw(CAR.format(c1=colors[0], c2=colors[1], grill=grill, plate=plate, region=region), path, full=True)


def goods_photo(path, kind):
    inner = GOODS[kind]
    if kind == 'tire':
        import math
        inner = inner.format(tread=''.join(
            f'<line x1="{200 + 96 * math.cos(a):.0f}" y1="{150 + 96 * math.sin(a):.0f}" '
            f'x2="{200 + 116 * math.cos(a):.0f}" y2="{150 + 116 * math.sin(a):.0f}" stroke="#3b4148" stroke-width="7"/>'
            for a in [i * math.pi / 12 for i in range(24)]))
    elif kind == 'brush':
        inner = inner.format(bristle=''.join(f'<line x1="{258 + i * 8}" y1="205" x2="{258 + i * 8}" y2="240"/>' for i in range(8)))
    return _draw(inner, path, (480, 360))


# ---------------------------------------------------------------------------
# Наполнение
# ---------------------------------------------------------------------------

def seed(db, ctx):
    from models import Service, WorkOrder
    from services import directions, OrderService
    from services.settings_service import SettingsService
    from services.calendar_service import CalendarService
    from services.wheel_service import WheelSettings
    from services.arrival_service import covers_dir
    from services.shop_service import ShopService
    from services.wash_timing import WashTiming, TireTiming
    from services.live_queue_service import LiveQueueService
    from utils import as_naive, get_moscow_time
    from webui import api

    st = SettingsService(db)
    now = as_naive(get_moscow_time())
    orders = OrderService(db)
    ids = ctx['people']

    # Прайс шиномонтажа — как у обычной точки
    def svc(name, r16, r17, minutes, **kw):
        s = Service(name=name, vehicle_type='car', price_r13=r16 - 200, price_r14=r16 - 150, price_r15=r16 - 100,
                    price_r16=r16, price_r17=r17, price_r18=r17 + 200, price_r19=r17 + 400, price_r20=r17 + 600,
                    duration_minutes=minutes, **kw)
        db.add(s)
        return s
    svc('Ремонт жгутом', 400, 450, 15)
    svc('Ремонт латкой', 900, 1000, 30)
    svc('Правка диска', 1500, 1800, 40)
    svc('Вентиль', 150, 150, 5)
    svc('Подкачка азотом', 300, 350, 5)
    svc('Мойка колёс', 400, 450, 10)
    db.commit()
    WheelSettings(db).set_enabled(True)

    # Магазин и наряд по фото
    directions.set_shop_on(db, True)
    directions.set_photo_on(db, 'tire', True)

    # Мойка: услуги по группам «Мойка» и «Детейлинг», цены и минуты по классам
    for name, price, minutes in (('Химчистка салона', 6500, 180), ('Полировка фар', 2500, 40),
                                 ('Керамика кузова', 15000, 300)):
        db.add(Service(name=name, direction='wash', vehicle_type='car', price_sedan=price, minutes_sedan=minutes))
    db.commit()
    prices = {'комплексная': (1900, 60), 'двигател': (1200, 30), 'кузова': (900, 30), 'салона': (800, 30),
              'чернение': (300, 5), 'воск': (700, 15)}
    detail = ('химчист', 'полиров', 'чернен', 'керамик', 'антидожд', 'воск')
    for s_ in db.query(Service).filter_by(direction='wash').all():
        low = s_.name.lower()
        s_.group_name = 'Детейлинг' if any(w_ in low for w_ in detail) else 'Мойка'
        for key, (price, minutes) in prices.items():
            if key in low and not any(x in low for x in ('химчист', 'керамик', 'полиров')):
                s_.price_sedan, s_.minutes_sedan = price, minutes
        base, mins = s_.price_sedan or 900, s_.minutes_sedan or 30
        s_.price_crossover, s_.price_jeep, s_.price_minivan = (round(base * 1.15, -1), round(base * 1.3, -1),
                                                               round(base * 1.3, -1))
        s_.minutes_crossover, s_.minutes_jeep, s_.minutes_minivan = (round(mins * 1.15), round(mins * 1.3),
                                                                     round(mins * 1.3))
    db.commit()
    wash_rows = db.query(Service).filter_by(direction='wash').all()
    ctx['wash_names'] = [s.name for s in wash_rows]
    body = next((s for s in wash_rows if s.name.lower().startswith('мойка кузова')), wash_rows[0])
    polish = next(s for s in wash_rows if s.name == 'Полировка фар')
    blacken = next(s for s in wash_rows if s.name.lower().startswith('чернение'))
    w = orders.create_order('О808ОО197', '', 'car', client_name='Марина Ковалёва', client_phone='+79165550011',
                            directions=['wash'], wash_class='crossover')
    for s_ in (body, polish, blacken):
        orders.add_service_to_order(w.id, s_.id)
    orders.set_wash_masters(w.id, [ids['Анна'], ids['Мария']])
    w.wash_post_number = 1
    w.wash_started_at = now - timedelta(minutes=25)
    db.commit()
    ctx['wash_order'] = w.id

    # Посты и живая очередь — всегда; часы постов
    st.set('wash_posts', '3')
    LiveQueueService(db).set_mode('on')
    for p in (1, 2, 3, 4):
        TireTiming(db).set_hours(p, '09:00', '21:00')
        WashTiming(db).set_hours(p, '09:00', '21:00')
    main0 = db.get(WorkOrder, ctx['order'])
    main0.post_number = 1
    second = db.query(WorkOrder).filter(WorkOrder.id != main0.id, WorkOrder.status != 'paid').first()
    if second is not None:
        second.post_number = 2
    db.commit()
    # Мастера на наряд: двое
    directions.set_tire_assign(db, True)
    orders.set_order_masters(main0.id, [ids['Иван'], ids['Пётр']])

    # История А123ВС77: прошлые визиты (весна, осень) и комплект на хранении
    from services.tire_storage_service import TireStorageService
    main_client = main0.client_id
    for days, items in ((200, ('mount', 'balance')), (45, ('mount', 'balance', 'tire'))):
        past = orders.create_order('А123ВС77', 'R16', 'car', client_id=main_client)
        for key in items:
            orders.add_service_to_order(past.id, ctx['services'][key])
        orders.set_order_masters(past.id, [ids['Иван']])
        orders.save_order_composition(past.id)
        api.pay(past.id, 'cash')
        db.expire_all()
        past = db.get(WorkOrder, past.id)
        when = now - timedelta(days=days)
        for col in ('created_at', 'paid_at', 'started_at', 'finished_at'):
            if hasattr(past, col):
                setattr(past, col, when)
        db.commit()
    TireStorageService(db).accept_storage('А123ВС77', '77 12 345678', 'Шины с дисками', 'R16', 'Nokian Nordman 7',
                                          '', '30%', client_id=main_client, client_name='Сергей Петров',
                                          client_phone='+79161234567', wheel_type='Литые')
    # Продавец в магазине: процент с продаж
    directions.set_shop_pay_on(db, True)

    # Новая версия программы — полоска под шапкой
    from services import updater
    updater.banner = lambda db_: ({'title': 'Вышла новая версия программы от 28.11',
                                   'note': 'Скидки за оплату на год, быстрее открывается «Отчёты»'}
                                  if UPDATE['on'] else None)

    # Задачи на сегодня: одна скоро, одна просрочена
    cal = CalendarService(db)
    today = now.date()
    cal.create('Позвонить клиенту о шинах', today, due_time='13:00', license_plate='Т321ОР77')
    cal.create('Забрать диски с покраски', today - timedelta(days=1), due_time='17:00')
    cal.create('Приедет таксопарк, 3 машины', today, due_time='16:30')

    # Обложка наряда: машина снята на телефон
    main = db.get(WorkOrder, ctx['order'])
    cover = car_photo(os.path.join(covers_dir(), f'order_{main.id}.jpg'), 'А123ВС', '77')
    main.cover_path = os.path.basename(cover)
    db.commit()
    ctx['cover_order'] = main.id

    # Прошлые визиты А123ВС77 (для «Всё по машине»)
    # и машина с историей для окна «Новый наряд»
    old = orders.create_order('Е777КХ77', 'R17', 'car', client_name='Дмитрий Орлов', client_phone='+79057776655')
    for sid in (ctx['services']['mount'], ctx['services']['balance']):
        orders.add_service_to_order(old.id, sid)
    orders.set_order_masters(old.id, [ids['Пётр']])
    orders.save_order_composition(old.id)
    api.pay(old.id, 'card')

    # Товары магазина с фото
    shop = ShopService(db)
    photos = os.path.join(covers_dir(), '..', 'demo_goods')
    os.makedirs(photos, exist_ok=True)
    cards = {}
    for name, kind, price, qty, cat in (
            ('Шина зимняя 205/55 R16', 'tire', 6900, 12, 'Шины'),
            ('Незамерзайка −20 °C, 4 л', 'can', 450, 30, 'Химия'),
            ('Щётка-скребок', 'brush', 590, 8, 'Аксессуары'),
            ('Вентиль TR414', 'valve', 90, 120, 'Расходники'),
            ('Герметик для шин', 'spray', 690, 6, 'Химия'),
            ('Ароматизатор «Ёлочка»', 'fresh', 150, 40, 'Аксессуары')):
        pic = goods_photo(os.path.join(photos, f'{kind}.jpg'), kind)
        cards[kind] = shop.save_card(name=name, price=price, quantity=qty, category=cat, photo_from=pic)
    ctx['cards'] = {k: c.id for k, c in cards.items()}

    # Партнёр: сварка дисков
    from models.calendar import Counterparty
    from services.partner_service import PartnerService
    party = Counterparty(name='Сварка-Сервис', kind='Аргонная сварка дисков', phone='+79990002233',
                         is_executor=True)
    db.add(party)
    db.commit()
    PartnerService(db).save_offering(counterparty_uid=party.uid, name='Сварка диска', our_price=2500)
    PartnerService(db).save_offering(counterparty_uid=party.uid, name='Прокатка диска', our_price=1500)
    ctx['party'] = party.uid

    # Отзывы: адрес страницы известен, ссылки вписаны
    from webui import orders_api
    review_url = 'https://zaezd.app/otzyv/zaezd'
    st.set(orders_api.REVIEW_URL_KEY, review_url)
    orders_api.review_qr = lambda: {'matrix': orders_api._qr(review_url),
                                    'title': 'Спасибо, что заехали в «Заезд»!'}
    orders_api.phone_code = lambda: {'matrix': orders_api._qr('https://zaezd.app/m/zaezd?k=7Hq2xV'), 'minutes': 15}


SEEDS = [seed]


# ---------------------------------------------------------------------------
# Помощники
# ---------------------------------------------------------------------------

_N = [0]


def go(s, path='orders', wait=2.0, **params):
    # ?r=N — каждый раз новая загрузка (смена только #… страницу не перезагружает)
    _N[0] += 1
    extra = ''.join(f'&{k}={v}' for k, v in params.items())
    s.b.go(f'{s.base}/{path}?r={_N[0]}#token={s.token}&theme=light{extra}', wait)


def opened(s, order=None, **params):
    """«Наряды» с открытым нарядом (по умолчанию — А123ВС77)."""
    go(s, 'orders', 1.0, order=order or s.ctx['order'], **params)
    s.b.until('!document.getElementById("orderBody").hidden && document.querySelector("#orderBody h1")')
    time.sleep(0.6)


def modal(s):
    s.b.until('!document.getElementById("modal").hidden')
    time.sleep(0.5)


def around(s, selectors, pad=16):
    """Прямоугольник вокруг нескольких элементов."""
    rs = [s.b.rect(x) for x in selectors]
    rs = [r for r in rs if r]
    x1 = min(r['x'] for r in rs) - pad
    y1 = min(r['y'] for r in rs) - pad
    x2 = max(r['x'] + r['w'] for r in rs) + pad
    y2 = max(r['y'] + r['h'] for r in rs) + pad
    x1, y1 = max(0, x1), max(0, y1)
    return (x1, y1, min(s.b.width, x2) - x1, min(s.b.height, y2) - y1)


def widen(s, area, ratio=1.25):
    """Шаг на сайте — не уже, чем ratio: добираем ширину вокруг."""
    x, y, w, h = area
    need = h * ratio
    if w < need:
        x = max(0, x - (need - w) / 2)
        w = min(s.b.width - x, need)
    return (x, y, w, h)


# ---------------------------------------------------------------------------
# Снимки
# ---------------------------------------------------------------------------

def open_order(s):
    opened(s)
    return s.grab(callouts=['#orderBody h1', '#svcGrid .svc', 'table.lines', '.o-foot .btn.main'])


def new_order_dialog(s):
    go(s, 'orders', 2.0, order=s.ctx['order'], open='create-Е777КХ77')
    modal(s)
    return s.grab('.modal', 16)


def wheel_picker(s):
    opened(s)
    s.b.js("pickWheels(state.order, 'Ремонт жгутом', ['ПЛ', 'ЗП'], '')")
    modal(s)
    return s.grab(widen(s, around(s, ['.modal'])))


def pay_dialog(s):
    opened(s, open='pay')
    modal(s)
    s.b.click('.modal [data-k="mixed"]', 0.3)
    s.b.fill('.modal .split input', '2000')
    s.b.js('document.activeElement.blur()', 0.3)
    return s.grab(widen(s, around(s, ['.modal'])))


def discounts(s):
    opened(s)
    pick = '''(() => { const el = document.getElementById("discount"); el.value = "%s";
      el.dispatchEvent(new Event("change", {bubbles: true})); })()'''
    s.b.js(pick % '10', 1.2)
    shot = s.grab(around(s, ['table.lines', '.o-foot'], 12))
    s.b.js(pick % '0', 1.2)          # другим снимкам — без скидки
    return shot


def masters_pick(s):
    from webui import api  # noqa: F401  (тот же процесс — наряд уже с двумя мастерами)
    opened(s, open='workers')
    modal(s)
    return s.grab(widen(s, around(s, ['.modal'])))


def qr_arrival(s):
    opened(s, open='qr')
    modal(s)
    return s.grab(widen(s, around(s, ['.modal'])))


def arrival_cover(s):
    opened(s)
    r = s.b.rect('#tabs')
    return s.grab((r['x'] - 10, r['y'] - 8, 660, 330))


def post_pick(s):
    opened(s)
    s.b.click('.blk-h .chip')
    modal(s)
    return s.grab(widen(s, around(s, ['.modal'])))


def tasks_strip(s):
    opened(s)
    bar, strip = s.b.rect('.bar'), s.b.rect('#strip')
    return s.grab((strip['x'] - 40, bar['y'] - 10, 900, 360))


def wash(s):
    go(s, 'orders', 1.0, mode='wash', order=s.ctx['wash_order'])
    s.b.until('!document.getElementById("orderBody").hidden && document.querySelector("#orderBody h1")')
    time.sleep(0.8)
    s.b.js("pickServices(state.order, 'wash')")
    modal(s)
    time.sleep(0.6)
    for name in ('Химчистка салона',):
        s.b.click(name, 0.2, within='document.querySelector(".modal")')
    return s.grab()


def partner_job(s):
    go(s, 'cash', 2.0, open='job', order=s.ctx['order'])
    modal(s)
    s.b.js(f'''(() => {{ const sel = document.querySelector('.modal select[aria-label="Партнёр"]');
      sel.value = {json.dumps(s.ctx['party'])}; sel.dispatchEvent(new Event('change', {{bubbles: true}})); }})()''', 1.0)
    s.b.fill('.modal input[aria-label="Услуга"]', 'Сварка диска', 0.4)
    s.b.js('''(() => { const sel = document.querySelector('.modal select[aria-label="Оформил"]');
      sel.selectedIndex = 1; sel.dispatchEvent(new Event('change', {bubbles: true})); })()''', 0.2)
    s.b.click('тому, кто оформил', 0.3, within='document.querySelector(".modal")')
    s.b.fill('.modal input[aria-label="Сколько"]', '10', 0.2)
    s.b.js('document.activeElement.blur()', 0.2)
    return s.grab(widen(s, around(s, ['.modal'])))


def shop_item(s):
    opened(s, open='shop')
    modal(s)
    s.b.click('.modal .pick-list .opt', 0.3)
    return s.grab(widen(s, around(s, ['.modal'])))


def pay_review(s):
    opened(s, open='pay')
    modal(s)
    s.b.click('#review', 0.2)
    s.b.click('QR для отзыва', 1.0)
    return s.grab(widen(s, around(s, ['.modal'], 24)),
                  callouts=['label.check[for=review]', '.modal .acts2 .btn:last-child', '.modal .btn.main'])


def update_strip(s):
    UPDATE['on'] = True
    opened(s)
    UPDATE['on'] = False
    s.b.until('document.getElementById("update-strip")')
    time.sleep(0.3)
    return s.grab((0, 0, s.b.width, 560),
                  callouts=['#update-strip b', '#update-strip .btn.main', '#update-strip .btn:last-child'])


def car_history(s):
    go(s, 'calendar', 2.5, open='car-А123ВС77')
    modal(s)
    return s.grab(widen(s, around(s, ['.modal'])))


def shop_sale(s):
    go(s, 'shop', 2.5)
    s.b.js('try { localStorage.removeItem("rif.shop.basket"); } catch (e) {}')
    s.b.js('clearBasket()', 0.5)
    tiles = '[...document.querySelectorAll(".sh-card .sh-add")]'
    s.b.js(f'{tiles}.find((b) => b.innerText.includes("Незамерзайка")).click()', 0.6)
    s.b.js(f'{tiles}.find((b) => b.innerText.includes("Щётка")).click()', 0.6)
    s.b.js(f'{tiles}.find((b) => b.innerText.includes("Незамерзайка")).click()', 0.8)
    s.b.js('''(() => { const sel = document.getElementById("seller"); if (!sel) return;
      sel.selectedIndex = Math.min(2, sel.options.length - 1); sel.dispatchEvent(new Event("change", {bubbles: true})); })()''', 0.3)
    return s.grab(callouts=['#grid .sh-card', '#lines', '#sellBtn', '#orderBtn'])


SCENES = {
    'orders-open-order': open_order,
    'orders-new-order-dialog': new_order_dialog,
    'orders-wheel-picker': wheel_picker,
    'orders-pay-dialog': pay_dialog,
    'orders-discounts': discounts,
    'orders-masters-pick': masters_pick,
    'orders-qr-arrival': qr_arrival,
    'orders-arrival-cover': arrival_cover,
    'orders-post-pick': post_pick,
    'orders-tasks-strip': tasks_strip,
    'orders-wash': wash,
    'orders-partner-job': partner_job,
    'orders-shop-item': shop_item,
    'pay-review-qr': pay_review,
    'update-strip': update_strip,
    'calendar-car-history': car_history,
    'shop-sale': shop_sale,
}
