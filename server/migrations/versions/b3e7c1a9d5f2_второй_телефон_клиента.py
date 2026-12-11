"""Второй телефон клиента

У человека два номера: в цеху записан один, кабинет он заводит на другой
(владелец 11.12.2026). Второй номер вписывают в карточке в цеху — по любому
из двух кабинет открывается к той же карточке.

Revision ID: b3e7c1a9d5f2
Revises: a7d3e9c5b1f8
Create Date: 2026-12-11 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b3e7c1a9d5f2'
down_revision: Union[str, Sequence[str], None] = 'a7d3e9c5b1f8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('clients', sa.Column('phone2', sa.String(20), nullable=True))
    op.create_index('ix_clients_phone2', 'clients', ['phone2'])


def downgrade() -> None:
    op.drop_index('ix_clients_phone2', table_name='clients')
    op.drop_column('clients', 'phone2')
