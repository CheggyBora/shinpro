"""
Тарифы, баланс и что открыто организации (решение владельца 30.11.2026).

    Начислили деньги → баланс → каждый день списание (цена ÷ 30 × точки)
          ↓ деньги кончились
    отсрочка GRACE_DAYS дней, всё работает
          ↓
    работает как «Лайт»: программа в цеху — да, платное — спрятано
          ↓ начислили снова
    всё открыто в ту же минуту

Что открыто, решает одно место — `features()`. Его спрашивают дашборд,
кабинеты, запись и программа в цеху (ответ на обмен). Обмен с цехом не
закрывается никогда: данные не должны теряться из-за неоплаты.
"""
import json
from datetime import date, timedelta

from fastapi import HTTPException, status

from app.models import Account, Plan, BalanceMove, Shop
from app.utils import now as shop_now

GRACE_DAYS = 3
# Сколько дней до конца денег предупреждать
WARN_DAYS = 3

# Функции, которые включаются тарифом. Порядок — как в таблице тарифов.
# Наряды, касса, клиенты, прайс, зарплата и обновления есть всегда.
FEATURES = [
    ('clients', 'Клиенты, машины и история визитов', 'program'),
    ('plates', 'Наряд по фото: номер распознаётся сам', 'program'),
    ('staff', 'Назначение сотрудников на наряд', 'program'),
    ('storage', 'Хранение шин', 'program'),
    ('stock', 'Склад с остатками и списанием расходников', 'program'),
    ('salary', 'Подсчёт зарплаты', 'program'),
    ('payouts', 'Выдача зарплаты и ведомость', 'program'),
    ('posts', 'Посты, график и живая очередь', 'program'),
    ('paint', 'Покраска дисков', 'program'),
    ('wash', 'Мойка и детейлинг', 'program'),
    ('shop', 'Магазин', 'program'),
    ('tasks', 'Календарь задач', 'program'),
    ('partners', 'Контрагенты: работы у партнёров', 'program'),
    ('customers', 'Контрагенты: заказчики и депозит', 'program'),
    ('booking', 'Онлайн-запись и кнопка на сайте', 'online'),
    ('dashboard', 'Дашборд со статистикой', 'online'),
    ('cabinet', 'Кабинет клиента, отзывы, напоминания', 'online'),
    ('telegram', 'Отчёты и уведомления в Telegram', 'online'),
    ('master', 'Кабинет мастера: фото и видео клиенту, фото колёс', 'online'),
    ('branding', 'Свой домен и логотип', 'online'),
]
FEATURE_KEYS = [key for key, _title, _group in FEATURES]
FEATURE_TITLES = {key: title for key, title, _group in FEATURES}
ALWAYS = 'Наряды без клиентов, касса и смены, прайс, сотрудники и зарплата, обновления программы'

# Направления в цене не участвуют (владелец 01.12.2026: «мы клиентоориентированы»):
# шиномонтаж, мойка/детейлинг и магазин есть на любом уровне
COMMON = ['wash', 'shop', 'staff', 'salary']

LITE = 'lite'

# Тарифы при первом запуске — пример с макета, владелец правит сам
# Уровни (владелец 01.12.2026), каждый включает предыдущий:
#   Старт (бесплатно) — наряды без клиентов, касса и смены, прайс,
#              сотрудники и зарплата (по нарядам/услугам или общим котлом)
#   Стандарт — + клиенты, машины и история, наряд по фото номера,
#              хранение шин, онлайн-запись, дашборд
#   Бизнес — + склад, выдача зарплаты и ведомость, посты, покраска,
#              Telegram, кабинет клиента
#   Про — + контрагенты, календарь, фото и видео клиенту, свой домен — всё
# Цены — за точку в месяц, владелец правит в «Тарифах»
STANDARD = COMMON + ['clients', 'plates', 'storage', 'booking', 'dashboard']
BUSINESS = STANDARD + ['stock', 'payouts', 'posts', 'paint', 'telegram', 'cabinet']
DEFAULT_PLANS = [
    {'code': LITE, 'name': 'Старт', 'price_month': 0, 'max_shops': 1, 'sort': 1,
     'features': COMMON},
    {'code': 'std', 'name': 'Стандарт', 'price_month': 990, 'max_shops': 1, 'sort': 2,
     'features': STANDARD},
    {'code': 'cal', 'name': 'Бизнес', 'price_month': 2490, 'max_shops': None, 'sort': 3,
     'features': BUSINESS},
    {'code': 'pro', 'name': 'Про', 'price_month': 3990, 'max_shops': None, 'sort': 4,
     'features': list(FEATURE_KEYS)},
]

# Состояния
OWN = 'own'          # свой: всё открыто, не списывается
FREE = 'free'        # бесплатный тариф
ACTIVE = 'active'    # деньги есть
GRACE = 'grace'      # кончились, идёт отсрочка
FALLEN = 'fallen'    # отсрочка прошла — работает как «Лайт»
BLOCKED = 'blocked'  # закрыт вручную

STATE_TITLES = {
    OWN: 'Свой, без оплаты',
    FREE: 'Бесплатный',
    ACTIVE: 'Оплачено',
    GRACE: 'Деньги кончились, отсрочка',
    FALLEN: 'Не оплачено — работает как «Старт»',
    BLOCKED: 'Доступ закрыт',
}


class PlanError(ValueError):
    """Текст — для человека."""


# ----------------------------------------------------------------------
# Тарифы
# ----------------------------------------------------------------------

def split(text):
    return [key for key in (text or '').split(',') if key in FEATURE_TITLES]


def join(keys):
    wanted = set(keys or [])
    return ','.join(key for key in FEATURE_KEYS if key in wanted)


def ensure_plans(db):
    """Тарифы по умолчанию, если их ещё нет. Возвращает все по порядку."""
    if db.query(Plan).count() == 0:
        for row in DEFAULT_PLANS:
            db.add(Plan(code=row['code'], name=row['name'], price_month=row['price_month'],
                        max_shops=row['max_shops'], sort=row['sort'],
                        features=join(row['features'])))
        db.commit()
    return db.query(Plan).order_by(Plan.sort, Plan.id).all()


def lite(db):
    ensure_plans(db)
    return (db.query(Plan).filter(Plan.code == LITE).first()
            or db.query(Plan).filter(Plan.price_month == 0).order_by(Plan.sort).first())


def plan_of(db, account):
    if account.tariff is not None:
        return account.tariff
    return lite(db)


def plan_out(plan):
    return {'id': plan.id, 'code': plan.code, 'name': plan.name,
            'price_month': plan.price_month, 'max_shops': plan.max_shops,
            'features': split(plan.features), 'is_hidden': bool(plan.is_hidden),
            'sort': plan.sort}


def save_plan(db, plan_id, name=None, price_month=None, max_shops=None, features=None,
              is_hidden=None, unlimited=False):
    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if plan is None:
        raise PlanError('Такого тарифа нет')
    if name is not None:
        name = ' '.join(name.split())[:64]
        if not name:
            raise PlanError('Впишите название тарифа')
        plan.name = name
    if price_month is not None:
        if int(price_month) < 0:
            raise PlanError('Цена не может быть меньше нуля')
        plan.price_month = int(price_month)
    if unlimited:
        plan.max_shops = None
    elif max_shops is not None:
        if int(max_shops) < 1:
            raise PlanError('Точек — хотя бы одна')
        plan.max_shops = int(max_shops)
    if features is not None:
        plan.features = join(features)
    if is_hidden is not None:
        plan.is_hidden = bool(is_hidden)
    db.commit()
    return plan


def add_plan(db, name, price_month=0):
    ensure_plans(db)
    name = ' '.join((name or '').split())[:64]
    if not name:
        raise PlanError('Впишите название тарифа')
    code = 'p%d' % (db.query(Plan).count() + 1)
    while db.query(Plan).filter(Plan.code == code).first() is not None:
        code += 'x'
    last = db.query(Plan).order_by(Plan.sort.desc()).first()
    plan = Plan(code=code, name=name, price_month=max(0, int(price_month or 0)),
                max_shops=1, sort=(last.sort + 1) if last else 1, features='')
    db.add(plan)
    db.commit()
    return plan


# ----------------------------------------------------------------------
# Деньги
# ----------------------------------------------------------------------

def shop_count(db, account):
    return db.query(Shop).filter(Shop.account_id == account.id,
                                 Shop.is_active.is_(True)).count() or 1


# ----------------------------------------------------------------------
# Скидки (владелец 01.12.2026): на каждую следующую точку и за оплату
# сразу за 3, 6 или 12 месяцев. Задаёт владелец сервера в «Заказчиках».
# ----------------------------------------------------------------------

DISCOUNTS_KEY = 'platform_discounts'
DISCOUNT_FIELDS = [
    ('next_shop', 'Каждая следующая точка'),
    ('m3', 'Оплата за 3 месяца'),
    ('m6', 'Оплата за полгода'),
    ('m12', 'Оплата за год'),
]
DEFAULT_DISCOUNTS = {'next_shop': 30, 'm3': 5, 'm6': 10, 'm12': 20}
PERIODS = (1, 3, 6, 12)
PERIOD_WORDS = {1: 'месяц', 3: '3 месяца', 6: 'полгода', 12: 'год'}
MAX_DISCOUNT = 90


def _home_shop(db):
    from app.services import tenancy
    home = tenancy.home_account(db)
    return home.shops[0] if home is not None and home.shops else None


def discounts(db):
    """Скидки в процентах: {'next_shop': 30, 'm3': 5, 'm6': 10, 'm12': 20}."""
    from app.services import shop_settings
    shop = _home_shop(db)
    raw = shop_settings.get(db, DISCOUNTS_KEY, shop=shop) if shop is not None else None
    out = dict(DEFAULT_DISCOUNTS)
    try:
        saved = json.loads(raw) if raw else {}
    except ValueError:
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    for key, _title in DISCOUNT_FIELDS:
        try:
            out[key] = max(0, min(MAX_DISCOUNT, int(saved.get(key, out[key]))))
        except (TypeError, ValueError):
            pass
    return out


def save_discounts(db, values):
    from app.services import shop_settings
    shop = _home_shop(db)
    if shop is None:
        raise PlanError('Нет своей организации на сервере')
    clean = {}
    for key, title in DISCOUNT_FIELDS:
        value = (values or {}).get(key, 0)
        try:
            value = int(str(value).strip().rstrip('%').strip() or 0)
        except ValueError:
            raise PlanError(f'{title}: впишите процент цифрами')
        if not 0 <= value <= MAX_DISCOUNT:
            raise PlanError(f'{title}: скидка от 0 до {MAX_DISCOUNT}%')
        clean[key] = value
    shop_settings.set_value(db, DISCOUNTS_KEY, json.dumps(clean), shop=shop)
    return discounts(db)


def discounts_out(db):
    return {'values': discounts(db), 'fields': [{'key': k, 'title': t} for k, t in DISCOUNT_FIELDS]}


def month_price(db, account):
    """
    Рублей в месяц за все точки: первая — по цене тарифа, каждая
    следующая — со скидкой «на следующую точку».
    """
    plan = plan_of(db, account)
    per_shop = account.price_override if account.price_override is not None else plan.price_month
    per_shop = max(0, int(per_shop or 0))
    extra = shop_count(db, account) - 1
    if not per_shop or extra <= 0:
        return per_shop
    off = discounts(db)['next_shop']
    return per_shop + round(per_shop * (100 - off) / 100) * extra


def period_offers(db, account):
    """Сколько платить сразу за 1, 3, 6, 12 месяцев и сколько встанет на баланс."""
    month = month_price(db, account) if not account.is_own else 0
    if not month:
        return []
    off = discounts(db)
    out = []
    for months in PERIODS:
        percent = 0 if months == 1 else off[f'm{months}']
        full = month * months
        out.append({'months': months, 'title': PERIOD_WORDS[months], 'discount': percent,
                    'credit': full, 'pay': round(full * (100 - percent) / 100)})
    return out


def prepay(db, account, months, note=None, staff_id=None):
    """
    Заказчик оплатил сразу за несколько месяцев: на баланс — полная
    цена периода, разница — отдельной строкой «скидка за оплату».
    """
    offer = next((o for o in period_offers(db, account) if o['months'] == months), None)
    if offer is None:
        raise PlanError('Оплата за период — за 1, 3, 6 или 12 месяцев и только на платном тарифе')
    word = PERIOD_WORDS[months]
    text = ' · '.join(x for x in (f'оплата за {word}', (note or '').strip()) if x)
    paid = _move(db, account, offer['pay'] * 100, 'credit', text, staff_id=staff_id)
    bonus = offer['credit'] - offer['pay']
    if bonus > 0:
        _move(db, account, bonus * 100, 'gift', f'скидка {offer["discount"]}% за оплату на {word}',
              staff_id=staff_id)
    if account.balance_kop > 0:
        account.funds_out_at = None
    db.commit()
    charge(db, account)
    return paid, offer


def day_price_kop(db, account):
    """Копеек в день: месячная цена ÷ 30."""
    return round(month_price(db, account) * 100 / 30)


def _extras(account):
    try:
        data = json.loads(account.extra_features or '{}')
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def extras_live(account, today=None):
    """Функции сверх тарифа, которые ещё действуют: {ключ: 'ГГГГ-ММ-ДД' или ''}."""
    today = (today or shop_now().date()).isoformat()
    return {key: until for key, until in _extras(account).items()
            if key in FEATURE_TITLES and (not until or until >= today)}


def is_paying(db, account):
    """Платит ли вообще: не свой и тариф не бесплатный."""
    return not account.is_own and day_price_kop(db, account) > 0


def state(db, account, now=None):
    now = now or shop_now()
    if account.blocked_at is not None or not account.is_active:
        return BLOCKED
    from app.services import license
    if license.mode():
        # Сервер по лицензии: оплачено разово, списаний нет
        return OWN
    if account.is_own:
        return OWN
    if not is_paying(db, account):
        return FREE
    if account.balance_kop > 0:
        return ACTIVE
    if account.funds_out_at is None or now - account.funds_out_at <= timedelta(days=GRACE_DAYS):
        return GRACE
    return FALLEN


def features(db, account, now=None):
    """Что открыто организации прямо сейчас — список ключей."""
    if account is None:
        return list(FEATURE_KEYS)
    from app.services import license
    if license.mode():
        lic = license.current()
        if account.blocked_at is not None or not account.is_active:
            return []
        # Лицензия не действует (испорчена, другой домен) — как «Базовая»
        keys = set(lic['features']) if lic else set(COMMON)
        return [key for key in FEATURE_KEYS if key in keys]
    current = state(db, account, now)
    if current == OWN:
        return list(FEATURE_KEYS)
    if current == BLOCKED:
        return []
    plan = plan_of(db, account) if current != FALLEN else lite(db)
    keys = set(split(plan.features)) | set(extras_live(account, (now or shop_now()).date()))
    return [key for key in FEATURE_KEYS if key in keys]


def has(db, account_id, key):
    if account_id is None:
        return True
    account = db.query(Account).filter(Account.id == account_id).first()
    return account is None or key in features(db, account)


def has_shop(db, shop, key):
    return shop is None or has(db, shop.account_id, key)


def which_plan_has(db, key):
    for plan in ensure_plans(db):
        if not plan.is_hidden and key in split(plan.features):
            return plan.name
    return None


def require(db, account_id, key):
    """Отказ с понятным текстом, если функции нет в тарифе."""
    if has(db, account_id, key):
        return
    where = which_plan_has(db, key)
    raise HTTPException(
        status.HTTP_402_PAYMENT_REQUIRED,
        detail=f'«{FEATURE_TITLES.get(key, key)}» нет в вашем тарифе'
               + (f'. Есть в тарифе «{where}»' if where else '')
               + '. Тариф и баланс — в дашборде, раздел «Тариф»')


def _move(db, account, amount_kop, kind, note=None, day=None, staff_id=None, at=None):
    account.balance_kop = int(account.balance_kop or 0) + int(amount_kop)
    move = BalanceMove(account_id=account.id, amount_kop=int(amount_kop), kind=kind,
                       note=(note or '')[:255] or None, day=day, staff_id=staff_id,
                       balance_after_kop=account.balance_kop, at=at or shop_now())
    db.add(move)
    return move


def credit(db, account, rubles, note=None, gift=False, staff_id=None):
    """Начислить деньги (или подарок). Отрицательная сумма — поправка."""
    try:
        kop = round(float(str(rubles).replace(',', '.').replace(' ', '')) * 100)
    except (TypeError, ValueError):
        raise PlanError('Сумма выглядит неправильно')
    if kop == 0:
        raise PlanError('Впишите сумму')
    if abs(kop) > 100_000_000:
        raise PlanError('Слишком большая сумма')
    kind = 'fix' if kop < 0 else ('gift' if gift else 'credit')
    move = _move(db, account, kop, kind, note, staff_id=staff_id)
    if account.balance_kop > 0:
        account.funds_out_at = None
    elif account.funds_out_at is None and is_paying(db, account):
        account.funds_out_at = shop_now()
    db.commit()
    # Деньги пришли — сегодняшний день списываем сразу, чтобы «хватит до» не врало
    charge(db, account)
    return move


def charge(db, account, today=None):
    """
    Списать за все прошедшие и сегодняшний день, что ещё не списаны.

    Запускается каждые 5 минут (manage.py notify) и сразу после
    начисления. Второй раз за тот же день не списывает: помнит
    charged_through. Пока организация «упала» на Лайт, не списывает —
    платным она в эти дни не пользовалась.
    """
    today = today or shop_now().date()
    start = (account.charged_through + timedelta(days=1)) if account.charged_through \
        else (account.created_at.date() if account.created_at else today)
    if start > today:
        return 0
    taken = 0
    day = start
    last = account.charged_through
    while day <= today:
        current = state(db, account)
        if current in (ACTIVE, GRACE):
            price = day_price_kop(db, account)
            if price > 0:
                plan = plan_of(db, account)
                _move(db, account, -price, 'charge', f'за {day.strftime("%d.%m")}, «{plan.name}»', day=day)
                taken += price
                if account.balance_kop <= 0 and account.funds_out_at is None:
                    account.funds_out_at = shop_now()
            last = day
        elif day < today:
            # Прошедший день без платного — пропускаем навсегда. Сегодняшний
            # не закрываем: начислят деньги днём — спишется и он
            last = day
        day += timedelta(days=1)
    account.charged_through = last
    db.commit()
    return taken


def charge_all(db, today=None):
    """Для manage.py notify: списать у всех, кто платит."""
    done = 0
    for account in db.query(Account).filter(Account.is_own.is_(False)).all():
        if charge(db, account, today):
            done += 1
    return done


def low_balance(db):
    """У кого деньги кончатся через WARN_DAYS дней и раньше — для напоминаний."""
    rows = []
    for account in db.query(Account).filter(Account.is_own.is_(False),
                                            Account.is_active.is_(True)).all():
        info = money(db, account)
        if info['state'] in (ACTIVE, GRACE) and info['days_left'] is not None \
                and info['days_left'] <= WARN_DAYS:
            rows.append((account, info))
    return rows


def money(db, account):
    """Баланс, цена, на сколько хватит."""
    current = state(db, account)
    per_day = day_price_kop(db, account) if not account.is_own else 0
    days_left = until = None
    if per_day > 0 and current in (ACTIVE, GRACE, FALLEN):
        days_left = max(0, int(account.balance_kop // per_day))
        until = (shop_now().date() + timedelta(days=days_left)).isoformat()
    grace_until = None
    if current == GRACE and account.funds_out_at is not None:
        grace_until = (account.funds_out_at + timedelta(days=GRACE_DAYS)).date().isoformat()
    return {
        'state': current, 'state_title': STATE_TITLES[current],
        'balance': account.balance_kop / 100,
        'month_price': month_price(db, account) if not account.is_own else 0,
        'day_price': per_day / 100,
        'days_left': days_left, 'until': until, 'grace_until': grace_until,
        'shops': shop_count(db, account),
        'offers': period_offers(db, account),
        'next_shop_discount': discounts(db)['next_shop'],
    }


def moves(db, account, limit=30):
    rows = db.query(BalanceMove).filter(BalanceMove.account_id == account.id) \
        .order_by(BalanceMove.at.desc(), BalanceMove.id.desc()).limit(limit).all()
    return [{'at': row.at.isoformat(), 'amount': row.amount_kop / 100, 'kind': row.kind,
             'note': row.note or '', 'balance': row.balance_after_kop / 100} for row in rows]


def account_plan_out(db, account, with_moves=True):
    """Всё про тариф организации — для «Заказчиков» и для раздела «Тариф»."""
    plan = plan_of(db, account)
    live = features(db, account)
    out = {
        'plan': plan_out(plan),
        'is_own': bool(account.is_own),
        'own_brand': bool(account.own_brand),
        'has_logo': bool(account.logo),
        'price_override': account.price_override,
        'extras': extras_live(account),
        'features': live,
        'money': money(db, account),
    }
    if with_moves:
        out['moves'] = moves(db, account)
    return out


def set_plan(db, account, plan_id, by_owner=True):
    """Сменить тариф. Заказчик сам может выбрать только не скрытый."""
    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if plan is None or (plan.is_hidden and not by_owner):
        raise PlanError('Такого тарифа нет')
    shops = shop_count(db, account)
    if plan.max_shops is not None and shops > plan.max_shops:
        raise PlanError(f'В тарифе «{plan.name}» точек не больше {plan.max_shops}, а у вас {shops}')
    charge(db, account)
    account.tariff = plan
    account.plan_id = plan.id
    account.plan = plan.name
    # Перешёл на платный, а за сегодня ещё не списано (был бесплатный) —
    # сегодняшний день тоже платный: спишется, как только будут деньги
    today = shop_now().date()
    charged_today = db.query(BalanceMove).filter(BalanceMove.account_id == account.id,
                                                 BalanceMove.kind == 'charge',
                                                 BalanceMove.day == today).first()
    if is_paying(db, account) and charged_today is None:
        account.charged_through = today - timedelta(days=1)
    if is_paying(db, account) and account.balance_kop <= 0 and account.funds_out_at is None:
        # Перешёл на платный без денег — отсрочки нет, сразу как «Лайт»
        account.funds_out_at = shop_now() - timedelta(days=GRACE_DAYS + 1)
    if account.balance_kop > 0 or not is_paying(db, account):
        account.funds_out_at = None
    db.commit()
    # Сегодня уже списано по тарифу дешевле — доплата за сегодня по новому
    if charged_today is not None and is_paying(db, account) and \
            state(db, account) in (ACTIVE, GRACE):
        paid = -sum(row.amount_kop for row in db.query(BalanceMove).filter(
            BalanceMove.account_id == account.id, BalanceMove.kind == 'charge',
            BalanceMove.day == today).all())
        extra = day_price_kop(db, account) - paid
        if extra > 0:
            _move(db, account, -extra, 'charge', f'доплата за {today.strftime("%d.%m")}, «{plan.name}»', day=today)
            if account.balance_kop <= 0 and account.funds_out_at is None:
                account.funds_out_at = shop_now()
            db.commit()
    charge(db, account)
    return plan


def set_terms(db, account, is_own=None, price_override=None, clear_price=False, extras=None,
              own_brand=None):
    """Для владельца сервера: «свой», своя цена, функции сверх тарифа, свой бренд."""
    charge(db, account)
    if own_brand is not None:
        account.own_brand = bool(own_brand)
    if is_own is not None:
        account.is_own = bool(is_own)
        if account.is_own:
            account.funds_out_at = None
    if clear_price:
        account.price_override = None
    elif price_override is not None:
        if int(price_override) < 0:
            raise PlanError('Цена не может быть меньше нуля')
        account.price_override = int(price_override)
    if extras is not None:
        clean = {}
        for key, until in (extras or {}).items():
            if key not in FEATURE_TITLES:
                continue
            until = (until or '').strip()
            if until:
                try:
                    date.fromisoformat(until)
                except ValueError:
                    raise PlanError('Дата «до» выглядит неправильно')
            clean[key] = until
        account.extra_features = json.dumps(clean, ensure_ascii=False) if clean else None
    db.commit()


def check_new_shop(db, account):
    """Можно ли завести ещё точку по тарифу (по лицензии — сколько в ней)."""
    from app.services import license
    if license.mode():
        lic = license.current()
        limit = lic.get('max_shops') if lic else 1
        if limit is not None and shop_count(db, account) >= int(limit):
            raise PlanError(f'По лицензии точек не больше {limit}. Чтобы добавить, нужна новая лицензия')
        return
    if account.is_own:
        return
    plan = plan_of(db, account)
    if plan.max_shops is not None and shop_count(db, account) >= plan.max_shops:
        raise PlanError(f'В тарифе «{plan.name}» точек не больше {plan.max_shops}. '
                        'Чтобы открыть ещё одну, смените тариф')


def catalog(db):
    """Тарифы и функции — для таблицы."""
    return {'plans': [plan_out(plan) for plan in ensure_plans(db)],
            'features': [{'key': key, 'title': title, 'group': group} for key, title, group in FEATURES],
            'always': ALWAYS, 'grace_days': GRACE_DAYS}


# ----------------------------------------------------------------------
# Напоминания в Telegram: «хватит на 3 дня», «кончились», «работает как Лайт»
# ----------------------------------------------------------------------
#
# Каждое — один раз за «эпизод»: сказали «хватит на 3 дня» — до пополнения
# больше не повторяем. Пополнили выше порога — метка сбрасывается.

NOTICE_KEY = 'plan_notice'
_NOTICE_ORDER = {'': 0, 'low': 1, 'grace': 2, 'fallen': 3}


def _rub(value):
    text = f'{value:,.2f}'.replace(',', ' ').replace('.', ',')
    return text[:-3] if text.endswith(',00') else text


def notice_for(db, account):
    """Какое напоминание пора: ('low'|'grace'|'fallen', текст) или ('', None)."""
    info = money(db, account)
    current = info['state']
    plan = plan_of(db, account)
    if current == FALLEN:
        return 'fallen', (f'Деньги на балансе кончились, отсрочка прошла. Программа в цеху '
                          f'работает, но всё, что есть только в тарифе «{plan.name}», спрятано '
                          'до пополнения.')
    if current == GRACE:
        until = info.get('grace_until')
        when = f' до {date.fromisoformat(until):%d.%m}' if until else ''
        return 'grace', (f'Деньги на балансе кончились. Ещё {GRACE_DAYS} дня всё работает'
                         f'{when}, потом останется только то, что есть в бесплатном «Старте».')
    if current == ACTIVE and info['days_left'] is not None and info['days_left'] <= WARN_DAYS:
        days = info['days_left']
        word = 'день' if days % 10 == 1 and days % 100 != 11 else \
            ('дня' if days % 10 in (2, 3, 4) and days % 100 not in (12, 13, 14) else 'дней')
        return 'low', (f'Денег на балансе хватит на {days} {word}: {_rub(info["balance"])} ₽, '
                       f'списывается {_rub(info["day_price"])} ₽ в день (тариф «{plan.name}»).')
    return '', None


def warn_all(db, send=None):
    """
    Для manage.py notify: разослать созревшие напоминания о балансе в
    Telegram организации (туда же, куда сводка за смену). Возвращает,
    сколько организаций предупредили.
    """
    from app.services import shop_settings, notify
    from app.services.onboarding import topup_note
    send = send or notify.send
    told = 0
    note = None
    for account in db.query(Account).filter(Account.is_own.is_(False),
                                            Account.is_active.is_(True)).all():
        if not account.shops:
            continue
        shop = sorted(account.shops, key=lambda row: row.id)[0]
        kind, text = notice_for(db, account)
        said = shop_settings.get(db, NOTICE_KEY, shop=shop) or ''
        if not kind:
            if said:
                shop_settings.set_value(db, NOTICE_KEY, '', shop=shop)
            continue
        if _NOTICE_ORDER.get(said, 0) >= _NOTICE_ORDER[kind]:
            continue
        if note is None:
            note = topup_note(db) or ''
        # Telegram читает сообщение как HTML: название тарифа и текст
        # «как пополнить» пишут люди — экранируем
        from html import escape
        body = escape(text, quote=False) + \
            (f'\n\nКак пополнить: {escape(note, quote=False)}' if note else '') + \
            '\n\nТариф и баланс — в дашборде, раздел «Тариф».'
        try:
            send(db, body, shop=shop)
        except Exception:
            pass
        # Метку ставим, даже если Telegram не настроен: баннер в дашборде
        # всё равно есть, а повторять по 300 раз в день незачем
        shop_settings.set_value(db, NOTICE_KEY, kind, shop=shop)
        told += 1
    return told
