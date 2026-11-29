"""
Депозит заказчика (решение владельца 29.11.2026).

В долг не работаем: юрлицо вносит деньги вперёд, мы пополняем ему
депозит, и его машины обслуживаются с него. Остаток отдельно не
хранится — это сумма движений: пополнения плюс, наряды минус, возврат
по наряду плюс, вернули деньги заказчику минус. Хранимый остаток
рано или поздно разошёлся бы с тем, из чего он сложен.
"""
from sqlalchemy import Column, Integer, String, Float, DateTime

from config import Base
from utils import get_moscow_time

MOVE_TOPUP = 'topup'          # внёс деньги
MOVE_ORDER = 'order'          # списали за наряд
MOVE_REFUND = 'refund'        # вернули услугу по наряду — деньги обратно на депозит
MOVE_WITHDRAW = 'withdraw'    # отдали деньги с депозита заказчику

MOVE_TITLES = {MOVE_TOPUP: 'Пополнение', MOVE_ORDER: 'Наряд', MOVE_REFUND: 'Возврат по наряду',
               MOVE_WITHDRAW: 'Вернули заказчику'}


class DepositMove(Base):
    __tablename__ = 'deposit_moves'

    id = Column(Integer, primary_key=True, autoincrement=True)
    uid = Column(String(40), nullable=False, unique=True, index=True)
    counterparty_uid = Column(String(40), nullable=False, index=True)
    kind = Column(String(10), nullable=False)
    # Со знаком: + пришло на депозит, − ушло с него
    amount = Column(Float, nullable=False)
    # Пополнение и возврат денег: cash — через кассу ордером, noncash — по счёту
    method = Column(String(10), nullable=True)
    work_order_id = Column(Integer, nullable=True, index=True)
    # Кассовый ордер пополнения или возврата — его нельзя отменить из
    # кассы отдельно, иначе депозит разойдётся с деньгами
    cash_order_id = Column(Integer, nullable=True, index=True)
    note = Column(String(300), nullable=True)
    employee_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=get_moscow_time)
