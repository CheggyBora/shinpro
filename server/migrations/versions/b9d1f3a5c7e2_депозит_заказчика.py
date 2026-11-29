"""Депозит заказчика

Оплата «С депозита» (решение владельца 29.11.2026): у наряда способ
оплаты deposit, здесь — сколько списали с депозита. Не хватило —
остаток наличными (cash_amount) или картой.

Revision ID: b9d1f3a5c7e2
Revises: c7e9a1b3d5f6
Create Date: 2026-11-29 17:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b9d1f3a5c7e2'
down_revision: Union[str, Sequence[str], None] = 'c7e9a1b3d5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('visits', schema=None) as batch_op:
        batch_op.add_column(sa.Column('deposit_amount', sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('visits', schema=None) as batch_op:
        batch_op.drop_column('deposit_amount')
