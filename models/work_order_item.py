from sqlalchemy import Column, Integer, Float, Text, Boolean, ForeignKey, String
from sqlalchemy.orm import relationship
from config import Base

class WorkOrderItem(Base):
    __tablename__ = 'work_order_items'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    work_order_id = Column(Integer, ForeignKey('work_orders.id'), nullable=False)
    service_id = Column(Integer, ForeignKey('services.id'), nullable=False)
    quantity = Column(Integer, default=1)
    price = Column(Float, nullable=False)
    # Цена прайса на момент добавления (19.12.2026): price в наряде правят,
    # а «Контроль» показывает, где она сильно разошлась с прайсом. Пусто —
    # старая строка или прайсовой цены нет
    list_price = Column(Float, nullable=True)
    discount_percent = Column(Integer, default=0)
    comment = Column(Text, nullable=True)

    # Снимок себестоимости на момент добавления в наряд — так же, как price.
    # Когда подорожает закупка, уже закрытые наряды и начисленные
    # зарплаты не должны измениться задним числом.
    consumable_cost = Column(Float, default=0.0, nullable=False)

    # Снимок «это товар, а не работа». Снимок, а не взгляд в прайс:
    # позицию могут потом переделать из товара в услугу, и закрытые
    # наряды вместе с начисленными зарплатами от этого не должны
    # поменяться задним числом
    is_goods = Column(Boolean, default=False, nullable=False)

    # Снимок «зарплата с позиции не идёт» — по той же причине
    no_salary = Column(Boolean, default=False, nullable=False, server_default='0')

    # Скидку по этой позиции поставили вручную. Общая скидка на наряд
    # такую позицию не трогает: значение выставил человек осознанно,
    # и затирать его автоматикой нельзя.
    discount_manual = Column(Boolean, default=False, nullable=False)
    
    # На каких колёсах делали ремонт или правку: «ПЛ,ЗП». Пусто — услуга
    # колесо не спрашивает или наряд старый. См. services/wheel_service.py
    wheels = Column(String(100), nullable=True)

    # Направление строки — снимок с услуги: наряд бывает «и то и то», и
    # выручка в отчётах делится по строкам. Строке мойки назначают, кто её
    # делал: начисляется ему, а не всем на смене
    direction = Column(String(10), default='tire', server_default='tire', nullable=False)
    employee_id = Column(Integer, nullable=True)
    # Исполнители этой строки, если её делал не тот, кто в наряде
    # (решение владельца 13.11.2026): «7» или «3,4». Пусто — как в наряде
    employee_ids = Column(String(200), nullable=True)
    # Строка — принятый на хранение комплект с этим номером (04.12.2026)
    storage_id = Column(Integer, nullable=True)
    # Строка — работа у партнёра (задача календаря с этим uid): мастерам
    # не начисляется, зарплата — по правилу самой работы
    partner_task_uid = Column(String(40), nullable=True)
    # Эту услугу вернули клиенту (решение владельца 15.11.2026: возврат —
    # по услугам, галочками, а не произвольной суммой)
    refunded = Column(Boolean, default=False, nullable=False)
    # Минуты мойки на единицу строки: подставлены из прайса по классу
    # машины, в наряде их можно поменять (решение владельца 13.11.2026).
    # Пусто — строка не мойки или старый наряд: берём из прайса
    minutes = Column(Integer, nullable=True)

    work_order = relationship("WorkOrder", backref="items")
    service = relationship("Service", backref="order_items")
