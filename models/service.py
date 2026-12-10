import json

from sqlalchemy import Column, Integer, String, Float, Boolean, Text
from config import Base

# Классы мойки из коробки: у них свои колонки; у заведённых владельцем — class_prices
BUILTIN_WASH = ('sedan', 'crossover', 'jeep', 'minivan')

class Service(Base):
    __tablename__ = 'services'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(200), nullable=False)
    vehicle_type = Column(String(50), default='car')
    price_r13 = Column(Float, default=0.0)
    price_r14 = Column(Float, default=0.0)
    price_r15 = Column(Float, default=0.0)
    price_r16 = Column(Float, default=0.0)
    price_r17 = Column(Float, default=0.0)
    price_r18 = Column(Float, default=0.0)
    price_r19 = Column(Float, default=0.0)
    price_r20 = Column(Float, default=0.0)
    price_r21 = Column(Float, default=0.0)
    price_r22 = Column(Float, default=0.0)
    price_r23 = Column(Float, default=0.0)
    price_r24 = Column(Float, default=0.0)

    # Направление: шиномонтаж или мойка (services/directions.py). У мойки
    # цена зависит не от диаметра, а от класса машины
    direction = Column(String(10), default='tire', server_default='tire', nullable=False)
    price_sedan = Column(Float, default=0.0)
    price_crossover = Column(Float, default=0.0)
    price_jeep = Column(Float, default=0.0)
    price_minivan = Column(Float, default=0.0)
    # Время мойки по классу машины, минуты — как цена (решение владельца
    # 13.11.2026). В наряде подставляется в строку, там его можно поменять
    minutes_sedan = Column(Integer, default=0, nullable=False, server_default='0')
    minutes_crossover = Column(Integer, default=0, nullable=False, server_default='0')
    minutes_jeep = Column(Integer, default=0, nullable=False, server_default='0')
    minutes_minivan = Column(Integer, default=0, nullable=False, server_default='0')
    # Цены и минуты мойки у своих классов машин (решение владельца 03.12.2026):
    # {"ключ класса": [цена, минуты]} — services/vehicle_classes.py
    class_prices = Column(Text, nullable=True)
    # Цвет услуги на графике постов мойки: «#2563eb». Пусто — по номеру
    color = Column(String(9), nullable=True)

    # Группа в прайсе и в наряде: «Мойка», «Детейлинг» — у второго
    # направления, которое можно назвать по-своему (01.12.2026)
    group_name = Column(String(60), nullable=True)

    # Место кнопки в сетке наряда (перетаскивают в настройках, 04.12.2026);
    # пусто — порядок не меняли, services/service_layout.py
    button_order = Column(Integer, nullable=True)

    is_active = Column(Boolean, default=True)
    # Удалена насовсем, но по ней были наряды: в прайсе и «Скрытых» её нет,
    # в старых нарядах — есть (services/catalog.py, решение 29.11.2026)
    is_deleted = Column(Boolean, default=False, nullable=False, server_default='0')
    editable_price = Column(Boolean, default=False)

    # Себестоимость расходников на ЕДИНИЦУ услуги: грибок, жгут, вентиль,
    # грузики. Вычитается из суммы наряда до расчёта зарплаты, чтобы механик
    # получал процент с работы, а не с материалов.
    # Ноль по умолчанию: пока значения не заполнены, зарплата считается
    # ровно так же, как считалась раньше.
    consumable_cost = Column(Float, default=0.0, nullable=False)

    # Сколько минут занимает услуга на одно выполнение. Нужно, чтобы
    # оценивать время в живой очереди и при записи.
    # От диаметра колеса не зависит.
    duration_minutes = Column(Integer, default=0, nullable=False)

    # Основная услуга или допродажа. Основное — то, ради чего человек
    # приехал: перекидка, шиномонтаж, балансировка. Доп — то, что
    # продали сверх: ремонт прокола, правка диска, хранение, азот.
    #
    # Деление нужно не для учёта, а для управления: по доле допов видно,
    # предлагают мастера что-то сверх или просто крутят колёса. Само по
    # себе оно ни на что не влияет — ни на цену, ни на зарплату.
    #
    # По умолчанию всё основное: пока владелец не разметил прайс,
    # выдумывать за него, что считать допродажей, нельзя.
    is_extra = Column(Boolean, default=False, nullable=False)

    # Товар, а не работа: вентиль, грузик, грибок, жгут. Продаётся
    # позицией в наряде так же, как услуга, но мастер его не делал —
    # значит, процент с него не начисляется. Себестоимость тут не
    # «расходник внутри работы», а закупочная цена самого товара.
    is_goods = Column(Boolean, default=False, nullable=False)
    # С этой позиции зарплата не идёт никому: вентиль под датчик сам и есть
    # расходник (решение владельца 03.12.2026)
    no_salary = Column(Boolean, default=False, nullable=False, server_default='0')
    # Отдельной строкой в сводке смены: утилизация, аргон — всегда видно,
    # было или нет (решение владельца 10.12.2026)
    report_line = Column(Boolean, default=False, nullable=False, server_default='0')
    # Работа у партнёра — своя строка прайса, в прайсе и на кнопках её
    # не видно (решение владельца 13.11.2026)
    is_partner = Column(Boolean, default=False, nullable=False, server_default='0')
    # «Своя позиция» наряда: название и сумму вписали руками (решение
    # владельца 29.11.2026). Строка живёт только в своём наряде — в прайсе,
    # в скрытых и на кнопках её нет
    is_custom = Column(Boolean, default=False, nullable=False, server_default='0')

    # Единая цена, не зависящая от диаметра. У вентиля и грузика нет
    # цены «под R17»: они стоят столько, сколько стоят. Пусто —
    # значит цена берётся по диаметру, как у обычной услуги.
    flat_price = Column(Float, nullable=True)

    # Закупочная цена товара. Нужна для наценки в отчётах: выручка с
    # перепродажи без закупки — это не прибыль, а оборот.
    purchase_price = Column(Float, default=0.0, nullable=False)

    # В чём считаем: штуки, комплекты, метры
    unit = Column(String(16), default='шт', nullable=False)

    # Наибольшая скидка, допустимая для этой услуги, в процентах.
    # Ограничивает и ручную скидку по позиции, и общую скидку на наряд:
    # иначе смысл ограничения теряется.
    # 100 по умолчанию — то есть без ограничений, пока не задали своё.
    max_discount_percent = Column(Integer, default=100, nullable=False)

    # ------------------------------------------------------------------
    # Мойка: цена и минуты по классу машины
    # ------------------------------------------------------------------

    def _class_prices(self):
        try:
            value = json.loads(self.class_prices or '{}')
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    def wash_price(self, wash_class):
        if wash_class in BUILTIN_WASH:
            return float(getattr(self, f'price_{wash_class}') or 0)
        return float((self._class_prices().get(wash_class or '') or [0, 0])[0] or 0)

    def wash_minutes(self, wash_class):
        if wash_class in BUILTIN_WASH:
            return int(getattr(self, f'minutes_{wash_class}') or 0)
        return int((self._class_prices().get(wash_class or '') or [0, 0])[1] or 0)

    def set_wash(self, wash_class, price, minutes):
        if wash_class in BUILTIN_WASH:
            setattr(self, f'price_{wash_class}', price)
            setattr(self, f'minutes_{wash_class}', minutes)
            return
        values = self._class_prices()
        values[wash_class] = [price, minutes]
        self.class_prices = json.dumps(values)
