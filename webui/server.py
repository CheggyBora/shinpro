"""
Внутренний сервер нового вида: только 127.0.0.1, только с ключом.

Ключ — случайный, живёт пока открыта программа: окно нового вида получает
его в адресе и шлёт в заголовке X-Token. Чужая страница в браузере на этом
же компьютере не может слать запросы с этим заголовком (браузер требует
разрешения, а сервер его не даёт) и ключа не знает — значит, ни наряд
пробить, ни данные прочитать не сможет.
"""
import json
import os
import secrets
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from logger import log
from webui import api, booking_api, orders_api

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
TOKEN = secrets.token_urlsafe(24)
_server = None
_lock = threading.Lock()

# (метод, путь из частей) → функция; {id} — номер в пути
ROUTES = [
    ('GET', ('api', 'board'), lambda p, b, q: api.board()),
    ('GET', ('api', 'orders'), lambda p, b, q: api.open_orders()),
    ('GET', ('api', 'orders', 'cards'), lambda p, b, q: api.order_cards()),
    ('GET', ('api', 'services'), lambda p, b, q: api.service_buttons(
        q.get('direction', 'tire'), q.get('order'), q.get('q', ''))),
    ('GET', ('api', 'timeline'), lambda p, b, q: api.timeline(q.get('day'))),
    ('GET', ('api', 'order', '{id}'), lambda p, b, q: api.order(p[2])),
    ('POST', ('api', 'order'), lambda p, b, q: api.create_order(
        b.get('plate'), b.get('direction'), b.get('wash_class'), b.get('diameter'))),
    ('GET', ('api', 'order', '{id}', 'services'), lambda p, b, q: api.services(
        p[2], q.get('direction', 'tire'), q.get('q', ''))),
    ('POST', ('api', 'order', '{id}', 'package'), lambda p, b, q: api.add_package(p[2], b.get('package_id'))),
    ('POST', ('api', 'order', '{id}', 'items'), lambda p, b, q: api.add_item(
        p[2], b.get('service_id'), b.get('wheels'))),
    ('PATCH', ('api', 'order', '{id}', 'items', '{id}'), lambda p, b, q: api.update_item(
        p[2], p[4], b.get('quantity'), b.get('minutes'), b.get('price'), b.get('discount'), b.get('wheels'))),
    ('DELETE', ('api', 'order', '{id}', 'items', '{id}'), lambda p, b, q: api.delete_item(p[2], p[4])),
    ('POST', ('api', 'order', '{id}', 'discount'), lambda p, b, q: api.set_discount(p[2], b.get('percent'))),
    ('POST', ('api', 'order', '{id}', 'save'), lambda p, b, q: api.save(p[2])),
    ('POST', ('api', 'order', '{id}', 'done'), lambda p, b, q: api.done(p[2], b.get('direction'))),
    ('POST', ('api', 'order', '{id}', 'reopen'), lambda p, b, q: api.reopen(p[2], b.get('direction'))),
    ('GET', ('api', 'order', '{id}', 'posts'), lambda p, b, q: api.posts(p[2], q.get('direction', 'tire'))),
    ('POST', ('api', 'order', '{id}', 'post'), lambda p, b, q: api.set_post(
        p[2], b.get('direction'), b.get('post'))),
    ('GET', ('api', 'staff'), lambda p, b, q: api.staff(q.get('direction'))),
    ('POST', ('api', 'order', '{id}', 'workers'), lambda p, b, q: api.set_workers(
        p[2], b.get('direction'), b.get('ids'))),
    ('POST', ('api', 'order', '{id}', 'direction'), lambda p, b, q: api.add_direction(
        p[2], b.get('direction'), b.get('wash_class'), b.get('diameter'))),
    ('POST', ('api', 'order', '{id}', 'move'), lambda p, b, q: api.move(
        p[2], b.get('source'), b.get('target'), b.get('wash_class'), b.get('diameter'), b.get('post'))),
    ('POST', ('api', 'order', '{id}', 'pay'), lambda p, b, q: api.pay(
        p[2], b.get('method'), b.get('cash'), b.get('expected_total'), bool(b.get('review')), b.get('rest'),
        b.get('method_id'), b.get('ref'), b.get('parts'))),
    ('POST', ('api', 'order', '{id}', 'classic'), lambda p, b, q: open_classic(p[2])),

    # Наряды: всё остальное старого экрана (webui/orders_api.py)
    ('GET', ('api', 'orders', 'top'), lambda p, b, q: orders_api.top(q.get('mode'))),
    ('GET', ('api', 'orders', 'phone-code'), lambda p, b, q: orders_api.phone_code()),
    ('GET', ('api', 'orders', 'plates'), lambda p, b, q: orders_api.plates(q.get('q', ''))),
    ('GET', ('api', 'orders', 'form'), lambda p, b, q: orders_api.create_form(q.get('plate'), q.get('arrival'))),
    ('GET', ('api', 'orders', 'client'), lambda p, b, q: orders_api.client_lookup(q.get('phone'), q.get('plate'))),
    ('POST', ('api', 'order', '{id}', 'client'), lambda p, b, q: orders_api.set_client(p[2], b)),
    ('POST', ('api', 'order', '{id}', 'car'), lambda p, b, q: orders_api.set_car(p[2], b)),
    ('GET', ('api', 'orders', 'brands'), lambda p, b, q: orders_api.car_brands()),
    ('GET', ('api', 'quick'), lambda p, b, q: orders_api.quick_list(q.get('mode'), q.get('order'))),
    ('POST', ('api', 'quick'), lambda p, b, q: orders_api.quick_fire(b)),
    ('GET', ('api', 'orders', 'models'), lambda p, b, q: orders_api.car_models(q.get('brand'))),
    ('GET', ('api', 'orders', 'clients'), lambda p, b, q: orders_api.client_search(q.get('q'), q.get('plate'))),
    ('GET', ('api', 'orders', 'clients', '{id}'), lambda p, b, q: orders_api.client_pick(p[3], q.get('plate'))),
    ('POST', ('api', 'orders', 'create'), lambda p, b, q: orders_api.create(b)),
    ('GET', ('api', 'orders', 'arrivals'), lambda p, b, q: orders_api.arrivals()),
    ('POST', ('api', 'orders', 'arrivals', '{id}', 'open'), lambda p, b, q: orders_api.arrival_open(p[3])),
    ('GET', ('api', 'orders', 'arrivals', '{id}', 'photo'), lambda p, b, q: orders_api.arrival_photo(p[3])),
    ('POST', ('api', 'orders', 'arrivals', '{id}', 'dismiss'), lambda p, b, q: orders_api.arrival_dismiss(p[3])),
    ('GET', ('api', 'orders', 'admins'), lambda p, b, q: orders_api.admins()),
    ('POST', ('api', 'orders', 'tasks', '{id}', 'done'), lambda p, b, q: _task_done(p[3])),
    ('GET', ('api', 'orders', 'review-qr'), lambda p, b, q: orders_api.review_qr()),
    ('GET', ('api', 'order', '{id}', 'cover'), lambda p, b, q: orders_api.cover(p[2])),
    ('POST', ('api', 'order', '{id}', 'recommendations'), lambda p, b, q: orders_api.recommendations(
        p[2], b.get('text'))),
    ('POST', ('api', 'order', '{id}', 'rim'), lambda p, b, q: orders_api.rim_discount(p[2], b.get('percent'))),
    ('POST', ('api', 'order', '{id}', 'autosave'), lambda p, b, q: orders_api.autosave(p[2])),
    ('POST', ('api', 'order', '{id}', 'items', '{id}', 'who'), lambda p, b, q: orders_api.item_who(
        p[2], p[4], b.get('ids'))),
    ('POST', ('api', 'order', '{id}', 'admin'), lambda p, b, q: orders_api.set_admin(
        p[2], b.get('direction'), b.get('employee_id'))),
    ('POST', ('api', 'order', '{id}', 'shop'), lambda p, b, q: orders_api.shop_add(
        p[2], b.get('card_id'), b.get('quantity'), b.get('seller_id'))),
    ('POST', ('api', 'order', '{id}', 'ready'), lambda p, b, q: orders_api.tell_ready(p[2])),
    ('GET', ('api', 'order', '{id}', 'photos'), lambda p, b, q: orders_api.photos(p[2])),
    ('POST', ('api', 'order', '{id}', 'delete'), lambda p, b, q: orders_api.delete(p[2])),
    ('GET', ('api', 'order', '{id}', 'pay'), lambda p, b, q: orders_api.pay_check(p[2])),
    ('POST', ('api', 'order', '{id}', 'receipt'), lambda p, b, q: orders_api.receipt_preview(p[2])),

    # Запись (webui/booking_api.py)
    ('GET', ('api', 'booking', 'day'), lambda p, b, q: booking_api.day(q.get('direction', 'tire'), q.get('day'))),
    ('POST', ('api', 'booking', 'posts'), lambda p, b, q: booking_api.set_posts(
        b.get('direction'), b.get('day'), b.get('days'), b.get('posts'))),
    ('GET', ('api', 'booking', 'lookup'), lambda p, b, q: booking_api.lookup(q.get('plate'), q.get('direction'))),
    ('GET', ('api', 'booking', 'duration'), lambda p, b, q: booking_api.duration(
        q.get('direction', 'tire'), q.get('wheels'))),
    ('POST', ('api', 'booking'), lambda p, b, q: booking_api.save(b.get('direction'), b)),
    ('GET', ('api', 'booking', '{id}'), lambda p, b, q: booking_api.details(p[2], q.get('direction', 'tire'))),
    ('PATCH', ('api', 'booking', '{id}'), lambda p, b, q: booking_api.save(b.get('direction'), b, key=p[2])),
    ('POST', ('api', 'booking', '{id}', 'arrived'), lambda p, b, q: booking_api.arrived(p[2], b.get('direction'))),
    ('POST', ('api', 'booking', '{id}', 'order'), lambda p, b, q: booking_api.order_from_booking(
        p[2], b.get('direction'))),
    ('POST', ('api', 'booking', '{id}', 'noshow'), lambda p, b, q: booking_api.no_show(p[2], b.get('direction'))),
    ('POST', ('api', 'booking', '{id}', 'cancel'), lambda p, b, q: booking_api.cancel(p[2], b.get('direction'))),
    ('GET', ('api', 'queue'), lambda p, b, q: booking_api.queue()),
    ('GET', ('api', 'queue', 'diameters'), lambda p, b, q: {'diameters': booking_api.queue_diameters()}),
    ('POST', ('api', 'queue', 'call'), lambda p, b, q: booking_api.queue_call(b.get('kind'), b.get('id'), b.get('post'))),
    ('POST', ('api', 'queue', 'open'), lambda p, b, q: booking_api.queue_open(b.get('kind'), b.get('id'))),
    ('POST', ('api', 'queue', '{id}', 'missed'), lambda p, b, q: booking_api.queue_missed(p[2])),
    ('POST', ('api', 'queue', '{id}', 'leave'), lambda p, b, q: booking_api.queue_leave(p[2])),
    ('POST', ('api', 'queue', 'add'), lambda p, b, q: booking_api.queue_add(
        b.get('plate'), b.get('phone'), b.get('diameter'), b.get('wheels'))),
    ('POST', ('api', 'queue', 'qr'), lambda p, b, q: booking_api.queue_qr(b.get('reissue'))),
    ('GET', ('api', 'pages'), lambda p, b, q: nav_items()),
    ('GET', ('api', 'update'), lambda p, b, q: update_state(False)),
    ('POST', ('api', 'update', 'check'), lambda p, b, q: update_state(True)),
    ('POST', ('api', 'update', 'install'), lambda p, b, q: update_install()),
    ('GET', ('api', 'ping'), lambda p, b, q: ping(q.get('page'))),
]

# Страницы нового вида: адрес → файл в static
PAGES = {'': 'orders.html', '/': 'orders.html', '/orders': 'orders.html', '/timeline': 'timeline.html',
         '/booking': 'booking.html'}
# Разделы в меню — в том же порядке, что в основном окне. Адрес есть —
# раздел уже в новом виде; нет — пока в основном окне программы
NAV_ORDER = ['Сотрудники', 'Наряды', 'Запись', 'Календарь', 'Клиенты', 'Хранение шин', 'Покраска',
             'Магазин', 'Склад', 'Касса', 'Отчёты', 'Прайс', 'Настройки']
NAV = {'Наряды': '/orders', 'Запись': '/booking'}

# Разделы, которые переводятся в новый вид по одному: webui/<имя>.py со
# списками ROUTES (как выше), PAGES ({'/cash': 'cash.html'}) и NAV
# ({'Касса': '/cash'}). Файла ещё нет — раздел просто остаётся в старом окне
SECTION_MODULES = ('staff_api', 'calendar_api', 'clients_api', 'storage_api', 'paint_api', 'shop_api',
                   'stock_api', 'cash_api', 'reports_api', 'price_api', 'settings_api', 'deposit_api',
                   'welcome_api', 'phone_api')


def _load_sections():
    import importlib
    for name in SECTION_MODULES:
        try:
            module = importlib.import_module('webui.' + name)
        except ModuleNotFoundError as e:
            if e.name == 'webui.' + name:
                continue
            raise
        ROUTES.extend(getattr(module, 'ROUTES', []))
        PAGES.update(getattr(module, 'PAGES', {}))
        NAV.update(getattr(module, 'NAV', {}))


_load_sections()


# Шапка в две строки (владелец 29.11.2026): сверху общее для точки, ниже —
# направление (Шиномонтаж | Мойка | Магазин) и его разделы. Пункт — (подпись,
# раздел из NAV, доп. параметр адреса)
NAV_COMMON = ['Сотрудники', 'Календарь', 'Клиенты', 'Касса', 'Склад', 'Отчёты', 'Настройки']
NAV_DIRECTIONS = [
    ('tire', 'Шиномонтаж', [('Наряды', 'Наряды', ''), ('Запись', 'Запись', ''), ('Хранение шин', 'Хранение шин', ''),
                            ('Покраска', 'Покраска', ''), ('Прайс', 'Прайс', '')]),
    ('wash', 'Мойка', [('Наряды', 'Наряды', ''), ('Запись', 'Запись', ''), ('Прайс мойки', 'Прайс', '')]),
    ('shop', 'Магазин', [('Продажа', 'Магазин', ''), ('Товары', 'Склад', 'direction=shop')]),
]


def _label(label, wash_title):
    # Мойку переименовали (например, «Детейлинг») — не «Прайс мойки», а просто «Прайс»
    return 'Прайс' if label == 'Прайс мойки' and wash_title != 'Мойка' else label


def nav_items():
    """
    Шапка: название точки (вместо «РИФ» — из настроек), общие разделы и
    включённые направления со своими разделами. Склад — когда его ведут или
    есть магазин; выключенное направление не показывается.
    """
    from services import directions
    from services.stock_service import stock_on
    from services.settings_service import SettingsService
    from services.company_service import get_company
    db = api._db()
    try:
        from services import tariff
        shop = directions.shop_on(db)
        enabled = set(directions.enabled(db)) | ({'shop'} if shop else set())
        # Тариф (30.11.2026): закрытые разделы не показываем
        closed = set()
        if not tariff.allowed(db, 'storage'):
            closed.add('Хранение шин')
        if not tariff.allowed(db, 'tasks'):
            closed.add('Календарь')
        if not tariff.allowed(db, 'paint'):
            closed.add('Покраска')
        if not tariff.allowed(db, 'clients'):
            closed.add('Клиенты')
        # Запись клиентов — с «Стандарта», вместе с клиентами
        if not tariff.allowed(db, 'booking'):
            closed.add('Запись')
        common = [t for t in NAV_COMMON if (t != 'Склад' or stock_on(db) or shop) and t not in closed]
        from services import brand_service
        brand = ((SettingsService(db).get('brand_name', '') or '').strip() or brand_service.server_name(db)
                 or (get_company(db).name or '').strip() or 'Заезд')
        dirs = [(key, [item for item in items if item[1] not in closed])
                for key, _title, items in NAV_DIRECTIONS if key in enabled]
        # Плоский список всех разделов (как было до шапки в две строки) —
        # по нему проверяют, что раздел подключён
        flat, seen = [], set()
        for title in common + [nav for _k, items in dirs for _l, nav, _e in items]:
            if title not in seen and NAV.get(title):
                seen.add(title)
                flat.append({'title': title, 'path': NAV.get(title),
                             'tire_only': title in ('Хранение шин', 'Покраска')})
        try:
            from services import updater
            update = updater.banner(db)
        except Exception:
            update = None
        wash_title = directions.title(db, directions.WASH)
        return {'brand': brand, 'sections': flat, 'update': update,
                'common': [{'title': t, 'key': t, 'path': NAV.get(t)} for t in common],
                'directions': [{'key': key, 'title': wash_title if key == 'wash' else title,
                                'items': [{'title': _label(label, wash_title), 'key': nav, 'path': NAV.get(nav), 'extra': extra}
                                          for label, nav, extra in items if NAV.get(nav) and nav not in closed]}
                               for key, title, items in NAV_DIRECTIONS if key in enabled]}
    finally:
        db.close()


def update_state(ask_server):
    """Есть ли новая версия программы (ask_server — спросить сервер сейчас)."""
    from services import updater
    db = api._db()
    try:
        if ask_server:
            from services.sync_service import SyncService
            if not SyncService(db).get_key():
                raise api.ApiError('Программа не подключена к серверу — проверить обновления негде')
            try:
                updater.check(db)
            except Exception as e:
                raise api.ApiError(f'Не получилось спросить сервер: {e}')
        return {'frozen': updater.is_frozen(), 'update': updater.banner(db)}
    finally:
        db.close()


def update_install():
    from services import updater
    from webui import launcher
    db = api._db()
    try:
        return updater.install(db, before_exit=launcher.close_windows)
    except updater.UpdateError as e:
        raise api.ApiError(str(e))
    finally:
        db.close()


# Главное окно ставит сюда «открыть наряд в старом виде» (вызывается из
# потока сервера — само окно переносит работу в свой поток)
on_open_classic = None


def open_classic(order_id):
    if on_open_classic is None:
        raise api.ApiError('Старый вид сейчас недоступен')
    on_open_classic(int(order_id))
    return {'ok': True}


# Открытые страницы нового вида: номер страницы → когда последний раз
# отзывалась. Программа живёт, пока открыта хоть одна (новый вид — главное
# окно, решение владельца 29.11.2026). Свёрнутое окно браузер будит редко —
# раз в минуту, поэтому «пропала» — только после долгой тишины
_pages = {}
_pages_lock = threading.Lock()
PAGE_STALE_SECONDS = 300
ever_seen = False


def ping(page):
    """Страница жива; заодно — новая версия («Обновить» появляется сама) и машина с телефона."""
    from services import updater
    from webui import orders_api
    page_seen(page)
    answer = {'ok': True, 'car': orders_api.waiting_car()}
    if not updater.is_frozen():
        return answer
    db = api._db()
    try:
        return {**answer, 'update': updater.banner(db)}
    finally:
        db.close()


def page_seen(page):
    global ever_seen
    import time
    if not page:
        return
    with _pages_lock:
        _pages[str(page)[:40]] = time.monotonic()
        ever_seen = True


def page_gone(page):
    with _pages_lock:
        _pages.pop(str(page)[:40], None)


def pages_open():
    """Сколько страниц нового вида сейчас открыто (давно молчащие не считаем)."""
    import time
    now = time.monotonic()
    with _pages_lock:
        for key in [k for k, seen in _pages.items() if now - seen > PAGE_STALE_SECONDS]:
            _pages.pop(key, None)
        return len(_pages)


def _task_done(task_id):
    """«Сделано» у задачи по машине в наряде — та же отметка, что в календаре."""
    from webui import calendar_api
    return calendar_api.set_done(task_id, True)


def _match(method, parts):
    for route_method, pattern, handler in ROUTES:
        if route_method != method or len(pattern) != len(parts):
            continue
        if all(p == '{id}' and part.isdigit() or p == part for p, part in zip(pattern, parts)):
            return handler
    return None


_icon = None


def _app_icon():
    """Значок программы (assets/app.ico — «Трасса-З»): тот же, что у exe и ярлыка."""
    global _icon
    if _icon is None:
        import sys
        base = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            with open(os.path.join(base, 'assets', 'app.ico'), 'rb') as f:
                _icon = f.read()
        except OSError:
            return None
    return _icon


def _brand_icon():
    """Значок партнёра со своим брендом (02.12.2026); нет — None."""
    try:
        from services import brand_service
        db = api._db()
        try:
            path = brand_service.current_icon(db)
        finally:
            db.close()
        if path != brand_service.app_icon_file() and os.path.isfile(path):
            with open(path, 'rb') as f:
                return f.read()
    except Exception:
        pass
    return None


class _Server(ThreadingHTTPServer):
    # Очередь входящих соединений (16.12.2026). У стандартного сервера — 5 мест:
    # окно открывает раздел пачкой запросов, и пока программа занята (обмен,
    # копия базы), лишние Windows сбрасывает — в окне «Failed to fetch»
    request_queue_size = 256


class Handler(BaseHTTPRequestHandler):
    server_version = 'RIF'

    def log_message(self, fmt, *args):   # в журнал программы, не в консоль
        # Только метод и путь: в параметрах адреса бывает ключ (прайс после
        # PIN) — в журнал он попадать не должен
        log.debug(f'webui: {self.command} {urlparse(self.path).path} {args[1] if len(args) > 1 else ""}')

    def _send(self, code, body, kind='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        try:
            self.end_headers()
            self.wfile.write(data)
        except ConnectionError:   # окно закрыли раньше, чем пришёл ответ
            log.debug(f'webui: {urlparse(self.path).path} — страницу закрыли')

    def _static(self, path):
        # Значок окна (02.12.2026): окно — Edge в режиме приложения, значок в
        # панели задач он берёт у страницы. Без него Windows рисует глобус
        if path == '/favicon.ico':
            icon = _brand_icon() or _app_icon()
            if icon is None:
                return self._send(404, {'error': 'Нет значка'})
            return self._send(200, icon, 'image/x-icon')
        name = PAGES.get(path, path.lstrip('/'))
        full = os.path.normpath(os.path.join(STATIC, name))
        if os.path.commonpath([full, STATIC]) != STATIC or not os.path.isfile(full):
            return self._send(404, {'error': 'Нет такой страницы'})
        kinds = {'.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
                 '.js': 'text/javascript; charset=utf-8', '.svg': 'image/svg+xml',
                 '.woff2': 'font/woff2', '.png': 'image/png', '.mp3': 'audio/mpeg'}
        with open(full, 'rb') as f:
            data = f.read()
        if full.endswith('.html'):
            data = data.replace(b'<head>', b'<head>\n<link rel="icon" href="/favicon.ico" type="image/x-icon">', 1)
        self._send(200, data, kinds.get(os.path.splitext(full)[1], 'application/octet-stream'))

    def _handle(self, method):
        url = urlparse(self.path)
        if url.path == '/bye' and method == 'POST':
            # Страницу закрыли или ушли с неё (sendBeacon не умеет заголовки —
            # ключ в адресе; в журнал адрес пишется без параметров)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if secrets.compare_digest(query.get('t', ''), TOKEN):
                page_gone(query.get('page'))
            return self._send(204, b'')
        if not url.path.startswith('/api/'):
            if method != 'GET':
                return self._send(405, {'error': 'Нельзя'})
            return self._static(url.path)
        if not secrets.compare_digest(self.headers.get('X-Token', ''), TOKEN):
            return self._send(403, {'error': 'Нет доступа'})
        parts = tuple(part for part in url.path.split('/') if part)
        handler = _match(method, parts)
        if handler is None:
            return self._send(404, {'error': 'Нет такого действия'})
        body = {}
        if method in ('POST', 'PATCH'):
            length = int(self.headers.get('Content-Length') or 0)
            if length > 64 * 1024:
                return self._send(413, {'error': 'Слишком большой запрос'})
            try:
                body = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                return self._send(400, {'error': 'Непонятный запрос'})
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            self._send(200, handler(parts, body, query))
        except api.ApiError as e:
            self._send(400, {'error': str(e)})
        except Exception as e:
            log.error(f'webui {method} {url.path}: {e}')
            self._send(500, {'error': 'Не получилось — подробности в журнале программы'})

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def do_PATCH(self):
        self._handle('PATCH')

    def do_DELETE(self):
        self._handle('DELETE')


def start(port=0):
    """Запустить сервер (один на программу) и вернуть адрес страницы «Наряды»."""
    global _server
    with _lock:
        if _server is None:
            _server = _Server(('127.0.0.1', port), Handler)
            _server.daemon_threads = True
            threading.Thread(target=_server.serve_forever, name='webui', daemon=True).start()
            log.info(f'Новый вид: сервер на 127.0.0.1:{_server.server_address[1]}')
    # Новая точка (30.11.2026): сначала мастер первого запуска
    page = 'orders'
    try:
        from webui import welcome_api
        if welcome_api.pending():
            page = 'welcome'
    except Exception as e:
        log.error(f'Мастер первого запуска не проверен: {e}')
    return f'http://127.0.0.1:{_server.server_address[1]}/{page}#token={TOKEN}'


def stop():
    global _server
    with _lock:
        if _server is not None:
            _server.shutdown()
            _server = None
