"""Депозиты заказчиков в дашборде

Решение владельца 04.12.2026: заказчик оплатил по счёту — владелец
пополняет депозит из дашборда, программа забирает пополнение сразу.

Revision ID: e5c1a7d3f9b4
Revises: d1f6b2c4e8a3
Create Date: 2026-12-04 17:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e5c1a7d3f9b4'
down_revision: Union[str, Sequence[str], None] = 'd1f6b2c4e8a3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'deposit_moves',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('shop_id', sa.Integer(), sa.ForeignKey('shops.id'), nullable=False),
        sa.Column('uid', sa.String(40), nullable=False),
        sa.Column('counterparty_uid', sa.String(40), nullable=False),
        sa.Column('local_id', sa.Integer(), nullable=True),
        sa.Column('kind', sa.String(10), nullable=False),
        sa.Column('amount', sa.Float(), nullable=False),
        sa.Column('method', sa.String(10), nullable=True),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('author', sa.String(200), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('sync_state', sa.String(20), nullable=True),
        sa.Column('reject_reason', sa.String(255), nullable=True),
        sa.UniqueConstraint('shop_id', 'uid', name='uq_deposit_moves_shop_uid'))
    op.create_index('ix_deposit_moves_party', 'deposit_moves', ['shop_id', 'counterparty_uid'])
    # Владельцу со своим списком прав — право пополнять депозиты
    op.execute("UPDATE staff_users SET permissions = permissions || ',cash_edit' "
               "WHERE role = 'owner' AND permissions LIKE '%cash%' AND permissions NOT LIKE '%cash_edit%'")


def downgrade() -> None:
    op.drop_table('deposit_moves')
