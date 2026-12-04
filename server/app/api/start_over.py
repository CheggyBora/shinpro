"""
Точка начинает с чистого листа (решение владельца 04.12.2026).

Зовёт программа цеха перед тем, как стереть своё (services/start_over):
иначе сервер вернул бы ей старые задачи, а дашборд показывал бы старые
наряды под новыми номерами. Разрешаем вручную и на время — настройкой
точки start_over_until: ключ обмена сам по себе стереть точку не может.
"""
import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import OrderPhoto, Shop
from app.security import require_sync_key
from app.services import shop_settings
from app.utils import now as shop_now

router = APIRouter(prefix='/sync/start-over', tags=['Обмен: начать с чистого листа'])

ALLOW_KEY = 'start_over_until'

# Порядок важен: сначала те, кто ссылается на других
WIPED = ('arrivals', 'work_offers', 'order_photos', 'order_chats', 'visits', 'appointments', 'stored_sets',
         'shop_cars', 'shop_clients', 'shop_shifts', 'salary_payouts', 'cash_orders', 'deposit_moves', 'tasks',
         'desk_commands', 'live_tickets', 'master_events', 'open_orders', 'queue_snapshots',
         'partner_messages', 'partner_quotes')


def allowed(db, shop):
    until = shop_settings.get(db, ALLOW_KEY, shop=shop)
    return bool(until) and str(until) > shop_now().isoformat()


def clear(db, shop):
    """Стереть рабочие данные точки. Сотрудники, прайс, настройки, доступ остаются."""
    from app.database import Base
    from app.services import photos

    tables = Base.metadata.tables

    def drop(name, where):
        db.execute(tables[name].delete().where(where(tables[name].c)))

    files = [photos.full_path(row) for row in db.query(OrderPhoto).filter(OrderPhoto.shop_id == shop.id)]
    visits = select(tables['visits'].c.id).where(tables['visits'].c.shop_id == shop.id)
    chats = select(tables['order_chats'].c.id).where(tables['order_chats'].c.shop_id == shop.id)
    drop('salary_accruals', lambda c: c.visit_id.in_(visits))
    drop('visit_items', lambda c: c.visit_id.in_(visits))
    drop('order_messages', lambda c: c.chat_id.in_(chats))
    for name in WIPED:
        drop(name, lambda c: c.shop_id == shop.id)

    # Клиенты — общие на организацию: стираем, только если точка одна
    if db.query(Shop).filter(Shop.account_id == shop.account_id).count() == 1:
        people = select(tables['clients'].c.id).where(tables['clients'].c.account_id == shop.account_id)
        drop('cars', lambda c: c.account_id == shop.account_id)
        for table in reversed(Base.metadata.sorted_tables):
            if 'client_id' in table.c:
                drop(table.name, lambda c: c.client_id.in_(people))
        drop('clients', lambda c: c.account_id == shop.account_id)
    db.commit()
    db.expire_all()

    for path in files:
        try:
            os.remove(path)
        except OSError:
            pass


@router.get('', summary='Разрешено ли начать с чистого листа')
def may(db: Session = Depends(get_db), shop: Shop = Depends(require_sync_key)):
    return {'allowed': allowed(db, shop)}


@router.post('', summary='Стереть рабочие данные точки')
def start_over(db: Session = Depends(get_db), shop: Shop = Depends(require_sync_key)):
    if not allowed(db, shop):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail='Очистка этой точки не разрешена')
    clear(db, shop)
    return {'ok': True}
