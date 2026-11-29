"""
Календарь задач и контрагенты (docs/calendar.md).

Задача одна и та же в цеху и на сервере: её узнают по uid, а не по
номеру строки. Номер строки у цеха свой, у сервера свой, а задачу
ставят с обеих сторон — из программы цеха и из дашборда, — и по
номеру они бы разошлись после первого же обмена.

Удалённую задачу не стираем, а помечаем: строка должна дожить до
обмена, иначе вторая сторона так и не узнает, что её удалили, и
задача воскреснет при следующей присылке.
"""
from sqlalchemy import (Column, Integer, String, Boolean, DateTime, Date,
                        Float, Text, ForeignKey, Index, UniqueConstraint)

from app.database import Base
from app.utils import now as shop_now

# Разделы задач — в этом порядке их показывают везде
WORK = 'work'
STORAGE = 'storage'
TIRES = 'tires'
PAINT = 'paint'
SUPPLY = 'supply'
CATEGORIES = (WORK, STORAGE, TIRES, PAINT, SUPPLY)

CATEGORY_TITLES = {
    WORK: 'Рабочая',
    STORAGE: 'Хранение',
    TIRES: 'Шины',
    PAINT: 'Покраска',
    SUPPLY: 'Поставки',
}

# Направление — слой календаря. У мойки свои задачи и свои контрагенты:
# хранение и покраска ей ни к чему, а поставщик химии шиномонтажу
# не нужен в списке (docs/calendar.md, «Мойка: свой слой календаря»)
TIRE = 'tire'
WASH = 'wash'
DIRECTIONS = (TIRE, WASH)

DIRECTION_CATEGORIES = {
    TIRE: (WORK, STORAGE, TIRES, PAINT),
    WASH: (WORK, SUPPLY),
}

# Откуда задача взялась
SOURCE_SHOP = 'shop'
SOURCE_DASHBOARD = 'dashboard'
SOURCE_AUTO = 'auto'
SOURCE_CABINET = 'cabinet'
SOURCES = (SOURCE_SHOP, SOURCE_DASHBOARD, SOURCE_AUTO, SOURCE_CABINET)

# Вид записи: задача — с галочкой, напоминает и переходит на завтра;
# комментарий — просто запись на день (решение владельца 29.10.2026)
KIND_TASK = 'task'
KIND_NOTE = 'note'
KINDS = (KIND_TASK, KIND_NOTE)


class Task(Base):
    __tablename__ = 'tasks'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False,
                     index=True)

    # uuid4 строкой. Задачам из кабинета — свой, предсказуемый
    # («cab-appt-12»): повторный запрос не должен ставить вторую
    uid = Column(String(40), nullable=False)

    # Всё, что было до мойки, — шиномонтаж: так и стоит по умолчанию
    direction = Column(String(10), default=TIRE, nullable=False,
                       server_default=TIRE)
    category = Column(String(10), default=WORK, nullable=False)
    due_date = Column(Date, nullable=False)
    # «HH:MM» или пусто: у «заказать грузики» времени нет
    due_time = Column(String(5), nullable=True)
    # До скольки — «HH:MM» или пусто. Без начала конца не бывает
    end_time = Column(String(5), nullable=True)
    kind = Column(String(10), default=KIND_TASK, nullable=False,
                  server_default=KIND_TASK)

    title = Column(String(200), nullable=False)
    note = Column(Text, nullable=True)

    license_plate = Column(String(50), nullable=True)
    # Для показа там, где клиента в базе нет
    client_name = Column(String(200), nullable=True)
    client_phone = Column(String(20), nullable=True)

    counterparty_uid = Column(String(40), nullable=True)
    # Номер комплекта хранения в цеху. Через запятую, если их несколько
    storage_ref = Column(String(100), nullable=True)
    amount = Column(Float, nullable=True)

    done_at = Column(DateTime, nullable=True)
    done_by = Column(String(100), nullable=True)
    deleted = Column(Boolean, default=False, nullable=False,
                     server_default='0')

    source = Column(String(20), default=SOURCE_SHOP, nullable=False)
    created_by = Column(String(100), nullable=True)

    # Время правки ставится руками, а не onupdate: при обмене это время
    # правки в цеху, а не время, когда строка доехала. По нему решается,
    # чья правка новее, и подменять его нельзя
    created_at = Column(DateTime, default=shop_now, nullable=False)
    updated_at = Column(DateTime, default=shop_now, nullable=False)

    # --- Работа у партнёра (решения владельца 13.11.2026) -------------
    # Задача, которую делает контрагент: сварка, покраска, заказ шин.
    # Наша цена — в наряде цеха, цена партнёра — только здесь и в отчётах
    partner_kind = Column(String(10), nullable=True)
    partner_status = Column(String(12), nullable=True)
    our_price = Column(Float, nullable=True)
    partner_price = Column(Float, nullable=True)
    needs_client = Column(Boolean, nullable=True)
    order_local_id = Column(Integer, nullable=True)
    pay_method = Column(String(10), nullable=True)
    pay_note = Column(String(300), nullable=True)
    paid_at = Column(DateTime, nullable=True)


class Counterparty(Base):
    """Поставщик, склад, покрасочная — с кем цех работает по задачам."""
    __tablename__ = 'counterparties'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False,
                     index=True)
    uid = Column(String(40), nullable=False)
    direction = Column(String(10), default=TIRE, nullable=False,
                       server_default=TIRE)

    name = Column(String(200), nullable=False)
    kind = Column(String(200), nullable=True)       # чем занимается
    contact = Column(String(200), nullable=True)
    phone = Column(String(40), nullable=True)
    email = Column(String(200), nullable=True)
    address = Column(String(300), nullable=True)
    inn = Column(String(20), nullable=True)
    note = Column(Text, nullable=True)
    # Ник в Telegram без «@»: задачу с контрагентом шлём и ему лично
    telegram = Column(String(64), nullable=True)
    # Чат партнёра с ботом организации: заявки и кнопки «Назначить
    # цену» / «Готово» уходят сюда (решение владельца 13.11.2026)
    telegram_chat_id = Column(String(32), nullable=True)
    # Исполнитель (делает работы для цеха) и/или заказчик (юрлицо, которое
    # платит с депозита), скидка заказчика — решение владельца 29.11.2026
    is_executor = Column(Boolean, default=True, nullable=False,
                         server_default='1')
    is_customer = Column(Boolean, default=False, nullable=False,
                         server_default='0')
    discount_percent = Column(Integer, default=0, nullable=False,
                              server_default='0')
    deleted = Column(Boolean, default=False, nullable=False,
                     server_default='0')

    updated_at = Column(DateTime, default=shop_now, nullable=False)


# uid уникален внутри точки: задача другой точки с тем же uid — другая
# задача, и затирать её чужим обменом нельзя
UniqueConstraint(Task.shop_id, Task.uid, name='uq_tasks_shop_uid')
UniqueConstraint(Counterparty.shop_id, Counterparty.uid,
                 name='uq_counterparties_shop_uid')

# Обмен спрашивает «что поменялось после», календарь — «что на эти дни»
Index('ix_tasks_shop_updated', Task.shop_id, Task.updated_at)
Index('ix_tasks_shop_due', Task.shop_id, Task.due_date)
Index('ix_counterparties_shop_updated', Counterparty.shop_id,
      Counterparty.updated_at)


class PartnerMessage(Base):
    """
    Переписка по работе у партнёра: сотрудники, партнёр и отметки системы
    («Партнёр назначил цену: 2 000 ₽»). Видят те, кто согласует, и главный.
    """
    __tablename__ = 'partner_messages'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False, index=True)
    task_uid = Column(String(40), nullable=False, index=True)
    author = Column(String(10), nullable=False)          # staff / partner / system
    name = Column(String(100), nullable=True)
    text = Column(Text, nullable=True)
    photo = Column(String(200), nullable=True)           # файл в папке фото
    telegram_message_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=shop_now, nullable=False)


class PartnerQuote(Base):
    """
    Цена работы на согласование клиенту (покраска, шины): ссылка без
    входа, клиент отвечает «Да» / «Нет» / «Позвоните».
    """
    __tablename__ = 'partner_quotes'

    id = Column(Integer, primary_key=True, autoincrement=True)
    shop_id = Column(Integer, ForeignKey('shops.id'), nullable=False, index=True)
    task_uid = Column(String(40), nullable=False, index=True)
    token = Column(String(40), nullable=False, unique=True, index=True)
    price = Column(Float, nullable=False)
    state = Column(String(10), nullable=False, default='pending')
    created_at = Column(DateTime, default=shop_now, nullable=False)
    answered_at = Column(DateTime, nullable=True)
