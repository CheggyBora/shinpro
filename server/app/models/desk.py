"""
Наряд целиком с телефона (решение владельца 03.12.2026, docs/phone_orders.md).

Наряд живёт в цеху, поэтому телефон его сам не меняет: команда ложится
сюда, программа цеха тут же её забирает, выполняет и кладёт ответ.
Рядом — страница наряда для клиента: ссылка, снимки и переписка.
"""
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Index, Integer, String, Text

from app.database import Base
from app.utils import now as shop_now


class DeskCommand(Base):
    """Что сделать с нарядом: команда сотрудника и ответ программы цеха."""
    __tablename__ = 'desk_commands'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False)
    employee_local_id = Column(Integer, nullable=False)
    author = Column(String(80), nullable=True)

    op = Column(String(30), nullable=False)
    args = Column(Text, nullable=True)

    created_at = Column(DateTime, default=shop_now, nullable=False)
    # Цех забрал; ответа долго нет — отдадим ещё раз (цех дважды не выполнит)
    taken_at = Column(DateTime, nullable=True)
    answered_at = Column(DateTime, nullable=True)
    # Телефон не дождался: выполнять поздно, человек уже нажал ещё раз
    cancelled = Column(Boolean, default=False, nullable=False, server_default='0')
    ok = Column(Boolean, default=False, nullable=False, server_default='0')
    answer = Column(Text, nullable=True)


class OrderChat(Base):
    """Страница наряда для клиента: /n/<token>, без входа — ссылка и есть пропуск."""
    __tablename__ = 'order_chats'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False)
    order_local_id = Column(Integer, nullable=False)
    license_plate = Column(String(50), nullable=True)
    token = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=shop_now, nullable=False)
    # Клиент открыл ссылку: теперь фото и вопросы до него доходят и без Telegram
    opened_at = Column(DateTime, nullable=True)
    seen_at = Column(DateTime, nullable=True)


class OrderMessage(Base):
    """Сообщение в переписке по наряду."""
    __tablename__ = 'order_messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    chat_id = Column(Integer, ForeignKey('order_chats.id'), nullable=False, index=True)
    # shop — написали из цеха, client — написал клиент
    side = Column(String(8), nullable=False)
    author = Column(String(80), nullable=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, default=shop_now, nullable=False)
    read_at = Column(DateTime, nullable=True)
    # Приёмщику сказали: клиент пишет, а с телефона никто не читает
    reminded_at = Column(DateTime, nullable=True)


Index('ix_desk_commands_wait', DeskCommand.shop_id, DeskCommand.answered_at)
Index('ix_order_chats_order', OrderChat.shop_id, OrderChat.order_local_id)
