"""
То, что сервер знает о работе цеха: записи, хранение, визиты, очередь.

Все эти таблицы — отражение базы шиномонтажа. Сервер их не выдумывает,
а получает при обмене. Исключение — заявки, пришедшие из приложения:
они рождаются здесь и ждут, пока цех их заберёт.
"""
from datetime import datetime

from sqlalchemy import (Column, Integer, String, Boolean, DateTime, Date,
                        Float, Text, ForeignKey, Index, UniqueConstraint)
from sqlalchemy.orm import relationship

from app.database import Base
from app.utils import now as shop_now

# Заявка из приложения проходит три состояния: ждёт цеха, забрана
# цехом, отклонена. Пока не забрана — клиент видит «подтверждаем».
PENDING = 'pending'
TAKEN = 'taken'
REJECTED = 'rejected'


class ShopSetting(Base):
    """
    Настройки, присланные цехом.

    Сколько времени закладывать на запись, за сколько дней вперёд пускать
    клиента записываться — всё это решает шиномонтаж, а не сервер.
    Сервер только применяет присланное, чтобы приложение и программа
    в цеху считали одинаково.
    """
    __tablename__ = 'shop_settings'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    key = Column(String(64), nullable=False, index=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=shop_now,
                        onupdate=shop_now, nullable=False)


UniqueConstraint(ShopSetting.shop_id, ShopSetting.key,
                 name='uq_shop_settings_shop_key')


class Appointment(Base):
    """
    Запись на обслуживание.

    Приходит двумя путями: из цеха (записали по телефону) или из
    приложения (клиент записался сам). Второй случай отличается тем,
    что local_id пока пуст, а sync_state — «ждёт цеха».
    """
    __tablename__ = 'appointments'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=True, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    client_id = Column(Integer, ForeignKey('clients.id'), nullable=True, index=True)
    car_id = Column(Integer, ForeignKey('cars.id'), nullable=True)

    scheduled_at = Column(DateTime, nullable=False, index=True)
    duration_minutes = Column(Integer, default=60, nullable=False)

    license_plate = Column(String(50), nullable=True, index=True)
    client_name = Column(String(200), nullable=True)
    client_phone = Column(String(20), nullable=True)

    # Колёса в сборе или россыпью: от этого считается время
    wheels_assembled = Column(Boolean, nullable=True)
    # Диаметр — чтобы по приезду наряд открылся сразу с ценами пакета
    wheel_diameter = Column(String(10), nullable=True)
    # Шиномонтаж или мойка (docs/booking_wash.md). У мойки свои посты,
    # часы и окна, и занятость считается отдельно: машина на мойке не
    # занимает пост шиномонтажа. Всё, что было до мойки, — шиномонтаж
    direction = Column(String(10), default='tire', nullable=False,
                       server_default='tire')
    # Класс машины для мойки: sedan / crossover / jeep / minivan. У
    # шиномонтажа пусто — там считают по колёсам и диаметру
    wash_class = Column(String(16), nullable=True)
    # Клиент нажал «Я на месте» — цех даст ему первый свободный пост
    on_site_at = Column(DateTime, nullable=True)
    # Цех позвал на пост: номер и когда (docs/live_queue.md)
    called_post = Column(Integer, nullable=True)
    called_at = Column(DateTime, nullable=True)
    comment = Column(Text, nullable=True)

    # Те же состояния, что в цеху: scheduled / arrived / cancelled / no_show
    status = Column(String(20), default='scheduled', nullable=False, index=True)
    source = Column(String(20), default='app', nullable=False)

    sync_state = Column(String(20), default=PENDING, nullable=False, index=True)
    reject_reason = Column(String(255), nullable=True)

    created_at = Column(DateTime, default=shop_now, nullable=False)
    updated_at = Column(DateTime, default=shop_now,
                        onupdate=shop_now, nullable=False)

    client = relationship('Client')
    car = relationship('Car')


class BookingDay(Base):
    """
    Сколько постов открыто под запись на день.

    Цех присылает это при обмене. Приложение по этим числам считает,
    какие окна показать клиенту свободными.
    """
    __tablename__ = 'booking_days'

    id = Column(Integer, primary_key=True, autoincrement=True)
    day = Column(Date, nullable=False, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)
    posts = Column(Integer, default=1, nullable=False)

    # Рабочие часы этого дня. Пусто — берём общие часы шиномонтажа
    # из настроек: своё расписание нужно редкому дню, а не каждому
    opens_at = Column(String(5), nullable=True)
    closes_at = Column(String(5), nullable=True)

    # Выходной: постов может быть сколько угодно, а цех закрыт
    is_closed = Column(Boolean, default=False, nullable=False)


class StoredSet(Base):
    """Комплект шин на хранении и заявка клиента привезти его к дате."""
    __tablename__ = 'stored_sets'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=True, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    client_id = Column(Integer, ForeignKey('clients.id'), nullable=True, index=True)
    license_plate = Column(String(50), nullable=True, index=True)
    # Телефон с приёмки: клиента с ним в базе может ещё не быть (04.12.2026)
    client_phone = Column(String(20), nullable=True)

    storage_type = Column(String(50), nullable=True)     # шины / шины с дисками
    wheel_type = Column(String(50), nullable=True)       # литые / штампованные
    diameter = Column(String(10), nullable=True)
    brand = Column(String(200), nullable=True)

    accepted_at = Column(DateTime, nullable=True)
    expires_at = Column(DateTime, nullable=True)
    status = Column(String(20), default='stored', nullable=False, index=True)

    # Заявка «привезите к этой дате». Пока цех её не забрал,
    # клиент видит «заявка отправлена»
    requested_for = Column(DateTime, nullable=True)
    request_state = Column(String(20), nullable=True, index=True)
    requested_at = Column(DateTime, nullable=True)
    # Комплект привезли со склада в цех — приёмщик нажал «Приехало»
    # (решение владельца 13.11.2026). Клиенту — «колёса приехали»
    arrived_at = Column(DateTime, nullable=True)
    # Когда выдали. По нему убираем фото колёс: через 3 месяца после выдачи
    released_at = Column(DateTime, nullable=True)

    client = relationship('Client')


class Visit(Base):
    """
    Оплаченный наряд: что делали, за сколько, кто работал.

    Одна строка — один наряд в цеху. Её читают двое, и видят разное:
    клиент в приложении — дату, услуги и рекомендации мастера; владелец
    на дашборде — ещё и деньги, расходники и зарплату.

    Двух таблиц под это нет намеренно. Наряд один, и если завести ему
    здесь две записи — «для клиента» и «для владельца», — они разойдутся
    после первого же возврата.

    Состав работ лежит и строкой (services), и позициями (items).
    Строка — для приложения: ему нужен читаемый список, а не таблица.
    Позиции — для дашборда, где по ним считают выручку по услугам.
    """
    __tablename__ = 'visits'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=True, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    client_id = Column(Integer, ForeignKey('clients.id'), nullable=True, index=True)
    license_plate = Column(String(50), nullable=True, index=True)

    visited_at = Column(DateTime, nullable=False, index=True)
    # Когда наряд создан в цеху. visited_at — когда пробит. Старые наряды,
    # пришедшие до 29.10.2026, этого не знают — пусто
    opened_at = Column(DateTime, nullable=True)
    total_amount = Column(Float, default=0.0, nullable=False)
    services = Column(Text, nullable=True)           # по услуге в строке
    recommendations = Column(Text, nullable=True)
    is_warranty = Column(Boolean, default=False, nullable=False)
    # Отзыв: отметили при оплате — когда поставили сообщение клиенту
    ask_review = Column(Boolean, nullable=True)
    # Гарантийная переделка — какого наряда цеха (выработка мастеров)
    warranty_of_local_id = Column(Integer, nullable=True)
    review_planned_at = Column(DateTime, nullable=True)
    # Клиент закрыл карточку «Оставьте отзыв» в кабинете (или нажал площадку)
    review_closed_at = Column(DateTime, nullable=True)

    # --- Для дашборда ---------------------------------------------------
    # Когда наряд последний раз менялся в цеху: оплата, возврат, удаление.
    # По этой отметке цех досылает только новое, а не всю историю каждые
    # десять минут
    changed_at = Column(DateTime, nullable=True, index=True)

    shift_local_id = Column(Integer, nullable=True, index=True)
    vehicle_type = Column(String(50), nullable=True)
    wheel_diameter = Column(String(10), nullable=True)

    payment_method = Column(String(20), nullable=True)
    # Раздельная оплата (payment_method = mixed): сколько наличными,
    # картой — остаток. У cash и card пусто
    cash_amount = Column(Float, nullable=True)
    # С депозита заказчика (payment_method = deposit): сколько списали с
    # депозита; остаток — cash_amount наличными, что не хватило — картой
    deposit_amount = Column(Float, nullable=True)
    # Свой способ оплаты (02.12.2026): название на момент оплаты («СБП»,
    # «Терминал Альфа»; у раздельной — безналичной части), комиссия банка
    # в рублях и номер операции. У старых нарядов пусто — значит «Карта»
    pay_name = Column(String(60), nullable=True)
    pay_fee = Column(Float, nullable=True)
    pay_ref = Column(String(60), nullable=True)
    # Частями (02.12.2026): ППР 3 000 + карта 2 400 — JSON [{name, kind,
    # amount, fee}]. Пусто — одним способом (или старая раздельная)
    pay_parts = Column(Text, nullable=True)
    consumables_amount = Column(Float, default=0.0, nullable=False)
    salary_base = Column(Float, default=0.0, nullable=False)

    general_discount = Column(Integer, default=0, nullable=False)
    rim_discount = Column(Integer, default=0, nullable=False)
    auto_discount = Column(Boolean, default=False, nullable=False)

    # Возврат и сторно. Деньги вычитаются из того дня, когда вернули,
    # а не когда работали: иначе вчерашняя выручка меняется задним числом
    refunded_amount = Column(Float, default=0.0, nullable=False)
    refunded_at = Column(DateTime, nullable=True, index=True)
    refund_type = Column(String(20), nullable=True)
    refund_reason = Column(String(500), nullable=True)

    # Удалённый наряд не исчезает, а помечается: в отчёты он не идёт,
    # но след того, что он был, остаётся
    is_deleted = Column(Boolean, default=False, nullable=False, index=True)

    planned_minutes = Column(Integer, default=0, nullable=False)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)

    # Направления наряда: «tire», «wash» или «tire,wash», если в одном
    # наряде и шиномонтаж, и мойка (docs/wash_dashboard.md). Деньги по
    # направлениям делятся не по этому полю, а по позициям: оно нужно
    # тому наряду, у которого позиций нет
    directions = Column(String(20), default='tire', nullable=False,
                        server_default='tire')
    # Класс машины для мойки: sedan / crossover / jeep / minivan
    wash_class = Column(String(16), nullable=True)

    client = relationship('Client')
    items = relationship('VisitItem', back_populates='visit',
                         cascade='all, delete-orphan')
    accruals = relationship('SalaryAccrual', back_populates='visit',
                            cascade='all, delete-orphan')


Index('ix_visits_client_date', Visit.client_id, Visit.visited_at)


class VisitItem(Base):
    """
    Позиция наряда: услуга, сколько раз, почём.

    Цена здесь — та, по которой продали, уже со скидкой на позицию.
    Пересчитывать её на сервере нельзя: скидку мог поставить руками
    приёмщик, и правило «10% на диски» такую цену не повторит.
    """
    __tablename__ = 'visit_items'

    id = Column(Integer, primary_key=True, autoincrement=True)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)

    # Номер строки в базе цеха: по нему позиция обновляется, а не двоится
    local_id = Column(Integer, nullable=True, index=True)

    service_name = Column(String(200), nullable=False)
    quantity = Column(Integer, default=1, nullable=False)
    unit_price = Column(Float, default=0.0, nullable=False)
    discount_percent = Column(Integer, default=0, nullable=False)
    # Цена прайса и цена в наряде до скидки (19.12.2026) — «Контроль»
    # показывает, где её сильно поправили руками. Пусто — старый наряд
    list_price = Column(Float, nullable=True)
    price = Column(Float, nullable=True)
    total = Column(Float, default=0.0, nullable=False)
    consumable_cost = Column(Float, default=0.0, nullable=False)
    comment = Column(Text, nullable=True)

    # Товар, а не работа: вентиль, грузик, грибок. Нужен отдельно от
    # допродажи, потому что это разные вопросы. Допродажа — «предложили
    # ли сверх», товар — «это наша работа или перепродажа». Вентиль и
    # то, и другое; правка диска — допродажа, но работа
    is_goods = Column(Boolean, default=False, nullable=False)

    # Основная услуга или допродажа. Приезжает из цеха вместе с позицией
    # и запоминается как было в день продажи: разметят прайс иначе —
    # прошлые наряды от этого меняться не должны, иначе сравнение
    # месяцев перестанет что-либо значить
    is_extra = Column(Boolean, default=False, nullable=False, index=True)

    # Шиномонтаж или мойка. По нему смешанный наряд делится на дашборде:
    # строки мойки — выручка мойки, остальные — шиномонтажа
    direction = Column(String(10), default='tire', nullable=False,
                       server_default='tire')
    # Кто мыл. Мойку делает один человек, и в наряде это видно по строке;
    # у шиномонтажа пусто — там работают все мастера наряда
    employee_local_id = Column(Integer, nullable=True)

    visit = relationship('Visit', back_populates='items')


class SalaryAccrual(Base):
    """
    Сколько мастер заработал на этом наряде.

    Считает цех и присылает готовым. Сервер не пересчитывает: правила
    начисления живут в одном месте, иначе дашборд и программа со
    временем начнут показывать разные суммы одному и тому же человеку.
    """
    __tablename__ = 'salary_accruals'

    id = Column(Integer, primary_key=True, autoincrement=True)
    visit_id = Column(Integer, ForeignKey('visits.id'), nullable=False, index=True)

    employee_local_id = Column(Integer, nullable=False, index=True)
    amount = Column(Float, default=0.0, nullable=False)
    accrued_at = Column(DateTime, nullable=True, index=True)

    # За шиномонтаж или за мойку. Цех делит начисление сам и присылает
    # человеку до двух строк на наряд — по строке на направление.
    # Остаток к выдаче от этого не делится: человеку платят одной суммой
    direction = Column(String(10), default='tire', nullable=False,
                       server_default='tire')

    visit = relationship('Visit', back_populates='accruals')


class SalaryPayout(Base):
    """
    Выдача зарплаты: кому, сколько, чем.

    Две дороги ведут сюда. Выдали в цеху наличными — запись приезжает
    копией при обмене. Отметил владелец перевод на карту — запись
    рождается здесь и ждёт, пока цех её заберёт: до этого остаток в
    цеху ещё не уменьшился, и честнее показать «ждёт цеха», чем делать
    вид, что деньги уже учтены.
    """
    __tablename__ = 'salary_payouts'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=True, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    employee_local_id = Column(Integer, nullable=False, index=True)
    amount = Column(Float, default=0.0, nullable=False)
    method = Column(String(20), default='cash', nullable=False)
    paid_at = Column(DateTime, nullable=True, index=True)
    comment = Column(String(500), nullable=True)
    is_advance = Column(Boolean, default=False, nullable=False)

    # shop — выдали в цеху, dashboard — отметил владелец
    source = Column(String(20), default='shop', nullable=False)

    # Для выплат, рождённых здесь: ждёт цеха, забрана, отклонена
    sync_state = Column(String(20), nullable=True, index=True)
    reject_reason = Column(String(255), nullable=True)

    created_by_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=shop_now, nullable=False)


class ShopEmployee(Base):
    """
    Сотрудник цеха.

    Имя нужно там, где речь о его деньгах: «Игорь — 18 400 ₽» читается,
    «№3 — 18 400 ₽» заставляет помнить номера. У старых сотрудников
    имени может не быть — тогда остаётся номер.
    """
    __tablename__ = 'shop_employees'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=False, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    name = Column(String(100), nullable=True)
    salary_percent = Column(Float, default=40.0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # ПИН для телефона мастера — отпечатком, как его прислал цех. Ставит
    # приёмщик в программе: «Настройки» → «Сотрудники». Пусто —
    # войти в кабинет мастера этим сотрудником нельзя
    pin_hash = Column(String(64), nullable=True)
    # Согласует работы с партнёрами: видит переписку в кабинете на
    # телефоне, пишет партнёру, принимает цену (решение владельца 13.11.2026)
    can_partners = Column(Boolean, default=False, nullable=False, server_default='0')
    # Создаёт и ведёт наряды с телефона (решение владельца 03.12.2026)
    can_orders = Column(Boolean, default=False, nullable=False, server_default='0')
    # Календарь в телефоне: 0 — нет, 1 — смотрит, 2 — ещё и записывает
    calendar_access = Column(Integer, default=0, nullable=False, server_default='0')

    @property
    def title(self):
        if not self.name:
            return f"№{self.local_id}"
        return f"{self.name} (№{self.local_id})"


class ShopShift(Base):
    """Смена цеха: когда открыли, когда закрыли, сколько начислили."""
    __tablename__ = 'shop_shifts'

    id = Column(Integer, primary_key=True, autoincrement=True)
    local_id = Column(Integer, nullable=False, index=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)

    started_at = Column(DateTime, nullable=True, index=True)
    ended_at = Column(DateTime, nullable=True)
    status = Column(String(20), default='open', nullable=False)
    open_posts = Column(Integer, default=1, nullable=False)
    total_salary = Column(Float, default=0.0, nullable=False)

    # Касса (docs/cash.md). Пусто — не считали: старая программа цеха
    # этого не шлёт. У открытой смены cash_expected — остаток сейчас
    cash_start = Column(Float, nullable=True)
    cash_expected = Column(Float, nullable=True)
    cash_counted = Column(Float, nullable=True)
    # Пересчитали минус «должно быть»: меньше нуля — недостача
    cash_diff = Column(Float, nullable=True)
    cash_diff_reason = Column(String(300), nullable=True)


class QueueSnapshot(Base):
    """
    Слепок очереди на текущий момент.

    Живая очередь — самое хрупкое место: она честна ровно настолько,
    насколько аккуратно мастера отмечают начало и конец работ. Поэтому
    храним ещё и время слепка: если цех давно не выходил на связь,
    приложение покажет «данные устарели», а не соврёт.
    """
    __tablename__ = 'queue_snapshots'

    id = Column(Integer, primary_key=True, autoincrement=True)

    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=True,
                     index=True)
    taken_at = Column(DateTime, default=shop_now, nullable=False, index=True)

    cars_in_work = Column(Integer, default=0, nullable=False)
    cars_waiting = Column(Integer, default=0, nullable=False)
    open_posts = Column(Integer, default=0, nullable=False)

    # Через сколько минут освободится ближайший пост
    free_in_minutes = Column(Integer, nullable=True)

    shift_is_open = Column(Boolean, default=False, nullable=False)


# ----------------------------------------------------------------------
# Что уникально внутри точки, а что — вообще
# ----------------------------------------------------------------------
#
# Номер наряда уникален в своём цеху, а не на всём сервере: у второй
# точки тоже есть наряд №412, и это другой наряд. Поэтому уникальность
# везде парная — точка плюс номер в её базе.

UniqueConstraint(Appointment.shop_id, Appointment.local_id,
                 name='uq_appointments_shop_local')
UniqueConstraint(BookingDay.shop_id, BookingDay.day,
                 name='uq_booking_days_shop_day')
UniqueConstraint(StoredSet.shop_id, StoredSet.local_id,
                 name='uq_stored_sets_shop_local')
UniqueConstraint(Visit.shop_id, Visit.local_id,
                 name='uq_visits_shop_local')
UniqueConstraint(SalaryPayout.shop_id, SalaryPayout.local_id,
                 name='uq_salary_payouts_shop_local')
UniqueConstraint(ShopEmployee.shop_id, ShopEmployee.local_id,
                 name='uq_shop_employees_shop_local')
UniqueConstraint(ShopShift.shop_id, ShopShift.local_id,
                 name='uq_shop_shifts_shop_local')
