"""
Прайс-лист: позиции целиком, а не строки по типам машин.

В базе одна услуга — это несколько строк: «Балансировка» для легкового,
джипа и категории С, у каждой свои цены по диаметрам. Цены и правда
разные, а вот время, расходник, вид и скидка почти всегда одни и те же —
и править их по трём строкам было мучением (решение владельца 28.10.2026).

Здесь всё, что делается с позицией как с целым: добавить, переименовать,
скрыть, вернуть, поменять свойство сразу у всех типов машин. Удалить —
services/catalog.py: позиция, по которой были наряды, в них остаётся.
"""
from models import Service
from services import directions

TYPES = (('car', 'Легковой'), ('suv', 'Джип'), ('truck', 'Категория С'))
TYPE_TITLES = dict(TYPES, all='Любой')
SHORT_TITLES = {'car': 'Легк', 'suv': 'Джип', 'truck': 'Кат.С', 'all': 'любые'}
RADII = tuple(range(13, 25))
# У категории С в прайсе только R15–R19 — как в таблице цен
TRUCK_RADII = tuple(range(15, 20))

FLAT, BY_RADIUS, EDITABLE = 'flat', 'radius', 'editable'


class PriceError(ValueError):
    """Понятная владельцу причина, почему позицию не сохранить."""


def radii_of(vehicle_type, db=None):
    if db is not None:
        from services import vehicle_classes
        return TRUCK_RADII if vehicle_classes.is_truck(db, vehicle_type) else RADII
    return TRUCK_RADII if vehicle_type == 'truck' else RADII


class PriceListService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Чтение
    # ------------------------------------------------------------------

    def _sorted(self, rows):
        from services import vehicle_classes
        keys = ['all'] + vehicle_classes.keys(self.db)
        return sorted(rows, key=lambda r: (keys.index(r.vehicle_type) if r.vehicle_type in keys else len(keys), r.id))

    def shown(self, rows):
        """Строки действующих классов: строки другого режима классов в «Свойствах» не показываем."""
        from services import vehicle_classes
        keys = set(vehicle_classes.keys(self.db)) | {'all'}
        return [r for r in rows if r.vehicle_type in keys]

    def rows(self, name, direction=None, active=True):
        query = self.db.query(Service).filter(Service.name == name, Service.is_deleted.isnot(True))
        if direction:
            query = query.filter(Service.direction == direction)
        if active is not None:
            query = query.filter(Service.is_active.isnot(False) if active
                                 else Service.is_active.is_(False))
        return self._sorted(query.all())

    def groups(self, direction=None):
        """[(направление, имя, [строки по типам])] — по одной на позицию."""
        query = self.db.query(Service).filter(Service.is_active.isnot(False))
        if direction:
            query = query.filter(Service.direction == direction)
        found = {}
        for row in query.order_by(Service.name).all():
            found.setdefault((row.direction or directions.TIRE, row.name), []).append(row)
        return [(key[0], key[1], self._sorted(rows)) for key, rows in found.items()]

    def hidden(self, direction=directions.TIRE):
        """Скрытые позиции — те, у которых не осталось ни одной видимой строки."""
        visible = {name for (name,) in self.db.query(Service.name).filter(
            Service.direction == direction, Service.is_active.isnot(False)).distinct()}
        # Работы у партнёров — свои строки, в скрытых прайса им не место
        names = {name for (name,) in self.db.query(Service.name).filter(
            Service.direction == direction, Service.is_active.is_(False),
            Service.is_deleted.isnot(True), Service.is_partner.isnot(True),
            Service.is_custom.isnot(True)).distinct()}
        return sorted(names - visible)

    def exists(self, name, direction):
        return bool(self.rows(name, direction))

    # ------------------------------------------------------------------
    # Добавление
    # ------------------------------------------------------------------

    def _check_name(self, name, direction):
        name = (name or '').strip()
        if not name:
            raise PriceError('Впишите название')
        if len(name) > 200:
            raise PriceError('Название слишком длинное')
        if self.exists(name, direction):
            raise PriceError(f'«{name}» уже есть в прайсе')
        if name in self.hidden(direction):
            raise PriceError(f'«{name}» скрыта — верните её кнопкой «Скрытые»')
        return name

    def add_service(self, name, direction=directions.TIRE, mode=BY_RADIUS,
                    prices=None, flat_price=None, is_extra=True,
                    consumable_cost=0.0, minutes=0):
        """
        Новая услуга.

        prices — {класс машины: {радиус: цена}}. Первый класс — основной: у
        кого цен не заполнили, у того они как у него. Если своих цен нет ни у
        кого, кроме основного, строка одна — «для любых машин»: так заведены
        почти все допы, и плодить одинаковые незачем.
        """
        name = self._check_name(name, direction)
        common = dict(direction=direction, is_active=True, is_extra=bool(is_extra),
                      consumable_cost=float(consumable_cost or 0),
                      duration_minutes=int(minutes or 0))

        if direction == directions.WASH:
            # У мойки цена по классу машины — её ставят в окне «Мойка»;
            # «вводят в наряде» — плавающая, как в шиномонтаже
            row = Service(name=name, vehicle_type='all', editable_price=(mode == EDITABLE), **common)
            self.db.add(row)
            self.db.commit()
            return [row]

        if mode == FLAT:
            if flat_price is None or float(flat_price) <= 0:
                raise PriceError('Впишите цену')
            row = Service(name=name, vehicle_type='all', flat_price=float(flat_price), **common)
            self.db.add(row)
            self.db.commit()
            return [row]

        if mode == EDITABLE:
            row = Service(name=name, vehicle_type='all', editable_price=True, **common)
            self.db.add(row)
            self.db.commit()
            return [row]

        prices = prices or {}
        from services import vehicle_classes
        kinds = vehicle_classes.classes(self.db)
        main = kinds[0]
        car = {int(r): float(v) for r, v in (prices.get(main['key']) or {}).items() if v is not None}
        if not any(car.values()):
            raise PriceError(f'Впишите цены для класса «{main["title"]}» хотя бы на один радиус')
        own = {kind['key']: {int(r): float(v) for r, v in (prices.get(kind['key']) or {}).items()
                             if v is not None}
               for kind in kinds[1:]}

        def row_for(vehicle_type, values):
            row = Service(name=name, vehicle_type=vehicle_type, **common)
            for radius in RADII:
                setattr(row, f'price_r{radius}', values.get(radius, car.get(radius, 0.0)))
            return row

        if not any(any(values.values()) for values in own.values()):
            rows = [row_for('all', car)]
        else:
            rows = [row_for(main['key'], car)] + [row_for(key, values) for key, values in own.items()]
        self.db.add_all(rows)
        self.db.commit()
        return rows

    def add_goods(self, name, price, purchase=None, direction=directions.TIRE):
        """Товар: одна цена на любую машину. Склад включён — встаёт и туда."""
        name = self._check_name(name, direction)
        try:
            price = float(str(price).replace(',', '.'))
        except (TypeError, ValueError):
            raise PriceError('Цена продажи — числом')
        if price <= 0:
            raise PriceError('Впишите цену продажи')
        if purchase not in (None, ''):
            try:
                purchase = float(str(purchase).replace(',', '.'))
            except ValueError:
                raise PriceError('Закупка — числом или пусто')
        else:
            purchase = None

        from services.stock_service import StockService
        stock = StockService(self.db)
        if stock.enabled():
            from models.stock import GOODS
            item = stock.save_item(None, direction=direction, kind=GOODS, name=name,
                                   price=price, purchase_price=purchase, unit='шт')
            return self.db.query(Service).filter(Service.id == item.service_id).first()

        row = Service(name=name, vehicle_type='all', direction=direction, is_goods=True,
                      is_extra=True, flat_price=price, purchase_price=purchase or 0.0,
                      is_active=True)
        self.db.add(row)
        self.db.commit()
        return row

    # ------------------------------------------------------------------
    # Переименовать, скрыть, вернуть
    # ------------------------------------------------------------------

    def rename(self, name, new_name, direction=directions.TIRE):
        new_name = (new_name or '').strip()
        if new_name == name:
            return
        new_name = self._check_name(new_name, direction)
        rows = self.db.query(Service).filter(Service.name == name,
                                             Service.direction == direction).all()
        if not rows:
            raise PriceError(f'«{name}» не найдена')
        for row in rows:
            row.name = new_name
        self._rename_in_settings(name, new_name)
        # Комплексы (16.12.2026) — состав по названию
        from services.package_service import PackageService
        PackageService(self.db).rename_service(direction, name, new_name)
        self.db.commit()

    def _rename_in_settings(self, old, new):
        """Имя хранится ещё в раскладке кнопок, вопросе про колесо и категориях мастеров."""
        from services.service_layout import _read_saved, save_layout
        from services.wheel_service import WheelSettings
        from models.employee_role import EmployeeRole

        layout = _read_saved(self.db)
        if layout and any(old in column for column in layout):
            save_layout(self.db, [[new if n == old else n for n in column] for column in layout])

        wheels = WheelSettings(self.db)
        names = wheels.names()
        if old in names:
            wheels.set_names([new if n == old else n for n in names])

        for role in self.db.query(EmployeeRole).all():
            if old in role.excluded:
                role.set_excluded([new if n == old else n for n in role.excluded])

        # Своё у сотрудников (11.12.2026) — тоже по названию
        import json
        from models import Employee
        from services.employee_role_service import EmployeeRoleService
        for person in self.db.query(Employee).filter(Employee.own_services.isnot(None)).all():
            own = EmployeeRoleService.own_of(person)
            if old in own:
                own[new] = own.pop(old)
                person.own_services = json.dumps(own, ensure_ascii=False, sort_keys=True)

    def hide(self, name, direction=directions.TIRE):
        """Скрыть из прайса и кнопок наряда. В старых нарядах позиция остаётся."""
        rows = self.rows(name, direction)
        for row in rows:
            row.is_active = False
        self.db.commit()
        return len(rows)

    def restore(self, name, direction=directions.TIRE):
        rows = self.rows(name, direction, active=False)
        for row in rows:
            row.is_active = True
        self.db.commit()
        return len(rows)

    # ------------------------------------------------------------------
    # Свойства — сразу у всех типов машин
    # ------------------------------------------------------------------

    @staticmethod
    def cost_field(row):
        return 'purchase_price' if row.is_goods else 'consumable_cost'

    def set_values(self, rows, field, values):
        """
        Поставить свойство. values — одно значение на все строки или
        {id строки: значение}, когда у типов машин оно своё.
        Возвращает [(строка, было, стало)] — только то, что поменялось.
        """
        changed = []
        for row in rows:
            value = values.get(row.id) if isinstance(values, dict) else values
            if value is None and field != 'flat_price':
                continue
            target = self.cost_field(row) if field == 'cost' else field
            old = getattr(row, target)
            if old != value:
                setattr(row, target, value)
                changed.append((row, old, value))
        if changed:
            self.db.commit()
        return changed


def merge_duplicates(db):
    """
    Одна позиция — одна строка на тип машины. Если строк на один тип две
    (так в прайсе оказался второй «Шиномонтаж» для легкового с ценой только
    на R16), оставляем ту, где заполнено больше цен, а лишнюю скрываем:
    в нарядах наряд брал любую из двух, как повезёт.
    """
    rows = db.query(Service).filter(Service.is_active.isnot(False)).order_by(Service.id).all()
    seen = {}
    for row in rows:
        seen.setdefault((row.direction, row.name, row.vehicle_type), []).append(row)
    hidden = []
    for same in seen.values():
        if len(same) < 2:
            continue
        keep = max(same, key=lambda r: (sum(1 for n in RADII if getattr(r, f'price_r{n}')),
                                        -r.id))
        for row in same:
            if row is not keep:
                row.is_active = False
                hidden.append(row)
    return hidden
