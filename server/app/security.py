"""
Кто и на что имеет право.

Клиент входит по номеру телефона и получает токен — им он подписывает
каждый следующий запрос. Программа в цеху ходит не по клиентскому
токену, а по отдельному ключу: обмен даёт доступ ко всей базе сразу,
и путать эти два права нельзя.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

import jwt
from fastapi import Depends, Header, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Client
from app.utils import now as shop_now

ALGORITHM = 'HS256'


# ----------------------------------------------------------------------
# Коды входа
# ----------------------------------------------------------------------

def generate_code():
    """Код из SMS. secrets, а не random: код — это ключ от кабинета."""
    top = 10 ** settings.CODE_LENGTH
    return str(secrets.randbelow(top)).zfill(settings.CODE_LENGTH)


def hash_secret(login, secret):
    """
    Отпечаток кода или ПИНа. В базе лежит он, а не сам код.

    Логин подмешан в соль: одинаковые коды у разных людей дают разные
    отпечатки, и по базе не видно, у кого что совпало.
    """
    material = f"{login}:{secret}".encode('utf-8')
    return hashlib.pbkdf2_hmac(
        'sha256', material, settings.SECRET_KEY.encode('utf-8'), 100_000).hex()


def secrets_match(login, secret, stored_hash):
    """Сравнение за постоянное время: иначе код подбирается по задержке ответа."""
    if not stored_hash:
        return False
    return hmac.compare_digest(hash_secret(login, secret), stored_hash)


def is_valid_pin(pin):
    """
    Годится ли ПИН.

    Только цифры и нужной длины. Отказываем в четырёх одинаковых цифрах
    и в подряд идущих: «1111» и «1234» ставит каждый десятый, и подбор
    начинают именно с них.
    """
    pin = str(pin or '').strip()
    if len(pin) != settings.PIN_LENGTH or not pin.isdigit():
        return False

    if len(set(pin)) == 1:
        return False

    digits = [int(char) for char in pin]
    ascending = all(b - a == 1 for a, b in zip(digits, digits[1:]))
    descending = all(a - b == 1 for a, b in zip(digits, digits[1:]))
    return not (ascending or descending)


# ----------------------------------------------------------------------
# Токены
# ----------------------------------------------------------------------

def photo_key(photo_id, client_id):
    """
    Подпись ссылки на снимок.

    Картинку браузер грузит сам, тегом <img>, и заголовок с токеном
    туда не положить. Поэтому ключ в адресе — но не номер фото, а
    подпись: иначе чужой снимок открывался бы подбором номера.
    """
    material = f'photo:{photo_id}:{client_id}'.encode('utf-8')
    return hmac.new(settings.SECRET_KEY.encode('utf-8'),
                    material, 'sha256').hexdigest()[:32]


def staff_photo_key(photo_id, until):
    """Подпись ссылки на снимок для дашборда: номер снимка и срок."""
    material = f'staff-photo:{photo_id}:{until}'.encode('utf-8')
    return hmac.new(settings.SECRET_KEY.encode('utf-8'),
                    material, 'sha256').hexdigest()[:32]


def staff_photo_url(photo_id):
    """
    Адрес обложки наряда для вошедшего сотрудника.

    Картинку грузит тег <img>, заголовок с токеном туда не положить —
    поэтому ссылка подписана, как у снимков клиента, но живёт полдня:
    уволенному сотруднику старая ссылка ничего не откроет. Срок
    округлён до часа, чтобы в пределах часа адрес не менялся и браузер
    брал картинку из своего кэша.
    """
    import time

    until = (int(time.time()) // 3600 + 13) * 3600
    return (f'/dashboard/photo/{photo_id}?until={until}'
            f'&key={staff_photo_key(photo_id, until)}')


def staff_photo_allowed(photo_id, until, key):
    import time

    try:
        until = int(until)
    except (TypeError, ValueError):
        return False
    if until < time.time():
        return False
    return hmac.compare_digest(str(key or ''), staff_photo_key(photo_id, until))


def create_token(client_id):
    # Срок жизни токена — по UTC: так его проверяет библиотека. Всё
    # остальное время на сервере — время шиномонтажа, см. app/utils.now
    payload = {
        'sub': str(client_id),
        'kind': 'client',
        'exp': datetime.utcnow() + timedelta(days=settings.TOKEN_DAYS),
        'iat': datetime.utcnow(),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_token(token):
    """Номер клиента из токена. None, если токен испорчен или просрочен."""
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
        # Токен сотрудника подписан тем же ключом, и номер в нём — номер
        # сотрудника. Принять его здесь значило бы открыть кабинет чужого
        # клиента с тем же номером (ревью 26.10.2026). Старые клиентские
        # токены без пометки — клиентские
        if payload.get('kind') not in (None, 'client'):
            return None
        return int(payload['sub'])
    except (jwt.PyJWTError, KeyError, TypeError, ValueError):
        return None


# ----------------------------------------------------------------------
# Проверки на входе в запрос
# ----------------------------------------------------------------------

def check_paid(db, account_id):
    """
    Пустить, если пользование оплачено.

    Проверяется здесь, а не в интерфейсе: спрятанный раздел обходится
    прямым запросом. Обмена с цехом это не касается — там проверки нет
    намеренно, см. app/services/billing.py.
    """
    from app.models import Account
    from app.services import billing

    if account_id is None:
        return

    account = db.query(Account).filter(Account.id == account_id).first()
    if billing.is_open(account):
        return

    raise HTTPException(
        status.HTTP_402_PAYMENT_REQUIRED,
        detail='Пользование программой не оплачено. '
               'Цех работает как обычно, а онлайн откроется после оплаты')


def need(feature, skip=()):
    """
    Зависимость для разделов дашборда: функция есть в тарифе организации.

    Проверяется на сервере, а не только прятанием вкладки: спрятанный
    раздел обходится прямым запросом (решение владельца 30.11.2026).
    """
    def check(request: Request, authorization: str = Header(default=''),
              db: Session = Depends(get_db)):
        # Общее для всего дашборда (список точек, рабочий день) и снимки по
        # подписанной ссылке — без тарифа. «/…/» в конце — всё, что под ним
        path = request.url.path
        if any(path == s or (s.endswith('/') and path.startswith(s)) for s in skip):
            return None
        staff = current_staff(authorization, db)
        from app.services import plans
        plans.require(db, staff.account_id, feature)
        return staff

    return check


def client_feature(db, account_id):
    """Кабинет клиента: открыт, если в тарифе кабинет или онлайн-запись."""
    from app.services import plans
    if plans.has(db, account_id, 'cabinet') or plans.has(db, account_id, 'booking'):
        return
    plans.require(db, account_id, 'cabinet')


def current_client(authorization: str = Header(default=''),
                   db: Session = Depends(get_db)):
    """Клиент, приславший запрос. Без действующего токена — отказ."""
    if not authorization.lower().startswith('bearer '):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Нужен вход в приложение')

    client_id = decode_token(authorization[7:].strip())
    if client_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Вход устарел, войдите заново')

    client = db.query(Client).filter(Client.id == client_id).first()
    if client is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Клиент не найден')

    if client.is_blocked:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            detail='Доступ закрыт, обратитесь в шиномонтаж')

    check_paid(db, client.account_id)
    client_feature(db, client.account_id)

    client.last_seen_at = shop_now()
    db.commit()
    return client


def create_signup_token(email, minutes=60):
    """
    Пропуск на второй шаг регистрации на сайте (30.11.2026): почта
    подтверждена кодом из письма. Ни в кабинет, ни в дашборд не пускает.
    """
    payload = {'sub': email, 'kind': 'org_signup',
               'exp': datetime.utcnow() + timedelta(minutes=minutes),
               'iat': datetime.utcnow()}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def signup_email(token):
    """Почта из пропуска регистрации или None."""
    try:
        payload = jwt.decode(token or '', settings.SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    if payload.get('kind') != 'org_signup' or not payload.get('sub'):
        return None
    return payload['sub']


def create_staff_token(staff):
    """
    Токен сотрудника.

    Отдельный от клиентского: у них разные двери, и токен от кабинета
    не должен открывать дашборд с зарплатами всего шиномонтажа.

    В токен кладём отметку времени последнего изменения доступа. Сняли
    права или закрыли доступ — выданные раньше токены перестают
    годиться сразу, а не доживают свои тридцать дней.
    """
    payload = {
        'sub': str(staff.id),
        'kind': 'staff',
        'acc': staff.access_changed_at.isoformat() if staff.access_changed_at else '',
        'exp': datetime.utcnow() + timedelta(days=settings.STAFF_TOKEN_DAYS),
        'iat': datetime.utcnow(),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def current_staff(authorization: str = Header(default=''),
                  db: Session = Depends(get_db)):
    """Сотрудник, приславший запрос. Без действующего токена — отказ."""
    from app.models import StaffUser

    if not authorization.lower().startswith('bearer '):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Нужен вход в дашборд')

    try:
        payload = jwt.decode(authorization[7:].strip(), settings.SECRET_KEY,
                             algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Вход устарел, войдите заново')

    if payload.get('kind') != 'staff':
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            detail='Этот вход не для дашборда')

    staff = db.query(StaffUser).filter(
        StaffUser.id == int(payload.get('sub', 0) or 0)).first()

    if staff is None or not staff.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            detail='Доступ к дашборду закрыт')

    saved = staff.access_changed_at.isoformat() if staff.access_changed_at else ''
    if payload.get('acc') != saved:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Права изменились, войдите заново')

    check_paid(db, staff.account_id)

    staff.last_seen_at = shop_now()
    db.commit()
    return staff


def require(permission):
    """
    Проверка права для конкретного запроса.

    Используется как зависимость: Depends(require(PERM_REVENUE)).
    Отказ говорит, что прав нет, и не уточняет, что именно скрыто:
    подсказывать, где лежат зарплаты, незачем.
    """
    def check(staff=Depends(current_staff)):
        if not staff.can(permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                detail='Нет доступа к этому разделу')
        return staff

    return check


def require_sync_key(x_sync_key: str = Header(default=''),
                     db: Session = Depends(get_db), response: Response = None):
    """
    Пропустить программу из цеха и сказать, какая это точка.

    Ключ и есть удостоверение: по нему сервер понимает, чей цех вышел
    на связь. Никакой другой признак — ни адрес, ни номер в теле
    запроса — на это не влияет, иначе чужую точку можно было бы указать
    самому.

    Пока ни одной точки не заведено и ключ не задан в настройках, обмен
    закрыт совсем: сервер, поднятый «на посмотреть», не должен отдавать
    базу клиентов тому, кто угадал адрес.
    """
    from app.services import tenancy

    shop = tenancy.shop_by_sync_key(db, x_sync_key)
    if shop is not None:
        shop.last_sync_at = shop_now()
        db.commit()
        if response is not None:
            # Какая версия программы положена точке — в каждом ответе обмена:
            # вышла новая — программа узнаёт сразу, а не раз в день (03.12.2026)
            from app.services import onboarding
            sha = (onboarding.program_for(shop)[1] or {}).get('sha256')
            if sha:
                response.headers['X-Program'] = sha
        return shop

    from app.models import Shop

    # Точки уже есть — значит обмен настроен, и дело в ключе. Говорить
    # «не настроено» здесь означало бы посылать искать несуществующую
    # причину
    if db.query(Shop).count():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            detail='Неверный ключ обмена')

    if not settings.SYNC_KEY:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail='Обмен не настроен: не заведено ни одной '
                                   'точки и не задан SERVER_SYNC_KEY')

    raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                        detail='Неверный ключ обмена')
