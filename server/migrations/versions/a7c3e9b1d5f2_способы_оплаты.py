"""Свои способы оплаты в нарядах

Программа цеха заводит свои способы оплаты (СБП, терминал, перевод,
безнал по счёту) с комиссией — решение владельца 02.12.2026. В наряде
сохраняется название способа на момент оплаты, комиссия банка в рублях
и номер операции. У старых нарядов пусто — дашборд считает их «Картой».

Revision ID: a7c3e9b1d5f2
Revises: f2b4d6e8a0c2
Create Date: 2026-12-02 03:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7c3e9b1d5f2'
down_revision: Union[str, Sequence[str], None] = 'f2b4d6e8a0c2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('visits') as batch:
        batch.add_column(sa.Column('pay_name', sa.String(length=60), nullable=True))
        batch.add_column(sa.Column('pay_fee', sa.Float(), nullable=True))
        batch.add_column(sa.Column('pay_ref', sa.String(length=60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('visits') as batch:
        batch.drop_column('pay_ref')
        batch.drop_column('pay_fee')
        batch.drop_column('pay_name')
