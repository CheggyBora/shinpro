"""
Тарифы и баланс организации (решение владельца 30.11.2026).

Онлайн-оплаты пока нет. Владелец сервера «начисляет» организации деньги
на баланс — клиент перевёл любым способом, — а сервер каждый день
списывает цену тарифа ÷ 30 за каждую точку. Пока деньги есть, открыто
всё, что в тарифе. Кончились — несколько дней отсрочки, потом
организация сама работает как на «Лайт»: программа в цеху не
останавливается никогда, прячется только платное.

Тариф — это цена и набор функций. Набор правит владелец сервера в
«Заказчиках» → «Тарифы», поменял — поменялось у всех на этом тарифе.

Деньги — в копейках целым числом: 2 900 ₽ ÷ 30 = 96,67 ₽, и сумма таких
списаний в рублях с плавающей точкой через год разошлась бы с банком.
"""
from sqlalchemy import Column, Integer, String, Boolean, DateTime, Date, Text, ForeignKey
from sqlalchemy.orm import relationship

from app.database import Base
from app.utils import now as shop_now


class Plan(Base):
    """Тариф: цена за точку в месяц и что в него входит."""
    __tablename__ = 'plans'

    id = Column(Integer, primary_key=True, autoincrement=True)
    # lite / std / pro — по коду программа и сервер узнают бесплатный
    code = Column(String(32), nullable=False, unique=True)
    name = Column(String(64), nullable=False)
    # Рублей за одну точку в месяц. 0 — бесплатный
    price_month = Column(Integer, nullable=False, default=0)
    # Сколько точек можно. Пусто — без ограничений
    max_shops = Column(Integer, nullable=True)
    # Ключи функций через запятую: «storage,stock,booking»
    features = Column(Text, nullable=False, default='')
    sort = Column(Integer, nullable=False, default=0)
    # Скрытый тариф не предлагается при смене, но у кого он есть — работает
    is_hidden = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=shop_now, nullable=False)


class BalanceMove(Base):
    """Движение по балансу: начислили, подарили, списали за день, поправили."""
    __tablename__ = 'balance_moves'

    id = Column(Integer, primary_key=True, autoincrement=True)
    account_id = Column(Integer, ForeignKey('accounts.id'), nullable=False, index=True)
    at = Column(DateTime, default=shop_now, nullable=False, index=True)
    # Плюс — пришло, минус — списали
    amount_kop = Column(Integer, nullable=False)
    # credit — начислили деньги, gift — подарок, charge — за день, fix — поправка
    kind = Column(String(16), nullable=False)
    # За какой день списание: по нему второе за тот же день не пройдёт
    day = Column(Date, nullable=True)
    note = Column(String(255), nullable=True)
    balance_after_kop = Column(Integer, nullable=False, default=0)
    staff_id = Column(Integer, nullable=True)

    account = relationship('Account')


class License(Base):
    """
    Выписанная лицензия для сервера клиента (единоразовая покупка,
    app/services/license.py). Хранится, чтобы можно было скачать ещё раз.
    """
    __tablename__ = 'licenses'

    id = Column(Integer, primary_key=True, autoincrement=True)
    org = Column(String(200), nullable=False)
    domain = Column(String(255), nullable=False)
    plan_name = Column(String(64), nullable=False)
    features = Column(Text, nullable=False, default='')
    max_shops = Column(Integer, nullable=True)
    updates_until = Column(Date, nullable=False)
    server_key = Column(String(64), nullable=False)
    issued_at = Column(DateTime, default=shop_now, nullable=False)
    staff_id = Column(Integer, nullable=True)
    blob = Column(Text, nullable=True)
