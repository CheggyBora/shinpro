"""
К выдаче — только закрытые смены (решение владельца 25.12.2026).

Начисленное в смене, которая ещё открыта, показываем отдельно («за
открытую смену»), но в остаток к выдаче оно не входит: днём выдали часть
смены, вечером её посчитали целиком ещё раз — и сотрудник ушёл в минус.
Наряд без смены считается закрытым.
"""
from sqlalchemy import and_, exists, or_

from app.models import ShopShift, Visit

# Корректировка остатка из цеха (models/salary_payout.py программы)
CORRECTION = 'correction'
# Доплата до минимума за смену (services/shift_minimum.py программы)
MINIMUM = 'minimum'
NOT_PAID = (CORRECTION, MINIMUM)


def in_open_shift():
    """Условие на Visit: наряд в открытой смене своей точки."""
    return exists().where(and_(ShopShift.shop_id == Visit.shop_id,
                               ShopShift.local_id == Visit.shift_local_id,
                               ShopShift.status == 'open'))


def ready():
    """Условие на Visit: начисление уже можно выдавать."""
    return or_(Visit.shift_local_id.is_(None), ~in_open_shift())
