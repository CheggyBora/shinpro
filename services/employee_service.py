import hashlib

from models import Employee, WorkShift, SalaryTransaction
from sqlalchemy.orm import Session
from datetime import datetime
from utils import get_moscow_time

# Слишком простые ПИН для телефона мастера: их угадает любой, кто
# взял телефон со стола
SIMPLE_PINS = {'1234', '4321', '0123', '3210', '1212', '2580', '0852'}


def phone_pin_hash(pin):
    """Отпечаток ПИН — так же его считает сервер (app/services/master.py)."""
    return hashlib.sha256(f'tire-master-pin:{str(pin).strip()}'.encode('utf-8')).hexdigest()

class EmployeeService:
    def __init__(self, db: Session):
        self.db = db
    
    def register_employee(self, employee_id: int, name: str = None,
                          role_id=None, admin_percent=None, place=None) -> Employee:
        """
        Завести сотрудника. Категорию можно выбрать сразу: новому ещё
        ничего не начислено, и PIN тут не нужен. Менять её потом — по PIN.

        admin_percent — заводим администратора (решение владельца
        09.11.2026): категория «Администратор» и его процент с выручки.

        place — куда заводим: 'tire', 'wash', 'both'. Не сказали — как у категории.
        """
        existing = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if existing and not existing.is_active:
            raise ValueError(f"Номер {employee_id} — у убранного сотрудника {existing.title}. "
                             f"Верните его («Убранные») или возьмите другой номер")
        if existing:
            raise ValueError(f"Сотрудник с номером {employee_id} уже существует")

        if admin_percent is not None:
            admin_percent = float(admin_percent)
            if not 0 < admin_percent <= 100:
                raise ValueError("Процент администратора — от 0 до 100")
            from services.employee_role_service import EmployeeRoleService
            role_id = EmployeeRoleService(self.db).admin_role().id

        if role_id is not None:
            from services.employee_role_service import EmployeeRoleService
            role = EmployeeRoleService(self.db).get(role_id)
            if role is None:
                raise ValueError("Такой категории уже нет")
            if role.is_admin:
                place = 'both'
            elif place is None:
                place = role.place

        employee = Employee(place=place if place in ('tire', 'wash') else None,
                            id=employee_id, salary_percent=40.0,
                            name=(name or '').strip() or None,
                            role_id=role_id, admin_percent=admin_percent or 0.0)
        self.db.add(employee)
        self.db.commit()
        self.db.refresh(employee)
        return employee

    def set_name(self, employee_id: int, name: str) -> Employee:
        """
        Записать имя сотрудника.

        Имя не обязательно: у старых сотрудников его нет, и заставлять
        цех заполнять их разом незачем — где пусто, там останется номер.
        """
        employee = self.db.query(Employee).filter(
            Employee.id == employee_id).first()
        if employee is None:
            raise ValueError(f"Сотрудник №{employee_id} не найден")

        employee.name = (name or '').strip() or None
        self.db.commit()
        self.db.refresh(employee)
        return employee

    def set_phone_pin(self, employee_id: int, phone_pin: str, admin_pin: str) -> Employee:
        """
        ПИН для кабинета мастера на телефоне. Пусто — снять: телефон этого
        сотрудника сам выйдет из кабинета при ближайшем обмене.

        По админскому PIN: по ПИН мастера видно его заработок, и ставить
        его коллеге за спиной нельзя.
        """
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        audit = AuditService(self.db)
        if not AuthService(self.db).verify_pin(admin_pin):
            audit.log(AuditService.PIN_FAILED,
                      f"Неверный PIN при попытке задать ПИН телефона сотруднику №{employee_id}")
            raise ValueError("Неверный PIN-код")

        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            raise ValueError(f"Сотрудник №{employee_id} не найден")

        value = (phone_pin or '').strip()
        if value:
            if len(value) != 4 or not value.isdigit():
                raise ValueError("ПИН — ровно 4 цифры")
            if len(set(value)) == 1 or value in SIMPLE_PINS:
                raise ValueError("Слишком простой ПИН — его угадают. Придумайте другой")
        employee.phone_pin_hash = phone_pin_hash(value) if value else None
        self.db.commit()

        audit.log('employee.phone_pin',
                  f"Сотрудник №{employee_id}: ПИН телефона {'задан' if value else 'снят'}",
                  entity_type='employee', entity_id=employee_id)
        try:
            from services import sync_nudge
            sync_nudge.request('ПИН телефона мастера')
        except Exception:
            pass
        return employee

    def get_all_employees(self):
        return self.db.query(Employee).filter(Employee.is_active == True).all()

    def removed_employees(self):
        return self.db.query(Employee).filter(Employee.is_active.isnot(True)).order_by(Employee.id).all()

    def set_active(self, employee_id: int, active: bool, pin: str) -> Employee:
        """
        Убрать сотрудника или вернуть (решение владельца 29.11.2026: «просто
        можно убирать»). Ничего не удаляется: наряды, зарплата и выплаты по
        нему остаются в отчётах; из списков и со смены он пропадает. По
        админскому PIN — как смена категории и ставки.
        """
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        auth = AuthService(self.db)
        audit = AuditService(self.db)
        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            raise ValueError("Сотрудник не найден")
        if not auth.verify_pin(pin):
            audit.log(AuditService.PIN_FAILED,
                      f"Неверный PIN при попытке {'вернуть' if active else 'убрать'} "
                      f"сотрудника №{employee_id}")
            raise ValueError("Неверный PIN-код")
        if not active and self.db.query(WorkShift).filter(
                WorkShift.employee_id == employee_id, WorkShift.end_time.is_(None)).first():
            raise ValueError(f"{employee.title} сейчас на смене — сначала «Закончить смену»")
        employee.is_active = bool(active)
        self.db.commit()
        audit.log('employee.active',
                  f"Сотрудник №{employee_id} {employee.title}: {'возвращён' if active else 'убран'}",
                  entity_type='employee', entity_id=employee_id)
        try:
            from services import sync_nudge
            sync_nudge.request('сотрудник убран/возвращён')
        except Exception:
            pass
        return employee
    
    def update_role(self, employee_id: int, role_id, pin: str, place=None) -> Employee:
        """
        Сменить категорию сотрудника. От неё зависит, с каких услуг ему
        начисляется, — поэтому, как и ставка, только по админскому PIN.
        """
        from services.auth_service import AuthService
        from services.audit_service import AuditService
        from services.employee_role_service import EmployeeRoleService

        auth = AuthService(self.db)
        audit = AuditService(self.db)

        if not auth.verify_pin(pin):
            audit.log(AuditService.PIN_FAILED,
                      f"Неверный PIN при попытке сменить категорию "
                      f"сотрудника №{employee_id}")
            raise ValueError("Неверный PIN-код")

        roles = EmployeeRoleService(self.db)
        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if not employee:
            raise ValueError("Сотрудник не найден")

        old_title = roles.role_title(employee)
        roles.set_employee_role(employee_id, role_id, place)
        new_title = roles.role_title(employee)

        audit.log('employee.role_change',
                  f"Сотрудник №{employee_id}: категория «{old_title}» -> "
                  f"«{new_title}»",
                  entity_type='employee', entity_id=employee_id)
        return employee

    def update_salary_percent(self, employee_id: int, new_percent: float, pin: str,
                              direction: str = 'tire') -> Employee:
        """Ставка сотрудника: шиномонтажа или мойки — у каждой своя."""
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        auth = AuthService(self.db)
        audit = AuditService(self.db)

        if not auth.verify_pin(pin):
            audit.log(AuditService.PIN_FAILED,
                      f"Неверный PIN при попытке изменить ставку сотрудника №{employee_id}")
            raise ValueError("Неверный PIN-код")

        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if not employee:
            raise ValueError("Сотрудник не найден")
        # Ставка — процент: отрицательная или больше 100 — опечатка
        if new_percent is None or not 0 <= float(new_percent) <= 100:
            raise ValueError("Ставка — от 0 до 100%")

        if direction == 'shop':
            old_percent = employee.shop_percent
            employee.shop_percent = new_percent
            what = 'ставка магазина'
        elif direction == 'admin':
            old_percent = employee.admin_percent
            employee.admin_percent = new_percent
            what = 'ставка администратора'
        elif direction == 'wash':
            old_percent = employee.wash_percent
            employee.wash_percent = new_percent
            what = 'ставка мойки'
        else:
            old_percent = employee.salary_percent
            employee.salary_percent = new_percent
            what = 'ставка'
        self.db.commit()
        self.db.refresh(employee)

        audit.log(AuditService.SALARY_PERCENT_CHANGE,
                  f"Сотрудник №{employee_id}: {what} {old_percent}% -> {new_percent}%",
                  entity_type='employee', entity_id=employee_id)
        return employee
    
    def start_shift(self, employee_id: int) -> WorkShift:
        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if not employee:
            raise ValueError("Сотрудник не найден")
        if not employee.is_active:
            raise ValueError(f"{employee.title} убран из сотрудников — сначала верните его")
        
        active_shift = self.db.query(WorkShift).filter(
            WorkShift.employee_id == employee_id,
            WorkShift.end_time.is_(None)
        ).first()
        
        if active_shift:
            raise ValueError("У сотрудника уже есть открытая смена")

        # Съёмщик один на смене стоять не может: встаёт, когда мастер
        # уже там
        from services.employee_role_service import EmployeeRoleService
        roles = EmployeeRoleService(self.db)
        if not roles.can_work_alone(employee):
            if not any(self._covers(roles, other, employee)
                       for other in self._on_shift(exclude=employee_id)):
                raise ValueError(
                    f"{roles.role_title(employee)} не может стоять на смене "
                    f"один. Сначала на смену встаёт мастер")

        shift = WorkShift(employee_id=employee_id)
        self.db.add(shift)
        self.db.commit()
        self.db.refresh(shift)
        return shift
    
    def end_shift(self, employee_id: int) -> WorkShift:
        shift = self.db.query(WorkShift).filter(
            WorkShift.employee_id == employee_id,
            WorkShift.end_time.is_(None)
        ).first()
        
        if not shift:
            raise ValueError("Открытая смена не найдена")

        # Последний мастер не уходит, пока на смене остаётся съёмщик:
        # иначе съёмщик окажется на смене один
        from services.employee_role_service import EmployeeRoleService
        roles = EmployeeRoleService(self.db)
        leaving = self.db.query(Employee).filter(
            Employee.id == employee_id).first()
        if roles.can_work_alone(leaving):
            staying = self._on_shift(exclude=employee_id)
            alone = [e for e in staying if not roles.can_work_alone(e)
                     and not any(self._covers(roles, other, e) for other in staying)]
            if alone:
                numbers = ', '.join(f'№{e.id}' for e in alone)
                raise ValueError(
                    f"Нельзя: на смене останется без мастера {numbers}. "
                    f"Сначала закончите смену ему")

        shift.end_time = get_moscow_time()
        self.db.commit()
        self.db.refresh(shift)
        return shift
    
    @staticmethod
    def _covers(roles, master, helper):
        """Съёмщику нужен мастер своего направления: мойщик его не заменит."""
        return roles.can_work_alone(master) and (
            not master.place or not helper.place or master.place == helper.place)

    def _on_shift(self, exclude=None):
        """Сотрудники, у которых сейчас открыта смена."""
        rows = self.db.query(Employee).join(
            WorkShift, WorkShift.employee_id == Employee.id).filter(
                WorkShift.end_time.is_(None)).all()
        return [e for e in rows if e.id != exclude]

    def get_active_shifts(self):
        return self.db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()
    
    def get_salary_report(self, employee_id: int, date_from: datetime, date_to: datetime):
        # День — это смены, открытые в этот день (решение владельца
        # 27.10.2026): начисление — в смене, где оплатили наряд
        from models import WorkOrder
        from services import workday

        transactions = self.db.query(SalaryTransaction).join(
            WorkOrder, SalaryTransaction.work_order_id == WorkOrder.id).filter(
            SalaryTransaction.employee_id == employee_id,
            workday.orders_filter(self.db, date_from, date_to)
        ).all()
        
        return transactions
