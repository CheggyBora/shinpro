"""Депозиты заказчиков: раздел дашборда и обмен с цехом (app/services/deposits.py)."""
from datetime import datetime
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.cash import _shops
from app.database import get_db
from app.models import PERM_CASH, PERM_CASH_EDIT, Shop, StaffUser
from app.security import need, require, require_sync_key
from app.services import deposits
from app.services.deposits import DepositError

router = APIRouter(prefix='/dashboard/deposits', tags=['Дашборд: депозиты'],
                   dependencies=[Depends(need('dashboard')), Depends(need('customers'))])
sync_router = APIRouter(prefix='/sync', tags=['Депозиты — цех'])


def _bad(e):
    return HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get('', summary='Заказчики и остатки')
def rows(shop: Optional[str] = Query(None), staff: StaffUser = Depends(require(PERM_CASH)),
         db: Session = Depends(get_db)):
    found = deposits.customers(db, _shops(db, staff, shop))
    return {'rows': found, 'total': round(sum(r['balance'] for r in found), 2), 'can_edit': staff.can(PERM_CASH_EDIT)}


@router.get('/{shop_id}/{uid}', summary='Депозит заказчика и история')
def card(shop_id: int, uid: str, staff: StaffUser = Depends(require(PERM_CASH)), db: Session = Depends(get_db)):
    try:
        result = deposits.card(db, _shops(db, staff, str(shop_id))[0], uid)
    except DepositError as e:
        raise _bad(e)
    return {**result, 'can_edit': staff.can(PERM_CASH_EDIT)}


class MoveIn(BaseModel):
    kind: str = deposits.TOPUP
    amount: Any = None
    note: Optional[str] = None


@router.post('/{shop_id}/{uid}', summary='Пополнить или вернуть безналом')
def add(shop_id: int, uid: str, payload: MoveIn, staff: StaffUser = Depends(require(PERM_CASH_EDIT)),
        db: Session = Depends(get_db)):
    shop = _shops(db, staff, str(shop_id))[0]
    try:
        deposits.add(db, shop, uid, payload.kind, payload.amount, payload.note, staff.name or staff.role_title)
        return {**deposits.card(db, shop, uid), 'can_edit': True}
    except DepositError as e:
        raise _bad(e)


# --- цех ---------------------------------------------------------------

@sync_router.get('/deposits', summary='Что провести по депозитам')
def pending(db: Session = Depends(get_db), shop: Shop = Depends(require_sync_key)):
    return deposits.for_shop(db, shop.id)


class ShopMove(BaseModel):
    uid: str
    counterparty_uid: str
    local_id: int
    kind: str
    amount: float
    method: Optional[str] = None
    text: Optional[str] = None
    created_at: datetime


class Refused(BaseModel):
    uid: str
    reason: Optional[str] = None


class MovesIn(BaseModel):
    moves: List[ShopMove] = []
    full: bool = False
    refused: List[Refused] = []


@sync_router.post('/deposits', summary='Движения по депозитам из цеха')
def accept(payload: MovesIn, db: Session = Depends(get_db), shop: Shop = Depends(require_sync_key)):
    moves = [{**m.model_dump(), 'created_at': m.created_at.replace(tzinfo=None)} for m in payload.moves]
    deposits.accept(db, shop.id, moves, payload.full, [r.model_dump() for r in payload.refused])
    return {'ok': True}
