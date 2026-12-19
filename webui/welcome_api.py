"""
Первый запуск программы на новой точке (решение владельца 30.11.2026).

Четыре экрана в новом виде, до «Нарядов»:

    1. Код подключения — программа сама узнаёт, чья она точка
       (нет кода — «Работать без сервера», тогда как «Лайт»)
    2. ПИН администратора вместо 0000
    3. Прайс: «Взять стандартный» или «Заполню сам»
    4. Готово: адрес дашборда, вход владельца, адрес записи и QR

Показывается только на новой базе (программу поставили впервые). Точки,
которые работали раньше, его не видят никогда.
"""
import json
import urllib.error
import urllib.request

from webui.api import ApiError, _db

KEY = 'first_run'                  # pending / done
INSTALL_KEY = 'install_kind'       # new / legacy
ANSWER_KEY = 'first_run_answer'    # что сказал сервер при подключении

PAGES = {'/welcome': 'welcome.html'}
NAV = {}


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def mark_install(db, fresh):
    """
    При запуске: новая база — мастер первого запуска и «Лайт», пока сервер
    не скажет тариф; старая — как была, ничего не меняется.
    """
    settings = _settings(db)
    if settings.get(INSTALL_KEY, ''):
        return
    settings.set(INSTALL_KEY, 'new' if fresh else 'legacy')
    if fresh:
        settings.set(KEY, 'pending')
        # Программа новая целиком — «обновилась» говорить не о чем
        from services import whats_new
        whats_new.mark_seen(db)


def pending(db=None):
    own = db is None
    db = db or _db()
    try:
        return _settings(db).get(KEY, '') == 'pending'
    finally:
        if own:
            db.close()


def _answer(db):
    try:
        return json.loads(_settings(db).get(ANSWER_KEY, '') or '{}')
    except ValueError:
        return {}


def state():
    from services.auth_service import AuthService, DEFAULT_PIN
    from services.sync_service import SyncService
    from models import Service
    db = _db()
    try:
        sync = SyncService(db)
        return {
            'pending': pending(db),
            'connected': bool(sync.get_key()),
            'answer': _answer(db),
            'pin_default': AuthService(db).verify_pin(DEFAULT_PIN),
            'services': db.query(Service).filter(Service.is_active.is_(True)).count(),
        }
    finally:
        db.close()


def _server_url(db):
    from services.sync_service import SyncService, DEFAULT_URL
    return (SyncService(db).get_url() or DEFAULT_URL).strip().rstrip('/')


def check_code(code):
    """Подходит ли код — не тратит его: «Найдено: …» до подключения."""
    digits = ''.join(ch for ch in (code or '') if ch.isdigit())
    if len(digits) != 8:
        raise ApiError('В коде 8 цифр')
    db = _db()
    try:
        url = _server_url(db)
    finally:
        db.close()
    request = urllib.request.Request(
        f'{url}/connect/check', data=json.dumps({'code': digits}).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            answer = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode('utf-8')).get('detail', '')
        except Exception:
            detail = ''
        raise ApiError(detail or 'Код не подошёл')
    except urllib.error.URLError:
        raise ApiError('Нет связи с сервером. Проверьте интернет')
    return {'account': answer.get('account'), 'shop': answer.get('shop')}


def connect(code):
    from services.sync_service import SyncService, SyncError
    db = _db()
    try:
        sync = SyncService(db)
        try:
            answer = sync.connect_by_code(code)
        except SyncError as e:
            raise ApiError(str(e))
        _settings(db).set(ANSWER_KEY, json.dumps(answer, ensure_ascii=False))
        # Своё название — сразу в шапку и на чек, пока не вписали другое
        name = str(answer.get('account') or '').strip()[:60]
        if name and not (_settings(db).get_raw('company_name') or '').strip():
            _settings(db).set('company_name', name)
        # Сразу обмен: сервер скажет тариф, программа откроет, что положено
        try:
            sync.run_in_background()
        except Exception:
            pass
        return {'answer': answer}
    finally:
        db.close()


def set_pin(pin, again):
    from services.auth_service import AuthService, DEFAULT_PIN
    pin = (pin or '').strip()
    if pin != (again or '').strip():
        raise ApiError('ПИН-коды не совпадают')
    if pin == DEFAULT_PIN:
        raise ApiError('0000 знают все — придумайте свой')
    db = _db()
    try:
        auth = AuthService(db)
        if not auth.verify_pin(DEFAULT_PIN):
            return {'ok': True, 'skipped': True}
        try:
            auth.change_pin(DEFAULT_PIN, pin)
        except ValueError as e:
            raise ApiError(str(e))
        return {'ok': True}
    finally:
        db.close()


def price(choice):
    """
    «Взять стандартный» — оставить прайс, который программа завела сама.
    «Заполню сам» — спрятать его услуги шиномонтажа (вернуть можно в
    «Прайс» → «Скрытые»). Хранение шин остаётся: его цена — по радиусу.
    """
    from models import Service, WorkOrder
    db = _db()
    try:
        if choice == 'own':
            if db.query(WorkOrder).count():
                raise ApiError('Наряды уже есть — прайс правьте в разделе «Прайс»')
            for row in db.query(Service).filter(Service.is_active.is_(True)).all():
                if 'хранен' not in (row.name or '').lower():
                    row.is_active = False
            db.commit()
        count = db.query(Service).filter(Service.is_active.is_(True)).count()
        return {'ok': True, 'services': count}
    finally:
        db.close()


def finish():
    """Последний экран: куда идти дальше и QR записи."""
    from webui.orders_api import _qr
    db = _db()
    try:
        answer = _answer(db)
        _settings(db).set(KEY, 'done')
        out = {'answer': answer, 'qr': None}
        if answer.get('lk_url'):
            try:
                out['qr'] = _qr(answer['lk_url'])
            except ApiError:
                pass
        return out
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'welcome'), lambda p, b, q: state()),
    ('POST', ('api', 'welcome', 'check'), lambda p, b, q: check_code(b.get('code'))),
    ('POST', ('api', 'welcome', 'connect'), lambda p, b, q: connect(b.get('code'))),
    ('POST', ('api', 'welcome', 'pin'), lambda p, b, q: set_pin(b.get('pin'), b.get('again'))),
    ('POST', ('api', 'welcome', 'price'), lambda p, b, q: price(b.get('choice'))),
    ('POST', ('api', 'welcome', 'finish'), lambda p, b, q: finish()),
]
