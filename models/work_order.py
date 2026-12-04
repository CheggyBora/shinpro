from sqlalchemy import Column, Integer, String, Float, Boolean, DateTime, ForeignKey, Text, event, text
from sqlalchemy.orm import relationship
from config import Base
from utils import get_moscow_time

# Как заплатили. Раздельно — часть наличными, часть картой (решение
# владельца 30.10.2026): наличная часть в cash_amount, картой — остаток
PAY_CASH, PAY_CARD, PAY_MIXED = 'cash', 'card', 'mixed'
# С депозита заказчика (решение владельца 29.11.2026): deposit_amount —
# сколько списали с депозита; не хватило — остаток наличными (cash_amount)
# или картой (что не наличными и не с депозита)
PAY_DEPOSIT = 'deposit'


def _rub(value):
    return f"{value:,.0f}".replace(',', ' ') + ' ₽'


def load_parts(value):
    """
    Части раздельной оплаты (02.12.2026): [{'id', 'name', 'kind', 'amount',
    'fee', 'ref'}] — «ППР 3 000 + Карта 2 400». Пусто — старая раздельная
    (наличные + один безнал) или оплата одним способом.
    """
    if not value:
        return []
    import json
    try:
        rows = json.loads(value)
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get('name')] if isinstance(rows, list) else []


def payment_title(method, total, cash_amount=None, deposit_amount=None, pay_name=None, parts=None):
    """
    «Наличные», «Карта», «Наличные 2 000 ₽ + карта 3 400 ₽» или «С депозита».
    pay_name — свой способ оплаты (02.12.2026): «СБП», «Терминал Альфа» — вместо «карта».
    parts — части раздельной оплаты: «ППР 3 000 ₽ + Карта 2 400 ₽».
    """
    other = (pay_name or '').strip()
    if method in (PAY_MIXED, PAY_CARD) and parts:
        return ' + '.join(f"{p['name']} {_rub(float(p.get('amount') or 0))}" for p in parts)
    if method == PAY_MIXED:
        cash = float(cash_amount or 0)
        return f"Наличные {_rub(cash)} + {other or 'карта'} {_rub(float(total or 0) - cash)}"
    if method == PAY_DEPOSIT:
        deposit = float(deposit_amount if deposit_amount is not None else total or 0)
        cash = float(cash_amount or 0)
        card = round(float(total or 0) - deposit - cash, 2)
        parts = [f"С депозита {_rub(deposit)}"]
        if cash > 0:
            parts.append(f"наличные {_rub(cash)}")
        if card > 0:
            parts.append(f"{other or 'карта'} {_rub(card)}")
        return ' + '.join(parts) if len(parts) > 1 else 'С депозита'
    if method == PAY_CASH:
        return other or 'Наличные'
    return other or 'Карта'


class WorkOrder(Base):
    __tablename__ = 'work_orders'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    car_id = Column(Integer, ForeignKey('cars.id'), nullable=False)
    client_id = Column(Integer, ForeignKey('clients.id'), nullable=True)
    shift_id = Column(Integer, ForeignKey('shifts.id'), nullable=True)
    wheel_diameter = Column(String(10), nullable=False)
    vehicle_type = Column(String(50), default='car')
    auto_discount = Column(Boolean, default=False)
    # Скидка клиента, %, на момент, когда его вписали (services/client_discount.py)
    client_discount = Column(Integer, nullable=True)
    general_discount = Column(Integer, default=0)
    rim_discount = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=get_moscow_time)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    payment_method = Column(String(20), nullable=True)
    total_amount = Column(Float, default=0.0)
    # Раздельная оплата: сколько из total_amount дали наличными. У
    # «cash» и «card» пусто — там всё одним способом
    cash_amount = Column(Float, nullable=True)
    status = Column(String(20), default='draft')
    employee_ids = Column(String(200), nullable=True)
    # Мойщики машины (решение владельца 09.11.2026): мойку делят они, как
    # мастера шиномонтаж, — каждому по его проценту мойки ÷ сколько их
    wash_employee_ids = Column(String(200), nullable=True)
    # Администратор наряда по направлениям: «tire:5,wash:6,shop:5». Двое
    # и больше на смене — процент получает выбранный, а не делят пополам
    # (решение владельца 13.11.2026). Один на смене — пусто, он сам
    admin_ids = Column(String(100), nullable=True)
    # Предложить клиенту оставить отзыв — галочка при оплате (решение
    # владельца 13.11.2026). Сервер пришлёт ему ссылки на карты и сайт
    ask_review = Column(Boolean, nullable=True)
    # Заказчик-юрлицо (контрагент), чья машина: его скидка в наряде,
    # оплата с его депозита (решение владельца 29.11.2026). party_discount
    # — скидка заказчика на момент выбора: потом её поменяют в карточке,
    # а наряд должен остаться таким, каким его посчитали
    counterparty_uid = Column(String(40), nullable=True, index=True)
    party_discount = Column(Integer, nullable=True)
    # Свой способ оплаты (02.12.2026): название на момент оплаты, комиссия
    # банка в рублях, номер операции/чека терминала, чей способ (services/payment_methods)
    pay_name = Column(String(60), nullable=True)
    pay_fee = Column(Float, nullable=True)
    pay_ref = Column(String(60), nullable=True)
    pay_method_id = Column(String(20), nullable=True)
    # Раздельная оплата частями любыми способами (02.12.2026): JSON,
    # [{id, name, kind, amount, fee, ref}]. Наличная часть — ещё и в
    # cash_amount (касса смены, возвраты считают по нему)
    pay_parts = Column(Text, nullable=True)
    deposit_amount = Column(Float, nullable=True)
    # Сколько из возвращённого ушло обратно на депозит
    refunded_deposit = Column(Float, default=0.0)
    recommendations = Column(Text, nullable=True)
    
    # Плановое время работ в минутах. Меняется ТОЛЬКО по кнопке
    # «Сохранить наряд»: пока мастер прикидывает стоимость и добавляет
    # услуги для обсуждения с клиентом, время в очереди не должно скакать.
    planned_minutes = Column(Integer, default=0)

    # Колонка on_queue_post (пост онлайн-очереди) была здесь до отмены
    # той очереди. В старых базах она осталась, но всегда с DEFAULT 0 —
    # и от create_all, и от add_missing_columns, — поэтому наряды, где
    # её больше нет, SQLite записывает без ошибок

    # Когда сказали клиенту, что машина готова. Нужно, чтобы приёмщик
    # видел: уже позвали или ещё нет. Иначе в запарке клиента зовут
    # дважды или не зовут вовсе — каждый думает, что это сделал другой
    client_told_at = Column(DateTime(timezone=True), nullable=True)

    # На каком посту стоит машина (1, 2, 3…). По нему программа знает,
    # какие посты заняты и когда освободятся, и раздаёт их записи и
    # живой очереди. Пусто — старые наряды и наряды без поста
    post_number = Column(Integer, nullable=True)

    # На что приехал человек: «tire», «wash» или «tire,wash». Каждое
    # направление занимает свой пост: шиномонтаж — post_number, мойка —
    # wash_post_number. Класс машины — для цены мойки
    directions = Column(String(20), default='tire', server_default='tire', nullable=False)
    wash_post_number = Column(Integer, nullable=True)
    # Время на посту мойки (решения владельца 13–27.11.2026): отсчёт с
    # «Сохранить», когда выбраны пост, услуги и мойщики; «Готово» — пост
    # свободен, наряд ждёт оплаты. Оплата без «Готово» ставит его сама
    wash_started_at = Column(DateTime(timezone=True), nullable=True)
    wash_done_at = Column(DateTime(timezone=True), nullable=True)
    wash_class = Column(String(16), nullable=True)
    # Обложка: снимок машины с телефона при приезде (docs/order_photo.md).
    # Имя файла в папке photos/covers рядом с базой
    cover_path = Column(String(200), nullable=True)

    # Время пакета, с которым машина пришла из очереди или записи:
    # на дисках 30 минут, только шины — час (настройки booking_minutes_*).
    # Плановое время наряда не меньше пакета, даже если у услуг в прайсе
    # длительность не заполнена
    package_minutes = Column(Integer, nullable=True)

    # Фактическое время: нужно, чтобы уточнять нормативы по реальным данным
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    # Пауза: ждём деталь, клиент уехал за деньгами. Пост занят,
    # но работа не идёт — это время не должно портить статистику.
    paused_at = Column(DateTime(timezone=True), nullable=True)
    paused_minutes = Column(Integer, default=0)

    # Расходники и база для зарплаты — сохраняются в момент оплаты,
    # чтобы через полгода можно было объяснить механику, откуда взялась
    # цифра в его начислении
    consumables_amount = Column(Float, default=0.0)
    salary_base = Column(Float, default=0.0)

    # Возврат денег клиенту или сторно кассовой ошибки.
    # Наряд при этом НЕ удаляется: он был, работа выполнялась,
    # и в истории это должно остаться видно.
    refunded_amount = Column(Float, default=0.0)
    refunded_at = Column(DateTime(timezone=True), nullable=True)
    refund_reason = Column(String(500), nullable=True)
    refund_type = Column(String(20), nullable=True)  # refund | reversal
    # Сколько из возвращённого отдали наличными, из кассы. У раздельной
    # оплаты наличными нельзя вернуть больше, чем ими заплатили
    refunded_cash = Column(Float, default=0.0)

    # Гарантийная переделка — отдельный наряд на ту же машину, услуги в
    # нём по 0 ₽ (решение владельца 26.10.2026). Товары — по цене: вентиль
    # при переделке ставят новый. В отчётах виден, сколько было переделок
    is_warranty = Column(Boolean, default=False)
    # По какому наряду переделка и почему
    warranty_of_id = Column(Integer, nullable=True)
    warranty_reason = Column(String(500), nullable=True)

    is_deleted = Column(Boolean, default=False)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    deleted_reason = Column(String(500), nullable=True)
    
    @property
    def cash_part(self):
        """Сколько по наряду пришло наличными — столько ушло в кассу."""
        total = float(self.total_amount or 0)
        if self.payment_method == PAY_CASH:
            return total
        if self.payment_method in (PAY_MIXED, PAY_DEPOSIT):
            return round(min(total, float(self.cash_amount or 0)), 2)
        return 0.0

    @property
    def deposit_part(self):
        """Сколько списали с депозита заказчика — в кассу не идёт, на карту тоже."""
        if self.payment_method != PAY_DEPOSIT:
            return 0.0
        return round(float(self.deposit_amount or 0), 2)

    @property
    def card_part(self):
        return round(float(self.total_amount or 0) - self.cash_part - self.deposit_part, 2)

    @property
    def parts(self):
        return load_parts(self.pay_parts) if self.payment_method in (PAY_MIXED, PAY_CARD) else []

    @property
    def noncash_ways(self):
        """
        Безнал наряда по способам: [('ППР', 3000), ('Карта', 2400)] — для
        отчётов и сводки смены. Одним способом — [('СБП', сумма)].
        """
        parts = [(p['name'], round(float(p.get('amount') or 0), 2)) for p in self.parts if p.get('kind') != 'cash']
        if parts:
            return [(name, amount) for name, amount in parts if amount > 0.004]
        card = self.card_part
        return [((self.pay_name or 'Карта').strip() or 'Карта', card)] if card > 0.004 else []

    @property
    def payment_title(self):
        return payment_title(self.payment_method, self.total_amount, self.cash_amount,
                             self.deposit_amount, self.pay_name, self.parts)

    car = relationship("Car", backref="work_orders")
    client = relationship("Client", backref="work_orders")


@event.listens_for(WorkOrder, 'before_insert')
def _never_reuse_number(mapper, connection, order):
    """
    Номер удалённого наряда второй раз не выдаём (04.12.2026). SQLite после
    удаления последней записи отдаёт её номер следующей — и новый наряд
    получал обложку, фото и переписку удалённого: они лежат на сервере по
    номеру. Удаления записаны в журнале действий — по нему и считаем.
    """
    if order.id is not None:
        return
    top = connection.scalar(text('SELECT MAX(id) FROM work_orders')) or 0
    used = connection.scalar(text("SELECT MAX(entity_id) FROM audit_log WHERE entity_type = 'work_order'")) or 0
    if used > top:
        # Два наряда одной записью: второй ещё не видит первого в базе
        order.id = max(used, connection.info.get('order_number', 0) if connection.info.get('order_after') == used else 0) + 1
        connection.info['order_after'], connection.info['order_number'] = used, order.id
