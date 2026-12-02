"""Свой бренд партнёра в программе цеха

Владелец «Заезда» включает в админке, в карточке заказчика (решение
владельца 02.12.2026): у его точек значок окна и ярлык — из логотипа,
название — их. По умолчанию выключено: значок «Заезда».

Revision ID: b8d4f0a2c6e1
Revises: a7c3e9b1d5f2
Create Date: 2026-12-02 17:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b8d4f0a2c6e1'
down_revision: Union[str, Sequence[str], None] = 'a7c3e9b1d5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('accounts') as batch:
        batch.add_column(sa.Column('own_brand', sa.Boolean(), nullable=False, server_default='0'))


def downgrade() -> None:
    with op.batch_alter_table('accounts') as batch:
        batch.drop_column('own_brand')
