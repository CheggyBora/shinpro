"""
Свои услуги у сотрудника поверх категории (владелец 11.12.2026).

  · у категории — базовый набор; человеку можно снять или добавить услугу;
  · совпало с категорией — своё убирается само; «Как в категории» — всё своё долой;
  · расчёт зарплаты берёт категорию плюс своё;
  · переименовали услугу в прайсе — своё у человека переименовалось тоже.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('employee_services')

from config import init_db, SessionLocal
from models import Employee, EmployeeRole
from services.employee_role_service import EmployeeRoleService
from services.salary_service import SalaryService

init_db()
db = SessionLocal()
roles = EmployeeRoleService(db)

novice = EmployeeRole(title='Ученик')
novice.set_excluded(['Правка литого диска', 'Балансировка'])
db.add(novice)
db.commit()
kid = Employee(id=11, name='Новенький', salary_percent=30, role_id=novice.id)
master = Employee(id=12, name='Мастер', salary_percent=40)
db.add_all([kid, master])
db.commit()

print('=== Как в категории ===')
check('новенькому — без правки и балансировки',
      roles.excluded_for(kid) == {'Правка литого диска', 'Балансировка'}, str(roles.excluded_for(kid)))
check('мастеру без категории — со всего', roles.excluded_for(master) == set())

print('\n=== Выучил балансировку — добавили только ему ===')
roles.set_own(kid.id, 'Балансировка', True)
db.refresh(kid)
check('с балансировки теперь начисляется', 'Балансировка' not in roles.excluded_for(kid))
check('правка — по-прежнему нет', 'Правка литого диска' in roles.excluded_for(kid))
check('категория не изменилась', novice.excluded == {'Правка литого диска', 'Балансировка'})

print('\n=== Мастеру сняли правку ===')
roles.set_own(master.id, 'Правка литого диска', False)
db.refresh(master)
check('мастеру с правки — нет', roles.excluded_for(master) == {'Правка литого диска'})

print('\n=== В расчёте зарплаты ===')
people = {emp_id: excluded for emp_id, _p, excluded in SalaryService(db)._people_of([kid.id, master.id])}
check('новенький: только правка исключена', people[kid.id] == {'Правка литого диска'}, str(people[kid.id]))
check('мастер: правка исключена', people[master.id] == {'Правка литого диска'}, str(people[master.id]))

print('\n=== Совпало с категорией — своё убралось ===')
roles.set_own(kid.id, 'Балансировка', False)
db.refresh(kid)
check('своего не осталось', roles.own_of(kid) == {} and kid.own_services is None, str(kid.own_services))

print('\n=== «Как в категории» ===')
roles.set_own(kid.id, 'Правка литого диска', True)
roles.reset_own(kid.id)
db.refresh(kid)
check('всё своё убрано', kid.own_services is None)
check('снова как у категории', roles.excluded_for(kid) == novice.excluded)

print('\n=== Переименовали услугу в прайсе ===')
from services.price_list_service import PriceListService
PriceListService(db)._rename_in_settings('Правка литого диска', 'Правка диска')
db.commit()
db.refresh(master)
check('у мастера своё переименовалось', roles.own_of(master) == {'Правка диска': False}, str(roles.own_of(master)))

db.close()
finish()
