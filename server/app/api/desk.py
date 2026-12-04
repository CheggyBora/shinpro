"""
Наряд целиком с телефона: команды цеху, переписка, страница клиента
(app/services/desk.py, docs/phone_orders.md).

Ждать ответа приходится секундами, поэтому ждём без занятого соединения с
базой и без занятого потока: спросили, отпустили, подождали, спросили.
"""
import asyncio
import os
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.photos import WEB_DIR, _device
from app.database import SessionLocal, get_db
from app.models import Shop
from app.security import require_sync_key
from app.services import arrivals, desk, master
from app.services.desk import DeskError

router = APIRouter(prefix='/m', tags=['Наряд с телефона'])
sync_router = APIRouter(prefix='/sync', tags=['Наряд с телефона — цех'])
client_router = APIRouter(tags=['Страница наряда для клиента'])

# Сколько держим запрос цеха открытым и как часто смотрим, нет ли новой команды
HOLD_SECONDS = 25
STEP = 0.4


def _bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


def _with_db(work, *args):
    """Своя короткая сессия: пока ждём, соединение с базой свободно."""
    db = SessionLocal()
    try:
        return work(db, *args)
    finally:
        db.close()


# ----------------------------------------------------------------------
# Телефон
# ----------------------------------------------------------------------

class DeskIn(BaseModel):
    op: str
    args: dict = {}


class TextIn(BaseModel):
    text: str = ''


def _worker(db, request, op=''):
    """Сотрудник с правом «Наряды с телефона» и его точка."""
    device = _device(request, db)
    person = master.employee_of(db, device)
    if op.startswith('cal_'):
        if not person.calendar_access:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                detail='Календарь в телефоне вам не включён. Включают в программе: «Настройки» → «Сотрудники»')
    elif not person.can_orders:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            detail='Наряды с телефона вам не включены. Включают в программе: «Настройки» → «Сотрудники»')
    return person, db.get(Shop, device.shop_id)


def _ask(db, request, payload):
    person, shop = _worker(db, request, payload.op)
    args = {k: v for k, v in (payload.args or {}).items() if not k.startswith('_')}
    # Снимок машины станет обложкой. Машину заводим сразу «разобранной»:
    # иначе у приёмщика всплыло бы окно «новая машина с телефона»
    args.pop('arrival_id', None)
    photo_id = args.pop('photo_id', None)
    if payload.op == 'create' and str(photo_id or '').isdigit():
        args['arrival_id'] = arrivals.for_desk(db, shop, photo_id, args.get('plate'))
    try:
        return desk.ask(db, shop, person, payload.op, args)
    except DeskError as e:
        raise _bad(e)


@router.post('/desk', summary='Сделать с нарядом: команда программе цеха')
async def command(payload: DeskIn, request: Request):
    command_id = await run_in_threadpool(_with_db, _ask, request, payload)
    until = time.monotonic() + desk.WAIT_SECONDS
    while time.monotonic() < until:
        answer = await run_in_threadpool(_with_db, desk.answer_of, command_id)
        if answer is not None:
            if not answer['ok']:
                raise _bad(answer['answer'] or 'Не получилось')
            return answer['answer']
        await asyncio.sleep(STEP / 2)
    reason = await run_in_threadpool(_with_db, desk.give_up, command_id)
    raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=reason)


@router.get('/order/{local_id}/chat', summary='Переписка с клиентом по наряду')
def chat(local_id: int, request: Request, db: Session = Depends(get_db)):
    _person, shop = _worker(db, request)
    try:
        row = master._open_order(db, shop, local_id)
    except master.MasterError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(e))
    return desk.staff_view(db, shop, row)


@router.post('/order/{local_id}/chat', summary='Написать клиенту')
def chat_write(local_id: int, payload: TextIn, request: Request, db: Session = Depends(get_db)):
    person, shop = _worker(db, request)
    try:
        row = master._open_order(db, shop, local_id)
        return desk.write(db, shop, row, person.name, payload.text,
                          master.client_of(db, shop, row.license_plate))
    except (master.MasterError, DeskError) as e:
        raise _bad(e)


# ----------------------------------------------------------------------
# Цех
# ----------------------------------------------------------------------

def _shop_id(db, key):
    return require_sync_key(x_sync_key=key, db=db).id


@sync_router.get('/desk', summary='Команды с телефонов — ждёт, пока появятся')
async def wait_commands(request: Request, wait: int = HOLD_SECONDS, arrival: Optional[int] = None,
                        payouts: bool = False, commands: bool = True):
    """
    arrival — последняя машина с телефона, о которой цех уже знает.
    payouts — сказать сразу, что владелец отметил выдачу зарплаты.
    commands=0 — с телефона никто не работает: смотрим только выдачи, пореже.
    """
    shop_id = await run_in_threadpool(_with_db, _shop_id, request.headers.get('x-sync-key') or '')
    if commands:
        await run_in_threadpool(_with_db, desk.seen, shop_id)
    until = time.monotonic() + max(0, min(wait, HOLD_SECONDS))
    while True:
        # Программа закрылась, не дождавшись, — забирать команду некому
        if await request.is_disconnected():
            return {'commands': []}
        rows = await run_in_threadpool(_with_db, desk.take, shop_id) if commands else []
        cars = [] if arrival is None else await run_in_threadpool(_with_db, arrivals.fresh, shop_id, arrival)
        pay = payouts and await run_in_threadpool(_with_db, desk.payouts_waiting, shop_id)
        if rows or cars or pay or time.monotonic() >= until:
            return {'commands': rows, **({'arrivals': cars} if cars else {}), **({'payouts': True} if pay else {})}
        await asyncio.sleep(STEP if commands else STEP * 4)


class ReplyIn(BaseModel):
    ok: bool = True
    answer: Any = None
    # Машины в цеху после команды: телефон видит новый наряд сразу
    cars: Optional[list] = None


@sync_router.post('/desk/{command_id}', summary='Цех выполнил команду')
def reply(command_id: int, payload: ReplyIn, db: Session = Depends(get_db),
          shop: Shop = Depends(require_sync_key)):
    if payload.cars is not None:
        from app.api.sync import OpenCarIn, save_open_cars
        save_open_cars(db, shop, [OpenCarIn(**car) for car in payload.cars])
        db.commit()
    if not desk.reply(db, shop, command_id, payload.ok, payload.answer):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Нет такой команды')
    return {'ok': True}


@sync_router.get('/chat-notes', summary='Клиент пишет, а с телефона не отвечают')
def chat_notes(db: Session = Depends(get_db), shop: Shop = Depends(require_sync_key)):
    return {'notes': desk.notes(db, shop)}


# ----------------------------------------------------------------------
# Клиент: страница наряда без входа
# ----------------------------------------------------------------------

def _chat(db, token):
    row = desk.by_token(db, token)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Ссылка устарела')
    return row


@client_router.get('/n/{token}', response_class=HTMLResponse, include_in_schema=False)
def order_page(token: str):
    with open(os.path.join(WEB_DIR, 'order.html'), encoding='utf-8') as page:
        return HTMLResponse(page.read(), headers={'Cache-Control': 'no-cache',
                                                  'Referrer-Policy': 'no-referrer'})


@client_router.get('/public/order/{token}', include_in_schema=False)
def order_data(token: str, db: Session = Depends(get_db)):
    return desk.client_view(db, _chat(db, token))


@client_router.post('/public/order/{token}', include_in_schema=False)
def order_write(token: str, payload: TextIn, db: Session = Depends(get_db)):
    row = _chat(db, token)
    try:
        desk.client_write(db, row, payload.text)
    except DeskError as e:
        raise _bad(e)
    return desk.client_view(db, row)


@client_router.get('/public/order/{token}/media/{photo_id}', include_in_schema=False)
def order_media(token: str, photo_id: int, db: Session = Depends(get_db)):
    from app.services import photos
    from app.utils import now as shop_now

    photo = desk.client_media(db, _chat(db, token), photo_id)
    path = photos.full_path(photo) if photo is not None else None
    if path is None or not os.path.exists(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Файл не найден')
    if photo.viewed_at is None:
        photo.viewed_at = shop_now()
        db.commit()
    return FileResponse(path, media_type=photos.media_type(photo),
                        headers={'Cache-Control': 'private, max-age=86400'})
