"""
Заказчики, коды подключения и страница скачивания программы.

Три части, у каждой свои права:

    /platform/...   «Заказчики» — только владелец сервера (его номер)
    /dashboard/points   «Точки» организации — её владелец: код, чтобы
                    переподключить компьютер в цеху
    /connect, /setup    без входа — по коду подключения

Как устроен запуск точки — app/services/onboarding.py.
"""
import os
from datetime import datetime
from typing import Optional

from fastapi import (APIRouter, Depends, Form, HTTPException, Query, Request,
                     status)
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Account, Shop, StaffUser, PERM_STAFF, PERM_STAFF_VIEW, ROLE_OWNER
from app.security import current_staff, require, require_sync_key
from app.services import billing, onboarding, plans, tenancy
from app.services.onboarding import CodeError, OnboardingError, TooManyTries

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web')

router = APIRouter(prefix='/platform', tags=['Заказчики'])
points_router = APIRouter(prefix='/dashboard', tags=['Дашборд: точки'])
connect_router = APIRouter(tags=['Подключение точки'])


def platform_owner(staff: StaffUser = Depends(current_staff),
                   db: Session = Depends(get_db)):
    from app.services import license
    # Сервер клиента по лицензии: «Заказчиков» на нём нет — тарифы,
    # лицензии и программа приходят с нашего сервера
    if license.mode() or not onboarding.is_platform_owner(db, staff):
        # Не говорим, что раздел есть: остальным о нём знать незачем
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Не найдено')
    return staff


def _bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


def _account(db, account_id):
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Заказчик не найден')
    return account


def _date(value):
    if not value:
        return None
    try:
        day = datetime.fromisoformat(value[:10])
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail='Дата выглядит неправильно')
    # «Оплачено до 30.11» — значит весь день 30-го
    return day.replace(hour=23, minute=59, second=59)


# ----------------------------------------------------------------------
# Заказчики
# ----------------------------------------------------------------------

class CustomerIn(BaseModel):
    name: str
    owner_phone: str
    slug: Optional[str] = None
    shop_name: Optional[str] = None
    paid_until: Optional[str] = None


class PointIn(BaseModel):
    name: str


class PayIn(BaseModel):
    amount: float = 0
    months: int = 1
    until: Optional[str] = None
    comment: Optional[str] = None


class BlockIn(BaseModel):
    reason: Optional[str] = None


class CreditIn(BaseModel):
    amount: str
    note: Optional[str] = None
    gift: bool = False


class PrepayIn(BaseModel):
    months: int
    note: Optional[str] = None


class DiscountsIn(BaseModel):
    next_shop: str = '0'
    m3: str = '0'
    m6: str = '0'
    m12: str = '0'


class PlanPick(BaseModel):
    plan_id: int


class TermsIn(BaseModel):
    is_own: Optional[bool] = None
    own_brand: Optional[bool] = None
    price_override: Optional[int] = None
    clear_price: bool = False
    extras: Optional[dict] = None


class PlanIn(BaseModel):
    name: Optional[str] = None
    price_month: Optional[int] = None
    max_shops: Optional[int] = None
    unlimited: bool = False
    features: Optional[list] = None
    is_hidden: Optional[bool] = None


class NewPlanIn(BaseModel):
    name: str
    price_month: int = 0


def _plan_bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get('/me', summary='Видит ли вошедший «Заказчиков»')
def me(staff: StaffUser = Depends(platform_owner)):
    return {'platform': True}


@router.get('/summary', summary='Сводка админки «Заезда»: клиенты, деньги, подключения')
def summary(days: int = 30, staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    from app.services import platform_stats
    return platform_stats.summary(db, days)


@router.get('/accounts', summary='Все организации на сервере')
def accounts(staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    rows = db.query(Account).order_by(Account.id).all()
    return {
        'accounts': [onboarding.account_out(db, account) for account in rows],
        'program': onboarding.release_state(),
        'setup_url': onboarding.setup_url(db),
        'catalog': plans.catalog(db),
        'topup': onboarding.topup_note(db),
        'discounts': plans.discounts_out(db),
        'signup': _signup_info(db),
    }


def _signup_info(db):
    from app.services import mail, signup
    return {'open': signup.is_open(db), 'mail_ready': mail.is_ready(),
            'url': _signup_url(db)}


def _signup_url(db):
    url = onboarding.setup_url(db)
    return url[:-len('/setup')] + '/start' if url.endswith('/setup') else url + '/start'


@router.post('/accounts', summary='Новый заказчик и код его первой точки')
def create(payload: CustomerIn, staff: StaffUser = Depends(platform_owner),
           db: Session = Depends(get_db)):
    try:
        account, shop, code = onboarding.create_customer(
            db, payload.name, payload.owner_phone, slug=payload.slug,
            shop_name=payload.shop_name, paid_until=_date(payload.paid_until),
            staff_id=staff.id)
    except OnboardingError as e:
        raise _bad(e)
    return {'account': onboarding.account_out(db, account),
            'code': onboarding.code_out(db, shop, code)}


@router.post('/accounts/{account_id}/shops', summary='Ещё одна точка заказчика')
def add_shop(account_id: int, payload: PointIn,
             staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    account = _account(db, account_id)
    try:
        shop, code = onboarding.add_point(db, account, payload.name, staff.id)
    except OnboardingError as e:
        raise _bad(e)
    return {'account': onboarding.account_out(db, account),
            'code': onboarding.code_out(db, shop, code)}


@router.get('/plans', summary='Тарифы и функции')
def plans_list(staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    return plans.catalog(db)


@router.post('/plans', summary='Новый тариф')
def plan_add(payload: NewPlanIn, staff: StaffUser = Depends(platform_owner),
             db: Session = Depends(get_db)):
    try:
        plan = plans.add_plan(db, payload.name, payload.price_month)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return plans.plan_out(plan)


@router.put('/plans/{plan_id}', summary='Цена, точки и функции тарифа')
def plan_save(plan_id: int, payload: PlanIn, staff: StaffUser = Depends(platform_owner),
              db: Session = Depends(get_db)):
    try:
        plan = plans.save_plan(db, plan_id, name=payload.name, price_month=payload.price_month,
                               max_shops=payload.max_shops, unlimited=payload.unlimited,
                               features=payload.features, is_hidden=payload.is_hidden)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return plans.plan_out(plan)


@router.post('/accounts/{account_id}/credit', summary='Начислить деньги на баланс')
def credit(account_id: int, payload: CreditIn, staff: StaffUser = Depends(platform_owner),
           db: Session = Depends(get_db)):
    account = _account(db, account_id)
    try:
        plans.credit(db, account, payload.amount, note=payload.note, gift=payload.gift,
                     staff_id=staff.id)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return onboarding.account_out(db, account)


@router.post('/accounts/{account_id}/prepay', summary='Оплата сразу за 3, 6 или 12 месяцев — со скидкой')
def prepay(account_id: int, payload: PrepayIn, staff: StaffUser = Depends(platform_owner),
           db: Session = Depends(get_db)):
    account = _account(db, account_id)
    try:
        plans.prepay(db, account, payload.months, note=payload.note, staff_id=staff.id)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return onboarding.account_out(db, account)


@router.put('/discounts', summary='Скидки: на следующие точки и за оплату на 3, 6, 12 месяцев')
def discounts_save(payload: DiscountsIn, staff: StaffUser = Depends(platform_owner),
                   db: Session = Depends(get_db)):
    try:
        plans.save_discounts(db, payload.dict())
    except plans.PlanError as e:
        raise _plan_bad(e)
    return plans.discounts_out(db)


@router.post('/accounts/{account_id}/plan', summary='Сменить тариф заказчику')
def account_plan(account_id: int, payload: PlanPick, staff: StaffUser = Depends(platform_owner),
                 db: Session = Depends(get_db)):
    account = _account(db, account_id)
    try:
        plans.set_plan(db, account, payload.plan_id, by_owner=True)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return onboarding.account_out(db, account)


@router.post('/accounts/{account_id}/terms', summary='Свой, своя цена, функции сверх тарифа')
def account_terms(account_id: int, payload: TermsIn, staff: StaffUser = Depends(platform_owner),
                  db: Session = Depends(get_db)):
    account = _account(db, account_id)
    try:
        plans.set_terms(db, account, is_own=payload.is_own, price_override=payload.price_override,
                        clear_price=payload.clear_price, extras=payload.extras, own_brand=payload.own_brand)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return onboarding.account_out(db, account)


class TopupIn(BaseModel):
    text: str = ''


@router.put('/topup', summary='Текст «как пополнить» для заказчиков')
def topup_save(payload: TopupIn, staff: StaffUser = Depends(platform_owner),
               db: Session = Depends(get_db)):
    onboarding.set_topup_note(db, payload.text)
    return {'text': onboarding.topup_note(db)}


@router.post('/accounts/{account_id}/pay', summary='Записать оплату')
def pay(account_id: int, payload: PayIn,
        staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    account = _account(db, account_id)
    if payload.amount < 0 or not 1 <= payload.months <= 36:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail='Проверьте сумму и срок')
    billing.record_payment(db, account, payload.amount, months=payload.months,
                           until=_date(payload.until),
                           comment=(payload.comment or '').strip()[:500] or None)
    db.refresh(account)
    return onboarding.account_out(db, account)


@router.post('/accounts/{account_id}/block', summary='Закрыть доступ')
def block(account_id: int, payload: BlockIn,
          staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    account = _account(db, account_id)
    home = tenancy.home_account(db)
    if home is not None and home.id == account.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Свою организацию закрыть нельзя — вы потеряете вход')
    billing.block(db, account, payload.reason)
    return onboarding.account_out(db, account)


@router.post('/accounts/{account_id}/unblock', summary='Открыть доступ')
def unblock(account_id: int, staff: StaffUser = Depends(platform_owner),
            db: Session = Depends(get_db)):
    account = _account(db, account_id)
    billing.unblock(db, account)
    return onboarding.account_out(db, account)


def _shop(db, shop_id, account_id=None):
    shop = db.get(Shop, shop_id)
    if shop is None or (account_id is not None and shop.account_id != account_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Точка не найдена')
    return shop


@router.post('/shops/{shop_id}/code', summary='Код подключения точки')
def shop_code(shop_id: int, staff: StaffUser = Depends(platform_owner),
              db: Session = Depends(get_db)):
    shop = _shop(db, shop_id)
    try:
        row = onboarding.issue_code(db, shop, staff.id)
    except OnboardingError as e:
        raise _bad(e)
    return onboarding.code_out(db, shop, row)


@router.delete('/shops/{shop_id}/code', summary='Отменить код')
def drop_shop_code(shop_id: int, staff: StaffUser = Depends(platform_owner),
                   db: Session = Depends(get_db)):
    onboarding.cancel_code(db, _shop(db, shop_id))
    return {'ok': True}


# --- Программа для скачивания ------------------------------------------

@router.get('/program', summary='Какая версия программы отдаётся')
def program(staff: StaffUser = Depends(platform_owner)):
    return onboarding.release_state()


class PilotIn(BaseModel):
    shop_ids: list = []


@router.post('/program/pilot', summary='Новую версию — на пробу этим точкам')
def program_pilot(payload: PilotIn, staff: StaffUser = Depends(platform_owner)):
    try:
        return onboarding.set_pilot(payload.shop_ids)
    except OnboardingError as e:
        raise _bad(e)


@router.post('/program/release', summary='Новую версию — всем')
def program_release(staff: StaffUser = Depends(platform_owner)):
    try:
        return onboarding.release_next()
    except OnboardingError as e:
        raise _bad(e)


@router.delete('/program/next', summary='Убрать новую версию, не выпуская')
def program_drop_next(staff: StaffUser = Depends(platform_owner)):
    return onboarding.drop_next()


@router.post('/program/start', summary='Начать загрузку новой версии')
def program_start(staff: StaffUser = Depends(platform_owner)):
    return {'upload': onboarding.start_upload(),
            'part_bytes': onboarding.PART_MAX_BYTES}


@router.post('/program/part', summary='Кусок файла программы')
async def program_part(request: Request, upload: str = Query(...),
                       offset: int = Query(..., ge=0),
                       staff: StaffUser = Depends(platform_owner)):
    data = await request.body()
    try:
        return {'size': onboarding.add_part(upload, offset, data)}
    except OnboardingError as e:
        raise _bad(e)


@router.post('/program/finish', summary='Файл загружен целиком')
def program_finish(upload: str = Query(...), size: int = Query(..., ge=1),
                   note: str = Query('', max_length=300),
                   sig: str = Query('', max_length=200),
                   staff: StaffUser = Depends(platform_owner)):
    try:
        return onboarding.finish_upload(upload, size, note, sig)
    except OnboardingError as e:
        raise _bad(e)


# ----------------------------------------------------------------------
# «Точки» в дашборде организации
# ----------------------------------------------------------------------

@points_router.get('/points', summary='Точки организации и их связь')
def points(staff: StaffUser = Depends(require(PERM_STAFF_VIEW)), db: Session = Depends(get_db)):
    account = db.get(Account, staff.account_id)
    shops = sorted(account.shops, key=lambda s: s.id) if account else []
    return {'points': [onboarding.point_out(db, shop) for shop in shops if shop.is_active],
            'setup_url': onboarding.setup_url(db)}


@points_router.get('/plan', summary='Тариф, баланс и что открыто')
def my_plan(staff: StaffUser = Depends(current_staff), db: Session = Depends(get_db)):
    account = db.get(Account, staff.account_id)
    if account is None:
        return {'features': plans.FEATURE_KEYS, 'own': True}
    out = plans.account_plan_out(db, account, with_moves=staff.role == ROLE_OWNER)
    out['catalog'] = plans.catalog(db)
    out['catalog']['plans'] = [p for p in out['catalog']['plans'] if not p['is_hidden']]
    out['can_change'] = staff.role == ROLE_OWNER and not account.is_own
    out['topup'] = onboarding.topup_note(db)
    out['own'] = bool(account.is_own)
    return out


@points_router.post('/plan', summary='Сменить свой тариф')
def my_plan_change(payload: PlanPick, staff: StaffUser = Depends(current_staff),
                   db: Session = Depends(get_db)):
    if staff.role != ROLE_OWNER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail='Тариф меняет только владелец')
    account = db.get(Account, staff.account_id)
    if account is None or account.is_own:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail='Тариф здесь не меняется')
    try:
        plans.set_plan(db, account, payload.plan_id, by_owner=False)
    except plans.PlanError as e:
        raise _plan_bad(e)
    return my_plan(staff, db)


@points_router.post('/points/{shop_id}/code', summary='Код, чтобы подключить компьютер')
def point_code(shop_id: int, staff: StaffUser = Depends(require(PERM_STAFF)),
               db: Session = Depends(get_db)):
    shop = _shop(db, shop_id, staff.account_id)
    try:
        row = onboarding.issue_code(db, shop, staff.id)
    except OnboardingError as e:
        raise _bad(e)
    return onboarding.code_out(db, shop, row)


@points_router.delete('/points/{shop_id}/code', summary='Отменить код')
def drop_point_code(shop_id: int, staff: StaffUser = Depends(require(PERM_STAFF)),
                    db: Session = Depends(get_db)):
    onboarding.cancel_code(db, _shop(db, shop_id, staff.account_id))
    return {'ok': True}


# ----------------------------------------------------------------------
# По коду: страница скачивания и программа цеха
# ----------------------------------------------------------------------

class CodeIn(BaseModel):
    code: str


def _address(request):
    return request.client.host if request.client else '?'


def _code_error(e):
    if isinstance(e, TooManyTries):
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=str(e))
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@connect_router.get('/sync/plan-key', summary='Открытая половина ключа подписи тарифа')
def plan_key():
    """Её зашивают в программу при сборке (tools/plan_key.py). Секрета в ней нет."""
    from app.services import plan_sign
    return {'key': plan_sign.public_key()}


@connect_router.post('/connect/check', summary='Подходит ли код — не тратит его')
def connect_check(payload: CodeIn, request: Request, db: Session = Depends(get_db)):
    try:
        row = onboarding.find(db, payload.code, _address(request))
    except CodeError as e:
        raise _code_error(e)
    answer = onboarding.describe(db, row.shop)
    answer['expires_at'] = row.expires_at.isoformat()
    answer['program'] = onboarding.program_info().get('exists', False)
    return answer


@connect_router.post('/connect', summary='Подключить программу цеха по коду')
def connect(payload: CodeIn, request: Request, db: Session = Depends(get_db)):
    """
    Программа цеха вводит код и получает ключ обмена. Код погашен:
    второй компьютер с тем же кодом не подключится.
    """
    try:
        shop, key = onboarding.redeem(db, payload.code, _address(request))
    except CodeError as e:
        raise _code_error(e)
    answer = onboarding.describe(db, shop)
    answer['key'] = key
    return answer


def setup_page():
    with open(os.path.join(WEB_DIR, 'setup.html'), encoding='utf-8') as page:
        return HTMLResponse(page.read(), headers={'Cache-Control': 'no-cache'})


@connect_router.get('/setup', response_class=HTMLResponse, include_in_schema=False)
def setup():
    return setup_page()


def _setup_error(text):
    from html import escape
    return HTMLResponse(
        status_code=400,
        content='<!doctype html><meta charset="utf-8"><meta name="viewport" '
                'content="width=device-width,initial-scale=1"><title>Код не подошёл</title>'
                '<body style="font-family:system-ui,sans-serif;max-width:480px;margin:40px auto;'
                f'padding:0 16px"><h1>Не получилось</h1><p>{escape(text)}</p>'
                '<p><a href="javascript:history.back()">Назад</a></p></body>')


@connect_router.post('/setup/download', include_in_schema=False)
def setup_download(request: Request, code: str = Form(''), db: Session = Depends(get_db)):
    """Обычная форма, а не fetch: 40 МБ браузер скачивает сам, с полосой."""
    try:
        onboarding.find(db, code, _address(request))
    except CodeError as e:
        return _setup_error(str(e))
    path = onboarding.program_path()
    if not os.path.isfile(path):
        return _setup_error('Программа ещё не загружена на сервер. '
                            'Напишите тому, кто прислал код.')
    return FileResponse(path, media_type='application/vnd.microsoft.portable-executable',
                        filename=onboarding.DOWNLOAD_NAME,
                        headers={'Cache-Control': 'no-store'})


# ----------------------------------------------------------------------
# Регистрация на сайте (30.11.2026): почта → код из письма → организация
# ----------------------------------------------------------------------

signup_router = APIRouter(tags=['Регистрация'])


class SignupMailIn(BaseModel):
    email: str


class SignupCodeIn(BaseModel):
    email: str
    code: str


class SignupIn(BaseModel):
    token: str
    name: str
    address: str = ''
    slug: str = ''
    person: str = ''
    phone: str = ''


def _signup_bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


def _signup_host_ok(db):
    """Регистрация — на наших адресах, а не на адресах организаций."""
    account_id, _role = tenancy.host_target(db, tenancy.current_host())
    home = tenancy.home_account(db)
    return account_id is None or (home is not None and account_id == home.id)


def _signup_host_check(db):
    if not _signup_host_ok(db):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Нет такой страницы')


@signup_router.get('/start', response_class=HTMLResponse, include_in_schema=False)
def signup_page(db: Session = Depends(get_db)):
    if not _signup_host_ok(db):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Нет такой страницы')
    with open(os.path.join(WEB_DIR, 'start.html'), encoding='utf-8') as page:
        return HTMLResponse(page.read(), headers={'Cache-Control': 'no-cache'})


@signup_router.get('/signup/state', summary='Открыта ли регистрация и какие тарифы')
def signup_state(db: Session = Depends(get_db)):
    from app.services import signup
    if not _signup_host_ok(db):
        return {'open': False, 'reason': 'Регистрация — на сайте программы', 'plans': [], 'domain': ''}
    return signup.state(db)


@signup_router.post('/signup/mail', summary='Письмо с кодом на почту')
def signup_mail(payload: SignupMailIn, request: Request, db: Session = Depends(get_db)):
    from app.services import signup
    _signup_host_check(db)
    try:
        return signup.send_code(db, payload.email, _address(request))
    except signup.SignupError as e:
        raise _signup_bad(e)


@signup_router.post('/signup/code', summary='Проверить код из письма')
def signup_code(payload: SignupCodeIn, db: Session = Depends(get_db)):
    from app.services import signup
    _signup_host_check(db)
    try:
        return signup.check_code(db, payload.email, payload.code)
    except signup.SignupError as e:
        raise _signup_bad(e)


@signup_router.get('/signup/slug', summary='Подсказать или проверить адрес')
def signup_slug(name: str = '', slug: str = '', db: Session = Depends(get_db)):
    from app.services import signup
    if slug:
        return signup.slug_answer(db, slug)
    if name:
        return signup.slug_answer(db, signup.suggest_slug(db, name))
    return {'ok': False, 'text': ''}


@signup_router.post('/signup', summary='Завести организацию')
def signup_create(payload: SignupIn, request: Request, db: Session = Depends(get_db)):
    from app.services import signup
    _signup_host_check(db)
    try:
        return signup.create(db, payload.token, payload.name, payload.address,
                             payload.slug, payload.person, payload.phone, _address(request))
    except signup.SignupError as e:
        raise _signup_bad(e)


class SignupOpenIn(BaseModel):
    open: bool


@router.put('/signup', summary='Открыть или закрыть регистрацию на сайте')
def signup_switch(payload: SignupOpenIn, staff: StaffUser = Depends(platform_owner),
                  db: Session = Depends(get_db)):
    from app.services import signup
    signup.set_open(db, payload.open)
    return {'open': signup.is_open(db)}


# ----------------------------------------------------------------------
# Обновление программы в цеху одной кнопкой (30.11.2026)
# ----------------------------------------------------------------------

program_router = APIRouter(prefix='/sync/program', tags=['Обмен с цехом'])


@program_router.get('', summary='Какая версия программы положена точке')
def program_for_shop(have: str = '', shop=Depends(require_sync_key),
                     db: Session = Depends(get_db)):
    """
    Программа присылает, какая у неё стоит (have — отпечаток sha256),
    и узнаёт, какую поставить. Пустой ответ — нечего ставить.
    """
    onboarding.note_version(db, shop, have)
    _path, info = onboarding.program_for(shop)
    if info is None:
        return {}
    return {'sha256': info.get('sha256'), 'size': info.get('size'),
            'uploaded_at': info.get('uploaded_at'), 'note': info.get('note') or '',
            'sig': info.get('sig') or '', 'version': info.get('version') or 0,
            'newer': bool(have) and info.get('sha256') != have.strip().lower()}


@program_router.get('/file', summary='Скачать положенную версию')
def program_file_for_shop(shop=Depends(require_sync_key)):
    path, _info = onboarding.program_for(shop)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Программа не загружена')
    return FileResponse(path, media_type='application/vnd.microsoft.portable-executable',
                        filename=onboarding.PROGRAM_FILE, headers={'Cache-Control': 'no-store'})


# ----------------------------------------------------------------------
# «Запуск» и свой сайт шиномонтажа (30.11.2026)
# ----------------------------------------------------------------------

class MarkIn(BaseModel):
    key: str
    done: bool = True


class SiteIn(BaseModel):
    url: str = ''


def _owner_account(db, staff):
    if staff.role != ROLE_OWNER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail='Это видит только владелец')
    account = db.get(Account, staff.account_id)
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Организация не найдена')
    return account


def _launch_out(db, account):
    from app.services import launch
    rows = launch.steps(db, account)
    return {'steps': rows, 'done': sum(1 for row in rows if row['done']), 'total': len(rows),
            'embed': launch.snippet(db, account) if plans.has(db, account.id, 'booking') else None,
            'own': bool(account.is_own)}


@points_router.get('/launch', summary='Запуск: шаги подключения')
def launch_steps(staff: StaffUser = Depends(current_staff), db: Session = Depends(get_db)):
    return _launch_out(db, _owner_account(db, staff))


@points_router.post('/launch/mark', summary='Отметить шаг «Сделано»')
def launch_mark(payload: MarkIn, staff: StaffUser = Depends(current_staff),
                db: Session = Depends(get_db)):
    from app.services import launch
    account = _owner_account(db, staff)
    launch.mark(db, account, (payload.key or '')[:32], payload.done)
    return _launch_out(db, account)


@points_router.put('/site', summary='Адрес своего сайта — для окна записи')
def launch_site(payload: SiteIn, staff: StaffUser = Depends(current_staff),
                db: Session = Depends(get_db)):
    from app.services import launch
    account = _owner_account(db, staff)
    try:
        launch.set_site(db, account, payload.url)
    except launch.SiteError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    return _launch_out(db, account)


# ----------------------------------------------------------------------
# Лицензии для серверов клиентов (единоразовая покупка, 30.11.2026)
# ----------------------------------------------------------------------

class LicenseIn(BaseModel):
    org: str
    domain: str
    plan_id: int
    max_shops: Optional[int] = None
    updates_until: str
    server_key: str


@router.get('/licenses', summary='Выписанные лицензии')
def licenses(staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    from app.models import License
    from app.services import license
    rows = db.query(License).order_by(License.id.desc()).all()
    return {'licenses': [license.out(row) for row in rows]}


@router.post('/licenses', summary='Выписать лицензию для сервера клиента')
def license_issue(payload: LicenseIn, staff: StaffUser = Depends(platform_owner),
                  db: Session = Depends(get_db)):
    from app.services import license
    if license.mode():
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail='Лицензии выписывает только наш сервер')
    try:
        row = license.issue(db, payload.org, payload.domain, payload.plan_id, payload.max_shops,
                            payload.updates_until, payload.server_key, staff.id)
    except license.LicenseError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    return license.out(row)


# ----------------------------------------------------------------------
# Сервер для клиента: сборка и обновления по лицензии (30.11.2026)
# ----------------------------------------------------------------------

license_router = APIRouter(prefix='/license', tags=['Сервер клиента по лицензии'])


class LicenseAsk(BaseModel):
    license: str
    have: int = 0


def _package_bad(e):
    return HTTPException(status.HTTP_403_FORBIDDEN, detail=str(e))


@router.get('/client-package', summary='Сборка сервера для установки клиенту')
def client_package_download(staff: StaffUser = Depends(platform_owner)):
    from app.services import client_package
    meta = client_package.info()
    if meta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail='Сборки ещё нет — она делается при выкладке сервера')
    return FileResponse(client_package.package_path(), media_type='application/gzip',
                        filename=f"tire-server-{meta['version']}.tar.gz",
                        headers={'Cache-Control': 'no-store'})


@router.get('/client-package/info', summary='Какая сборка сервера для клиентов есть')
def client_package_info(staff: StaffUser = Depends(platform_owner)):
    from app.services import client_package
    return client_package.info() or {}


@license_router.post('/package/info', summary='Есть ли новая сборка сервера для этой лицензии')
def license_package_info(payload: LicenseAsk):
    from app.services import client_package, license
    if license.mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Не найдено')
    meta = client_package.info()
    if meta is None:
        return {}
    try:
        client_package.allowed(payload.license, meta['version'])
    except client_package.PackageError as e:
        raise _package_bad(e)
    return {key: meta[key] for key in ('version', 'sha256', 'size', 'sig', 'python', 'built_at')} | {
        'newer': int(meta['version']) > int(payload.have or 0)}


@license_router.post('/package/file', summary='Скачать сборку сервера по лицензии')
def license_package_file(payload: LicenseAsk):
    from app.services import client_package, license
    if license.mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Не найдено')
    meta = client_package.info()
    if meta is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Сборки нет')
    try:
        client_package.allowed(payload.license, meta['version'])
    except client_package.PackageError as e:
        raise _package_bad(e)
    return FileResponse(client_package.package_path(), media_type='application/gzip',
                        filename=client_package.NAME, headers={'Cache-Control': 'no-store'})


@license_router.post('/program/info', summary='Программа цеха для точек по лицензии')
def license_program_info(payload: LicenseAsk):
    from app.services import client_package, license
    if license.mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Не найдено')
    try:
        client_package.allowed(payload.license, None)
    except client_package.PackageError as e:
        raise _package_bad(e)
    _path, info = client_package.program_for_license(payload.license)
    if info is None:
        return {}
    return {key: info.get(key) for key in ('sha256', 'size', 'sig', 'version', 'note', 'uploaded_at')}


@license_router.post('/program/file', summary='Скачать программу цеха по лицензии')
def license_program_file(payload: LicenseAsk):
    from app.services import client_package, license
    if license.mode():
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Не найдено')
    try:
        client_package.allowed(payload.license, None)
    except client_package.PackageError as e:
        raise _package_bad(e)
    path, _info = client_package.program_for_license(payload.license)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Программы нет или она новее срока обновлений')
    return FileResponse(path, media_type='application/vnd.microsoft.portable-executable',
                        filename=onboarding.PROGRAM_FILE, headers={'Cache-Control': 'no-store'})


# ----------------------------------------------------------------------
# Сайт программы: контакты и реквизиты (01.12.2026)
# ----------------------------------------------------------------------

class SiteInfoIn(BaseModel):
    values: dict = {}


@router.get('/site', summary='Контакты и реквизиты для сайта')
def site_info_get(staff: StaffUser = Depends(platform_owner), db: Session = Depends(get_db)):
    from app.services import site_info
    return {'fields': site_info.fields(), 'values': site_info.load(db)}


@router.put('/site', summary='Сохранить контакты и реквизиты')
def site_info_put(payload: SiteInfoIn, staff: StaffUser = Depends(platform_owner),
                  db: Session = Depends(get_db)):
    from app.services import site_info
    try:
        values = site_info.save(db, payload.values)
    except site_info.SiteInfoError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))
    return {'fields': site_info.fields(), 'values': values}


@signup_router.get('/site/info', summary='Контакты и реквизиты — для страниц сайта')
def site_info_public(db: Session = Depends(get_db)):
    from app.services import site_info
    return site_info.public(db)
