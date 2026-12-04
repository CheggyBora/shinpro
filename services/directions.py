"""
Направления объекта: шиномонтаж и мойка (решения владельца от 26.10.2026).

Объект может быть только шиномонтажом, только мойкой или и тем и другим.
Смена одна, сотрудники общие; у мойки свои посты, свой прайс — по классу
машины, а не по диаметру, — и услуги мойки начисляются тому, кто их
делал, а не всем на смене.

Наряд один на машину: при создании отмечают, на что приехал человек, и
потом можно добавить второе направление. Каждое направление занимает свой
пост.
"""
TIRE, WASH = 'tire', 'wash'
# Магазин (решение владельца 08.11.2026) — не направление наряда, а
# продажа товаров: отдельная вкладка, продажа без машины и товары в любом
# наряде. Строки наряда с товарами магазина помечены direction='shop'
SHOP = 'shop'
TITLES = {TIRE: 'Шиномонтаж', WASH: 'Мойка', SHOP: 'Магазин'}
SHOP_KEY = 'direction_shop'

TIRE_KEY = 'direction_tire'
WASH_KEY = 'direction_wash'
WASH_POSTS_KEY = 'wash_posts'
WASH_POSTS_DEFAULT = 2

# Классы машины для прайса мойки — в этом порядке и показываем
WASH_CLASSES = ['sedan', 'crossover', 'jeep', 'minivan']
WASH_CLASS_TITLES = {'sedan': 'Седан', 'crossover': 'Кроссовер', 'jeep': 'Джип',
                     'minivan': 'Минивэн'}

# Чем заполнить прайс мойки, когда её впервые включили: цены ставит
# владелец, названия — чтобы не начинать с пустого экрана
WASH_STARTER = ['Мойка кузова, 2 фазы', 'Комплексная мойка', 'Уборка салона',
                'Чернение шин', 'Воск', 'Мойка двигателя']


WASH_TITLE_KEY = 'wash_title'
WASH_TITLE_MAX = 24


def title(db, direction):
    """
    Название направления для людей. Второе направление владелец называет
    сам (01.12.2026): «Мойка», «Детейлинг», «Мойка и детейлинг» — настройки
    у них одни, разные только услуги.
    """
    if direction == WASH:
        try:
            value = ' '.join((_settings(db).get(WASH_TITLE_KEY, '') or '').split())
        except Exception:
            value = ''
        return value or TITLES[WASH]
    return TITLES.get(direction, direction)


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def _flag(db, key, default):
    # Не is_on(): тот считает пустое включённым, а мойка по умолчанию
    # выключена — объект, где её нет, не должен вдруг увидеть переключатель
    value = _settings(db).get(key)
    value = default if value in (None, '') else value
    return str(value).strip().lower() not in ('0', 'false', 'no', 'нет', 'выкл')


def tire_on(db):
    return _flag(db, TIRE_KEY, '1')


def wash_on(db):
    # Тариф (30.11.2026): мойки нет в тарифе — её нет нигде
    from services import tariff
    return _flag(db, WASH_KEY, '0') and tariff.allowed(db, 'wash')


def shop_on(db):
    from services import tariff
    return _flag(db, SHOP_KEY, '0') and tariff.allowed(db, 'shop')


def set_shop_on(db, on):
    _settings(db).set(SHOP_KEY, '1' if on else '0')
    if ON_CHANGE is not None:
        try:
            ON_CHANGE()
        except Exception:
            pass


# Процент с продаж магазина (решение владельца 09.11.2026): включён —
# при продаже выбирают одного продавца, ему и процент по его ставке
# магазина; выключен — продажа просто пробивается. От суммы продажи или
# от наценки (продажа − закупка). Раньше было «никому / администратору /
# продавцу / обоим» — любое «кому-то» теперь значит «включён»
SHOP_PAY_NONE, SHOP_PAY_SELLER = 'none', 'seller'


def shop_pay_to(db):
    value = _settings(db).get('shop_salary_to') or SHOP_PAY_NONE
    return SHOP_PAY_SELLER if value in ('seller', 'both', 'admin') else SHOP_PAY_NONE


def shop_pay_on(db):
    """Процент с продаж сотрудникам включён: продавца выбирают при продаже."""
    return shop_pay_to(db) == SHOP_PAY_SELLER


def set_shop_pay_on(db, on):
    _settings(db).set('shop_salary_to', SHOP_PAY_SELLER if on else SHOP_PAY_NONE)


ADMIN_SHOP_KEY = 'salary_admin_shop'


def admin_shop_on(db):
    """
    Администратору — его процент с выручки и с продаж магазина (решение
    владельца 13.11.2026). Продал он сам — процент продавца второй раз
    не получает.
    """
    return _flag(db, ADMIN_SHOP_KEY, '0')


def set_admin_shop_on(db, on):
    _settings(db).set(ADMIN_SHOP_KEY, '1' if on else '0')


# Процент администратора с работ, которые делали не мы (04.12.2026):
# с покраски — по умолчанию нет, с остальных работ у партнёров — да
ADMIN_PAINT_KEY, ADMIN_PARTNER_KEY = 'salary_admin_paint', 'salary_admin_partner'


def admin_paint_on(db):
    return _flag(db, ADMIN_PAINT_KEY, '0')


def admin_partner_on(db):
    return _flag(db, ADMIN_PARTNER_KEY, '1')


def set_admin_paint_on(db, on):
    _settings(db).set(ADMIN_PAINT_KEY, '1' if on else '0')


def set_admin_partner_on(db, on):
    _settings(db).set(ADMIN_PARTNER_KEY, '1' if on else '0')


def shop_salary_base(db):
    """sale — от суммы продажи, margin — от наценки."""
    return 'margin' if _settings(db).get('shop_salary_base') == 'margin' else 'sale'


def stock_negative(db):
    """Товара нет на складе: warn — продать с предупреждением, block — не давать."""
    return 'block' if _settings(db).get('stock_negative') == 'block' else 'warn'


# Мастера шиномонтажа — по наряду, а не все на смене. Отдельный тумблер в
# настройках (решение владельца от 26.10.2026): включён — наряд ставят на
# пост и в наряд добавляют мастеров, которые на нём работают; шиномонтаж
# делят они. Выключен — как всегда: все, кто был на смене при создании
TIRE_ASSIGN_KEY = 'tire_assign_employees'


def tire_assign(db):
    """
    Мастеров шиномонтажа выбирают в наряде. С включённой мойкой — всегда
    (решение владельца 08.11.2026): смена общая, и мойщики, отметившиеся
    на смене, не должны делить шиномонтаж — исполнителей назначает
    администратор.
    """
    return wash_on(db) or _flag(db, TIRE_ASSIGN_KEY, '0')


def set_tire_assign(db, on):
    _settings(db).set(TIRE_ASSIGN_KEY, '1' if on else '0')


def photo_on(db, direction):
    """
    Наряд по фото и обложка (docs/order_photo.md) — включаются отдельно
    у шиномонтажа и у мойки. По умолчанию выключено. У выключенной мойки
    выключено и фото.
    """
    if direction == WASH and not wash_on(db):
        return False
    if direction == TIRE and not tire_on(db):
        return False
    # Наряд по фото с распознаванием номера — с «Стандарта» (01.12.2026)
    from services import tariff
    if not (tariff.allowed(db, 'plates') or tariff.allowed(db, 'master')):
        return False
    return _flag(db, f'arrival_photo_{direction}', '0')


def set_photo_on(db, direction, on):
    _settings(db).set(f'arrival_photo_{direction}', '1' if on else '0')
    if ON_CHANGE is not None:
        try:
            ON_CHANGE()
        except Exception:
            pass


def photo_directions(db):
    """Где включён наряд по фото: ['tire'], ['wash'], оба или пусто."""
    return [d for d in (TIRE, WASH) if photo_on(db, d)]


def assigned(db, direction):
    """Начисляется ли строка тому, кого выбрали в ней. Только мойка:
    мастеров шиномонтажа выбирают на весь наряд."""
    return direction == WASH


def enabled(db):
    """Включённые направления. Ничего не включено — считаем шиномонтажом."""
    found = [d for d, on in ((TIRE, tire_on(db)), (WASH, wash_on(db))) if on]
    return found or [TIRE]


def both(db):
    return len(enabled(db)) == 2


# Главное окно ставит сюда «направления поменялись»: перерисовать
# переключатель сверху и спрятать лишние разделы
ON_CHANGE = None


def set_enabled(db, tire, wash):
    if not tire and not wash:
        raise ValueError('Хотя бы одно направление должно работать')
    settings = _settings(db)
    settings.set(TIRE_KEY, '1' if tire else '0')
    settings.set(WASH_KEY, '1' if wash else '0')
    if wash:
        seed_wash_services(db)
    if ON_CHANGE is not None:
        try:
            ON_CHANGE()
        except Exception:
            pass


def salary_base(db, direction):
    """От чего процент: revenue — итог строки после скидок, minus — минус расходник."""
    value = _settings(db).get(f'salary_base_{direction}') or 'minus'
    return 'revenue' if value == 'revenue' else 'minus'


def admin_salary_base(db):
    """Процент администратора: revenue — со всей суммы наряда, minus — без расходников."""
    value = _settings(db).get('salary_base_admin') or 'revenue'
    return 'minus' if value == 'minus' else 'revenue'


def wash_booking_on(db):
    """Принимать запись на мойку через кабинет."""
    return wash_on(db) and _flag(db, 'wash_booking_enabled', '0')


def wash_booking_posts(db):
    return max(1, _settings(db).get_int('wash_booking_posts', 2))


def wash_booking_minutes(db):
    return max(10, _settings(db).get_int('wash_booking_minutes', 30))


def wash_posts(db):
    return max(1, _settings(db).get_int(WASH_POSTS_KEY, WASH_POSTS_DEFAULT))


def parse(value):
    """«tire,wash» → ['tire', 'wash'] в постоянном порядке."""
    chosen = {part.strip() for part in str(value or '').split(',') if part.strip()}
    return [d for d in (TIRE, WASH) if d in chosen] or [TIRE]


def join(directions):
    return ','.join(parse(','.join(directions)))


def class_title(wash_class):
    return WASH_CLASS_TITLES.get(wash_class or '', '—')


def class_by_title(title):
    return next((key for key, value in WASH_CLASS_TITLES.items() if value == title), None)


def seed_wash_services(db):
    """Завести услуги мойки, если их ещё нет. Цены — нули: ставит владелец."""
    from models import Service
    have = db.query(Service).filter(Service.direction == WASH).count()
    if have:
        return 0
    for name in WASH_STARTER:
        db.add(Service(name=name, vehicle_type='all', direction=WASH, is_active=True))
    db.commit()
    return len(WASH_STARTER)
