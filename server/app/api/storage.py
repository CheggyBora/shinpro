"""
Шины на хранении и заявка привезти комплект к дате.

Заявка не меняет ничего в цеху сама — она ложится в очередь и ждёт,
пока программа шиномонтажа её заберёт. До этого клиент видит
«заявка отправлена», а не «привезём»: обещать за цех сервер не вправе.
"""
from datetime import datetime, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Client, StoredSet, PENDING
from app.schemas import StorageFindIn, StoredSetOut, StorageRequestIn
from app.security import current_client
from app.services import notify, storage_owner, tasks
from app.utils import now as shop_now

router = APIRouter(prefix='/storage', tags=['Хранение шин'])

# Заявку принимаем не «на завтра утром», а с запасом: комплект надо
# найти на складе и подготовить
MIN_HOURS_AHEAD = 12


def _to_public(row, now=None):
    now = now or shop_now()
    days_left = None
    if row.expires_at:
        days_left = (row.expires_at - now).days

    return StoredSetOut(
        id=row.id,
        license_plate=row.license_plate,
        storage_type=row.storage_type,
        wheel_type=row.wheel_type,
        diameter=row.diameter,
        brand=row.brand,
        accepted_at=row.accepted_at,
        expires_at=row.expires_at,
        days_left=days_left,
        status=row.status,
        requested_for=row.requested_for,
        request_state=row.request_state)


@router.get('', response_model=List[StoredSetOut],
            summary='Мои комплекты на хранении')
def my_sets(client: Client = Depends(current_client),
            db: Session = Depends(get_db)):
    storage_owner.link(db, client)
    return _mine(db, client)


def _mine(db, client):
    rows = db.query(StoredSet).filter(
        StoredSet.client_id == client.id,
        StoredSet.status == 'stored',
    ).order_by(StoredSet.accepted_at.desc()).all()

    return [_to_public(row) for row in rows]


# Подбирать чужие номера незачем: десяти попыток в час хватит любому
FIND_PER_HOUR = 10
_tries = {}


@router.post('/find', response_model=List[StoredSetOut],
             summary='Найти свой комплект по номеру машины')
def find_set(payload: StorageFindIn, client: Client = Depends(current_client),
             db: Session = Depends(get_db)):
    now = shop_now()
    marks = [mark for mark in _tries.get(client.id, []) if mark > now - timedelta(hours=1)]
    if len(marks) >= FIND_PER_HOUR:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            detail='Слишком много попыток. Позвоните нам — найдём ваши шины')
    _tries[client.id] = marks + [now]
    try:
        storage_owner.find(db, client, payload.license_plate)
    except storage_owner.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(e))
    except storage_owner.Taken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e))
    return _mine(db, client)


@router.post('/{set_id}/request', response_model=StoredSetOut,
             summary='Попросить привезти комплект к дате')
def request_delivery(set_id: int, payload: StorageRequestIn,
                     client: Client = Depends(current_client),
                     db: Session = Depends(get_db)):
    row = db.query(StoredSet).filter(
        StoredSet.id == set_id,
        StoredSet.client_id == client.id).first()

    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail='Комплект не найден')

    if row.status != 'stored':
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Этот комплект уже выдан')

    now = shop_now()
    # Тот же срок, что при записи (решение владельца 13.11.2026): за
    # сколько суток заказывать — настройка точки, отсчёт со следующего дня
    from app.services.booking_service import BookingService
    from app.models import Shop
    shop = db.get(Shop, row.shop_id) if row.shop_id else None
    ready_from = BookingService(db, shop).storage_ready_from(now) if shop is not None else None
    if ready_from is not None and payload.at.date() < ready_from:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f'Комплект со склада привезут не раньше {ready_from:%d.%m}. '
                   f'Если нужно срочно — позвоните в шиномонтаж')
    if payload.at < now + timedelta(hours=MIN_HOURS_AHEAD):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f'Комплект нужно заказать минимум за {MIN_HOURS_AHEAD} ч. '
                   f'Если нужно срочно — позвоните в шиномонтаж')

    row.requested_for = payload.at
    row.request_state = PENDING
    row.requested_at = now

    # Задача кладовщику в календарь цеха. Тот же комплект, заказанный
    # повторно, — та же задача, а не вторая
    tasks.for_storage_request(db, row)
    db.commit()
    db.refresh(row)

    _tell_the_shop(row)
    return _to_public(row, now=now)


def _tell_the_shop(row):
    """
    Сообщить в Telegram, что комплект надо привезти к дате.

    Ждать следующего обмена нельзя: комплект надо найти на складе и
    привезти, а между заявкой и приездом бывает меньше суток.
    """
    from app.utils import format_phone

    at = row.requested_for
    client = row.client
    who = ' · '.join(part for part in (
        row.license_plate,
        (client.name if client else None) or 'без имени',
        format_phone(client.phone) if client else None) if part)
    clock = '' if at.time() == datetime.min.time() else f' в {at:%H:%M}'

    notify.send_in_background(
        f'<b>Привезти со склада</b> к {at:%d.%m}{clock}\n\n'
        f'№ {tasks.set_number(row)} — {tasks.set_title(row)}\n'
        f'{who}\n\n'
        f'Клиент заказал из кабинета.',
        shop=row.shop_id, kind=notify.KIND_STORAGE)


@router.delete('/{set_id}/request', response_model=StoredSetOut,
               summary='Отменить заявку на комплект')
def cancel_request(set_id: int,
                   client: Client = Depends(current_client),
                   db: Session = Depends(get_db)):
    row = db.query(StoredSet).filter(
        StoredSet.id == set_id,
        StoredSet.client_id == client.id).first()

    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND,
                            detail='Комплект не найден')

    # Отмену тоже надо донести до цеха — комплект уже могли начать
    # доставать. Поэтому не стираем заявку, а помечаем отменённой
    row.requested_for = None
    row.request_state = PENDING if row.request_state else None
    tasks.drop_storage_request(db, row)
    db.commit()
    db.refresh(row)
    return _to_public(row)
