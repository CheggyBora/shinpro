from sqlalchemy import Column, Integer, Float, String, DateTime, Boolean, Text
from config import Base
from utils import get_moscow_time

class Employee(Base):
    __tablename__ = 'employees'

    id = Column(Integer, primary_key=True)

    # Имя нужно там, где речь о деньгах человека: «Игорь — 18 400 ₽»
    # понятнее, чем «№3 — 18 400 ₽». В остальных местах — наряды,
    # чеки, смены — сотрудник по-прежнему номер: так он подписывается
    # в наряде, и менять этот порядок в цеху незачем
    name = Column(String(100), nullable=True)

    salary_percent = Column(Float, default=40.0, nullable=False)
    # Процент с услуг мойки — свой, отдельно от шиномонтажа
    wash_percent = Column(Float, default=30.0, server_default='30', nullable=False)
    # Ставка администратора — процент со всего наряда. Пока не задана — 0:
    # сколько платить администратору, решает владелец
    admin_percent = Column(Float, default=0.0, server_default='0', nullable=False)
    # Ставка с продаж магазина — продавцу и администратору, смотря что
    # выбрано в настройках
    shop_percent = Column(Float, default=0.0, server_default='0', nullable=False)
    created_at = Column(DateTime(timezone=True), default=get_moscow_time)
    is_active = Column(Boolean, default=True)

    # Категория (EmployeeRole): с каких услуг ему не начисляется.
    # Пусто — обычный мастер, начисляется со всех услуг, как раньше
    role_id = Column(Integer, nullable=True)
    # Своё поверх категории (владелец 11.12.2026): JSON {«Правка литого
    # диска»: false, «Балансировка»: true} — снять или добавить услугу
    # только этому человеку. Пусто — всё как в категории
    own_services = Column(Text, nullable=True)

    # Где работает (решение владельца 03.12.2026): 'tire', 'wash', пусто — и там,
    # и там. От этого — кого предлагать в наряде и какую ставку показывать
    place = Column(String(8), nullable=True)

    # Минимум за смену (владелец 25.12.2026): сумма за 24 часа, час — её
    # 1/24. Пусто — только сделка. min_shift_people — минимум положен, если
    # на участке было не больше стольких человек; пусто — без условия
    min_shift_pay = Column(Float, nullable=True)
    min_shift_people = Column(Integer, nullable=True)

    # ПИН для кабинета мастера на телефоне — отпечатком. Ставит
    # приёмщик по админскому PIN: «Настройки» → «Сотрудники».
    # Пусто — войти этим сотрудником на телефоне нельзя
    phone_pin_hash = Column(String(64), nullable=True)
    # Согласует работы с партнёрами: в кабинете на телефоне — переписка с
    # партнёром, его цена (решение владельца 13.11.2026)
    can_partners = Column(Boolean, default=False, nullable=False, server_default='0')
    # Создаёт и ведёт наряды с телефона (решение владельца 03.12.2026)
    can_orders = Column(Boolean, default=False, nullable=False, server_default='0')
    # Календарь в телефоне: 0 — нет, 1 — смотрит, 2 — ещё и записывает (03.12.2026)
    calendar_access = Column(Integer, default=0, nullable=False, server_default='0')

    @property
    def title(self):
        """Как называть сотрудника там, где показываем зарплату."""
        if not self.name:
            return f"№{self.id}"
        # Номер оставляем рядом: по нему сотрудник подписан в нарядах,
        # и при разборе «за что начислили» связать одно с другим надо
        # без расспросов
        return f"{self.name} (№{self.id})"
