"""
Второй телефон клиента (владелец 11.12.2026).

  · в карточке вписывают второй номер — по нему клиент находится в цеху;
  · совпадать с основным или с чужим номером он не может;
  · в обмен с сервером уходит — там по нему открывается тот же кабинет;
  · новый наряд по второму номеру не заводит двойника.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('second_phone')

from config import init_db, SessionLocal
from models import Client
from services.client_service import ClientService
from services.sync_service import SyncService

init_db()
db = SessionLocal()
clients = ClientService(db)

anna = Client(name='Анна', phone='79990000001')
boris = Client(name='Борис', phone='79990000003')
db.add_all([anna, boris])
db.commit()

print('=== Второй номер в карточке ===')
clients.update_client(anna.id, phone2='8 (999) 000-00-02')
db.refresh(anna)
check('записан в одном виде', anna.phone2 == '79990000002', str(anna.phone2))
check('по второму номеру — та же карточка', clients.find_by_phone('+7 999 000-00-02').id == anna.id)
check('по основному — тоже', clients.find_by_phone('79990000001').id == anna.id)
found = clients.search('0000002')
check('поиск по цифрам второго номера', [c.id for c in found] == [anna.id], str([c.id for c in found]))

print('\n=== Чужой и свой номер нельзя ===')
for value, why in (('79990000001', 'совпадает с основным'), ('79990000003', 'основной у Бориса')):
    try:
        clients.update_client(anna.id, phone2=value)
        check(f'отказ: {why}', False)
    except ValueError as e:
        check(f'отказ: {why}', True, str(e))
try:
    clients.update_client(boris.id, phone='79990000002')
    check('Борису нельзя основным второй номер Анны', False)
except ValueError as e:
    check('Борису нельзя основным второй номер Анны', True, str(e))

print('\n=== В обмен с сервером ===')
payload = SyncService(db).collect_push()
row = next(c for c in payload['clients'] if c['local_id'] == anna.id)
check('второй номер уходит на сервер', row.get('phone2') == '79990000002', str(row))

print('\n=== Поиск «что помню» (история нарядов) по второму номеру ===')
from services import search_service
found = search_service.find(db, '0000002')
check('по цифрам второго номера находится клиент', anna.id in found['client_ids'], str(found))

print('\n=== Убрали второй номер ===')
clients.update_client(anna.id, phone2='')
db.refresh(anna)
check('пусто', anna.phone2 is None)
check('по нему больше не находится', clients.find_by_phone('79990000002') is None)

db.close()
finish()
