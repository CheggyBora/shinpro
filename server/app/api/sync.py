"""
Работа программы в цеху с сервером.

Делится не «база локально или на сервере», а по данным:

    живёт только в цеху   наряды, оплата, зарплата, смены, прайс,
                          расходники, печать, отчёты, клиенты, хранение

    живёт только здесь    запись и посты под запись

    уходит копией наверх  клиенты, машины, история визитов,
                          хранение, очередь

Запись — единственное, что клиент и цех меняют оба. Поэтому она живёт
в одном месте, и оба к ней обращаются: и приложение, и программа цеха.
Двух копий нет — значит, нечему и разойтись. Цена решения: без интернета
записать нельзя, и это осознанный выбор.

Всё остальное цех делает без интернета вообще: наряды, оплата и печать
чеков работают, даже когда связи нет неделю.

Закрыто отдельным ключом: программа цеха видит всю базу целиком,
и путать этот доступ с клиентским входом нельзя.
"""
import re
from datetime import datetime, timedelta, time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (Client, Car, Appointment, BookingDay, StoredSet,
                        Visit, VisitItem, SalaryAccrual, SalaryPayout,
                        ShopEmployee, ShopShift, QueueSnapshot, Shop,
                        PENDING, TAKEN, REJECTED, KIND_READY, KIND_STATUS)
from app.security import require_sync_key
from app.services import shop_settings
from app.services import cash as cash_service
from app.models.photo import MasterDevice, OpenOrder, OrderPhoto
from app.services.booking_service import (BookingService, SLOT_TAKEN, WASH,
                                           clean_direction, clean_wash_class, wash_classes)
from app.utils import normalize_phone, normalize_plate, normalize_email, now as shop_now

router = APIRouter(prefix='/sync', tags=['Обмен с цехом'])

# Точка, предъявившая ключ обмена. Она же — единственное, что этот
# запрос имеет право видеть и менять
Mine = Depends(require_sync_key)


# ----------------------------------------------------------------------
# Что цех присылает наверх
# ----------------------------------------------------------------------

class ClientIn(BaseModel):
    local_id: int
    # У клиента, записанного в цеху по имени, телефона нет. Обязательный
    # телефон отклонял весь обмен целиком (ревью 26.10.2026) — такого
    # клиента просто пропускаем ниже
    phone: Optional[str] = None
    name: Optional[str] = None
    # Второй номер из карточки (11.12.2026)
    phone2: Optional[str] = None


class CarIn(BaseModel):
    local_id: int
    license_plate: str
    client_local_id: Optional[int] = None
    vehicle_type: Optional[str] = None
    wheel_diameter: Optional[str] = None
    wheels_assembled: Optional[bool] = None


class AppointmentIn(BaseModel):
    local_id: int
    scheduled_at: datetime
    duration_minutes: int = 60
    license_plate: Optional[str] = None
    client_local_id: Optional[int] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    wheels_assembled: Optional[bool] = None
    status: str = 'scheduled'
    source: str = 'phone'
    comment: Optional[str] = None


class VisitItemIn(BaseModel):
    local_id: Optional[int] = None
    service_name: str
    quantity: int = 1
    unit_price: float = 0.0
    discount_percent: int = 0
    # Цена прайса и цена в наряде до скидки — для «Контроля» (19.12.2026)
    list_price: Optional[float] = None
    price: Optional[float] = None
    total: float = 0.0
    consumable_cost: float = 0.0
    comment: Optional[str] = None

    # Старая программа цеха этих полей не шлёт — считаем всё основной
    # работой, пока она не обновится
    is_extra: bool = False
    is_goods: bool = False

    # Шиномонтаж или мойка и кто мыл (docs/wash_dashboard.md). Старая
    # программа не шлёт — значит, шиномонтаж
    direction: Optional[str] = 'tire'
    employee_local_id: Optional[int] = None


class AccrualIn(BaseModel):
    employee_local_id: int
    amount: float = 0.0
    accrued_at: Optional[datetime] = None
    # Новая программа делит начисление человека по направлениям и шлёт
    # до двух строк на наряд. Старая шлёт одну — она вся шиномонтаж
    direction: Optional[str] = 'tire'


class VisitIn(BaseModel):
    local_id: int
    client_local_id: Optional[int] = None
    license_plate: Optional[str] = None
    visited_at: datetime
    opened_at: Optional[datetime] = None
    total_amount: float = 0.0
    services: Optional[str] = None
    recommendations: Optional[str] = None
    is_warranty: bool = False
    # Предложить отзыв — галочка при оплате (13.11.2026)
    ask_review: Optional[bool] = None
    warranty_of_local_id: Optional[int] = None

    # Деньги и работа — для дашборда. Приложению клиента это не отдаётся
    changed_at: Optional[datetime] = None
    shift_local_id: Optional[int] = None
    vehicle_type: Optional[str] = None
    wheel_diameter: Optional[str] = None
    payment_method: Optional[str] = None
    cash_amount: Optional[float] = None
    deposit_amount: Optional[float] = None
    # Свой способ оплаты (02.12.2026): старая программа не шлёт — пусто
    pay_name: Optional[str] = None
    pay_fee: Optional[float] = None
    pay_ref: Optional[str] = None
    # Частями (02.12.2026): [{name, kind, amount, fee}]
    pay_parts: Optional[List[dict]] = None
    consumables_amount: float = 0.0
    salary_base: float = 0.0
    general_discount: int = 0
    rim_discount: int = 0
    auto_discount: bool = False
    refunded_amount: float = 0.0
    refunded_at: Optional[datetime] = None
    refund_type: Optional[str] = None
    refund_reason: Optional[str] = None
    is_deleted: bool = False
    planned_minutes: int = 0
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    # «tire», «wash» или «tire,wash»; класс машины — для мойки
    directions: Optional[str] = 'tire'
    wash_class: Optional[str] = None

    items: List[VisitItemIn] = []
    accruals: List[AccrualIn] = []


class EmployeeIn(BaseModel):
    local_id: int
    name: Optional[str] = None
    salary_percent: float = 40.0
    is_active: bool = True
    # ПИН для телефона мастера — отпечатком. Старая программа не шлёт:
    # тогда ПИН на сервере не трогаем
    pin_hash: Optional[str] = None
    # Согласует работы с партнёрами (13.11.2026). Старая программа не шлёт
    can_partners: Optional[bool] = None
    # Наряды с телефона (03.12.2026)
    can_orders: Optional[bool] = None
    calendar_access: Optional[int] = None


class PayoutIn(BaseModel):
    local_id: int
    employee_local_id: int
    amount: float = 0.0
    method: str = 'cash'
    paid_at: Optional[datetime] = None
    comment: Optional[str] = None
    is_advance: bool = False
    source: str = 'shop'
    # Отменили в цеху — с сервера выдачу убираем (старый цех не шлёт)
    cancelled: bool = False
    # Выдача из дашборда: её номер на сервере. По нему узнаём свою же
    # запись, даже если подтверждение цеха потерялось по дороге
    server_id: Optional[int] = None


class ShiftIn(BaseModel):
    local_id: int
    started_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    status: str = 'open'
    open_posts: int = 1
    total_salary: float = 0.0

    # Касса (docs/cash.md). Старая программа не шлёт — поля не трогаем.
    # Any, а не float: кривое число в одной смене не должно ронять весь
    # обмен, его чистит services/cash.py
    cash_start: Any = None
    cash_expected: Any = None
    cash_counted: Any = None
    cash_diff: Any = None
    cash_diff_reason: Any = None


class StorageIn(BaseModel):
    local_id: int
    client_local_id: Optional[int] = None
    client_phone: Optional[str] = None
    license_plate: Optional[str] = None
    storage_type: Optional[str] = None
    wheel_type: Optional[str] = None
    diameter: Optional[str] = None
    brand: Optional[str] = None
    accepted_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    status: str = 'stored'
    # Привезли со склада («Приехало» в цеху). Старая программа не шлёт
    arrived_at: Optional[datetime] = None
    # Когда выдали — по нему убираем фото колёс хранения
    released_at: Optional[datetime] = None


class OpenCarIn(BaseModel):
    local_id: int
    license_plate: str
    state: str = 'waiting'
    started_at: Optional[datetime] = None

    # Старая программа цеха этого не шлёт — тогда время работ неизвестно.
    # Прежнее поле on_queue_post (пост онлайн-очереди) старые версии ещё
    # присылают: лишнее pydantic молча отбрасывает
    planned_minutes: int = 0

    # Для кабинета мастера: чьи машины и что с ними делают. Старая
    # программа не шлёт — тогда «мои» не выделяются
    masters: Optional[str] = None
    car: Optional[str] = None
    client_name: Optional[str] = None
    wheel_diameter: Optional[str] = None
    wash_class: Optional[str] = None
    directions: Optional[str] = None
    services: Optional[str] = None
    post: Optional[int] = None
    finished_at: Optional[datetime] = None
    told_at: Optional[datetime] = None


class ServiceIn(BaseModel):
    """Строка прайса: мастер предлагает работу по этим ценам."""
    local_id: int
    name: str
    direction: str = 'tire'
    # {"R16": 650, "sedan": 500} — по радиусам и классам мойки
    prices: Dict[str, float] = {}
    editable: bool = False


class QueueIn(BaseModel):
    cars_in_work: int = 0
    cars_waiting: int = 0
    open_posts: int = 0
    free_in_minutes: Optional[int] = None
    shift_is_open: bool = False

    # Сами машины, а не только их число. Нужны телефону мастера: он
    # тыкает в свою машину вместо того, чтобы набирать госномер.
    # Старая программа цеха их не шлёт — тогда список просто пуст
    cars: List[OpenCarIn] = []


class PushIn(BaseModel):
    clients: List[ClientIn] = []
    cars: List[CarIn] = []
    visits: List[VisitIn] = []
    employees: List[EmployeeIn] = []
    shifts: List[ShiftIn] = []
    payouts: List[PayoutIn] = []
    storage: List[StorageIn] = []
    queue: Optional[QueueIn] = None

    # Кассовые ордера, изменённые с прошлого обмена (docs/cash.md).
    # Словари, а не строгая модель: кривой ордер пропускается, а не
    # роняет весь обмен. Старая программа не шлёт — пусто
    cash_orders: List[Any] = []
    settings: dict = {}

    # Прайс целиком (кабинет мастера). Пусто — прайс не трогаем:
    # старая программа его не шлёт
    services: Optional[List[ServiceIn]] = None

    # Когда каждую настройку поменяли в цеху. Старая версия программы
    # этого не присылает — тогда её значения принимаются как раньше,
    # без разбора, кто был позже
    settings_changed_at: Dict[str, datetime] = {}


class SettingOut(BaseModel):
    key: str
    value: Optional[str] = None
    changed_at: datetime


class PushOut(BaseModel):
    clients: int = 0
    cars: int = 0
    visits: int = 0
    employees: int = 0
    shifts: int = 0
    payouts: int = 0
    storage: int = 0
    queue: bool = False
    settings: int = 0
    cash_orders: int = 0
    # uid ордеров, которые понять не удалось: вид, сумма или uid кривые
    cash_rejected: List[str] = []

    # Настройки, которые владелец поменял из дашборда позже, чем цех у
    # себя. Цех их принимает: иначе правка из дашборда жила бы до
    # первого обмена и молча исчезала
    from_server: List[SettingOut] = []

    # Люди из «Доступа», которым отмечены отчёты: {отчёт: [ники]}. Цех
    # шлёт им сводку по смене, склад и покраску вдобавок к своим чатам
    staff_reports: dict = {}

    # Тариф организации (30.11.2026): что открыто в программе цеха.
    # {name, features: [...], own, state, state_title, balance, until}
    plan: dict = {}
    # Входы по звонку за месяц — показать рядом с ключом flashcall (30.11.2026)
    calls: dict = {}

    # Бот организации на сервере (решение владельца 13.11.2026): цех берёт
    # его токен и список людей отсюда и сам телеграм не опрашивает —
    # {'username', 'token'} или пусто, если бот не на сервере
    org_bot: dict = {}
    telegram_people: List[dict] = []

    # Свой бренд в программе (02.12.2026): {'own', 'name', 'logo': версия}.
    # Выключен — {'own': False}: программа вернёт значок «Заезда»
    brand: dict = {}


# ----------------------------------------------------------------------
# Что цех забирает вниз
# ----------------------------------------------------------------------

class NewAppointmentOut(BaseModel):
    """Заявка клиента, которую цех ещё не забрал."""
    server_id: int
    local_id: Optional[int] = None
    scheduled_at: datetime
    duration_minutes: int
    license_plate: Optional[str] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    wheels_assembled: Optional[bool] = None
    status: str
    comment: Optional[str] = None


class StorageRequestOut(BaseModel):
    server_id: int
    storage_local_id: Optional[int] = None
    license_plate: Optional[str] = None
    requested_for: Optional[datetime] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None


class PullOut(BaseModel):
    appointments: List[NewAppointmentOut] = []
    storage_requests: List[StorageRequestOut] = []


class AckAppointment(BaseModel):
    server_id: int
    # Номер, который запись получила в базе цеха
    local_id: Optional[int] = None
    accepted: bool = True
    reason: Optional[str] = None


class AckStorage(BaseModel):
    server_id: int
    accepted: bool = True
    reason: Optional[str] = None


class AckIn(BaseModel):
    appointments: List[AckAppointment] = []
    storage_requests: List[AckStorage] = []


# ----------------------------------------------------------------------
# Наверх
# ----------------------------------------------------------------------

def _client_by_local_id(db, local_id, cache, shop):
    """Клиент по номеру строки в базе ЭТОЙ точки (models/links.py)."""
    if local_id is None:
        return None
    if local_id in cache:
        return cache[local_id]

    from app.models import ShopClient
    link = db.query(ShopClient).filter(ShopClient.shop_id == shop.id,
                                       ShopClient.local_id == local_id).first()
    row = db.get(Client, link.client_id) if link is not None else None
    cache[local_id] = row
    return row


def _link(db, model, shop, local_id, field, target_id):
    """Запомнить: номер строки этой точки — вот эта запись сервера."""
    link = db.query(model).filter(model.shop_id == shop.id,
                                  model.local_id == local_id).first()
    if link is None:
        link = model(shop_id=shop.id, local_id=local_id)
        db.add(link)
    setattr(link, field, target_id)


def _direction(value):
    """
    Направление строки наряда или начисления: «tire» или «wash».

    Здесь, в отличие от записи, непонятное — шиномонтаж: наряд уже
    оплачен, и отказаться его принять из-за опечатки значило бы потерять
    деньги на дашборде. Шиномонтаж — то, чем было всё до мойки.
    """
    # Магазин (08.11.2026) — строки и начисления с продаж: в записи его
    # нет, поэтому общий clean_direction его не знает
    if (value or '').strip().lower() == 'shop':
        return 'shop'
    return clean_direction(value) or 'tire'


def _directions(value):
    """«tire», «wash» или «tire,wash» — всегда в этом порядке, без мусора."""
    found = {clean_direction(part) for part in (value or '').split(',')
             if part.strip()}
    found.discard(None)
    ordered = [name for name in ('tire', WASH) if name in found]
    return ','.join(ordered) or 'tire'


def save_open_cars(db, shop, cars):
    """Машины, которые сейчас в цеху, — списком целиком."""
    # Список машин заменяем целиком: это снимок на момент обмена,
    # и уехавшая машина не должна висеть в телефоне до вечера
    db.query(OpenOrder).filter(OpenOrder.shop_id == shop.id).delete()
    for car in cars:
        plate = normalize_plate(car.license_plate)
        if not plate:
            continue
        db.add(OpenOrder(
            shop_id=shop.id,
            local_id=car.local_id,
            license_plate=plate,
            state=car.state if car.state in ('work', 'waiting') else 'waiting',
            started_at=car.started_at,
            planned_minutes=max(0, car.planned_minutes),
            updated_at=shop_now(),
            masters=(car.masters or '')[:200] or None,
            car=(car.car or '')[:120] or None,
            client_name=(car.client_name or '')[:200] or None,
            wheel_diameter=(car.wheel_diameter or '')[:10] or None,
            wash_class=(car.wash_class or '')[:16] or None,
            directions=(car.directions or '')[:20] or None,
            services=car.services or None,
            post=car.post,
            finished_at=car.finished_at,
            told_at=car.told_at))


@router.post('/push', response_model=PushOut, summary='Цех отдаёт свои данные')
def push(payload: PushIn, db: Session = Depends(get_db),
         shop: Shop = Mine):
    """
    Принять всё, что цех накопил.

    Записи находятся по local_id — номеру строки в базе шиномонтажа.
    Повторная присылка того же не создаёт дубль, а обновляет: после
    долгого простоя цех присылает всё подряд, и это должно быть
    безопасно.
    """
    result = PushOut()
    cache = {}
    account_id = shop.account_id

    # --- Клиенты ------------------------------------------------------
    # Человек в сети один — его узнаём по телефону. Номер строки у каждой
    # точки свой и связан через ShopClient, а не через сам клиент
    from app.models import ShopClient, ShopCar
    for item in payload.clients:
        phone = normalize_phone(item.phone)
        if not phone:
            continue

        # Человек мог зарегистрироваться в приложении раньше, чем
        # приехал в цех, или бывал в другой точке сети — он уже есть
        row = db.query(Client).filter(
            Client.phone == phone,
            Client.account_id == account_id).first()
        if row is None:
            linked = _client_by_local_id(db, item.local_id, {}, shop)
            # В цеху поменяли телефон — тот же человек, новый номер
            if linked is not None and linked.account_id == account_id:
                row = linked

        if row is None:
            row = Client(phone=phone, account_id=account_id)
            db.add(row)

        row.account_id = account_id
        row.phone = phone
        # Второй номер — только из цеха; пусто — значит его убрали
        row.phone2 = normalize_phone(item.phone2) or None
        # Имя из цеха главнее: там его записывал человек, а не
        # подставляло приложение
        if item.name:
            row.name = item.name
        db.flush()
        _link(db, ShopClient, shop, item.local_id, 'client_id', row.id)
        cache[item.local_id] = row
        result.clients += 1

    # --- Машины -------------------------------------------------------
    for item in payload.cars:
        plate = normalize_plate(item.license_plate)
        if not plate:
            continue

        # Машину в сети узнаём по номеру, номер строки — свой у точки
        row = db.query(Car).filter(
            Car.license_plate == plate,
            Car.account_id == account_id).first()
        if row is None:
            link = db.query(ShopCar).filter(ShopCar.shop_id == shop.id,
                                            ShopCar.local_id == item.local_id).first()
            if link is not None:
                row = db.get(Car, link.car_id)
        if row is None:
            row = Car(license_plate=plate, account_id=account_id)
            db.add(row)

        row.account_id = account_id

        owner = _client_by_local_id(db, item.client_local_id, cache, shop)
        row.license_plate = plate
        row.vehicle_type = item.vehicle_type
        row.wheel_diameter = item.wheel_diameter
        row.wheels_assembled = item.wheels_assembled
        if owner is not None:
            row.client_id = owner.id
        db.flush()
        _link(db, ShopCar, shop, item.local_id, 'car_id', row.id)
        result.cars += 1

    # --- Визиты -------------------------------------------------------
    for item in payload.visits:
        row = db.query(Visit).filter(
            Visit.local_id == item.local_id,
            Visit.shop_id == shop.id).first()
        if row is None:
            row = Visit(local_id=item.local_id, shop_id=shop.id,
                        visited_at=item.visited_at)
            db.add(row)

        owner = _client_by_local_id(db, item.client_local_id, cache, shop)
        row.visited_at = item.visited_at
        # Старый цех времени создания не присылает — не стираем
        if item.opened_at is not None:
            row.opened_at = item.opened_at
        row.license_plate = normalize_plate(item.license_plate) or None
        row.total_amount = item.total_amount
        row.services = item.services
        row.recommendations = item.recommendations
        row.is_warranty = item.is_warranty
        if owner is not None:
            row.client_id = owner.id

        row.changed_at = item.changed_at or item.visited_at
        row.shift_local_id = item.shift_local_id
        row.vehicle_type = item.vehicle_type
        row.wheel_diameter = item.wheel_diameter
        row.payment_method = item.payment_method
        row.cash_amount = item.cash_amount if item.payment_method in ('mixed', 'deposit') else None
        row.deposit_amount = item.deposit_amount if item.payment_method == 'deposit' else None
        row.pay_name = (item.pay_name or '').strip()[:60] or None
        row.pay_fee = round(max(0.0, float(item.pay_fee)), 2) if item.pay_fee else None
        row.pay_ref = (item.pay_ref or '').strip()[:60] or None
        row.pay_parts = _clean_parts(item.pay_parts)
        row.consumables_amount = item.consumables_amount
        row.salary_base = item.salary_base
        row.general_discount = item.general_discount
        row.rim_discount = item.rim_discount
        row.auto_discount = item.auto_discount
        row.refunded_amount = item.refunded_amount
        row.refunded_at = item.refunded_at
        row.refund_type = item.refund_type
        row.refund_reason = item.refund_reason
        row.is_deleted = item.is_deleted
        row.planned_minutes = item.planned_minutes
        row.started_at = item.started_at
        row.finished_at = item.finished_at
        row.directions = _directions(item.directions)
        # Класс — ключ из списка точки; список приедет в этом же обмене, поэтому не сверяем
        row.wash_class = re.sub(r'[^a-z0-9_]', '', (item.wash_class or '').lower())[:16] or None
        db.flush()
        if item.warranty_of_local_id:
            row.warranty_of_local_id = item.warranty_of_local_id
        if item.ask_review:
            row.ask_review = True
            if row.review_planned_at is None and not item.is_deleted:
                from app.services import reviews
                reviews.plan(db, shop, row, owner)

        # Позиции и начисления кладём заново. Наряд мог измениться как
        # угодно — позицию убрали, скидку поправили, — и сверять построчно
        # дороже, чем переписать: строк в наряде единицы
        if item.items:
            for old in list(row.items):
                db.delete(old)
            db.flush()
            for line in item.items:
                db.add(VisitItem(
                    visit_id=row.id,
                    local_id=line.local_id,
                    service_name=line.service_name,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    discount_percent=line.discount_percent,
                    list_price=line.list_price,
                    price=line.price,
                    total=line.total,
                    consumable_cost=line.consumable_cost,
                    comment=line.comment,
                    is_extra=line.is_extra,
                    is_goods=line.is_goods,
                    direction=_direction(line.direction),
                    employee_local_id=line.employee_local_id))

        if item.accruals:
            for old in list(row.accruals):
                db.delete(old)
            db.flush()
            for accrual in item.accruals:
                db.add(SalaryAccrual(
                    visit_id=row.id,
                    employee_local_id=accrual.employee_local_id,
                    amount=accrual.amount,
                    accrued_at=accrual.accrued_at or item.visited_at,
                    direction=_direction(accrual.direction)))

        db.flush()
        result.visits += 1

    # --- Выплаты ---------------------------------------------------
    for item in payload.payouts:
        row = db.query(SalaryPayout).filter(
            SalaryPayout.local_id == item.local_id,
            SalaryPayout.shop_id == shop.id).first()
        if row is None and item.server_id:
            # Подтверждение потерялось — без этого выдача задвоилась бы
            row = db.query(SalaryPayout).filter(
                SalaryPayout.id == item.server_id,
                SalaryPayout.shop_id == shop.id).first()
            if row is not None:
                row.local_id = item.local_id
        if item.cancelled:
            if row is not None:
                db.delete(row)
                db.flush()
            result.payouts += 1
            continue
        if row is None:
            row = SalaryPayout(local_id=item.local_id, shop_id=shop.id)
            db.add(row)

        row.employee_local_id = item.employee_local_id
        row.amount = item.amount
        row.method = item.method
        row.paid_at = item.paid_at
        row.comment = item.comment
        row.is_advance = item.is_advance
        row.source = item.source
        db.flush()
        result.payouts += 1

    # --- Сотрудники ---------------------------------------------------
    for item in payload.employees:
        row = db.query(ShopEmployee).filter(
            ShopEmployee.local_id == item.local_id,
            ShopEmployee.shop_id == shop.id).first()
        if row is None:
            row = ShopEmployee(local_id=item.local_id, shop_id=shop.id)
            db.add(row)

        row.name = item.name
        row.salary_percent = item.salary_percent
        row.is_active = item.is_active
        if 'pin_hash' in item.model_fields_set:
            row.pin_hash = (item.pin_hash or '').strip()[:64] or None
        if item.can_partners is not None:
            row.can_partners = bool(item.can_partners)
        if item.can_orders is not None:
            row.can_orders = bool(item.can_orders)
        if item.calendar_access is not None:
            row.calendar_access = int(item.calendar_access)
        db.flush()
        result.employees += 1

    # --- Прайс (кабинет мастера) ------------------------------------------
    if payload.services is not None:
        import json

        from app.models import ShopService
        db.query(ShopService).filter(ShopService.shop_id == shop.id).delete()
        for item in payload.services:
            prices = {str(key)[:16]: float(value) for key, value in item.prices.items()
                      if value is not None and float(value) > 0}
            db.add(ShopService(shop_id=shop.id, local_id=item.local_id,
                               name=item.name[:200],
                               direction=(item.direction or 'tire')[:10],
                               prices=json.dumps(prices, ensure_ascii=False),
                               editable=bool(item.editable)))
        db.flush()

    # --- Смены ----------------------------------------------------------
    for item in payload.shifts:
        row = db.query(ShopShift).filter(
            ShopShift.local_id == item.local_id,
            ShopShift.shop_id == shop.id).first()
        if row is None:
            row = ShopShift(local_id=item.local_id, shop_id=shop.id)
            db.add(row)

        row.started_at = item.started_at
        row.ended_at = item.ended_at
        row.status = item.status
        row.open_posts = item.open_posts
        row.total_salary = item.total_salary
        cash_service.apply_shift(row, item)
        db.flush()
        result.shifts += 1

    # --- Касса ----------------------------------------------------------
    if payload.cash_orders:
        result.cash_orders, result.cash_rejected = cash_service.upsert_orders(
            db, shop, payload.cash_orders)

    # --- Хранение -----------------------------------------------------
    for item in payload.storage:
        row = db.query(StoredSet).filter(
            StoredSet.local_id == item.local_id,
            StoredSet.shop_id == shop.id).first()
        if row is None:
            row = StoredSet(local_id=item.local_id, shop_id=shop.id)
            db.add(row)

        owner = _client_by_local_id(db, item.client_local_id, cache, shop)
        if 'client_phone' in item.model_fields_set:
            row.client_phone = (normalize_phone(item.client_phone) or '')[:20] or None
            if owner is None and row.client_phone:
                owner = db.query(Client).filter(Client.phone == row.client_phone,
                                                Client.account_id == account_id).first()
        row.license_plate = normalize_plate(item.license_plate) or None
        row.storage_type = item.storage_type
        row.wheel_type = item.wheel_type
        row.diameter = item.diameter
        row.brand = item.brand
        row.accepted_at = item.accepted_at
        row.expires_at = item.expires_at
        row.status = item.status
        if 'released_at' in item.model_fields_set:
            row.released_at = item.released_at
        if owner is not None:
            row.client_id = owner.id
        # «Приехало» — клиенту «колёса приехали, ждём вас»; один раз
        if item.arrived_at is not None and row.arrived_at is None:
            row.arrived_at = item.arrived_at
            db.flush()
            try:
                from app.services import storage_arrival
                storage_arrival.tell_client(db, shop, row)
            except Exception as e:
                import logging
                logging.getLogger('tire_server').warning('Клиенту о приезде комплекта не сказали: %s', e)
        elif item.arrived_at is None and 'arrived_at' in item.model_fields_set:
            # Комплект снова заказали — следующий «приехал» тоже скажем
            row.arrived_at = None
        db.flush()
        result.storage += 1

    # --- Очередь --------------------------------------------------------
    if payload.queue is not None:
        db.add(QueueSnapshot(
            shop_id=shop.id,
            taken_at=shop_now(),
            cars_in_work=payload.queue.cars_in_work,
            cars_waiting=payload.queue.cars_waiting,
            open_posts=payload.queue.open_posts,
            free_in_minutes=payload.queue.free_in_minutes,
            shift_is_open=payload.queue.shift_is_open))
        result.queue = True

        save_open_cars(db, shop, payload.queue.cars)

    # --- Настройки ------------------------------------------------------
    stamps = payload.settings_changed_at or {}

    for key, value in (payload.settings or {}).items():
        theirs = stamps.get(key)
        mine = shop_settings.updated_at(db, key, shop=shop)

        # Разошлись — прав тот, кто поставил позже. Часы записи, посты и
        # выключатель записи меняют с двух сторон, и без этого правка
        # владельца из дашборда жила бы до первого обмена
        if theirs is not None and mine is not None and mine > theirs:
            result.from_server.append(SettingOut(
                key=key, value=shop_settings.get(db, key, shop=shop),
                changed_at=mine))
            continue

        shop_settings.set_value(db, key, value, commit=False, shop=shop,
                                when=theirs)
        result.settings += 1

        # Приём записи — не просто настройка, а признак самой точки:
        # по нему её показывают или прячут в кабинете. Держать его
        # только в настройках значило бы читать их при каждом запросе
        # списка точек
        if key == 'booking_enabled':
            shop.booking_enabled = shop_settings.is_on(value)

    db.commit()
    _drop_old_snapshots(db, shop.id)
    from app.services.staff_service import report_usernames
    result.staff_reports = report_usernames(db, shop.account_id)
    result.plan = _plan_for_shop(db, shop)
    if shop.account_id:
        from app.services import callcheck
        result.calls = callcheck.usage(db, shop.account_id)
    from app.models import Account
    account = db.get(Account, shop.account_id) if shop.account_id else None
    result.brand = _brand_for_shop(db, account)
    if account is not None and account.telegram_bot_token:
        from app.services import telegram
        result.org_bot = {'username': account.telegram_bot_username or '',
                          'token': account.telegram_bot_token}
        result.telegram_people = telegram.people(db, account)
    return result


class SyncBotIn(BaseModel):
    token: str = ''


def _bot_answer(db, account):
    from app.services import telegram
    on = bool(account.telegram_bot_token)
    return {'connected': on, 'username': account.telegram_bot_username or '',
            'org_bot': {'username': account.telegram_bot_username or '', 'token': account.telegram_bot_token} if on else {},
            'telegram_people': telegram.people(db, account) if on else []}


@router.post('/bot', summary='Подключить бота организации из программы цеха')
def sync_bot(payload: SyncBotIn, request: Request, db: Session = Depends(get_db), shop: Shop = Mine):
    """
    Бот из программы (решение владельца 02.12.2026): то же, что дашборд →
    «Оформление» → «Бот в Telegram», только токен вписывают в цеху.
    Телеграм шлёт сообщения на тот адрес, по которому цех говорит с сервером.
    """
    from app.models import Account
    from app.services import plans, telegram
    account = db.get(Account, shop.account_id) if shop.account_id else None
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Организация не найдена')
    if 'telegram' not in plans.features(db, account):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail='Telegram нет в вашем тарифе')
    token = (payload.token or '').strip()
    if not token:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail='Вставьте токен бота от @BotFather')
    host = (request.headers.get('x-forwarded-host') or request.headers.get('host') or '').split(',')[0].strip()
    try:
        telegram.connect_bot(db, account, token)
        telegram.set_webhook(account, f'https://{host}')
    except telegram.TelegramError as e:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f'Телеграм не принял бота: {e}')
    return _bot_answer(db, account)


@router.delete('/bot', summary='Отключить бота организации из программы цеха')
def sync_bot_off(db: Session = Depends(get_db), shop: Shop = Mine):
    from app.models import Account
    from app.services import telegram
    account = db.get(Account, shop.account_id) if shop.account_id else None
    if account is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Организация не найдена')
    telegram.disconnect_bot(db, account)
    return _bot_answer(db, account)


def _clean_parts(parts):
    """Части оплаты от цеха → JSON для визита; кривое — отбрасываем."""
    import json
    out = []
    for part in (parts or [])[:3]:
        if not isinstance(part, dict):
            continue
        try:
            amount = round(float(part.get('amount') or 0), 2)
            fee = round(max(0.0, float(part.get('fee') or 0)), 2)
        except (TypeError, ValueError):
            continue
        name = str(part.get('name') or '').strip()[:40]
        if name and amount > 0:
            out.append({'name': name, 'kind': 'cash' if part.get('kind') == 'cash' else str(part.get('kind') or 'card')[:10],
                        'amount': amount, 'fee': fee})
    return json.dumps(out, ensure_ascii=False) if len(out) > 1 else None


def _brand_for_shop(db, account):
    """Свой бренд партнёра для программы цеха: название и версия логотипа."""
    if account is None or not account.own_brand:
        return {'own': False}
    from app.services import branding
    return {'own': True, 'name': branding.brand_name(db, account),
            'logo': account.logo_at.strftime('%Y%m%d%H%M%S') if account.logo and account.logo_at else ''}


@router.get('/brand-logo', summary='Логотип организации — для значка программы')
def brand_logo(db: Session = Depends(get_db), shop: Shop = Mine):
    from fastapi.responses import Response
    from app.models import Account
    account = db.get(Account, shop.account_id) if shop.account_id else None
    if account is None or not account.own_brand or not account.logo:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Логотипа нет')
    return Response(account.logo, media_type=account.logo_type or 'image/png',
                    headers={'Cache-Control': 'private, max-age=3600'})


def _plan_for_shop(db, shop):
    """Тариф для программы цеха. Обмен при этом не закрывается никогда."""
    from app.models import Account
    from app.services import plans
    account = db.get(Account, shop.account_id) if shop.account_id else None
    if account is None:
        return {}
    info = plans.money(db, account)
    out = {'name': plans.plan_of(db, account).name if not account.is_own else 'Свой',
            'features': plans.features(db, account),
            'all': plans.FEATURE_KEYS,
            'titles': plans.FEATURE_TITLES,
            'where': {key: plans.which_plan_has(db, key) for key in plans.FEATURE_KEYS},
            'own': bool(account.is_own),
            'state': info['state'], 'state_title': info['state_title'],
            'balance': info['balance'], 'until': info['until'], 'days_left': info['days_left']}
    # Подпись сервера (30.11.2026): программа верит только подписанному
    # тарифу своей точки — правкой её базы платное не открыть
    from app.services import plan_sign, tenancy
    from app.config import settings
    key_hash = shop.sync_key_hash or (tenancy.hash_key(settings.SYNC_KEY) if settings.SYNC_KEY else '')
    from app.services import license
    lic = license.current() if license.mode() else None
    if license.mode():
        out['name'] = f"Лицензия «{lic['plan']}»" if lic else 'Лицензия не действует'
        out['own'] = False
        out['state'], out['state_title'] = ('licensed', 'Куплено') if lic else ('bad', license.problem() or '')
    out['signed'] = plan_sign.sign_plan(out, key_hash, own=bool(account.is_own) or bool(lic))
    if lic:
        # Программа проверит цепочку: наш ключ → лицензия → ключ этого сервера
        out['license'] = lic['blob']
    return out


def _drop_old_snapshots(db, shop_id, keep=200):
    """
    Слепков очереди накапливается по одному в минуту.

    Нужен только последний, но несколько прошлых полезны, когда
    разбираешься, что происходило. Остальное — мусор в базе.
    """
    # У каждой точки свои: раньше счёт шёл по всему серверу, и частые
    # слепки занятой точки вытирали последний слепок тихой (ревью 26.10.2026)
    mine = db.query(QueueSnapshot).filter(QueueSnapshot.shop_id == shop_id)
    if mine.count() <= keep:
        return

    edge = mine.order_by(QueueSnapshot.taken_at.desc()).offset(keep).first()
    if edge is not None:
        db.query(QueueSnapshot).filter(
            QueueSnapshot.shop_id == shop_id,
            QueueSnapshot.taken_at < edge.taken_at).delete()
        db.commit()


# ----------------------------------------------------------------------
# Вниз
# ----------------------------------------------------------------------

@router.get('/appointments', summary='Записи на день — то, что видит приёмщик')
def day_appointments(day: str, direction: Optional[str] = None,
                     db: Session = Depends(get_db),
                     shop: Shop = Mine):
    """
    Все записи дня, откуда бы они ни пришли, и разложенные по постам.

    Это тот же список, что видит клиент в приложении: база одна.
    Раскладку по колонкам считаем здесь, чтобы цех и приложение
    показывали одинаково.

    direction — шиномонтаж (по умолчанию) или мойка: у каждого свои
    посты, и колонки считаются внутри направления. По умолчанию —
    шиномонтаж: старая программа цеха о мойке не знает, и записи на
    мойку не должны занимать у неё посты шиномонтажа
    (docs/booking_wash.md).
    """
    try:
        target = datetime.strptime(day, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Дату нужно как ГГГГ-ММ-ДД')

    wanted = clean_direction(direction)
    if wanted is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Направление — tire или wash')

    start = datetime.combine(target, time.min)
    end = start + timedelta(days=1)

    rows = db.query(Appointment).filter(
        Appointment.shop_id == shop.id,
        Appointment.direction == wanted,
        Appointment.scheduled_at >= start,
        Appointment.scheduled_at < end).order_by(
        Appointment.scheduled_at).all()

    settings = BookingService(db, shop, wanted).day_settings(target)
    posts = settings['posts']

    # Первая свободная колонка на это время. Записи сверх постов
    # получают номер за сеткой — приёмщик увидит их отдельно
    free_at = [None] * posts
    result = []
    for row in rows:
        column = posts
        if row.status in ('scheduled', 'arrived'):
            finish = row.scheduled_at + timedelta(minutes=row.duration_minutes or 0)
            for index in range(posts):
                if free_at[index] is None or free_at[index] <= row.scheduled_at:
                    column = index
                    free_at[index] = finish
                    break

        result.append({
            'id': row.id,
            'scheduled_at': row.scheduled_at,
            'duration_minutes': row.duration_minutes,
            'license_plate': row.license_plate,
            'client_name': row.client_name or (row.client.name if row.client else None),
            'client_phone': row.client_phone or (row.client.phone if row.client else None),
            'wheels_assembled': row.wheels_assembled,
            'wheel_diameter': row.wheel_diameter,
            'direction': row.direction or 'tire',
            'wash_class': row.wash_class,
            'on_site': row.on_site_at is not None,
            'called_post': row.called_post,
            'called_at': row.called_at,
            'status': row.status,
            'source': row.source,
            'comment': row.comment,
            'column': column,
        })

    return {'day': target.isoformat(), 'direction': wanted, 'posts': posts,
            'is_closed': settings['is_closed'], 'appointments': result}


class ShopBookingIn(BaseModel):
    scheduled_at: datetime
    duration_minutes: int = 60
    license_plate: Optional[str] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    wheels_assembled: Optional[bool] = None
    comment: Optional[str] = None
    # Шиномонтаж (по умолчанию — так пишет старая программа цеха) или
    # мойка с классом машины (docs/booking_wash.md)
    direction: Optional[str] = None
    wash_class: Optional[str] = None


@router.post('/appointments', summary='Приёмщик записывает клиента')
def create_appointment(payload: ShopBookingIn, db: Session = Depends(get_db),
                       shop: Shop = Mine):
    """
    Записать клиента со стороны цеха.

    Проверка та же, что у клиента из интернета, и так же без поддавков:
    на занятое время не записываем никого. Двух машин на один пост в
    одно время не бывает, и кто бы ни нажал кнопку — ответ один:
    время занято, выберите другое.
    """
    plate = normalize_plate(payload.license_plate)
    phone = normalize_phone(payload.client_phone)
    name = (payload.client_name or '').strip() or None

    direction = clean_direction(payload.direction)
    if direction is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Направление — tire или wash')

    # Приёмщик записывает по телефону и тогда, когда запись на мойку в
    # кабинете выключена, — поэтому её выключатель здесь не проверяем.
    # Класс машины он может не знать, но непонятный не принимаем: цех
    # должен узнать об ошибке, а не потерять класс молча
    wash_class = None
    wheels_assembled = payload.wheels_assembled
    if direction == WASH:
        wash_class = clean_wash_class(payload.wash_class, wash_classes(db, shop))
        if payload.wash_class and wash_class is None:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                detail='Такого класса машин у точки нет — выберите из списка')
        # Колёса мойке ни к чему — и в карточку машины их не пишем
        wheels_assembled = None

    service = BookingService(db, shop, direction)
    settings = service.day_settings(payload.scheduled_at.date())
    free = service._slot_is_free(payload.scheduled_at,
                                 payload.duration_minutes, settings['posts'])

    if not free:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=SLOT_TAKEN)

    client = None
    if phone or name:
        client = _client_for(db, phone, name, shop.account_id)

    car = None
    if plate:
        car = db.query(Car).filter(
            Car.license_plate == plate,
            Car.account_id == shop.account_id).first()
        if car is None:
            car = Car(license_plate=plate, account_id=shop.account_id)
            db.add(car)
            db.flush()
        if client is not None and car.client_id is None:
            car.client_id = client.id
        if wheels_assembled is not None and car.wheels_assembled is None:
            car.wheels_assembled = wheels_assembled
        if client is None and car.client_id:
            client = car.client

    row = Appointment(
        shop_id=shop.id,
        client_id=client.id if client else None,
        car_id=car.id if car else None,
        scheduled_at=payload.scheduled_at,
        duration_minutes=payload.duration_minutes,
        license_plate=plate or None,
        client_name=name or (client.name if client else None),
        client_phone=phone or (client.phone if client else None),
        wheels_assembled=(None if direction == WASH
                          else wheels_assembled if wheels_assembled is not None
                          else (car.wheels_assembled if car else None)),
        comment=(payload.comment or '').strip() or None,
        direction=direction,
        wash_class=wash_class,
        status='scheduled',
        source='phone',
        sync_state=TAKEN)

    db.add(row)
    db.commit()
    db.refresh(row)
    return {'id': row.id, 'was_free': free, 'posts': settings['posts'],
            'direction': direction}


def _client_for(db, phone, name, account_id=None):
    """Найти клиента по телефону или завести. Имя из цеха главнее."""
    client = None
    if phone:
        # Ищем среди клиентов своего аккаунта: тот же номер в другой
        # сети — другой человек, и путать их нельзя
        from app.services import client_phones
        client = client_phones.find(db, phone, account_id)

    if client is None:
        if not phone:
            return None
        client = Client(phone=phone, name=name, account_id=account_id)
        db.add(client)
        db.flush()
    elif name:
        client.name = name

    return client


class AppointmentPatchIn(BaseModel):
    scheduled_at: Optional[datetime] = None
    duration_minutes: Optional[int] = None
    license_plate: Optional[str] = None
    client_name: Optional[str] = None
    client_phone: Optional[str] = None
    status: Optional[str] = None
    comment: Optional[str] = None
    # Приёмщик отметил «на месте»: приехал, а свободного поста нет
    on_site: Optional[bool] = None


@router.patch('/appointments/{appointment_id}', summary='Изменить запись')
def patch_appointment(appointment_id: int, payload: AppointmentPatchIn,
                      db: Session = Depends(get_db),
                      shop: Shop = Mine):
    row = db.query(Appointment).filter(
        Appointment.id == appointment_id,
        Appointment.shop_id == shop.id).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Запись не найдена')

    was_time, was_status = row.scheduled_at, row.status

    # Перенос на занятое время. Отмену и отметку приезда не проверяем:
    # там время не меняется, а запись, которую отменяют, пост освобождает
    moving = (payload.scheduled_at is not None
              or payload.duration_minutes is not None)
    if moving and (payload.status or row.status) == 'scheduled':
        # Перенос проверяем по постам того же направления, что у записи
        service = BookingService(db, shop, row.direction)
        at = payload.scheduled_at or row.scheduled_at
        minutes = payload.duration_minutes or row.duration_minutes or 0
        settings = service.day_settings(at.date())

        # Саму запись из расчёта убираем: иначе сдвиг на четверть часа
        # упёрся бы в собственный хвост
        if not service._slot_is_free(at, minutes, settings['posts'],
                                     exclude_id=row.id):
            raise HTTPException(status.HTTP_409_CONFLICT, detail=SLOT_TAKEN)

    if payload.scheduled_at is not None:
        row.scheduled_at = payload.scheduled_at
    if payload.duration_minutes is not None:
        row.duration_minutes = payload.duration_minutes
    if payload.license_plate is not None:
        row.license_plate = normalize_plate(payload.license_plate) or None
    if payload.client_name is not None:
        row.client_name = payload.client_name.strip() or None
    if payload.client_phone is not None:
        row.client_phone = normalize_phone(payload.client_phone) or None
    if payload.status is not None:
        row.status = payload.status
    if payload.comment is not None:
        row.comment = payload.comment.strip() or None
    if payload.on_site is not None:
        row.on_site_at = (row.on_site_at or shop_now()) if payload.on_site else None
        if not payload.on_site:
            # Позвали и не дождались — вызов снят, пост отдали дальше
            row.called_post = None
            row.called_at = None

    # Задача кладовщику по записи из кабинета: отменили запись — задача
    # снимается, перенесли — едет следом (docs/calendar.md)
    if row.status != was_status or row.scheduled_at != was_time:
        from app.services import tasks as _tasks
        _tasks.follow_appointment(db, row, was_time=was_time)

    db.commit()

    if payload.on_site:
        from app.models import KIND_ARRIVE, KIND_LATE
        from app.services import notices as _on_site_notices
        _on_site_notices.cancel_about(db, 'appointment', row.id,
                                      kinds=[KIND_ARRIVE, KIND_LATE])

    # Приезд отмечен, запись отменена или перенесена — «подъезжайте» и
    # «вы опоздали» по старому времени уходить не должны
    if row.status != 'scheduled' or row.scheduled_at != was_time:
        from app.models import KIND_ARRIVE, KIND_LATE
        from app.services import notices as _notices
        _notices.cancel_about(db, 'appointment', row.id, kinds=[KIND_ARRIVE, KIND_LATE])

        # Перенесли на другое время — «на месте» и вызов на пост были про
        # прежний приезд; новое время — свои «подъезжайте» и «опоздали»
        if row.status == 'scheduled' and row.scheduled_at != was_time:
            row.on_site_at = None
            row.called_post = None
            row.called_at = None
            db.commit()
            if row.client is not None:
                name = shop_settings.get(db, 'shop_name', shop=shop.id) or 'Шиномонтаж'
                _notices.plan_arrival(db, row.client, name, row)

    # Приёмщик перенёс или отменил запись — человек должен узнать об
    # этом от нас, а не обнаружить у закрытых ворот
    _tell_client(db, row, was_time, was_status)
    return {'ok': True, 'id': row.id, 'status': row.status}


class CallIn(BaseModel):
    # Пусто — вызов снят: записанный не подъехал, пост отдали другому
    post: Optional[int] = None


@router.post('/appointments/{appointment_id}/call', summary='Позвать записанного на пост')
def call_appointment(appointment_id: int, payload: CallIn,
                     db: Session = Depends(get_db), shop: Shop = Mine):
    """
    Цех позвал записанного на пост: в кабинете у него «Проезжайте на
    пост N» и схема, в Telegram или браузер — сообщение.
    """
    from app.models import KIND_LATE, KIND_QUEUE
    from app.services import notices as _notices, shop_settings

    row = db.query(Appointment).filter(
        Appointment.id == appointment_id,
        Appointment.shop_id == shop.id).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Запись не найдена')

    row.called_post = payload.post
    row.called_at = shop_now() if payload.post else None
    db.commit()
    if payload.post is None:
        return {'ok': True, 'channel': None}
    _notices.cancel_about(db, 'appointment', row.id, kinds=[KIND_LATE])

    channel = None
    client = row.client
    if client is not None:
        name = shop_settings.get(db, 'shop_name', shop=shop.id) or 'Шиномонтаж'
        try:
            channel = _notices.send_now(db, client, shop.account, KIND_QUEUE,
                                        _notices.called_text(name, row.license_plate,
                                                             payload.post),
                                        about='appointment', about_id=row.id)
        except Exception:
            channel = None
    return {'ok': True, 'channel': channel}


def _tell_client(db, appointment, was_time, was_status):
    """
    Сказать клиенту, что его запись изменилась.

    Только тем, кто подключил напоминания: остальным сообщать нечем,
    и это не повод заводить рассылку по SMS без спроса.
    """
    from app.services import notices, shop_settings

    client = appointment.client
    if client is None or not client.telegram_chat_id:
        return

    shop = appointment.shop_id
    name = shop_settings.get(db, 'shop_name',
                             shop=shop) or 'Шиномонтаж'

    if appointment.status in ('cancelled', 'no_show') and was_status != appointment.status:
        notices.cancel_about(db, 'appointment', appointment.id)
        notices.add(db, client, notices.KIND_CANCELLED,
                     notices.cancelled_text(name, appointment),
                     about='appointment', about_id=appointment.id)
        return

    if appointment.scheduled_at != was_time:
        # Старое напоминание указывало на прежнее время — снимаем и
        # ставим новое, иначе человек получит два разных
        notices.cancel_about(db, 'appointment', appointment.id,
                              kinds=[notices.KIND_REMINDER])
        notices.add(db, client, notices.KIND_MOVED,
                     notices.moved_text(name, appointment),
                     about='appointment', about_id=appointment.id)

        from datetime import timedelta

        remind_at = appointment.scheduled_at - timedelta(
            hours=notices.REMIND_HOURS)
        if remind_at > shop_now():
            notices.add(db, client, notices.KIND_REMINDER,
                         notices.reminder_text(name, appointment),
                         send_at=remind_at,
                         about='appointment', about_id=appointment.id)


@router.get('/posts', summary='Постов под запись по дням')
def get_posts(day: str, days: int = 1, db: Session = Depends(get_db),
              shop: Shop = Mine):
    try:
        start = datetime.strptime(day, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Дату нужно как ГГГГ-ММ-ДД')

    service = BookingService(db, shop)
    answer = {}
    for offset in range(max(1, min(days, 400))):
        target = start + timedelta(days=offset)
        answer[target.isoformat()] = service.day_settings(target)['posts']
    return answer


class PostsIn(BaseModel):
    day: str
    days: int = 1
    posts: int = 1
    opens_at: Optional[str] = None
    closes_at: Optional[str] = None
    is_closed: Optional[bool] = None


@router.put('/posts', summary='Задать постов под запись')
def set_posts(payload: PostsIn, db: Session = Depends(get_db),
              shop: Shop = Mine):
    try:
        start = datetime.strptime(payload.day, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            detail='Дату нужно как ГГГГ-ММ-ДД')

    posts = max(1, min(3, payload.posts))
    changed = 0
    for offset in range(max(1, min(payload.days, 400))):
        target = start + timedelta(days=offset)
        row = db.query(BookingDay).filter(
            BookingDay.day == target,
            BookingDay.shop_id == shop.id).first()
        if row is None:
            row = BookingDay(day=target, shop_id=shop.id)
            db.add(row)

        row.posts = posts
        if payload.opens_at:
            row.opens_at = payload.opens_at
        if payload.closes_at:
            row.closes_at = payload.closes_at
        if payload.is_closed is not None:
            row.is_closed = payload.is_closed
        changed += 1

    db.commit()
    return {'ok': True, 'days': changed, 'posts': posts}


@router.get('/storage-requests', response_model=List[StorageRequestOut],
            summary='Заявки клиентов привезти комплект')
def storage_requests(db: Session = Depends(get_db),
                     shop: Shop = Mine):
    """
    Заявка висит здесь, пока цех не подтвердит приём.

    Это единственное, что до сих пор ходит очередью: комплект лежит
    на складе в цеху, и сервер про него ничего решить не может.
    """
    # Только свои: у другой точки свои клиенты и свой склад
    rows = db.query(StoredSet).filter(StoredSet.request_state == PENDING,
                                      StoredSet.shop_id == shop.id).all()
    return [StorageRequestOut(
        server_id=row.id,
        storage_local_id=row.local_id,
        license_plate=row.license_plate,
        requested_for=row.requested_for,
        client_name=row.client.name if row.client else None,
        client_phone=row.client.phone if row.client else None) for row in rows]


@router.post('/storage-requests/ack', summary='Цех принял заявки на комплекты')
def ack_storage(payload: AckIn, db: Session = Depends(get_db),
                shop: Shop = Mine):
    taken = 0
    for item in payload.storage_requests:
        row = db.query(StoredSet).filter(
            StoredSet.id == item.server_id,
            StoredSet.shop_id == shop.id).first()
        if row is None:
            continue

        row.request_state = TAKEN if item.accepted else REJECTED
        if not item.accepted:
            row.requested_for = None
            # Цех отказал — задача «привезти» из кабинета больше не нужна
            from app.services import tasks as _tasks
            _tasks.drop_storage_request(db, row)
        taken += 1

    db.commit()
    return {'ok': True, 'taken': taken}


class PayoutOut(BaseModel):
    """Выплата, отмеченная владельцем и ещё не учтённая цехом."""
    server_id: int
    employee_local_id: int
    amount: float
    method: str
    comment: Optional[str] = None
    paid_at: Optional[datetime] = None


class AckPayout(BaseModel):
    server_id: int
    local_id: Optional[int] = None
    accepted: bool = True
    reason: Optional[str] = None


class AckPayoutsIn(BaseModel):
    payouts: List[AckPayout] = []


@router.get('/payouts', response_model=List[PayoutOut],
            summary='Выплаты, которые цех ещё не забрал')
def pending_payouts(corrections: int = 0, db: Session = Depends(get_db),
                    shop: Shop = Mine):
    query = db.query(SalaryPayout).filter(
        SalaryPayout.shop_id == shop.id,
        SalaryPayout.sync_state == PENDING)
    # Корректировку старая программа приняла бы за выдачу с минусом и
    # отклонила навсегда — отдаём только той, что их понимает (25.12.2026)
    if not corrections:
        query = query.filter(SalaryPayout.method != 'correction')
    rows = query.order_by(SalaryPayout.id).all()

    return [PayoutOut(
        server_id=row.id,
        employee_local_id=row.employee_local_id,
        amount=row.amount,
        method=row.method,
        comment=row.comment,
        paid_at=row.paid_at) for row in rows]


@router.post('/payouts/ack', summary='Цех подтверждает, что выплату учёл')
def ack_payouts(payload: AckPayoutsIn, db: Session = Depends(get_db),
                shop: Shop = Mine):
    """
    Пока цех не подтвердил, выплата остаётся в очереди и придёт снова.

    Лучше повторить дважды, чем потерять один раз: потерянная выплата —
    это деньги, которые человек получил, а программа об этом не знает.
    """
    taken = 0
    for item in payload.payouts:
        row = db.query(SalaryPayout).filter(
            SalaryPayout.id == item.server_id,
            SalaryPayout.shop_id == shop.id).first()
        if row is None:
            continue

        if item.accepted:
            row.sync_state = TAKEN
            row.local_id = item.local_id
            taken += 1
        else:
            row.sync_state = REJECTED
            row.reject_reason = (item.reason or '')[:255]

    db.commit()
    return {'taken': taken}


@router.get('/state', summary='Что сейчас на сервере')
def state(db: Session = Depends(get_db),
          shop: Shop = Mine):
    """
    Короткая сводка — по ней программа показывает состояние связи.

    Здесь же отметка visits_changed_until: до какого момента сервер знает
    наряды. Цех смотрит на неё и досылает только то, что изменилось
    после. Хранить эту отметку у себя цех не может: сервер могли поднять
    заново из пустой базы, и тогда местная отметка врала бы, а история
    на сервере так и осталась бы дырявой.
    """
    last = db.query(QueueSnapshot).filter(
        QueueSnapshot.shop_id == shop.id).order_by(
        QueueSnapshot.taken_at.desc()).first()

    changed_until = db.query(func.max(Visit.changed_at)).filter(
        Visit.shop_id == shop.id).scalar()

    return {
        'shop': {'id': shop.id, 'name': shop.name, 'slug': shop.slug},
        'visits_changed_until': changed_until,
        'clients': db.query(Client).filter(
            Client.account_id == shop.account_id).count(),
        'appointments': db.query(Appointment).filter(
            Appointment.shop_id == shop.id).count(),
        'visits': db.query(Visit).filter(Visit.shop_id == shop.id).count(),
        'storage': db.query(StoredSet).filter(
            StoredSet.shop_id == shop.id).count(),
        'pending_appointments': db.query(Appointment).filter(
            Appointment.shop_id == shop.id,
            Appointment.sync_state == PENDING).count(),
        'pending_storage_requests': db.query(StoredSet).filter(
            StoredSet.shop_id == shop.id,
            StoredSet.request_state == PENDING).count(),
        'pending_payouts': db.query(SalaryPayout).filter(
            SalaryPayout.shop_id == shop.id,
            SalaryPayout.sync_state == PENDING).count(),
        'queue_taken_at': last.taken_at if last else None,
    }


# ----------------------------------------------------------------------
# «Машина готова»
# ----------------------------------------------------------------------

class ReadyIn(BaseModel):
    client_phone: Optional[str] = None
    license_plate: Optional[str] = None
    order_local_id: Optional[int] = None


@router.post('/ready', summary='Сказать клиенту, что машина готова')
def tell_ready(payload: ReadyIn, db: Session = Depends(get_db),
               shop: Shop = Mine):
    """
    Открыл клиент страницу наряда (03.12.2026) — «готово» он увидит и там,
    даже если ни телефона, ни Телеграма у него нет.
    """
    from app.services import desk

    page = desk.say_ready(db, shop, payload.order_local_id,
                          normalize_plate(payload.license_plate) or None)
    answer = _tell_ready(payload, db, shop)
    if page and not answer['sent']:
        return {'sent': True, 'channel': 'page'}
    return answer


class StatusIn(ReadyIn):
    kind: str
    direction: Optional[str] = None


@router.post('/status', summary='Статус по машине клиенту: начали, перевели')
def tell_status(payload: StatusIn, db: Session = Depends(get_db), shop: Shop = Mine):
    from app.services import desk, notices

    plate = normalize_plate(payload.license_plate) or None
    text = notices.status_text(payload.kind, payload.direction)
    if text is None:
        raise HTTPException(status_code=422, detail='Неизвестный статус')
    page = desk.say(db, shop, payload.order_local_id, plate, text)
    if not payload.client_phone:
        return {'sent': page, 'channel': 'page' if page else None}
    answer = _tell_ready(payload, db, shop, KIND_STATUS,
                         notices.titled(shop_settings.title(db, shop), text, plate))
    if page and not answer['sent']:
        return {'sent': True, 'channel': 'page'}
    return answer


def _tell_ready(payload, db, shop, kind=KIND_READY, text=None):
    """
    Приёмщик нажал «сообщить, что готово».

    Шлём сразу, а не кладём в очередь до следующего прохода рассыльщика:
    человек ждёт машину сейчас, и сообщение через десять минут — это
    сообщение, которое он прочтёт уже у ворот.

    Ответ честный. Нечем сказать — так и говорим: приёмщик снимет
    трубку и позвонит, а не решит, что клиента уже позвали.
    """
    from app.models import Account
    from app.services import notices

    phone = normalize_phone(payload.client_phone)
    if not phone:
        return {'sent': False, 'reason': 'У клиента не записан телефон'}

    client = db.query(Client).filter(
        Client.phone == phone,
        Client.account_id == shop.account_id).first()

    if client is None:
        return {'sent': False,
                'reason': 'Клиент ещё не заходил в кабинет'}

    account = db.query(Account).filter(
        Account.id == shop.account_id).first()
    name = shop_settings.title(db, shop)
    plate = normalize_plate(payload.license_plate) or None

    try:
        channel = notices.send_now(
            db, client, account, kind,
            text or notices.ready_text(name, plate),
            about='order', about_id=payload.order_local_id)
    except Exception as e:
        return {'sent': False, 'reason': f'Не доставлено: {e}'}

    if channel is None:
        return {'sent': False,
                'reason': 'Клиент не подключил ни Телеграм, ни уведомления '
                          'в браузере'}

    return {'sent': True, 'channel': channel}


# ----------------------------------------------------------------------
# Фото из цеха
# ----------------------------------------------------------------------

@router.post('/master-link', summary='Ключ для QR-кода мастеру')
def master_link(shop: Shop = Mine):
    """
    Выдать одноразовый ключ, из которого цех нарисует QR.

    Адрес страницы цех собирает сам: он и так знает, по какому адресу
    стучится на сервер. Второе место, где хранится имя домена, — это
    второе место, где оно однажды разойдётся.
    """
    from app.api.photos import issue_link
    from app.services.photos import LINK_MINUTES

    return {'link': issue_link(shop.id), 'minutes': LINK_MINUTES}


@router.get('/photos', summary='Фото по наряду')
def order_photos(order_local_id: int, db: Session = Depends(get_db),
                 shop: Shop = Mine):
    """
    Что мастера прислали по этому наряду.

    Сами файлы цех не скачивает: их десятки мегабайт, а нужны они
    редко. Здесь — список, картинка берётся по ссылке, когда приёмщик
    решит посмотреть.
    """
    # Обложку цех держит у себя сам (docs/order_photo.md): в список
    # снимков мастеров она не идёт, иначе висела бы «не отправлено»
    rows = db.query(OrderPhoto).filter(
        OrderPhoto.shop_id == shop.id,
        OrderPhoto.kind != 'cover',
        OrderPhoto.order_local_id == order_local_id).order_by(
        OrderPhoto.created_at).all()

    return [{
        'id': row.id,
        'comment': row.comment,
        'author': row.author,
        'created_at': row.created_at,
        'sent_at': row.sent_at,
        'channel': row.channel,
        'error': row.last_error,
        # Видео — две недели, и цех его не показывает картинкой
        'media': row.media or 'photo',
    } for row in rows]


# ----------------------------------------------------------------------
# Кабинет мастера: «Начал» / «Готово» и ответы клиентов
# ----------------------------------------------------------------------

@router.get('/master-events', summary='Что нажали мастера на телефонах')
def master_events(db: Session = Depends(get_db), shop: Shop = Mine):
    """Цех забирает при живом обмене и сам начинает или заканчивает работу."""
    from app.services import master

    return {'events': [master.event_dict(row) for row in master.pending_events(db, shop)]}


@router.post('/master-events/{event_id}/done', summary='Цех применил нажатие')
def master_event_done(event_id: int, db: Session = Depends(get_db), shop: Shop = Mine):
    from app.services import master

    if not master.take_event(db, shop, event_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Нет такого события')
    return {'ok': True}


@router.get('/offers', summary='Ответы клиентов на предложения мастеров')
def offers(db: Session = Depends(get_db), shop: Shop = Mine):
    """
    Ответившие и не забранные, плюс молчащие дольше 10 минут — о них
    приёмщику напоминание позвонить.
    """
    from app.services import master

    return {'offers': master.offers_for_shop(db, shop)}


@router.post('/offers/{offer_id}/taken', summary='Цех разобрал ответ клиента')
def offer_taken(offer_id: int, db: Session = Depends(get_db), shop: Shop = Mine):
    from app.services import master

    if not master.take_offer(db, shop, offer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Нет такого предложения')
    return {'ok': True}


# ----------------------------------------------------------------------
# Машина с телефона (docs/order_photo.md)
# ----------------------------------------------------------------------

class ArrivalDoneIn(BaseModel):
    # Номер созданного наряда; пусто — приёмщик закрыл окно
    order_local_id: Optional[int] = None


@router.get('/arrivals', summary='Машины с телефона, ждущие наряда')
def pending_arrivals(db: Session = Depends(get_db), shop: Shop = Mine):
    """
    Ждущие — не разобранные и не старше двух часов. Цех спрашивает при
    каждом живом обмене и открывает окно создания наряда.
    """
    from app.services import arrivals

    return {'arrivals': [arrivals.to_dict(row)
                         for row in arrivals.pending(db, shop)]}


@router.get('/arrivals/{arrival_id}/photo', summary='Снимок машины с телефона')
def arrival_photo(arrival_id: int, db: Session = Depends(get_db),
                  shop: Shop = Mine):
    import os

    from fastapi.responses import FileResponse

    from app.services import arrivals, photos

    arrival = arrivals.of_shop(db, shop, arrival_id)
    if arrival is None or arrival.photo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Снимка нет')

    path = photos.full_path(arrival.photo)
    if not os.path.exists(path):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Файл не найден')

    return FileResponse(path, media_type='image/jpeg',
                        headers={'Cache-Control': 'private, max-age=86400'})


@router.post('/arrivals/{arrival_id}/done', summary='Цех разобрался с машиной')
def arrival_done(arrival_id: int, payload: ArrivalDoneIn,
                 db: Session = Depends(get_db), shop: Shop = Mine):
    """
    С номером наряда — снимок становится его обложкой; без номера —
    приёмщик закрыл окно, машина снимается и больше не всплывает.
    """
    from app.services import arrivals

    arrival = arrivals.of_shop(db, shop, arrival_id)
    if arrival is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail='Машины нет')

    arrivals.done(db, shop, arrival, payload.order_local_id)
    return {'ok': True}
