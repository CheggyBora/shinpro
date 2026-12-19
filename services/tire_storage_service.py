"""
Хранение шин: приёмка, поиск и выдача комплектов.

Раньше каждый метод открывал СВОЮ сессию базы данных, а остальная
программа работала в другой. Из-за этого запись, только что созданная
здесь, не была видна остальному коду, и её приходилось перезапрашивать
вручную. Теперь сервис работает в той же сессии, что и весь интерфейс.
"""
from datetime import timedelta

from sqlalchemy import or_

from models import TireStorage, Settings, Car
from utils import get_moscow_time, normalize_plate, normalize_phone

# Цены хранения по размеру, если в настройках ничего не задано
DEFAULT_STORAGE_PRICES = {
    13: 4000, 14: 4000, 15: 4000,
    16: 5000, 17: 5000, 18: 5000,
    19: 6000, 20: 6000,
    21: 8000, 22: 8000, 23: 8000, 24: 8000,
}


# Услуга прайса, которой хранение стоит в наряде
SERVICE_NAME = 'Хранение шин'


def takes_in(db, name):
    """«Хранение шин» в наряде — не просто строка, а приём комплекта (04.12.2026)."""
    from services import tariff
    return name == SERVICE_NAME and tariff.allowed(db, 'storage')


def lying(db, storage_ids):
    """Комплекты из этих, что ещё лежат: их строку из наряда не убрать."""
    ids = [i for i in storage_ids if i]
    return db.query(TireStorage).filter(TireStorage.id.in_(ids), TireStorage.status == 'stored').all() if ids else []


class TireStorageService:
    # Отметка о том, что сроки уже проставлены разом. Живёт в настройках,
    # а не в коде: иначе переустановка программы прошлась бы по складу
    # второй раз
    FILLED_KEY = 'storage_deadlines_filled'

    def __init__(self, db):
        self.db = db

    def calculate_price(self, diameter):
        """Цена хранения для конкретного размера шин."""
        try:
            diameter_num = int(str(diameter).upper().replace('R', ''))
        except (TypeError, ValueError):
            return 0.0

        if diameter_num not in DEFAULT_STORAGE_PRICES:
            return 0.0

        setting_key = f'storage_price_r{diameter_num}'
        price_setting = self.db.query(Settings).filter(Settings.key == setting_key).first()

        if price_setting and price_setting.value:
            try:
                return float(price_setting.value)
            except ValueError:
                pass

        return float(DEFAULT_STORAGE_PRICES[diameter_num])

    def line_of(self, storage):
        """Строка наряда с этим комплектом. Принят без наряда — её нет."""
        from models import WorkOrder, WorkOrderItem
        return self.db.query(WorkOrderItem).join(WorkOrder, WorkOrder.id == WorkOrderItem.work_order_id).filter(
            WorkOrderItem.storage_id == storage.id, WorkOrder.is_deleted.isnot(True)).first()

    def price_of(self, storage):
        """
        Сколько за хранение берут с клиента (владелец 19.12.2026): цену и
        скидку правят в наряде, и в акте должна стоять та же сумма, а не
        цена прайса на день приёма.
        """
        return self.prices_of([storage])[storage.id]

    def prices_of(self, storages):
        """То же для списка — одним запросом: {номер комплекта: сумма}."""
        from models import WorkOrder, WorkOrderItem
        from services.order_service import OrderService
        query = self.db.query(WorkOrderItem).join(WorkOrder, WorkOrder.id == WorkOrderItem.work_order_id).filter(
            WorkOrderItem.storage_id.isnot(None), WorkOrder.is_deleted.isnot(True))
        if len(storages) == 1:
            query = query.filter(WorkOrderItem.storage_id == storages[0].id)
        lines = {line.storage_id: line for line in query.all()}
        return {s.id: OrderService.item_total(lines[s.id]) if s.id in lines else float(s.price or 0)
                for s in storages}

    def set_price(self, storage, price):
        """
        Поменять сумму в «Хранении». Комплект в наряде — меняется и строка
        наряда. Наряд пробит — нельзя: клиент заплатил ту сумму, что в чеке.
        """
        from services.audit_service import AuditService
        line = self.line_of(storage)
        order = line.work_order if line is not None else storage.work_order
        if order is not None and order.status == 'paid':
            raise ValueError(f'Наряд №{order.id} уже пробит — сумма как в чеке, её не меняют')
        before = self.price_of(storage)
        if line is not None:
            # Выбрали итог, поэтому скидка с него уже не вычитается
            line.price, line.discount_percent, line.discount_manual = price, 0, True
        storage.price = price
        self.db.commit()
        if before != price:
            AuditService(self.db).log(
                AuditService.STORAGE_SUM, f'Комплект №{storage.id} ({storage.car_number}): {before:.0f} -> {price:.0f}',
                entity_type='tire_storage', entity_id=storage.id)
        return storage

    def sync_service_prices(self):
        """
        Цена хранения одна — та, что в блоке «Цены на хранение шин». Услуга
        «Хранение шин», добавленная прямо в наряд, берёт её же (04.12.2026:
        были две цены в двух местах прайса). Не коммитит.
        """
        from models import Service
        for row in self.db.query(Service).filter(Service.name == SERVICE_NAME).all():
            row.flat_price = None
            for diameter in DEFAULT_STORAGE_PRICES:
                price = self.calculate_price(diameter)
                if getattr(row, f'price_r{diameter}') != price:
                    setattr(row, f'price_r{diameter}', price)

    def storage_months(self):
        """Срок хранения в месяцах. Ноль — срок не ставим."""
        from services.settings_service import SettingsService

        return SettingsService(self.db).get_int('storage_months', '6')

    def deadline_for(self, accepted, months=None):
        """
        До какого числа лежит комплект, принятый в этот день.

        Месяц считаем как 30 дней, а не календарным сдвигом: разница
        в пару дней никого не касается, зато нет случая «приняли
        31 августа, а срок — 31 февраля».
        """
        if accepted is None:
            return None

        months = self.storage_months() if months is None else months
        if not months:
            return None

        return accepted + timedelta(days=30 * months)

    def set_deadline(self, storage_id, when):
        """
        Поставить комплекту свой срок.

        Договорились с человеком иначе — значит в базе должно стоять то,
        о чём договорились. Напоминание уйдёт по этому числу.
        """
        storage = self.get_storage_by_id(storage_id)
        if storage is None:
            return None

        storage.expires_at = when
        self.db.commit()
        self.db.refresh(storage)
        return storage

    def expiring(self, days=7):
        """
        Комплекты, у которых срок на исходе или уже вышел.

        Нужно и цеху — видеть, кому звонить, — и обмену: сервер по этим
        же числам предупреждает владельцев сам.
        """
        now = get_moscow_time()
        edge = now + timedelta(days=days)

        rows = self.db.query(TireStorage).filter(
            TireStorage.status == 'stored',
            TireStorage.expires_at.isnot(None),
            TireStorage.expires_at <= edge).all()

        return sorted(rows, key=lambda row: row.expires_at)

    def fill_missing_deadlines(self, again=False):
        """
        Проставить срок комплектам, принятым до того, как срок появился.

        Без этого у всего, что уже лежит на складе, срока нет, и
        владельцам никто не напомнит.

        Делается ровно один раз, и это важно. Пустой срок значит две
        разных вещи: «срока ещё не было в программе» и «приняли
        бессрочно, потому что так настроено». Отличить их по строке
        нельзя, поэтому отличаем по времени: при первом запуске новой
        версии бессрочных быть не может — настройки ещё не было. Дальше
        пустой срок означает только намеренно бессрочное хранение, и
        трогать его нельзя.
        """
        from services.settings_service import SettingsService

        settings = SettingsService(self.db)
        if not again and settings.get_raw(self.FILLED_KEY) == '1':
            return 0

        settings.set(self.FILLED_KEY, '1')

        months = self.storage_months()
        if not months:
            return 0

        rows = self.db.query(TireStorage).filter(
            TireStorage.status == 'stored',
            TireStorage.expires_at.is_(None),
            TireStorage.accepted_date.isnot(None)).all()

        for row in rows:
            row.expires_at = self.deadline_for(row.accepted_date, months)

        if rows:
            self.db.commit()

        return len(rows)

    def accept_storage(self, car_number, driver_license, storage_type, diameter,
                       brand, damage, wear, comments='', wheel_type=None,
                       client_id=None, client_name=None, client_phone=None,
                       vehicle_type=None, sizes=None):
        """Принять комплект на хранение. sizes — строки размера (services/tire_sizes)."""
        from services import tire_sizes
        if sizes:
            diameter = tire_sizes.max_diameter(sizes) or diameter
            brand = brand or tire_sizes.brands(sizes)
        try:
            storage = TireStorage(
                client_id=client_id,
                client_name=(client_name or '').strip() or None,
                client_phone=normalize_phone(client_phone) if client_phone else None,
                vehicle_type=vehicle_type,
                car_number=normalize_plate(car_number),
                driver_license=driver_license,
                storage_type=storage_type,
                diameter=diameter,
                sizes=tire_sizes.dump(sizes),
                brand=brand,
                damage=damage,
                wear=wear,
                comments=comments,
                wheel_type=wheel_type,
                price=self.calculate_price(diameter),
                status='stored'
            )
            storage.expires_at = self.deadline_for(get_moscow_time())
            self.db.add(storage)
            self.db.commit()
            self.db.refresh(storage)

            # Комплект должен появиться в кабинете владельца сразу:
            # человек уехал, а шины остались, и он это проверяет
            from services import sync_nudge

            sync_nudge.request('приняли комплект на хранение')

            return storage
        except Exception:
            self.db.rollback()
            raise

    def search_by_car_number(self, car_number):
        """
        Комплекты по номеру машины: и лежащие на хранении, и уже выданные.

        Номер ищется в любом написании.
        """
        return self.db.query(TireStorage).filter(
            TireStorage.car_number == normalize_plate(car_number)
        ).order_by(
            # 'stored' идёт после 'released' в алфавите, поэтому desc()
            TireStorage.status.desc(),
            TireStorage.accepted_date.desc()
        ).all()

    # ------------------------------------------------------------------
    # Заказ со склада: «едут» и «приехало» (решение владельца 13.11.2026)
    # ------------------------------------------------------------------

    def to_warehouse(self):
        """Приняли — надо отвезти на склад: по дню."""
        rows = self.db.query(TireStorage).filter(TireStorage.status == 'stored',
                                                 TireStorage.warehouse_state == 'to_send').all()
        return sorted(rows, key=lambda r: (r.warehouse_due is None, r.warehouse_due or get_moscow_time()))

    def mark_sent(self, storage):
        """Отвезли на склад."""
        if storage.warehouse_state != 'to_send':
            raise ValueError('Этот комплект не ждёт отправки на склад')
        storage.warehouse_state = 'sent'
        self.db.commit()
        return storage

    def move_calendar_tasks(self):
        """
        Один раз при обновлении (решение владельца 13.11.2026): хранение
        больше не в календаре. Открытые «Отвезти на склад №…» становятся
        «надо отвезти», «Привезти со склада №…» — «едут со склада»; сами
        задачи удаляются, раздел «Хранение» в календаре прячется.
        """
        import re
        from datetime import datetime as _dt
        from models import CalendarTask
        from models.calendar import STORAGE
        from services.calendar_service import CalendarService
        from services.settings_service import SettingsService
        settings = SettingsService(self.db)
        if settings.get('storage_out_of_calendar') == '1':
            return 0
        calendar = CalendarService(self.db)
        moved = 0
        for task in self.db.query(CalendarTask).filter(CalendarTask.category == STORAGE,
                                                       CalendarTask.deleted.is_(False)).all():
            if task.done_at is None:
                numbers = [int(n) for n in re.findall(r'\d+', task.storage_ref or '')]
                when = _dt.combine(task.due_date, _dt.min.time())
                if task.due_time:
                    hour, minute = (int(x) for x in task.due_time.split(':')[:2])
                    when = when.replace(hour=hour, minute=minute)
                for number in numbers:
                    row = self.db.query(TireStorage).filter(TireStorage.id == number,
                                                            TireStorage.status == 'stored').first()
                    if row is None:
                        continue
                    if task.title.startswith('Отвезти на склад'):
                        row.warehouse_state, row.warehouse_due = 'to_send', when
                    elif task.title.startswith('Привезти со склада') and row.delivery_state != 'arrived':
                        row.delivery_state, row.delivery_for = 'ordered', when
            calendar.delete(task)
            moved += 1
        try:
            from services import task_sections
            task_sections.set_hidden(self.db, STORAGE, True)
        except Exception:
            self.db.rollback()
        settings.set('storage_out_of_calendar', '1')
        self.db.commit()
        return moved

    def in_transit(self):
        """Комплекты, заказанные со склада и ещё не приехавшие, — по дате."""
        rows = self.db.query(TireStorage).filter(TireStorage.status == 'stored',
                                                 TireStorage.delivery_state == 'ordered').all()
        return sorted(rows, key=lambda r: (r.delivery_for is None, r.delivery_for or get_moscow_time()))

    def mark_arrived(self, storage, by=None):
        """
        Комплект привезли в цех. Задача «Привезти со склада» — сделана;
        клиенту сервер напишет «колёса приехали, ждём вас» при обмене.
        """
        from models import CalendarTask
        from services.calendar_service import CalendarService
        if storage.delivery_state != 'ordered':
            raise ValueError('Этот комплект не заказывали со склада')
        storage.delivery_state = 'arrived'
        storage.arrived_at = get_moscow_time()
        self.db.commit()
        calendar = CalendarService(self.db)
        for task in self.db.query(CalendarTask).filter(
                CalendarTask.storage_ref == str(storage.id), CalendarTask.done_at.is_(None),
                CalendarTask.deleted.is_(False)).all():
            if task.title.startswith('Привезти со склада'):
                calendar.set_done(task, True, by=by)
        try:
            from services import sync_nudge
            sync_nudge.request('комплект приехал')
        except Exception:
            pass
        return storage

    def search(self, text):
        """
        Комплекты «что помню» (решение владельца 08.11.2026): кусок номера,
        последние цифры телефона, имя владельца, марка шин, № комплекта.
        Сначала лежащие на хранении, потом выданные.

        Комплектов немного — сверяем здесь: SQLite не сравнивает кириллицу
        без учёта регистра, а «нокиан» должен найти «Nokian».
        """
        from services import search_service
        text = (text or '').strip()
        if not text:
            return self.get_all_stored()
        found = search_service.find(self.db, text)
        plates = {car.license_plate for car in self.db.query(Car).filter(
            or_(Car.id.in_(found['car_ids']), Car.client_id.in_(found['client_ids']))).all()} \
            if (found['car_ids'] or found['client_ids']) else set()
        query = search_service.Query(text)

        def known(row):
            return (row.id == found['number'] or row.car_number in plates
                    or (row.client_id is not None and row.client_id in found['client_ids']))

        def fields(row):
            from services import tire_sizes
            size = tire_sizes.label(row)
            return dict(texts=[row.client_name, row.brand, size, ''.join(ch for ch in size if ch.isdigit())],
                        plates=[row.car_number], phones=[row.client_phone])

        rows = self.get_all_stored()
        first = [row for row in rows if known(row)]
        rest = search_service.filter_rows([r for r in rows if not known(r)], query, fields)
        return first + rest

    def release_storage(self, storage_id):
        """Выдать комплект владельцу."""
        try:
            storage = self.db.query(TireStorage).filter(
                TireStorage.id == storage_id
            ).first()
            if not storage:
                return None

            if storage.status == 'released':
                raise ValueError(
                    f"Комплект №{storage_id} уже выдан "
                    f"{storage.released_date.strftime('%d.%m.%Y') if storage.released_date else ''}"
                )

            # Строку выданного из наряда можно убрать — сумму запоминаем
            storage.price = self.price_of(storage)
            storage.status = 'released'
            storage.released_date = get_moscow_time()
            self.db.commit()
            self.db.refresh(storage)

            from services import tire_sizes
            from services.audit_service import AuditService
            AuditService(self.db).log(
                AuditService.STORAGE_RELEASE,
                f"Выдан комплект №{storage_id} ({storage.car_number}, "
                f"{storage.storage_type}, {tire_sizes.label(storage)})",
                entity_type='tire_storage', entity_id=storage_id
            )

            from services import sync_nudge

            sync_nudge.request('выдали комплект')

            return storage
        except Exception:
            self.db.rollback()
            raise

    def get_all_stored(self):
        """Все комплекты: сначала лежащие на хранении, затем выданные."""
        return self.db.query(TireStorage).order_by(
            TireStorage.status.desc(),
            TireStorage.accepted_date.desc()
        ).all()

    def get_storage_by_id(self, storage_id):
        return self.db.query(TireStorage).filter(TireStorage.id == storage_id).first()
