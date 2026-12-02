from sqlalchemy import Column, Integer, String, Boolean, ForeignKey, Text
from sqlalchemy.orm import relationship
from config import Base

class Car(Base):
    __tablename__ = 'cars'

    id = Column(Integer, primary_key=True, autoincrement=True)

    # Номер хранится в нормализованном виде (utils.normalize_plate):
    # верхний регистр, без пробелов, латинские буквы заменены на кириллические.
    # Иначе "а123вв777" и "A123BB777" создавали бы разные машины.
    license_plate = Column(String(50), unique=True, nullable=False, index=True)

    vehicle_type = Column(String(20))
    wheel_diameter = Column(String(10))

    # Колёса в сборе (второй комплект на своих дисках) или только шины.
    # От этого втрое отличается время работы: перекидка готовых колёс
    # против разбортовки, забортовки и балансировки каждого колеса.
    # None — ещё не выяснили.
    wheels_assembled = Column(Boolean, nullable=True)

    # Класс для прайса мойки: седан, кроссовер, джип, минивэн.
    # Спрашиваем один раз и запоминаем
    wash_class = Column(String(16), nullable=True)
    # Размер шин, что сдавали на хранение (02.12.2026): в следующий раз
    # подставится сам. JSON, как TireStorage.sizes
    tire_sizes = Column(Text, nullable=True)

    # Марка и модель (решение владельца 02.12.2026): по желанию. Добавили —
    # марка обязательна, модель нет: «BMW» можно, «BMW X6» тоже
    brand = Column(String(40), nullable=True)
    model = Column(String(60), nullable=True)

    @property
    def title(self):
        return ' '.join(x for x in (self.brand, self.model) if x)

    # Владелец машины. Один клиент может иметь несколько машин.
    # nullable=True: машину можно обслужить и без указания клиента.
    client_id = Column(Integer, ForeignKey('clients.id'), nullable=True, index=True)

    client = relationship("Client", back_populates="cars")

    def __repr__(self):
        return f"<Car #{self.id} {self.license_plate}>"
