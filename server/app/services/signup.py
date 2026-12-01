"""
Регистрация шиномонтажа на сайте программы (решение владельца 30.11.2026).

    Почта → письмо с кодом из 6 цифр (владелец 30.11.2026: «по имейлу»)
          ↓
    Название, адрес точки, короткое имя для адреса, имя и телефон
    владельца (телефон — для входа в дашборд звонком, как сейчас)
          ↓
    Сервер сам заводит организацию на «Лайт», точку, владельца и код
          ↓
    «Скачать программу» + код + адреса записи и дашборда

Владельцу сервера ничего делать не нужно: организация появляется в
«Заказчиках», и ему приходит сообщение в Telegram.

Защита от баловства: почта подтверждена кодом, на одну почту — одна
организация, писем на ящик — не больше трёх за 15 минут, а всех
регистраций — не больше SIGNUPS_PER_DAY в сутки. Регистрацию можно
закрыть в «Заказчиках».
"""
import re
import secrets
from datetime import timedelta

from app.config import settings
from app.models import Account, LoginCode, StaffUser
from app.models.staff import ROLE_OWNER
from app.services import onboarding, shop_settings, tenancy
from app.utils import now as shop_now, normalize_phone, is_valid_phone, format_phone

PURPOSE = 'org_signup'
CHANNEL_MAIL = 'email'
TOKEN_MINUTES = 60
CODES_PER_EMAIL = 3          # писем на ящик за 15 минут
CODES_PER_HOUR = 300         # всех писем — запас: держит лимит на адрес
CODES_PER_ADDRESS = 10       # писем с одного адреса (IP) за час
SIGNUPS_PER_DAY = 100        # всех организаций
SIGNUPS_PER_ADDRESS = 3      # организаций с одного адреса (IP) в сутки

OPEN_KEY = 'platform_signup_open'
ADDRESS_KEY = 'signup_address'


class SignupError(ValueError):
    """Текст — для человека."""


def _home_shop(db):
    home = tenancy.home_account(db)
    if home is None or not home.shops:
        return None
    return sorted(home.shops, key=lambda row: row.id)[0]


def is_open(db):
    """Открыта ли регистрация: владелец сервера может её закрыть."""
    from app.services import license
    if license.mode():
        return False
    shop = _home_shop(db)
    if shop is None:
        return False
    # Закрыта, пока владелец сервера сам не включит («Заказчики»)
    return (shop_settings.get(db, OPEN_KEY, shop=shop) or '0') == '1'


def set_open(db, value):
    shop = _home_shop(db)
    if shop is None:
        raise SignupError('Нет своей организации на сервере')
    shop_settings.set_value(db, OPEN_KEY, '1' if value else '0', shop=shop)


def state(db):
    """Для страницы: можно ли регистрироваться."""
    open_ = is_open(db)
    return {
        'open': open_,
        'reason': None if open_ else 'Регистрация сейчас закрыта. Попробуйте позже.',
        'domain': settings.PLATFORM_DOMAIN or '',
        'plans': _plans(db),
        'discounts': _discounts(db),
    }


def _discounts(db):
    from app.services import plans
    return plans.discounts(db)


def _plans(db):
    from app.services import plans
    out = []
    for plan in plans.ensure_plans(db):
        if plan.is_hidden:
            continue
        keys = plans.split(plan.features)
        out.append({'name': plan.name, 'price_month': plan.price_month,
                    'max_shops': plan.max_shops,
                    'features': [plans.FEATURE_TITLES[key] for key in keys]})
    return out


# ----------------------------------------------------------------------
# Почта: код из письма
# ----------------------------------------------------------------------

CODE_DIGITS = 6
CODE_MINUTES = 30
CODE_TRIES = 5

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


def clean_email(raw):
    """
    Почта в одном виде: строчными и без «+метки» (kolya+1@mail.ru и
    kolya@mail.ru — один ящик, иначе на одну почту заводили бы сотню
    организаций и обходили лимиты).
    """
    email = (raw or '').strip().lower()
    if len(email) > 200 or not _EMAIL_RE.match(email):
        raise SignupError('Почта выглядит неправильно')
    local, domain = email.rsplit('@', 1)
    local = local.split('+', 1)[0]
    if not local:
        raise SignupError('Почта выглядит неправильно')
    return f'{local}@{domain}'


def clean_text(raw, limit):
    """
    Название, адрес, имя — их вписывает кто угодно (регистрация открыта),
    а показываются они на страницах и в Telegram. Угловые скобки и
    служебные символы убираем ещё на входе — страницы и так экранируют,
    это вторая стена.
    """
    text = re.sub(r'[<>\x00-\x1f\x7f]', ' ', raw or '')
    return re.sub(r'\s+', ' ', text).strip()[:limit]


def _check_limits(db, email, address=None):
    now = shop_now()
    if address:
        mine = db.query(LoginCode).filter(
            LoginCode.purpose == PURPOSE, LoginCode.external_id == address,
            LoginCode.created_at > now - timedelta(hours=1)).count()
        if mine >= CODES_PER_ADDRESS:
            raise SignupError('Слишком много писем с этого адреса. Попробуйте через час')
    mine = db.query(LoginCode).filter(
        LoginCode.purpose == PURPOSE, LoginCode.login == email,
        LoginCode.created_at > now - timedelta(minutes=15)).count()
    if mine >= CODES_PER_EMAIL:
        raise SignupError('Слишком много писем. Попробуйте через 15 минут')
    total = db.query(LoginCode).filter(
        LoginCode.purpose == PURPOSE,
        LoginCode.created_at > now - timedelta(hours=1)).count()
    if total >= CODES_PER_HOUR:
        raise SignupError('Сейчас регистрироваться нельзя. Попробуйте через час')


def send_code(db, email, address=None):
    """Письмо с кодом на почту. Возвращает {'email', 'minutes'}."""
    from app.security import hash_secret
    from app.services import mail
    if not is_open(db):
        raise SignupError('Регистрация сейчас закрыта')
    email = clean_email(email)
    address = (address or '')[:64] or None
    _check_limits(db, email, address)
    code = ''.join(str(secrets.randbelow(10)) for _ in range(CODE_DIGITS))
    # Прежние коды на этот ящик больше не действуют: в силе код из последнего письма
    for row in db.query(LoginCode).filter(LoginCode.purpose == PURPOSE,
                                          LoginCode.login == email,
                                          LoginCode.used_at.is_(None)).all():
        row.used_at = shop_now()
    # external_id у письма не нужен — кладём туда адрес (IP) для лимита
    db.add(LoginCode(login=email, account_id=None, channel=CHANNEL_MAIL, external_id=address,
                     code_hash=hash_secret(email, code), purpose=PURPOSE,
                     created_at=shop_now(),
                     expires_at=shop_now() + timedelta(minutes=CODE_MINUTES)))
    db.commit()
    text = ('Вы регистрируете шиномонтаж в программе.\n\n'
            f'Код подтверждения: {code}\n\n'
            f'Код действует {CODE_MINUTES} минут. Никому его не сообщайте.\n'
            'Если это были не вы — просто не вводите код, ничего не произойдёт.')
    try:
        mail.send_text(email, f'Код для регистрации: {code}', text)
    except mail.MailError:
        raise SignupError('Письмо не отправилось. Проверьте почту или попробуйте позже')
    return {'email': email, 'minutes': CODE_MINUTES}


def check_code(db, email, code):
    """Код из письма верный — {'token', 'email', 'existing'}."""
    from app.security import secrets_match
    email = clean_email(email)
    code = re.sub(r'\D', '', code or '')
    record = db.query(LoginCode).filter(
        LoginCode.login == email, LoginCode.purpose == PURPOSE,
        LoginCode.used_at.is_(None)).order_by(LoginCode.id.desc()).first()
    if record is None or record.expires_at < shop_now():
        raise SignupError('Код устарел. Запросите новый')
    # Попытку считаем ДО сверки и одним запросом к базе: сотня
    # одновременных запросов не получит больше CODE_TRIES попыток
    bumped = db.query(LoginCode).filter(
        LoginCode.id == record.id, LoginCode.used_at.is_(None),
        LoginCode.attempts < CODE_TRIES).update(
        {LoginCode.attempts: LoginCode.attempts + 1}, synchronize_session=False)
    db.commit()
    if not bumped:
        raise SignupError('Слишком много ошибок. Запросите новый код')
    db.refresh(record)
    if not secrets_match(email, code, record.code_hash):
        left = CODE_TRIES - record.attempts
        raise SignupError('Код неверный' + (f'. Осталось попыток: {left}' if left > 0
                                            else '. Запросите новый код'))
    used = db.query(LoginCode).filter(LoginCode.id == record.id, LoginCode.used_at.is_(None)) \
        .update({LoginCode.used_at: shop_now()}, synchronize_session=False)
    db.commit()
    if not used:
        raise SignupError('Код уже использован. Запросите новый')
    return {'token': make_token(email), 'email': email,
            'existing': existing_by_email(db, email)}


def make_token(email):
    from app.security import create_signup_token
    return create_signup_token(email, TOKEN_MINUTES)


def email_of(token):
    from app.security import signup_email
    email = signup_email(token)
    if not email:
        raise SignupError('Подтверждение почты устарело. Начните заново')
    return email


def existing_by_email(db, email):
    """Организации, зарегистрированные на эту почту: [{'name', 'admin_url'}]."""
    out = []
    for account in db.query(Account).filter(Account.email == email,
                                            Account.is_active.is_(True)).all():
        places = onboarding.addresses(db, account)
        out.append({'name': account.brand_name or account.name,
                    'admin_url': places.get('admin')})
    return out


# ----------------------------------------------------------------------
# Организация
# ----------------------------------------------------------------------

def suggest_slug(db, name):
    """Свободное короткое имя по названию: «Колесо» → koleso."""
    clean = re.sub(r'(?i)шиномонтаж|шинный центр|шинсервис|автосервис|[«»"\']', ' ', name or '')
    clean = re.sub(r'\s+', ' ', clean).strip() or name
    return tenancy.make_slug(clean, tenancy.taken_slugs(db))[:30].strip('-') or 'shop'


def slug_answer(db, slug):
    """Для подсказки под полем: свободно ли имя."""
    try:
        clean = onboarding.check_slug(db, slug)
    except onboarding.OnboardingError as e:
        return {'ok': False, 'text': str(e)}
    domain = settings.PLATFORM_DOMAIN
    return {'ok': True, 'slug': clean,
            'text': f'Свободно: {clean}.{domain}' if domain else 'Свободно'}


def create(db, token, name, address, slug, person, phone, ip=None):
    """
    Завести организацию. Возвращает всё для последнего экрана: адреса,
    код, есть ли программа для скачивания.
    """
    if not is_open(db):
        raise SignupError('Регистрация сейчас закрыта')
    email = email_of(token)
    already = existing_by_email(db, email)
    if already:
        raise SignupError(f'На эту почту уже зарегистрирован «{already[0]["name"]}». '
                          'Войдите в дашборд по номеру владельца')
    phone = normalize_phone(phone)
    if not is_valid_phone(phone):
        raise SignupError('Телефон владельца выглядит неправильно — по нему вход в дашборд')
    # Номер владельца может быть владельцем и в другой организации: вход
    # в дашборд у каждой свой (по адресу). Отказывать нельзя — иначе
    # чужой номер можно было бы «занять» регистрацией
    since = shop_now() - timedelta(days=1)
    ip = (ip or '')[:64] or None
    if ip and db.query(Account).filter(Account.signup_ip == ip,
                                       Account.created_at > since).count() >= SIGNUPS_PER_ADDRESS:
        raise SignupError('С этого адреса сегодня уже зарегистрировали несколько шиномонтажей. Попробуйте завтра')
    made = db.query(Account).filter(Account.is_own.is_(False),
                                    Account.created_at > since).count()
    if made >= SIGNUPS_PER_DAY:
        raise SignupError('Сегодня регистраций слишком много. Попробуйте завтра')

    name = clean_text(name, 120)
    if len(name) < 2:
        raise SignupError('Впишите название шиномонтажа')
    address = clean_text(address, 300)
    person = clean_text(person, 100)
    try:
        account, shop, code = onboarding.create_customer(db, name, phone,
                                                         slug=(slug or '').strip() or None)
    except onboarding.OnboardingError as e:
        raise SignupError(str(e))

    account.email = email
    account.signup_ip = ip
    try:
        db.commit()
    except Exception:
        # Две регистрации на одну почту в одну секунду: вторая не проходит
        db.rollback()
        tenancy.drop_account(db, db.get(Account, account.id))
        raise SignupError('На эту почту уже зарегистрирован шиномонтаж')
    owner = db.query(StaffUser).filter(StaffUser.account_id == account.id,
                                       StaffUser.phone == phone).first()
    if owner is not None:
        owner.email = email
        db.commit()
    if person:
        owner = db.query(StaffUser).filter(StaffUser.account_id == account.id,
                                           StaffUser.phone == phone).first()
        if owner is not None and not owner.name:
            owner.name = person
            db.commit()
    if address:
        shop_settings.set_value(db, ADDRESS_KEY, address, shop=shop)

    _tell_owner(db, account, address, phone, person, email)

    places = onboarding.addresses(db, account)
    return {
        'account': account.brand_name or account.name,
        'shop': shop.name,
        'lk_url': places.get('lk'),
        'admin_url': places.get('admin'),
        'code': onboarding.pretty_code(code.code),
        'code_digits': code.code,
        'expires_at': code.expires_at.isoformat(),
        'program': onboarding.program_info().get('exists', False),
        'plan': 'Лайт',
        'owner_phone': format_phone(phone),
        'login_email': email,
    }


def _tell_owner(db, account, address, phone, person, email):
    """Владельцу сервера в Telegram: «Новый заказчик: …»."""
    from html import escape
    from app.services import notify
    shop = _home_shop(db)
    if shop is None:
        return
    parts = [f'Новый заказчик: {escape(account.name)}']
    if address:
        parts.append(escape(address))
    who = f'{format_phone(phone)}, {escape(email)}' + (f', {escape(person)}' if person else '')
    parts.append(who)
    parts.append('Уровень «Старт». Видно в дашборде → «Заказчики».')
    try:
        notify.send_in_background('\n'.join(parts), shop=shop)
    except Exception:
        pass
