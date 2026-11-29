"""Фото колёс при сдаче на хранение

Мастер снимает каждое колесо комплекта в кабинете на телефоне и ставит
отметку (решение владельца 29.11.2026). Снимок — строка order_photos с
kind='storage'; у комплекта — когда его выдали.

Revision ID: e6a8c0e2b4d6
Revises: d4f6a8c0e2b4
Create Date: 2026-11-29 20:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'e6a8c0e2b4d6'
down_revision: Union[str, Sequence[str], None] = 'd4f6a8c0e2b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('order_photos', schema=None) as batch_op:
        batch_op.add_column(sa.Column('stored_set_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('wheel', sa.String(length=4), nullable=True))
        batch_op.add_column(sa.Column('mark', sa.String(length=60), nullable=True))
        batch_op.create_index('ix_order_photos_stored_set_id', ['stored_set_id'], unique=False)
        batch_op.create_foreign_key('fk_order_photos_stored_set', 'stored_sets',
                                    ['stored_set_id'], ['id'])
    with op.batch_alter_table('stored_sets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('released_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('stored_sets', schema=None) as batch_op:
        batch_op.drop_column('released_at')
    with op.batch_alter_table('order_photos', schema=None) as batch_op:
        batch_op.drop_constraint('fk_order_photos_stored_set', type_='foreignkey')
        batch_op.drop_index('ix_order_photos_stored_set_id')
        batch_op.drop_column('mark')
        batch_op.drop_column('wheel')
        batch_op.drop_column('stored_set_id')
