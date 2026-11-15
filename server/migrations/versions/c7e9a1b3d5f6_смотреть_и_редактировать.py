"""Доступ: смотреть и редактировать — отдельно по каждому разделу

Решение владельца 15.11.2026: у каждого человека по каждому разделу
дашборда своё «смотрит» и «редактирует». Раньше кто видел календарь,
тот в нём и правил, а партнёры шли вместе с календарём. Чтобы ни у кого
ничего не пропало, тем, кому права заданы вручную, добавляем ровно то,
что они могли до сих пор: календарь — и править, и партнёров с правкой;
запись — и её настройки.

Revision ID: c7e9a1b3d5f6
Revises: b5d7f9a1c3e4
Create Date: 2026-11-15 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7e9a1b3d5f6'
down_revision: Union[str, Sequence[str], None] = 'b5d7f9a1c3e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ADDED = {'calendar': ('calendar_edit', 'partners', 'partners_edit'),
         'booking': ('booking_edit',)}


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, permissions FROM staff_users WHERE permissions IS NOT NULL")).fetchall()
    for staff_id, permissions in rows:
        chosen = [p.strip() for p in (permissions or '').split(',') if p.strip()]
        for had, extra in ADDED.items():
            if had in chosen:
                chosen += [item for item in extra if item not in chosen]
        bind.execute(sa.text("UPDATE staff_users SET permissions = :p WHERE id = :i"),
                     {'p': ','.join(chosen) or None, 'i': staff_id})


def downgrade() -> None:
    bind = op.get_bind()
    drop = {'calendar_edit', 'partners', 'partners_edit', 'booking_edit', 'staff_view'}
    rows = bind.execute(sa.text(
        "SELECT id, permissions FROM staff_users WHERE permissions IS NOT NULL")).fetchall()
    for staff_id, permissions in rows:
        chosen = [p.strip() for p in (permissions or '').split(',')
                  if p.strip() and p.strip() not in drop]
        bind.execute(sa.text("UPDATE staff_users SET permissions = :p WHERE id = :i"),
                     {'p': ','.join(chosen) or None, 'i': staff_id})
