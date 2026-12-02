"""Раздельная оплата частями любыми способами

Решение владельца 02.12.2026: ППР 3 000 + карта 2 400 (+ наличные). Части
лежат в визите JSON-ом [{name, kind, amount, fee}] — дашборд разносит
выручку по способам. У нарядов одним способом и старых — пусто.

Revision ID: c9e5a1b3d7f2
Revises: b8d4f0a2c6e1
Create Date: 2026-12-02 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c9e5a1b3d7f2'
down_revision: Union[str, Sequence[str], None] = 'b8d4f0a2c6e1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('visits') as batch:
        batch.add_column(sa.Column('pay_parts', sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('visits') as batch:
        batch.drop_column('pay_parts')
