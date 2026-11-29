"""Роли контрагента

Контрагент — исполнитель, заказчик или оба; у заказчика своя скидка
(решение владельца 29.11.2026). Цех присылает их обменом.

Revision ID: d4f6a8c0e2b4
Revises: b9d1f3a5c7e2
Create Date: 2026-11-29 19:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd4f6a8c0e2b4'
down_revision: Union[str, Sequence[str], None] = 'b9d1f3a5c7e2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('counterparties', schema=None) as batch_op:
        batch_op.add_column(sa.Column('is_executor', sa.Boolean(), nullable=False,
                                      server_default='1'))
        batch_op.add_column(sa.Column('is_customer', sa.Boolean(), nullable=False,
                                      server_default='0'))
        batch_op.add_column(sa.Column('discount_percent', sa.Integer(), nullable=False,
                                      server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('counterparties', schema=None) as batch_op:
        batch_op.drop_column('discount_percent')
        batch_op.drop_column('is_customer')
        batch_op.drop_column('is_executor')
