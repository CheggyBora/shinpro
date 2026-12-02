from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, ForeignKey, Text
from sqlalchemy.orm import relationship
from config import Base
from utils import get_moscow_time

class TireStorage(Base):
    __tablename__ = 'tire_storage'
    
    id = Column(Integer, primary_key=True)
    car_number = Column(String(20), nullable=False)
    driver_license = Column(String(50))
    # Кто сдал — чтобы на складе и в Telegram было видно, чей комплект,
    # не поднимая карточку клиента
    client_id = Column(Integer, nullable=True)
    client_name = Column(String(200), nullable=True)
    client_phone = Column(String(50), nullable=True)
    vehicle_type = Column(String(20), nullable=True)
    storage_type = Column(String(50), nullable=False)
    diameter = Column(String(10), nullable=False)
    # Размер шин строками (решение владельца 02.12.2026): обычный — одна
    # «225/45 R17 ×4», разноширокий — две со своими штуками и маркой.
    # JSON, services/tire_sizes. diameter — больший из них, по нему цена
    sizes = Column(Text, nullable=True)
    brand = Column(String(100))
    damage = Column(String(500))
    wear = Column(String(100))
    comments = Column(String(1000))
    wheel_type = Column(String(20), nullable=True)
    price = Column(Float, nullable=False)
    status = Column(String(20), default='stored', nullable=False)
    work_order_id = Column(Integer, ForeignKey('work_orders.id'), nullable=True)
    accepted_date = Column(DateTime(timezone=True), default=get_moscow_time)

    # До какого числа комплект лежит по оплаченному сроку. Считается при
    # приёмке от срока из настроек, но правится руками: с человеком
    # можно договориться на другой срок, и тогда в базе должно стоять
    # то, о чём договорились, а не то, что посчиталось
    expires_at = Column(DateTime(timezone=True), nullable=True)

    released_date = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=get_moscow_time)

    # Заказ со склада (решение владельца 13.11.2026): к какой дате везут,
    # «едет» (ordered) или «приехал» (arrived) и когда. «Приехало» —
    # клиенту приходит «колёса приехали, ждём вас»
    delivery_for = Column(DateTime(timezone=True), nullable=True)
    delivery_state = Column(String(12), nullable=True)
    arrived_at = Column(DateTime(timezone=True), nullable=True)
    # Отвезти на склад после приёмки: к какому дню и отвезли ли
    # (to_send / sent). Раньше это была задача календаря — теперь всё
    # хранение на своей вкладке (решение владельца 13.11.2026)
    warehouse_due = Column(DateTime(timezone=True), nullable=True)
    warehouse_state = Column(String(12), nullable=True)
    
    work_order = relationship("WorkOrder", backref="tire_storage")
