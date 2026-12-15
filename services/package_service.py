"""
Комплексы услуг (владелец 16.12.2026).

Комплекс — кнопка среди услуг наряда, которая одним нажатием добавляет
несколько строк: «Съем+Установка ×4, Шиномонтаж ×4, Балансировка ×4».
Только для скорости: в наряде это обычные отдельные строки — цена из
прайса под диаметр и класс машины, зарплата, склад, возврат как всегда.

Комплекс свой у шиномонтажа и у мойки. Показывать можно для всех
диаметров и классов машин или только для отмеченных.

Услуги в составе — по названию (как исключения категорий сотрудников):
у шиномонтажа одна услуга заведена строкой на каждый класс машин, в наряд
встаёт строка класса этого наряда. Услуги нет для этого класса или её
скрыли — строку пропускаем и говорим какую.
"""
from models import Service, ServicePackage, WorkOrder
from services import directions

DIRECTIONS = (directions.TIRE, directions.WASH)
DIAMETERS = tuple(f'R{r}' for r in range(13, 25))
MAX_NAME = 100
MAX_PARTS = 30


class PackageService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Список и правка
    # ------------------------------------------------------------------

    def all(self, direction, hidden=False):
        query = self.db.query(ServicePackage).filter(ServicePackage.direction == direction)
        query = query.filter(ServicePackage.is_active.is_(False) if hidden else ServicePackage.is_active.isnot(False))
        return query.order_by(ServicePackage.id).all()

    def get(self, package_id):
        row = self.db.query(ServicePackage).filter(ServicePackage.id == int(package_id)).first()
        if row is None:
            raise ValueError('Комплекс не найден')
        return row

    def _clean_name(self, direction, name, skip_id=None):
        name = ' '.join((name or '').split())
        if not name:
            raise ValueError('Впишите название комплекса')
        if len(name) > MAX_NAME:
            raise ValueError(f'Название — не длиннее {MAX_NAME} знаков')
        same = self.db.query(ServicePackage).filter(
            ServicePackage.direction == direction, ServicePackage.name == name)
        if skip_id is not None:
            same = same.filter(ServicePackage.id != skip_id)
        if same.first():
            raise ValueError(f'Комплекс «{name}» уже есть')
        return name

    def add(self, direction, name):
        if direction not in DIRECTIONS:
            raise ValueError('Комплекс — для шиномонтажа или мойки')
        row = ServicePackage(direction=direction, name=self._clean_name(direction, name), is_active=True)
        self.db.add(row)
        self.db.commit()
        return row

    def rename(self, package_id, name):
        row = self.get(package_id)
        row.name = self._clean_name(row.direction, name, skip_id=row.id)
        self.db.commit()
        return row

    def names_for(self, direction):
        """Что можно положить в комплекс: услуги и товары направления, без хранения."""
        from services.tire_storage_service import takes_in
        rows = self.db.query(Service.name).filter(
            Service.direction == direction, Service.is_active.isnot(False),
            Service.is_partner.isnot(True), Service.is_custom.isnot(True)).distinct().all()
        return sorted({name for (name,) in rows if name and not takes_in(self.db, name)})

    def set_parts(self, package_id, parts):
        row = self.get(package_id)
        known = set(self.names_for(row.direction)) | {p['name'] for p in row.parts}
        clean = []
        for part in parts or []:
            name = str((part or {}).get('name') or '').strip()
            if not name:
                continue
            if name not in known:
                raise ValueError(f'«{name}» нет в прайсе')
            raw = part.get('qty')
            try:
                qty = 1 if raw is None or raw == '' else int(raw)
            except (TypeError, ValueError):
                raise ValueError(f'«{name}»: количество — целым числом')
            if not 1 <= qty <= 99:
                raise ValueError(f'«{name}»: количество — от 1 до 99')
            if any(c['name'] == name for c in clean):
                raise ValueError(f'«{name}» уже есть в комплексе — поменяйте количество')
            clean.append({'name': name, 'qty': qty})
        if len(clean) > MAX_PARTS:
            raise ValueError(f'В комплексе — не больше {MAX_PARTS} строк')
        row.set_parts(clean)
        self.db.commit()
        return row

    def set_diameters(self, package_id, values):
        """None или пусто — для всех диаметров."""
        import json
        row = self.get(package_id)
        chosen = [v for v in DIAMETERS if v in set(values or [])]
        row.diameters = json.dumps(chosen) if chosen and len(chosen) < len(DIAMETERS) else None
        self.db.commit()
        return row

    def class_options(self, direction):
        from services import vehicle_classes
        return vehicle_classes.classes(self.db, direction)

    def set_classes(self, package_id, values):
        """None или пусто — для всех классов машин."""
        import json
        row = self.get(package_id)
        keys = [c['key'] for c in self.class_options(row.direction)]
        chosen = [k for k in keys if k in set(values or [])]
        row.classes = json.dumps(chosen) if chosen and len(chosen) < len(keys) else None
        self.db.commit()
        return row

    def hide(self, package_id, hidden=True):
        row = self.get(package_id)
        row.is_active = not hidden
        self.db.commit()
        return row

    def delete(self, package_id):
        row = self.get(package_id)
        name = row.name
        self.db.delete(row)
        self.db.commit()
        return name

    def rename_service(self, direction, old, new):
        """Услугу переименовали в прайсе — в комплексах тоже (без commit)."""
        for row in self.db.query(ServicePackage).filter(ServicePackage.direction == direction).all():
            parts = row.parts
            if any(p['name'] == old for p in parts):
                row.set_parts([dict(p, name=new) if p['name'] == old else p for p in parts])

    # ------------------------------------------------------------------
    # В наряде
    # ------------------------------------------------------------------

    @staticmethod
    def _class_of(order, direction):
        return order.wash_class if direction == directions.WASH else order.vehicle_type

    def fits(self, package, order):
        """Кнопку показывать в этом наряде: диаметр и класс машины подходят."""
        if order is None:
            return True
        if package.direction == directions.TIRE and package.diameter_list:
            if (order.wheel_diameter or '').upper() not in package.diameter_list:
                return False
        if package.class_list:
            if self._class_of(order, package.direction) not in package.class_list:
                return False
        return True

    def _rows(self, direction, vehicle):
        """{название: строка прайса} для класса машин: своя строка важнее общей."""
        rows = self.db.query(Service).filter(
            Service.is_active.isnot(False), Service.direction == direction,
            Service.is_partner.isnot(True), Service.is_custom.isnot(True),
            Service.vehicle_type.in_([vehicle or 'car', 'all'])).order_by(Service.id).all()
        found = {}
        for row in rows:
            if row.name not in found or row.vehicle_type == vehicle:
                found[row.name] = row
        return found

    def plan(self, package, order):
        """[(строка прайса или None, количество, название)] — что встанет в наряд."""
        from services.tire_storage_service import takes_in
        vehicle = order.vehicle_type if order is not None else None
        if vehicle is None:
            from services import vehicle_classes
            vehicle = vehicle_classes.tire_class(self.db, 'car')
        rows = self._rows(package.direction, vehicle)
        result = []
        for part in package.parts:
            row = rows.get(part['name'])
            if row is not None and takes_in(self.db, row.name):
                row = None
            result.append((row, part['qty'], part['name']))
        return result

    def price(self, package, order):
        """Сколько выйдет по прайсу для наряда; без наряда — если у всех цена одна."""
        from services.order_service import OrderService
        total = 0.0
        for row, qty, _name in self.plan(package, order):
            if row is None:
                continue
            if order is not None:
                total += (OrderService.price_for(row, order.wheel_diameter, order.wash_class) or 0) * qty
            elif row.flat_price is not None:
                total += row.flat_price * qty
            else:
                return None
        return total

    @staticmethod
    def parts_text(package):
        return ', '.join(f"{p['name']} ×{p['qty']}" for p in package.parts)

    def buttons(self, direction, order):
        """Комплексы для кнопок наряда: только подходящие диаметру и классу."""
        return [p for p in self.all(direction) if p.parts and self.fits(p, order)]

    def apply(self, order_id, package_id):
        """
        Добавить комплекс в наряд: строки в порядке комплекса, с количеством.
        Возвращает ([«Услуга ×4», …] что добавили, [что пропустили и почему]).
        Услуга уже есть в наряде — прибавляется к её строке, как при обычном нажатии.
        """
        from services.order_service import OrderService
        order = self.db.query(WorkOrder).filter(WorkOrder.id == int(order_id)).first()
        if order is None:
            raise ValueError('Наряд не найден')
        package = self.get(package_id)
        if not package.is_active:
            raise ValueError('Комплекс скрыт в прайсе')
        if package.direction not in directions.parse(order.directions):
            raise ValueError('Это комплекс мойки — сначала «+ Мойка» в наряде' if package.direction == directions.WASH
                             else 'Это комплекс шиномонтажа — сначала «+ Шиномонтаж» в наряде')
        if not self.fits(package, order):
            raise ValueError(f'Комплекс «{package.name}» не для этого диаметра или класса машины')
        orders = OrderService(self.db)
        added, skipped = [], []
        for row, qty, name in self.plan(package, order):
            if row is None:
                skipped.append(f'«{name}» — нет в прайсе для этой машины')
                continue
            try:
                orders.add_service_to_order(order.id, row.id, quantity=qty)
                added.append(f'{name} ×{qty}')
            except ValueError as e:
                self.db.rollback()
                skipped.append(f'«{name}» — {e}')
        return added, skipped
