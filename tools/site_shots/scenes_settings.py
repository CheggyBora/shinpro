"""
Настройки и мастер первого запуска — снимки для сайта.

    .venv/Scripts/python.exe tools/site_shots/run.py settings [id ...]

Всё, что ходит в интернет (бот, тариф с сервера, код подключения), в пробной
точке подменяется на месте: настоящих токенов и кодов здесь нет.
"""
from datetime import datetime

KIND = 'program'
STEP_WIDTH = 900            # шаги на сайте маленькие — окно уже, текст крупнее


# ----------------------------------------------------------------------
# Наполнение
# ----------------------------------------------------------------------

def _key():
    from webui import settings_api
    return settings_api.login('0000')['key']


def seed(db, ctx):
    from webui import settings_api as sa
    from services import TelegramService, telegram_outbox
    from services.telegram_service import Recipient, ORG_BOT_KEY
    from services.settings_service import SettingsService
    from services.employee_role_service import EmployeeRoleService
    key = _key()
    for name in ('stock', 'shop', 'photo_tire', 'wash_booking_enabled', 'task_digest_enabled'):
        sa.set_switch(key, name, True)
    sa.save(key, {'wash_posts': '3', 'storage_photo_enabled': True, 'storage_photo_client': True,
                  'task_digest_morning': '09:00', 'task_digest_evening': '20:00'})
    st = SettingsService(db)
    st.set('task_digest_morning', '09:00')
    st.set('task_digest_evening', '20:00')

    # Telegram: бот на сервере (только имя), люди нажали «Старт»
    st.set(ORG_BOT_KEY, 'zaezd_servis_bot')
    tg = TelegramService(db)
    tg.save_recipients([Recipient('500100201', 'Андрей — владелец', True, 'andrey_zaezd'),
                        Recipient('500100202', 'Светлана — управляющая', True, 'sveta_zaezd'),
                        Recipient('500100203', 'Диск-Мастер', False, 'diskmaster_msk')])
    for kind, chats in (('storage', ['500100202']), ('paint', ['500100201', '500100202']),
                        ('digest', ['500100201', '500100202'])):
        telegram_outbox.set_route(db, kind, chats)
    rows = sa._route_rows(db)
    tasks = [k for k, t in rows if t.startswith('Задачи: ')]
    for i, kind in enumerate(tasks):
        telegram_outbox.set_route(db, kind, ['500100202'] if i % 2 else ['500100201', '500100202'])

    # Контрагенты: таксопарк (и исполнитель, и заказчик), правка дисков
    taxi = sa.party_save(key, None, {
        'name': 'Таксопарк «Город»', 'kind': 'Такси, 40 машин', 'contact': 'Михаил, завгар',
        'phone': '+7 900 111-22-33', 'email': 'park@gorod-taxi.example', 'address': 'ул. Лесная, 12',
        'inn': '7701000000', 'telegram': 'gorod_park', 'note': 'Оплата с депозита, акт раз в месяц',
        'is_executor': True, 'is_customer': True, 'discount_percent': '5'}, 'tire')
    disk = sa.party_save(key, None, {
        'name': 'Диск-Мастер', 'kind': 'Правка и сварка дисков', 'contact': 'Артур',
        'phone': '+7 900 444-55-66', 'telegram': 'diskmaster_msk', 'is_executor': True,
        'is_customer': False}, 'tire')
    for party, name, kind, ours, theirs in (
            (taxi, 'Перегон машины на мойку', None, '500', '300'),
            (taxi, 'Подменный автомобиль, сутки', None, '2500', '2000'),
            (disk, 'Правка литого диска', None, '1500', '1000'),
            (disk, 'Сварка диска (аргон)', None, '3000', '2200')):
        try:
            sa.offering_save(key, party['uid'], None, {'name': name, 'kind': kind, 'our': ours, 'theirs': theirs})
        except Exception as e:  # форма услуги может требовать другие поля — снимок покажет
            print('услуга контрагента:', e)
    from services.deposit_service import DepositService, METHOD_NONCASH
    DepositService(db).topup(taxi['uid'], 30000, METHOD_NONCASH, 'аванс за декабрь')
    ctx['taxi'] = taxi['uid']

    # Категория «Сезонный съёмщик»: балансировка и шиномонтаж ему не начисляются
    roles = EmployeeRoleService(db)
    roles.ensure_defaults()
    helper = next((r for r in roles.roles() if r.title == 'Сезонный съёмщик'), None)
    if helper:
        roles.set_excluded(helper.id, ['Балансировка', 'Шиномонтаж'])
        ctx['helper_role'] = helper.id


SEEDS = [seed]


# ----------------------------------------------------------------------
# Помощники
# ----------------------------------------------------------------------

def open_settings(s, page, width=1440, height=900, wait=1.8):
    s.b.size(width, height)
    s.b.go('about:blank', 0.1)
    s.b.go(f'{s.base}/settings#token={s.token}&theme=light&page={page}&skey={_key()}', wait)
    s.b.until('!document.getElementById("mainPage").hidden')
    return s


def block(s, sel, pad=10, max_ratio=0.8, top_only=None):
    """Кусок экрана с блоком настроек: ширина ≥ высоты, главное сверху."""
    s.b.js(f'document.querySelector({sel!r}).scrollIntoView({{block: "start"}})', 0.4)
    r = s.b.rect(sel)
    x, y = max(0, r['x'] - pad), max(0, r['y'] - pad)
    w = min(s.b.width - x, r['w'] + pad * 2)
    h = min(s.b.height - y, r['h'] + pad * 2, (top_only or w * max_ratio))
    return s.grab((x, y, w, h))


def blocks(s, first, last, pad=10, max_ratio=0.8):
    """Несколько блоков подряд: от верха first до низа last (в пределах окна)."""
    s.b.js(f'document.querySelector({first!r}).scrollIntoView({{block: "start"}})', 0.4)
    a, b = s.b.rect(first), s.b.rect(last)
    x, y = max(0, a['x'] - pad), max(0, a['y'] - pad)
    w = min(s.b.width - x, a['w'] + pad * 2)
    h = min(s.b.height - y, b['y'] + b['h'] + pad - y, w * max_ratio)
    return s.grab((x, y, w, h))


# ----------------------------------------------------------------------
# Сцены
# ----------------------------------------------------------------------

def what_photo(s):
    open_settings(s, 'what', STEP_WIDTH)
    return block(s, '#b-what-photo')


def what_stock(s):
    open_settings(s, 'what', STEP_WIDTH)
    return block(s, '#b-what-stock')


def what_directions(s):
    from webui import settings_api as sa
    key = _key()
    sa.save(key, {'wash_title': 'Детейлинг'})
    try:
        open_settings(s, 'what', STEP_WIDTH)
        return block(s, '#b-what-directions')
    finally:
        sa.save(key, {'wash_title': ''})


def tire_queue(s):
    open_settings(s, 'tire_queue', STEP_WIDTH)
    return block(s, '#b-tire_queue-queue')


def tire_storage(s):
    open_settings(s, 'tire_storage', STEP_WIDTH, 1000)
    return blocks(s, '#b-tire_storage-storage', '#b-tire_storage-storagephoto', max_ratio=1.0)


def wash(s):
    open_settings(s, 'wash', STEP_WIDTH, 1000)
    return block(s, '#b-wash-washbooking', max_ratio=0.9)


def masters_salary(s):
    open_settings(s, 'masters', STEP_WIDTH, 1000)
    rid = s.ctx.get('helper_role')
    if rid:
        # Выбрать «Сезонный съёмщик» в списке категорий
        s.b.js('''(() => { const el = [...document.querySelectorAll('#b-masters-roles *')]
          .find((x) => x.children.length === 0 && x.textContent.trim() === 'Сезонный съёмщик');
          if (el) el.click(); })()''', 1.0)
    return block(s, '#b-masters-salary', max_ratio=0.9)


def people(s):
    open_settings(s, 'people', STEP_WIDTH, 1000, 2.0)
    return block(s, '#b-people-list', max_ratio=0.9)


def telegram(s):
    open_settings(s, 'telegram', 1440, 1700, 2.0)
    # Вся страница в окне: убираем внутреннюю прокрутку
    s.b.js('document.getElementById("scroll").scrollTop = 0', 0.3)
    last = s.b.rect('#b-telegram-parties')
    h = min(1700, last['y'] + last['h'] + 24)
    img, dots = s.grab((0, 0, 1440, h), callouts=['#b-telegram-bot h2', '#b-telegram-people h2',
                                                   '#b-telegram-routes h2', '#b-telegram-parties h2'])
    s.b.size(1440, 900)
    return img, dots


def parties(s):
    open_settings(s, 'parties_tire', 1440, 1500, 2.0)
    s.b.js('''(() => { const el = [...document.querySelectorAll('#partyList *')]
      .find((x) => x.children.length === 0 && x.textContent.trim() === 'Таксопарк «Город»');
      if (el) el.click(); })()''', 1.2)
    s.b.until('document.querySelector("#pf-name") && document.querySelector("#pf-name").value')
    # Подписи-цели для кружков
    s.b.js('''(() => {
      const mark = (el, id) => { if (el) el.id = el.id || id; return el; };
      const labels = [...document.querySelectorAll('#partyForm .st-label, #partyForm .st-col-t, #partyForm label')];
      const find = (t) => labels.find((x) => x.textContent.trim().startsWith(t));
      mark(find('Кто он'), 'co-who'); mark(find('Его услуги'), 'co-offers');
      mark(find('Депозит заказчика'), 'co-deposit'); mark(find('Telegram'), 'co-tg');
    })()''')
    bottom = s.b.js('''(() => { const r = document.getElementById("partyForm").getBoundingClientRect();
      return r.bottom; })()''')
    h = min(1500, round(bottom) + 40)
    img, dots = s.grab((0, 0, 1440, h), callouts=['#co-who', '#co-offers', '#co-deposit', '#co-tg'])
    s.b.size(1440, 900)
    return img, dots


def sync(s):
    from services import tariff
    from services.sync_service import SyncService
    saved = (tariff.summary, SyncService.get_url, SyncService.get_key, SyncService.is_enabled, SyncService.last_success)
    tariff.summary = lambda db: {'name': 'Про', 'own': False, 'state': 'active', 'state_title': 'Оплачено',
                                 'balance': 7980.0, 'until': '2027-02-28', 'locked': []}
    SyncService.get_url = lambda self: 'https://zaezd.app'
    SyncService.get_key = lambda self: 'k7Q2-demo-9xWp-4mRt'
    SyncService.is_enabled = lambda self: True
    SyncService.last_success = lambda self: datetime.now().replace(hour=12, minute=35, second=0, microsecond=0)
    try:
        open_settings(s, 'sync', STEP_WIDTH)
        # Галочка обмена — как у подключённой точки (только на экране, не сохраняем)
        s.b.js('''(() => { const box = [...document.querySelectorAll('#b-sync-main label.st-check')]
          .find((x) => x.textContent.includes('Обмениваться'));
          if (box) box.querySelector('input').checked = true; })()''')
        return blocks(s, '#b-sync-plan', '#b-sync-main', max_ratio=0.9)
    finally:
        (tariff.summary, SyncService.get_url, SyncService.get_key, SyncService.is_enabled,
         SyncService.last_success) = saved


def _welcome(s):
    from services.settings_service import SettingsService
    from config import SessionLocal
    db = SessionLocal()
    try:
        SettingsService(db).set('first_run', 'pending')
    finally:
        db.close()
    s.b.size(1440, 900)
    s.b.go('about:blank', 0.1)
    s.b.go(f'{s.base}/welcome#token={s.token}&theme=light', 1.5)


def welcome_code(s):
    from webui import welcome_api
    welcome_api.check_code = lambda code: {'account': 'Заезд', 'shop': 'Заезд на Лесной'}
    _welcome(s)
    s.b.until('!document.getElementById("s1").hidden')
    s.b.js('''(() => { const el = document.getElementById("code"); el.value = "4827 1936";
      el.dispatchEvent(new Event("input", {bubbles: true})); })()''', 1.0)
    s.b.until('!document.getElementById("found").hidden')
    s.b.js('document.activeElement && document.activeElement.blur()')
    return s.grab('#s1', pad=40, callouts=['#code', None, None, None])


def welcome_done(s):
    from webui import welcome_api
    from webui.orders_api import _qr
    url = 'https://zaezd-na-lesnoy.zaezd.app'
    answer = {'account': 'Заезд', 'shop': 'Заезд на Лесной',
              'admin_url': 'https://zaezd-admin.zaezd.app', 'owner_phone': '+7 900 000-00-00', 'lk_url': url}
    welcome_api.finish = lambda: {'answer': answer, 'qr': _qr(url)}
    _welcome(s)
    s.b.js('finish()', 1.2)
    s.b.until('!document.getElementById("s4").hidden')
    return s.grab('#s4', pad=24)


SCENES = {
    'settings-what-photo': what_photo,
    'settings-what-stock': what_stock,
    'settings-what-directions': what_directions,
    'settings-tire-queue': tire_queue,
    'settings-tire-storage': tire_storage,
    'settings-wash': wash,
    'settings-masters-salary': masters_salary,
    'settings-people': people,
    'settings-telegram': telegram,
    'settings-parties': parties,
    'settings-sync': sync,
    'welcome-step-code': welcome_code,
    'welcome-done': welcome_done,
}
