"""
Вход в дашборд и управление доступом.

Для человека это выглядит так же, как вход клиента:

    ввёл телефон  →  первый раз: код  →  придумал ПИН
                  →  дальше всегда: ПИН

Разница в том, кого пускают. Клиентом становится любой, кто подтвердил
свой номер. Сотрудника заводит владелец: человек с улицы, знающий чужой
номер, увидит здесь ровно то же, что и при неверном коде.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import tenancy
from app.models import (StaffUser, ALL_PERMISSIONS, PERMISSION_TITLES, REPORTS,
                        ROLE_TITLES, ROLE_PERMISSIONS, PERM_STAFF, PERM_STAFF_VIEW,
                        SECTIONS)
from app.security import (create_staff_token, current_staff, require,
                          check_paid)
from app.services.auth_service import AuthError, NeedEmail
from app.services.staff_service import StaffService, StaffError
from app.utils import format_phone

router = APIRouter(prefix='/staff', tags=['Дашборд: вход и доступ'])

def account_of(x_shop: str = Header(default=''),
               db: Session = Depends(get_db)):
    """
    Чей это шиномонтаж.

    Приложение и страница записи передают короткое имя точки или сети
    заголовком X-Shop. Когда на сервере один аккаунт, заголовок не
    нужен — незачем заставлять единственный шиномонтаж писать своё имя
    в каждом запросе.
    """
    try:
        account_id = tenancy.account_for(db, x_shop)
    except tenancy.ShopNeeded as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e))

    # Закрытый аккаунт не пускает с самого входа: пустить и отказать на
    # первом же запросе — хуже, человек решит, что сломалось
    check_paid(db, account_id)
    return account_id




# ----------------------------------------------------------------------
# Что приходит и уходит
# ----------------------------------------------------------------------

class PhoneIn(BaseModel):
    phone: str


class CodeRequestIn(BaseModel):
    phone: str
    email: Optional[str] = None


class VerifyIn(BaseModel):
    phone: str
    code: str


class PinLoginIn(BaseModel):
    phone: str
    pin: str


class PinIn(BaseModel):
    pin: str


class StartOut(BaseModel):
    step: str
    channel: str

    # Можно ли подтвердить номер звонком вместо кода
    call_available: bool = False
    # Можно ли кодом. Нет — только звонок: SMS не подключены
    code_available: bool = True
    # Куда уйдёт код: sms, email или log — никуда (не подключено)
    code_delivery: str = 'sms'


class StaffOut(BaseModel):
    id: int
    phone: str
    name: Optional[str] = None
    role: str
    role_title: str
    permissions: List[str] = []
    is_active: bool = True
    pin_is_set: bool = False
    email: Optional[str] = None
    password_is_set: bool = False
    # Telegram и отмеченные отчёты; telegram_ok — писал ли он боту
    telegram: Optional[str] = None
    reports: List[str] = []
    telegram_ok: Optional[bool] = None


class TokenOut(BaseModel):
    token: str
    staff: StaffOut


class StaffIn(BaseModel):
    phone: str
    name: Optional[str] = None
    role: str = 'admin'
    # None — права как у роли. Список — свой набор
    permissions: Optional[List[str]] = None


class StaffPatchIn(BaseModel):
    name: Optional[str] = None
    role: Optional[str] = None
    permissions: Optional[List[str]] = None
    is_active: Optional[bool] = None
    # Новый номер: старый сразу перестаёт пускать
    phone: Optional[str] = None
    # Ник в Telegram (пустая строка — убрать) и какие отчёты слать
    telegram: Optional[str] = None
    reports: Optional[List[str]] = None


def _out(staff):
    return StaffOut(
        id=staff.id,
        phone=format_phone(staff.phone),
        name=staff.name,
        role=staff.role,
        role_title=staff.role_title,
        permissions=staff.allowed(),
        is_active=staff.is_active,
        pin_is_set=bool(staff.pin_hash),
        email=staff.email,
        password_is_set=bool(staff.password_hash),
        telegram=staff.telegram,
        reports=staff.report_kinds())


# ----------------------------------------------------------------------
# Вход
# ----------------------------------------------------------------------

@router.post('/start', response_model=StartOut,
             summary='Что спросить у сотрудника, который ввёл телефон')
def start(payload: PhoneIn, db: Session = Depends(get_db),
          account_id: int = Depends(account_of)):
    """
    Первый шаг входа.

    Про незаведённый номер отвечаем так же, как про «первый заход»:
    иначе по форме входа можно перебрать номера и узнать, кто работает
    в шиномонтаже.
    """
    service = StaffService(db, account_id)
    try:
        step, _ = service.start(payload.phone)
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return StartOut(step=step, channel=service.channel(),
                    call_available=service.call_available(),
                    code_available=service.code_available(),
                    code_delivery=service.code_delivery())


class StaffCallIn(BaseModel):
    phone: str


class StaffCallCheckIn(BaseModel):
    phone: str
    ticket: str


@router.post('/call', summary='Начать подтверждение звонком')
def start_call(payload: StaffCallIn, db: Session = Depends(get_db),
               account_id: int = Depends(account_of)):
    try:
        return StaffService(db, account_id).start_call(payload.phone)
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post('/call/check', response_model=TokenOut, summary='Дозвонился ли')
def check_call(payload: StaffCallCheckIn, db: Session = Depends(get_db),
               account_id: int = Depends(account_of)):
    """Пока ждём — 202. Ответ 200 означает вход, в нём уже токен."""
    try:
        staff = StaffService(db, account_id).check_call(
            payload.phone, payload.ticket)
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    if staff is None:
        raise HTTPException(status.HTTP_202_ACCEPTED, detail='Ждём звонка')

    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.post('/code', summary='Выслать код сотруднику')
def request_code(payload: CodeRequestIn, db: Session = Depends(get_db),
                 account_id: int = Depends(account_of)):
    try:
        seconds, channel = StaffService(db, account_id).request_code(
            payload.phone, payload.email)
    except NeedEmail as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail={'email_required': True, 'detail': str(e)})
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return {'expires_in_seconds': seconds, 'channel': channel}


@router.post('/verify', response_model=TokenOut, summary='Проверить код и войти')
def verify(payload: VerifyIn, db: Session = Depends(get_db),
           account_id: int = Depends(account_of)):
    try:
        staff = StaffService(db, account_id).verify_code(payload.phone, payload.code)
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.post('/login', response_model=TokenOut,
             summary='Обычный вход: телефон и ПИН')
def login(payload: PinLoginIn, db: Session = Depends(get_db),
          account_id: int = Depends(account_of)):
    try:
        staff = StaffService(db, account_id).login_by_pin(payload.phone, payload.pin)
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(e))

    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.post('/pin', response_model=TokenOut, summary='Задать или сменить ПИН')
def set_pin(payload: PinIn, staff: StaffUser = Depends(current_staff),
            db: Session = Depends(get_db)):
    try:
        StaffService(db, staff.account_id).set_pin(staff, payload.pin)
    except AuthError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.get('/me', response_model=StaffOut, summary='Кто я и что мне доступно')
def me(staff: StaffUser = Depends(current_staff)):
    return _out(staff)


# ----------------------------------------------------------------------
# Люди и права
# ----------------------------------------------------------------------

def _features(db, account_id):
    """Что включено хоть у одной точки: склад, онлайн-запись, шиномонтаж."""
    from app.services import shop_settings, tenancy
    shops = tenancy.shops_of(db, account_id)
    return {'stock': any(shop_settings.stock_on(db, s) for s in shops),
            'booking': any(s.booking_enabled for s in shops),
            # Хранение шин — у шиномонтажа
            'storage': any(shop_settings.tire_on(db, s) for s in shops)}


@router.get('/roles', summary='Роли и права — для экрана настройки доступа')
def roles(staff: StaffUser = Depends(require(PERM_STAFF_VIEW)),
          db: Session = Depends(get_db)):
    features = _features(db, staff.account_id)
    return {
        'roles': [{'key': key, 'title': title,
                   'permissions': ROLE_PERMISSIONS.get(key, [])}
                  for key, title in ROLE_TITLES.items()],
        'permissions': [{'key': key, 'title': PERMISSION_TITLES[key]}
                        for key in ALL_PERMISSIONS],
        # Разделы: смотреть / редактировать у каждого человека отдельно
        # (решение владельца 15.11.2026). Выключенное на всех точках не
        # показываем — выключено значит не видно
        'sections': [{'key': key, 'title': title, 'view': view, 'edit': edit,
                      'edit_hint': hint}
                     for key, title, view, edit, hint, feature in SECTIONS
                     if feature is None or features.get(feature)],
        # Отчёты в Telegram и право, без которого отчёт не уйдёт
        'reports': [{'key': key, 'title': title, 'permission': perm}
                    for key, title, perm in REPORTS],
    }


@router.get('/people', response_model=List[StaffOut], summary='Кто имеет доступ')
def people(staff: StaffUser = Depends(require(PERM_STAFF_VIEW)),
           db: Session = Depends(get_db)):
    from app.services import tenancy
    from app.services.notify import personal_chat
    shops = tenancy.shops_of(db, staff.account_id)
    rows = []
    for row in StaffService(db, staff.account_id).people():
        item = _out(row)
        if row.telegram:
            item.telegram_ok = any(personal_chat(db, shop, row.telegram) for shop in shops)
        rows.append(item)
    return rows


@router.post('/people', response_model=StaffOut, summary='Завести сотрудника')
def add_person(payload: StaffIn,
               staff: StaffUser = Depends(require(PERM_STAFF)),
               db: Session = Depends(get_db)):
    try:
        row = StaffService(db, staff.account_id).add(
            staff, payload.phone, payload.name, payload.role,
            payload.permissions)
    except StaffError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return _out(row)


@router.patch('/people/{staff_id}', response_model=StaffOut,
              summary='Изменить роль, права или закрыть доступ')
def update_person(staff_id: int, payload: StaffPatchIn,
                  staff: StaffUser = Depends(require(PERM_STAFF)),
                  db: Session = Depends(get_db)):
    try:
        row = StaffService(db, staff.account_id).update(
            staff, staff_id, name=payload.name, role=payload.role,
            permissions=payload.permissions,
            is_active=payload.is_active, phone=payload.phone,
            telegram=payload.telegram, reports=payload.reports)
    except StaffError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    return _out(row)


@router.get('/log', summary='Кто заходил и что менял')
def log(limit: int = 100, staff: StaffUser = Depends(require(PERM_STAFF_VIEW)),
        db: Session = Depends(get_db)):
    return [{'happened_at': row.happened_at, 'action': row.action,
             'detail': row.detail, 'phone': format_phone(row.phone or '')}
            for row in StaffService(db, staff.account_id).actions(limit)]


# ----------------------------------------------------------------------
# Вход по почте и паролю (30.11.2026)
# ----------------------------------------------------------------------

class MailIn(BaseModel):
    email: str


class MailCodeIn(BaseModel):
    email: str
    code: str


class MailPasswordIn(BaseModel):
    email: str
    password: str


class PasswordIn(BaseModel):
    password: str


def _ip(request):
    return request.client.host if request.client else None


@router.post('/email/start', summary='Вход по почте: пароль или код из письма')
def mail_start(payload: MailIn, request: Request, db: Session = Depends(get_db),
               account_id: int = Depends(account_of)):
    from app.services import staff_mail_login as ml
    try:
        return {'step': ml.start(db, account_id, payload.email, _ip(request))}
    except ml.MailLoginError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post('/email/code', summary='Выслать код на почту (забыли пароль)')
def mail_code(payload: MailIn, request: Request, db: Session = Depends(get_db),
              account_id: int = Depends(account_of)):
    from app.services import staff_mail_login as ml
    try:
        ml.send_code(db, account_id, payload.email, _ip(request))
    except ml.MailLoginError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    return {'step': 'code'}


@router.post('/email/verify', response_model=TokenOut, summary='Войти кодом из письма')
def mail_verify(payload: MailCodeIn, db: Session = Depends(get_db),
                account_id: int = Depends(account_of)):
    from app.services import staff_mail_login as ml
    try:
        staff = ml.verify_code(db, account_id, payload.email, payload.code)
    except ml.MailLoginError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    StaffService(db, account_id).log(staff, 'verify', 'вход по коду из письма')
    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.post('/email/login', response_model=TokenOut, summary='Войти по почте и паролю')
def mail_login(payload: MailPasswordIn, db: Session = Depends(get_db),
               account_id: int = Depends(account_of)):
    from app.services import staff_mail_login as ml
    try:
        staff = ml.login(db, account_id, payload.email, payload.password)
    except ml.MailLoginError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail=str(e))
    StaffService(db, account_id).log(staff, 'login', 'вход по паролю')
    return TokenOut(token=create_staff_token(staff), staff=_out(staff))


@router.post('/password', response_model=TokenOut, summary='Придумать или сменить пароль')
def set_password(payload: PasswordIn, staff: StaffUser = Depends(current_staff),
                 db: Session = Depends(get_db)):
    from app.services import staff_mail_login as ml
    if not staff.email:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail='У вас нет почты для входа')
    try:
        ml.set_password(db, staff, payload.password)
    except ml.MailLoginError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    StaffService(db, staff.account_id).log(staff, 'set_password', 'задан пароль')
    return TokenOut(token=create_staff_token(staff), staff=_out(staff))
