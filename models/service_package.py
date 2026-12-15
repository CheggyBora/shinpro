import json

from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime

from config import Base
from utils import get_moscow_time


class ServicePackage(Base):
    """
    Комплекс (владелец 16.12.2026): одна кнопка в наряде добавляет сразу
    несколько строк — только чтобы быстрее забить наряд. Цены — из прайса,
    как будто каждую услугу добавили руками.

    Состав хранится названиями услуг: у шиномонтажа одна и та же услуга
    заведена строкой на каждый класс машин, в наряд встаёт строка его класса.
    """
    __tablename__ = 'service_packages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    direction = Column(String(10), nullable=False, default='tire')
    name = Column(String(100), nullable=False)
    # JSON: [{"name": "Съем+Установка", "qty": 4}, ...] — в этом порядке встают в наряд
    items = Column(Text, nullable=True)
    # JSON-список: диаметры ["R16", "R17"] (шиномонтаж). Пусто — для всех
    diameters = Column(Text, nullable=True)
    # JSON-список ключей классов машин. Пусто — для всех
    classes = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    # Место среди кнопок услуг — та же расстановка, что у услуг
    button_order = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=get_moscow_time)

    @staticmethod
    def _load(raw):
        try:
            value = json.loads(raw or 'null')
        except ValueError:
            return None
        return value

    @property
    def parts(self):
        rows = self._load(self.items) or []
        result = []
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict) or not str(row.get('name') or '').strip():
                continue
            try:
                qty = max(1, min(99, int(row.get('qty') or 1)))
            except (TypeError, ValueError):
                qty = 1
            result.append({'name': str(row['name']).strip(), 'qty': qty})
        return result

    def set_parts(self, parts):
        self.items = json.dumps(parts, ensure_ascii=False) if parts else None

    @property
    def diameter_list(self):
        value = self._load(self.diameters)
        return [str(v) for v in value] if isinstance(value, list) and value else None

    @property
    def class_list(self):
        value = self._load(self.classes)
        return [str(v) for v in value] if isinstance(value, list) and value else None

    def __repr__(self):
        return f'<ServicePackage {self.name}>'
