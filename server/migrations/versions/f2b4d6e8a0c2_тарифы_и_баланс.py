"""Тарифы и баланс организации

Владелец сервера начисляет организации деньги, сервер каждый день
списывает цену тарифа ÷ 30 за точку; что открыто — решает тариф
(решение владельца 30.11.2026). Плюс почта организации (регистрация
на сайте) и адрес её сайта (кнопка записи). Все, кто уже есть на сервере, остаются
как были: «свои», тариф «Про», ничего не списывается.

Revision ID: f2b4d6e8a0c2
Revises: e6a8c0e2b4d6
Create Date: 2026-11-30 16:00:00

"""
from typing import Sequence, Union
from datetime import datetime

from alembic import op
import sqlalchemy as sa


revision: str = 'f2b4d6e8a0c2'
down_revision: Union[str, Sequence[str], None] = 'e6a8c0e2b4d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ALL = ('clients,plates,staff,storage,stock,salary,payouts,posts,paint,wash,shop,tasks,partners,'
       'customers,booking,dashboard,cabinet,telegram,master,branding')
# Уровни (владелец 01.12.2026): направления в цене не участвуют
COMMON = 'wash,shop,staff,salary'
STANDARD = COMMON + ',clients,plates,storage,booking,dashboard'
BUSINESS = STANDARD + ',stock,payouts,posts,paint,telegram,cabinet'


def upgrade() -> None:
    plans = op.create_table(
        'plans',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('code', sa.String(length=32), nullable=False, unique=True),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('price_month', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('max_shops', sa.Integer(), nullable=True),
        sa.Column('features', sa.Text(), nullable=False, server_default=''),
        sa.Column('sort', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_hidden', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
    )
    now = datetime.now().replace(microsecond=0)
    op.bulk_insert(plans, [
        {'id': 1, 'code': 'lite', 'name': 'Старт', 'price_month': 0, 'max_shops': 1,
         'features': COMMON, 'sort': 1, 'is_hidden': False, 'created_at': now},
        {'id': 2, 'code': 'std', 'name': 'Стандарт', 'price_month': 990, 'max_shops': 1,
         'features': STANDARD, 'sort': 2, 'is_hidden': False, 'created_at': now},
        {'id': 3, 'code': 'pro', 'name': 'Про', 'price_month': 3990, 'max_shops': None,
         'features': ALL, 'sort': 4, 'is_hidden': False, 'created_at': now},
        {'id': 4, 'code': 'cal', 'name': 'Бизнес', 'price_month': 2490, 'max_shops': None,
         'features': BUSINESS, 'sort': 3, 'is_hidden': False, 'created_at': now},
    ])
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("SELECT setval(pg_get_serial_sequence('plans', 'id'), 4)")

    op.create_table(
        'balance_moves',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('account_id', sa.Integer(), sa.ForeignKey('accounts.id'), nullable=False),
        sa.Column('at', sa.DateTime(), nullable=False),
        sa.Column('amount_kop', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=16), nullable=False),
        sa.Column('day', sa.Date(), nullable=True),
        sa.Column('note', sa.String(length=255), nullable=True),
        sa.Column('balance_after_kop', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('staff_id', sa.Integer(), nullable=True),
    )
    op.create_index('ix_balance_moves_account_id', 'balance_moves', ['account_id'])
    op.create_index('ix_balance_moves_at', 'balance_moves', ['at'])

    with op.batch_alter_table('accounts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('plan_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('balance_kop', sa.Integer(), nullable=False, server_default='0'))
        batch_op.add_column(sa.Column('is_own', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('price_override', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('extra_features', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('funds_out_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('charged_through', sa.Date(), nullable=True))
        # Регистрация на сайте по почте и свой сайт шиномонтажа (кнопка записи)
        batch_op.add_column(sa.Column('email', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('signup_ip', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('site_url', sa.String(length=255), nullable=True))
        batch_op.create_unique_constraint('uq_accounts_email', ['email'])
        batch_op.create_foreign_key('fk_accounts_plan', 'plans', ['plan_id'], ['id'])

    # Лицензии для серверов клиентов (единоразовая покупка)
    op.create_table(
        'licenses',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('org', sa.String(length=200), nullable=False),
        sa.Column('domain', sa.String(length=255), nullable=False),
        sa.Column('plan_name', sa.String(length=64), nullable=False),
        sa.Column('features', sa.Text(), nullable=False, server_default=''),
        sa.Column('max_shops', sa.Integer(), nullable=True),
        sa.Column('updates_until', sa.Date(), nullable=False),
        sa.Column('server_key', sa.String(length=64), nullable=False),
        sa.Column('issued_at', sa.DateTime(), nullable=False),
        sa.Column('staff_id', sa.Integer(), nullable=True),
        sa.Column('blob', sa.Text(), nullable=True),
    )

    # Вход в дашборд по почте и паролю
    with op.batch_alter_table('staff_users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('password_hash', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('password_failures', sa.Integer(), nullable=False, server_default='0'))
        batch_op.add_column(sa.Column('password_set_at', sa.DateTime(), nullable=True))
        batch_op.create_index('ix_staff_users_email', ['email'])

    # Кто уже есть — как был: всё открыто, ничего не списывается
    op.execute(sa.text("UPDATE accounts SET is_own = :yes, plan_id = 3").bindparams(yes=True))


def downgrade() -> None:
    op.drop_table('licenses')
    with op.batch_alter_table('staff_users', schema=None) as batch_op:
        batch_op.drop_index('ix_staff_users_email')
        for name in ('password_set_at', 'password_failures', 'password_hash', 'email'):
            batch_op.drop_column(name)
    with op.batch_alter_table('accounts', schema=None) as batch_op:
        batch_op.drop_constraint('fk_accounts_plan', type_='foreignkey')
        batch_op.drop_constraint('uq_accounts_email', type_='unique')
        for name in ('site_url', 'signup_ip', 'email', 'charged_through', 'funds_out_at', 'extra_features', 'price_override',
                     'is_own', 'balance_kop', 'plan_id'):
            batch_op.drop_column(name)
    op.drop_index('ix_balance_moves_at', table_name='balance_moves')
    op.drop_index('ix_balance_moves_account_id', table_name='balance_moves')
    op.drop_table('balance_moves')
    op.drop_table('plans')
