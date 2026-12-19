"""Цена прайса в строке наряда

«Контроль» показывает, где цену в наряде сильно поправили руками
(владелец 19.12.2026): для этого нужны цена прайса и цена до скидки.

Revision ID: c8f2a6d4e1b7
Revises: b3e7c1a9d5f2
Create Date: 2026-12-19 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c8f2a6d4e1b7'
down_revision: Union[str, Sequence[str], None] = 'b3e7c1a9d5f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('visit_items', sa.Column('list_price', sa.Float(), nullable=True))
    op.add_column('visit_items', sa.Column('price', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('visit_items', 'price')
    op.drop_column('visit_items', 'list_price')
