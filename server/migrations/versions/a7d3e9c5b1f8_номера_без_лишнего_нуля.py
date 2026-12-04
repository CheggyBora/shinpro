"""Номера машин без лишнего нуля в регионе

«А123ВВ077» и «А123ВВ77» — одна машина (владелец 04.12.2026). Новые номера
приводит normalize_plate, здесь — те, что уже сохранены. И телефон с приёмки
у комплекта на хранении: по нему кабинет находит шины клиента.

Revision ID: a7d3e9c5b1f8
Revises: e5c1a7d3f9b4
Create Date: 2026-12-04 21:00:00

"""
import re
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a7d3e9c5b1f8'
down_revision: Union[str, Sequence[str], None] = 'e5c1a7d3f9b4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_L = '[АВЕКМНОРСТУХ]'
_EXTRA_ZERO = re.compile(rf'^({_L}\d{{3}}{_L}{{2}})0(\d\d)$')


def upgrade() -> None:
    op.add_column('stored_sets', sa.Column('client_phone', sa.String(20), nullable=True))
    db = op.get_bind()
    for table in ('cars', 'stored_sets', 'visits', 'appointments', 'tasks'):
        rows = sa.table(table, sa.column('license_plate', sa.String))
        plates = [row[0] for row in db.execute(
            sa.select(rows.c.license_plate).distinct().where(rows.c.license_plate.isnot(None)))]
        for old in plates:
            found = _EXTRA_ZERO.match(old)
            if not found:
                continue
            new = found.group(1) + found.group(2)
            if table == 'cars' and new in plates:
                continue  # такая машина уже есть — не плодим вторую
            db.execute(sa.update(rows).where(rows.c.license_plate == old).values(license_plate=new))


def downgrade() -> None:
    op.drop_column('stored_sets', 'client_phone')
