"""
Категории сотрудников и услуги, с которых им не начисляется.

Список задаётся на категорию, а не на человека: пришёл новый съёмщик —
поставили ему категорию, и всё уже настроено.

Правки действуют на будущие оплаты. Уже начисленное не пересчитывается:
разбор каждого начисления сохранён вместе с ним.
"""
from sqlalchemy.orm import Session

from models import Employee, EmployeeRole, Service

# Категории по умолчанию заводятся один раз. Без отметки удалённые
# владельцем возвращались бы при каждом запуске
SEEDED_KEY = 'employee_roles_seeded'

# Исключений по умолчанию нет ни у кого: какие услуги считать «только
# для мастеров», решает владелец. Пока он не отметил, считается как
# раньше — со всего.
# (название, может ли стоять на смене один)
DEFAULT_ROLES = [('Мастер', True), ('Сезонный мастер', True),
                 ('Сезонный съёмщик', False)]


# Категории мойки (решение владельца 03.12.2026) — когда мойка включена
WASH_ROLES = ['Мойщик', 'Детейлер']
PLACES = ('tire', 'wash')


def works_in(employee, direction):
    """Предлагать ли человека на это направление. Пусто — работает везде."""
    return direction not in PLACES or (employee.place or direction) == direction


class EmployeeRoleService:
    def __init__(self, db: Session):
        self.db = db

    def ensure_defaults(self):
        from services.settings_service import SettingsService

        settings = SettingsService(self.db)
        if settings.get(SEEDED_KEY) == '1':
            return
        if not self.db.query(EmployeeRole).count():
            for title, alone in DEFAULT_ROLES:
                self.db.add(EmployeeRole(title=title, can_work_alone=alone))
        settings.set(SEEDED_KEY, '1', commit=False)
        self.db.commit()

    # ------------------------------------------------------------------
    # Категории
    # ------------------------------------------------------------------

    ADMIN_SEEDED_KEY = 'employee_role_admin_seeded'
    ADMIN_TITLE = 'Администратор'

    def ensure_admin(self):
        """
        Категория «Администратор» — один раз. Удалили или сняли отметку —
        не возвращаем: значит, у владельца администратора нет.
        """
        from services.settings_service import SettingsService
        settings = SettingsService(self.db)
        if settings.get(self.ADMIN_SEEDED_KEY) == '1':
            return
        if not self.db.query(EmployeeRole).filter(EmployeeRole.is_admin.is_(True)).first():
            same = self.db.query(EmployeeRole).filter(
                EmployeeRole.title == self.ADMIN_TITLE).first()
            if same is not None:
                same.is_admin = True
            else:
                self.db.add(EmployeeRole(title=self.ADMIN_TITLE, can_work_alone=True,
                                         is_admin=True))
        settings.set(self.ADMIN_SEEDED_KEY, '1', commit=False)
        self.db.commit()

    def admin_role(self):
        """Категория администратора. Её удалили — заводим заново: человека
        отметили администратором при создании, значит, она нужна."""
        self.roles()
        role = self.db.query(EmployeeRole).filter(EmployeeRole.is_admin.is_(True)).order_by(
            EmployeeRole.id).first()
        if role is None:
            role = self.db.query(EmployeeRole).filter(EmployeeRole.title == self.ADMIN_TITLE).first()
            if role is None:
                role = EmployeeRole(title=self.ADMIN_TITLE, can_work_alone=True)
                self.db.add(role)
            role.is_admin = True
            self.db.commit()
        return role

    PLACES_SEEDED_KEY = 'employee_role_places_seeded'
    WASH_SEEDED_KEY = 'employee_role_wash_seeded'

    def ensure_places(self):
        """
        Где работает категория — один раз каждой стандартной; мойщика и
        детейлера заводим, когда включена мойка. Своим категориям владельца
        ничего не проставляем: они, как и были, работают везде.
        """
        from services import directions
        from services.settings_service import SettingsService
        settings = SettingsService(self.db)
        changed = False
        if settings.get(self.PLACES_SEEDED_KEY) != '1':
            titles = [title for title, _alone in DEFAULT_ROLES]
            for role in self.db.query(EmployeeRole).filter(EmployeeRole.title.in_(titles)).all():
                role.place = 'tire'
            settings.set(self.PLACES_SEEDED_KEY, '1', commit=False)
            changed = True
        if directions.wash_on(self.db) and settings.get(self.WASH_SEEDED_KEY) != '1':
            for title in WASH_ROLES:
                role = self.db.query(EmployeeRole).filter(EmployeeRole.title == title).first()
                if role is None:
                    role = EmployeeRole(title=title, can_work_alone=True)
                    self.db.add(role)
                role.place = 'wash'
            settings.set(self.WASH_SEEDED_KEY, '1', commit=False)
            changed = True
        if changed:
            self.db.commit()

    def roles(self):
        self.ensure_defaults()
        self.ensure_admin()
        self.ensure_places()
        return self.db.query(EmployeeRole).order_by(EmployeeRole.id).all()

    def offered(self):
        """Категории на выбор: выключенного направления в списке нет."""
        from services import directions
        enabled = directions.enabled(self.db)
        return [r for r in self.roles() if r.is_admin or r.place is None or r.place in enabled]

    def set_place(self, role_id, place):
        """Где работает категория — сразу у всех, кто в ней."""
        role = self.get(role_id)
        if role is None:
            raise ValueError('Категория не найдена')
        role.place = place if place in PLACES else None
        self.db.query(Employee).filter(Employee.role_id == role_id).update(
            {Employee.place: role.place}, synchronize_session=False)
        self.db.commit()
        return role

    def service_groups(self, role):
        """Услуги галочками «не начислять»: у мойщиков исключать нечего."""
        from services import directions
        groups = []
        if directions.tire_on(self.db) and (role.is_admin or role.place != 'wash'):
            groups.append(('Шиномонтаж', self.service_names('tire')))
        if role.is_admin and directions.wash_on(self.db):
            groups.append(('Мойка', self.service_names('wash')))
        return groups

    def get(self, role_id):
        if role_id is None:
            return None
        return self.db.query(EmployeeRole).filter(
            EmployeeRole.id == role_id).first()

    def _clean_title(self, title, skip_id=None):
        title = (title or '').strip()
        if not title:
            raise ValueError('Укажите название категории')
        same = self.db.query(EmployeeRole).filter(EmployeeRole.title == title)
        if skip_id is not None:
            same = same.filter(EmployeeRole.id != skip_id)
        if same.first():
            raise ValueError(f'Категория «{title}» уже есть')
        return title

    def add(self, title):
        self.ensure_defaults()
        role = EmployeeRole(title=self._clean_title(title))
        self.db.add(role)
        self.db.commit()
        return role

    def rename(self, role_id, title):
        role = self.get(role_id)
        if role is None:
            raise ValueError('Категория не найдена')
        role.title = self._clean_title(title, skip_id=role_id)
        self.db.commit()
        return role

    def count_employees(self, role_id):
        return self.db.query(Employee).filter(
            Employee.role_id == role_id).count()

    def delete(self, role_id):
        """Удалить категорию. Её сотрудники становятся обычными мастерами."""
        role = self.get(role_id)
        if role is None:
            return 0
        moved = self.db.query(Employee).filter(
            Employee.role_id == role_id).update(
                {Employee.role_id: None}, synchronize_session=False)
        self.db.delete(role)
        self.db.commit()
        return moved

    def set_excluded(self, role_id, names):
        role = self.get(role_id)
        if role is None:
            raise ValueError('Категория не найдена')
        before = role.excluded
        role.set_excluded(names)
        self.db.commit()

        # Это правка того, сколько людям начисляется, — в журнал
        after = role.excluded
        added, removed = sorted(after - before), sorted(before - after)
        if added or removed:
            from services.audit_service import AuditService
            parts = []
            if added:
                parts.append('не начислять: ' + ', '.join(added))
            if removed:
                parts.append('снова начислять: ' + ', '.join(removed))
            AuditService(self.db).log(
                'employee_role.services',
                f"Категория «{role.title}»: " + '; '.join(parts),
                entity_type='employee_role', entity_id=role.id)
        return role

    def set_can_work_alone(self, role_id, value):
        role = self.get(role_id)
        if role is None:
            raise ValueError('Категория не найдена')
        role.can_work_alone = bool(value)
        self.db.commit()
        return role

    def set_admin(self, role_id, value):
        role = self.get(role_id)
        if role is None:
            raise ValueError('Категория не найдена')
        role.is_admin = bool(value)
        self.db.commit()
        return self.set_place(role_id, None) if value else role

    def is_admin(self, employee):
        role = self.role_of(employee)
        return bool(role is not None and role.is_admin)

    def can_work_alone(self, employee):
        """Без категории — обычный мастер: может."""
        role = self.role_of(employee)
        return True if role is None else role.can_work_alone is not False

    def service_names(self, direction=None):
        """
        Услуги, которые можно исключить: работы из прайса, без товаров.
        По названию — одна строка на «Правку» для всех типов машин.
        direction — только этого направления ('tire', 'wash').
        """
        query = self.db.query(Service.name).filter(
            Service.is_active.isnot(False),
            Service.is_goods.isnot(True))
        if direction == 'tire':
            query = query.filter((Service.direction == 'tire') | Service.direction.is_(None))
        elif direction:
            query = query.filter(Service.direction == direction)
        return sorted({name for (name,) in query.distinct().all() if name})

    # ------------------------------------------------------------------
    # Сотрудник
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Своё у сотрудника поверх категории (владелец 11.12.2026): новенькому
    # сняли правку, выучился — добавили; мастеру сняли одну услугу
    # ------------------------------------------------------------------

    @staticmethod
    def own_of(employee):
        """{название: получает ли} — только то, что отличается от категории."""
        import json
        try:
            data = json.loads(getattr(employee, 'own_services', None) or '{}')
        except ValueError:
            data = {}
        return {str(k): bool(v) for k, v in data.items() if k} if isinstance(data, dict) else {}

    def excluded_for(self, employee):
        """С каких услуг человеку не начислять: категория плюс его своё."""
        role = self.role_of(employee)
        excluded = set(role.excluded) if role is not None else set()
        for name, paid in self.own_of(employee).items():
            if paid:
                excluded.discard(name)
            else:
                excluded.add(name)
        return excluded

    def set_own(self, employee_id, name, paid):
        """Поставить или снять услугу одному человеку. Совпало с категорией — своё убираем."""
        import json
        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            raise ValueError(f'Сотрудник №{employee_id} не найден')
        name = (name or '').strip()
        if not name:
            raise ValueError('Не указана услуга')
        role = self.role_of(employee)
        base_paid = name not in (role.excluded if role is not None else set())
        own = self.own_of(employee)
        if bool(paid) == base_paid:
            own.pop(name, None)
        else:
            own[name] = bool(paid)
        employee.own_services = json.dumps(own, ensure_ascii=False, sort_keys=True) if own else None
        self.db.commit()
        return employee

    def reset_own(self, employee_id):
        """«Как в категории»: своё у человека убрать."""
        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            raise ValueError(f'Сотрудник №{employee_id} не найден')
        employee.own_services = None
        self.db.commit()
        return employee

    def role_of(self, employee):
        if employee is None or employee.role_id is None:
            return None
        return self.get(employee.role_id)

    def set_employee_role(self, employee_id, role_id, place=None):
        employee = self.db.query(Employee).filter(
            Employee.id == employee_id).first()
        if employee is None:
            raise ValueError(f'Сотрудник №{employee_id} не найден')
        if role_id is not None and self.get(role_id) is None:
            raise ValueError('Такой категории уже нет')
        before, role = employee.role_id, self.get(role_id)
        employee.role_id = role_id
        # Место выбрали сами — оно; сменили категорию — место этой категории
        if role is not None and role.is_admin:
            employee.place = None
        elif place is not None:
            employee.place = place if place in PLACES else None
        elif role_id != before:
            employee.place = role.place if role is not None else None
        self.db.commit()
        return employee

    def role_title(self, employee):
        role = self.role_of(employee)
        if role is None:
            return 'Мойщик' if employee is not None and employee.place == 'wash' else 'Мастер'
        return role.title
