"""
Вход в дашборд по почте (решение владельца 30.11.2026).

    Первый раз (и «Забыли пароль») — код из 6 цифр на почту
          ↓
    сразу придумать пароль
          ↓
    дальше — почта и пароль

Почта владельца — та, на которую зарегистрировались на сайте. Вход по
телефону со звонком остаётся, когда в программе есть ключ flashcall.

Безопасность:
  · по ответам нельзя понять, заведена ли почта: на чужую тоже «код
    отправлен», просто письма нет;
  · код — 6 цифр, 5 попыток, попытка засчитывается до сверки одним
    запросом к базе (одновременные запросы не дают лишних попыток);
  · писем — не больше 5 в час на почту и 10 в час с одного адреса (IP);
  · пароль — от 8 знаков, хранится отпечатком PBKDF2 со своей солью;
    10 неверных подряд — пароль блокируется до входа кодом из письма.
"""
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta

from app.models import LoginCode, StaffUser
from app.utils import now as shop_now

PURPOSE = 'staff_mail'
CODE_DIGITS = 6
CODE_MINUTES = 15
CODE_TRIES = 5
CODES_PER_EMAIL = 5          # в час
CODES_PER_ADDRESS = 10       # в час с одного IP
PASSWORD_MIN = 8
PASSWORD_FAILS = 10
ITERATIONS = 200_000

_EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class MailLoginError(ValueError):
    """Текст — для человека."""


def clean_email(raw):
    from app.services.signup import clean_email as _clean, SignupError
    try:
        return _clean(raw)
    except SignupError:
        raise MailLoginError('Почта выглядит неправильно')


def hash_password(password):
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, ITERATIONS)
    return f'pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}'


def password_ok(password, stored):
    try:
        algorithm, iterations, salt, digest = (stored or '').split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        check = hashlib.pbkdf2_hmac('sha256', (password or '').encode('utf-8'),
                                    bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(check.hex(), digest)
    except (ValueError, TypeError):
        return False


def _staff(db, account_id, email):
    return db.query(StaffUser).filter(StaffUser.account_id == account_id,
                                      StaffUser.email == email).first()


def start(db, account_id, email, address=None):
    """
    Что спросить: 'password' — у человека есть пароль; 'code' — код
    ушёл на почту (или «ушёл»: на незаведённую почту письма нет, но
    ответ тот же).
    """
    email = clean_email(email)
    staff = _staff(db, account_id, email)
    if staff is not None and staff.is_active and staff.password_hash \
            and (staff.password_failures or 0) < PASSWORD_FAILS:
        return 'password'
    send_code(db, account_id, email, address)
    return 'code'


def send_code(db, account_id, email, address=None):
    from app.security import hash_secret
    from app.services import mail
    email = clean_email(email)
    now = shop_now()
    address = (address or '')[:64] or None
    if address and db.query(LoginCode).filter(
            LoginCode.purpose == PURPOSE, LoginCode.external_id == address,
            LoginCode.created_at > now - timedelta(hours=1)).count() >= CODES_PER_ADDRESS:
        raise MailLoginError('Слишком много писем. Попробуйте через час')
    if db.query(LoginCode).filter(
            LoginCode.purpose == PURPOSE, LoginCode.login == email,
            LoginCode.account_id == account_id,
            LoginCode.created_at > now - timedelta(hours=1)).count() >= CODES_PER_EMAIL:
        raise MailLoginError('Слишком много писем на эту почту. Попробуйте через час')

    staff = _staff(db, account_id, email)
    code = ''.join(str(secrets.randbelow(10)) for _ in range(CODE_DIGITS))
    for row in db.query(LoginCode).filter(LoginCode.purpose == PURPOSE, LoginCode.login == email,
                                          LoginCode.account_id == account_id,
                                          LoginCode.used_at.is_(None)).all():
        row.used_at = now
    # Запись — и для незаведённой почты: иначе по лимиту писем было бы
    # видно, кто заведён. Письмо уходит только своим
    db.add(LoginCode(login=email, account_id=account_id, channel='email', external_id=address,
                     code_hash=hash_secret(email, code), purpose=PURPOSE, created_at=now,
                     expires_at=now + timedelta(minutes=CODE_MINUTES)))
    db.commit()
    if staff is None or not staff.is_active:
        return
    text = ('Вход в дашборд.\n\n'
            f'Код: {code}\n\n'
            f'Код действует {CODE_MINUTES} минут. Никому его не сообщайте.\n'
            'Если это были не вы — просто не вводите код.')
    try:
        mail.send_text(email, f'Код для входа: {code}', text)
    except mail.MailError:
        raise MailLoginError('Письмо не отправилось. Попробуйте позже')


def verify_code(db, account_id, email, code):
    """Код верный — сотрудник (пароль после этого придумать обязательно)."""
    from app.security import secrets_match
    email = clean_email(email)
    code = re.sub(r'\D', '', code or '')
    record = db.query(LoginCode).filter(
        LoginCode.purpose == PURPOSE, LoginCode.login == email,
        LoginCode.account_id == account_id,
        LoginCode.used_at.is_(None)).order_by(LoginCode.id.desc()).first()
    if record is None or record.expires_at < shop_now():
        raise MailLoginError('Код устарел. Запросите новый')
    bumped = db.query(LoginCode).filter(
        LoginCode.id == record.id, LoginCode.used_at.is_(None),
        LoginCode.attempts < CODE_TRIES).update(
        {LoginCode.attempts: LoginCode.attempts + 1}, synchronize_session=False)
    db.commit()
    if not bumped:
        raise MailLoginError('Слишком много ошибок. Запросите новый код')
    db.refresh(record)
    if not secrets_match(email, code, record.code_hash):
        left = CODE_TRIES - record.attempts
        raise MailLoginError('Код неверный' + (f'. Осталось попыток: {left}' if left > 0
                                               else '. Запросите новый код'))
    used = db.query(LoginCode).filter(LoginCode.id == record.id, LoginCode.used_at.is_(None)) \
        .update({LoginCode.used_at: shop_now()}, synchronize_session=False)
    db.commit()
    staff = _staff(db, account_id, email)
    if not used or staff is None or not staff.is_active:
        raise MailLoginError('Доступ к дашборду закрыт. Обратитесь к владельцу')
    # Вошёл кодом — блокировку пароля снимаем: дальше он задаст новый
    staff.password_failures = 0
    staff.last_seen_at = shop_now()
    db.commit()
    return staff


def check_password_strength(password):
    password = password or ''
    if len(password) < PASSWORD_MIN:
        raise MailLoginError(f'Пароль — не короче {PASSWORD_MIN} знаков')
    if len(password) > 200:
        raise MailLoginError('Слишком длинный пароль')
    if len(set(password)) < 4 or password.isdigit() and password in '01234567890123456789':
        raise MailLoginError('Слишком простой пароль')
    if password.lower() in ('password', 'qwertyui', 'qwerty123', '12345678', '11111111', 'йцукенгш'):
        raise MailLoginError('Слишком простой пароль')


def set_password(db, staff, password):
    check_password_strength(password)
    staff.password_hash = hash_password(password)
    staff.password_failures = 0
    staff.password_set_at = shop_now()
    db.commit()
    return staff


def login(db, account_id, email, password):
    email = clean_email(email)
    staff = _staff(db, account_id, email)
    if staff is None or not staff.is_active or not staff.password_hash:
        # Тот же ответ, что и при неверном пароле: не выдаём, кто заведён
        raise MailLoginError('Почта или пароль не подходят')
    bumped = db.query(StaffUser).filter(
        StaffUser.id == staff.id, StaffUser.password_failures < PASSWORD_FAILS).update(
        {StaffUser.password_failures: StaffUser.password_failures + 1}, synchronize_session=False)
    db.commit()
    if not bumped:
        raise MailLoginError('Пароль заблокирован после неверных попыток. Войдите кодом из письма')
    db.refresh(staff)
    if not password_ok(password, staff.password_hash):
        if staff.password_failures >= PASSWORD_FAILS:
            raise MailLoginError('Пароль заблокирован после неверных попыток. Войдите кодом из письма')
        raise MailLoginError('Почта или пароль не подходят')
    staff.password_failures = 0
    staff.last_seen_at = shop_now()
    db.commit()
    return staff
