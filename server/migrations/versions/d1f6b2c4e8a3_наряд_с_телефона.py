"""Наряд целиком с телефона

Решение владельца 03.12.2026: команды сотрудника программе цеха, страница
наряда для клиента с перепиской, право «Наряды с телефона» у сотрудника.

Revision ID: d1f6b2c4e8a3
Revises: c9e5a1b3d7f2
Create Date: 2026-12-03 18:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'd1f6b2c4e8a3'
down_revision: Union[str, Sequence[str], None] = 'c9e5a1b3d7f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('shops') as batch:
        batch.add_column(sa.Column('desk_seen_at', sa.DateTime(), nullable=True))
    with op.batch_alter_table('shop_employees') as batch:
        batch.add_column(sa.Column('can_orders', sa.Boolean(), nullable=False,
                                   server_default='0'))
        batch.add_column(sa.Column('calendar_access', sa.Integer(), nullable=False,
                                   server_default='0'))

    op.create_table(
        'desk_commands',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('shop_id', sa.Integer(), sa.ForeignKey('shops.id'), nullable=False),
        sa.Column('employee_local_id', sa.Integer(), nullable=False),
        sa.Column('author', sa.String(80), nullable=True),
        sa.Column('op', sa.String(30), nullable=False),
        sa.Column('args', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('taken_at', sa.DateTime(), nullable=True),
        sa.Column('answered_at', sa.DateTime(), nullable=True),
        sa.Column('cancelled', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('ok', sa.Boolean(), nullable=False, server_default='0'),
        sa.Column('answer', sa.Text(), nullable=True))
    op.create_index('ix_desk_commands_wait', 'desk_commands', ['shop_id', 'answered_at'])

    op.create_table(
        'order_chats',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('shop_id', sa.Integer(), sa.ForeignKey('shops.id'), nullable=False),
        sa.Column('order_local_id', sa.Integer(), nullable=False),
        sa.Column('license_plate', sa.String(50), nullable=True),
        sa.Column('token', sa.String(64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('opened_at', sa.DateTime(), nullable=True),
        sa.Column('seen_at', sa.DateTime(), nullable=True))
    op.create_index('ix_order_chats_token', 'order_chats', ['token'], unique=True)
    op.create_index('ix_order_chats_order', 'order_chats', ['shop_id', 'order_local_id'])

    op.create_table(
        'order_messages',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('chat_id', sa.Integer(), sa.ForeignKey('order_chats.id'), nullable=False),
        sa.Column('side', sa.String(8), nullable=False),
        sa.Column('author', sa.String(80), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('read_at', sa.DateTime(), nullable=True),
        sa.Column('reminded_at', sa.DateTime(), nullable=True))
    op.create_index('ix_order_messages_chat_id', 'order_messages', ['chat_id'])


def downgrade() -> None:
    op.drop_table('order_messages')
    op.drop_table('order_chats')
    op.drop_table('desk_commands')
    with op.batch_alter_table('shop_employees') as batch:
        batch.drop_column('calendar_access')
        batch.drop_column('can_orders')
    with op.batch_alter_table('shops') as batch:
        batch.drop_column('desk_seen_at')
