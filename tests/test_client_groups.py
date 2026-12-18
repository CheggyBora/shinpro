"""
Группы клиентов: кому предлагать допы, а с кем лучше не говорить.

Это мнение цеха о человеке. Проверяем то, из-за чего им нельзя будет
пользоваться:

  · группы по умолчанию 11…55 заводятся один раз, удалённые не
    возвращаются при следующем запуске;
  · группы настраиваются, коды не повторяются;
  · удалили группу — клиенты остаются без группы, а не уезжают в
    соседнюю: 44 и 55 значат разное;
  · группа никогда не уходит на сервер — ни кодом, ни названием;
  · значок в наряде одинаковый у всех, пока его не нажмёшь.
"""
import _setup
from _setup import use_temp_db, check, finish

import json
import os

use_temp_db('client_groups')
os.chdir(_setup.PROJECT_DIR)

from config import init_db, SessionLocal
from init_data import initialize_data
from models import Client, ClientGroup
from services import OrderService, EmployeeService
from services.shift_service import ShiftService
from services.client_group_service import ClientGroupService

init_db()
initialize_data()

db = SessionLocal()
groups = ClientGroupService(db)

print('=== Группы по умолчанию ===')
codes = [g.code for g in groups.groups()]
check('пять групп от 11 до 55', codes == ['11', '22', '33', '44', '55'],
      str(codes))
first = groups.groups()[0]
check('11 — очень лояльный', first.title == 'Очень лояльный', first.title)
check('у группы есть подсказка, как говорить', bool(first.hint))
check('повторный вызов не плодит дублей',
      len(groups.groups()) == 5, str(len(groups.groups())))

print()
print('=== Своя группа и порядок ===')
nine = groups.add('9', 'Свой человек', 'Можно по-простому')
codes = [g.code for g in groups.groups()]
check('«9» стоит раньше «11», как число', codes[0] == '9', str(codes))

try:
    groups.add('11', 'Двойник')
    check('повтор кода не пускаем', False)
except ValueError as e:
    check('повтор кода не пускаем', 'уже есть' in str(e), str(e))

try:
    groups.add('', 'Без кода')
    check('пустой код не пускаем', False)
except ValueError as e:
    check('пустой код не пускаем', True)

groups.update(nine.id, '99', 'Свой человек', '')
check('код поменяли', groups.get(nine.id).code == '99')
check('пустая подсказка хранится как пусто', groups.get(nine.id).hint is None)

print()
print('=== Ставим группу клиенту ===')
ShiftService(db).open_shift(open_posts=2)
EmployeeService(db).register_employee(1)
EmployeeService(db).start_shift(1)
order = OrderService(db).create_order(
    'А123ВВ777', 'R16', 'car', client_name='Андрей',
    client_phone='79099018931')
client_id = order.client_id

check('у нового клиента группы нет', groups.group_of(client_id) is None)

g55 = next(g for g in groups.groups() if g.code == '55')
g11 = next(g for g in groups.groups() if g.code == '11')
groups.set_group(client_id, g55.id)
check('поставили 55', groups.group_of(client_id).code == '55')
stamp = db.get(Client, client_id).group_set_at
check('запомнили, когда', stamp is not None)

groups.set_group(client_id, g11.id)
check('прав последний: теперь 11', groups.group_of(client_id).code == '11')

groups.set_group(client_id, None)
check('сняли — группы нет', groups.group_of(client_id) is None)
check('и даты нет', db.get(Client, client_id).group_set_at is None)

print()
print('=== Группа не уходит с компьютера цеха ===')
groups.set_group(client_id, g55.id)
from services.sync_service import SyncService

push = SyncService(db).collect_push()
sent = json.dumps(push, ensure_ascii=False, default=str)
pushed_client = next(c for c in push['clients'] if c['local_id'] == client_id)
# Второй телефон уходит тоже (11.12.2026) — группа по-прежнему нет
check('у клиента на сервер только имя и телефоны',
      set(pushed_client) == {'local_id', 'phone', 'name', 'phone2'},
      str(sorted(pushed_client)))
check('названия группы нет нигде в обмене', 'Негатив' not in sent)
check('подсказки тоже', g55.hint not in sent)
check('и слова group', 'group' not in sent.lower())

print()
print('=== Удалили группу — клиенты без группы ===')
check('в 55 один клиент', groups.count_clients(g55.id) == 1)
moved = groups.delete(g55.id)
check('освободили одного', moved == 1, str(moved))
db.expire_all()
check('клиент остался без группы', groups.group_of(client_id) is None)
check('группы 55 больше нет',
      '55' not in [g.code for g in groups.groups()])

print()
print('=== Удалённые группы не возвращаются ===')
for group in groups.groups():
    groups.delete(group.id)
db.close()
db = SessionLocal()
check('после «перезапуска» групп нет',
      ClientGroupService(db).groups() == [],
      str(ClientGroupService(db).groups()))
ClientGroupService(db).add('11', 'Очень лояльный')
ClientGroupService(db).add('55', 'Негатив', 'Ничего не предлагать')
db.close()

print()
print('=== Код группы в наряде (новый вид) ===')
from webui import api as order_api, clients_api
db = SessionLocal()
other = OrderService(db).create_order('К900ОР99', 'R16', 'car', client_phone='79161234567')
groups = ClientGroupService(db)
g55 = next(g for g in groups.groups() if g.code == '55')
g11 = next(g for g in groups.groups() if g.code == '11')
groups.set_group(client_id, g55.id)
open_order = OrderService(db).create_order('А123ВВ777', 'R16', 'car', client_id=client_id)
OTHER, OPEN, G55, G11 = other.id, open_order.id, g55.id, g11.id
db.close()

marked = order_api.order(OPEN)
plain = order_api.order(OTHER)
check('наряд того же клиента', marked['client']['id'] == client_id)
check('код группы виден сразу', marked['client']['group'] == '55', str(marked['client']))
check('у клиента без группы кода нет', plain['client']['group'] is None, str(plain['client']))
check('что код значит — в наряде нет', 'Негатив' not in json.dumps(marked, ensure_ascii=False)
      and 'Ничего не предлагать' not in json.dumps(marked, ensure_ascii=False))

print()
print('=== Окошко группы: только коды, можно поменять ===')
box = clients_api.groups(client_id)
check('в окошке коды', [g['code'] for g in box['groups']] == ['11', '55'] and box['current'] == G55, str(box))
check('названий и «как говорить» нет', 'Негатив' not in json.dumps(box, ensure_ascii=False)
      and 'лояльный' not in json.dumps(box, ensure_ascii=False))
clients_api.set_group(client_id, G11)
check('теперь клиент в 11', ClientGroupService(SessionLocal()).group_of(client_id).code == '11')
check('новый код виден в наряде', order_api.order(OPEN)['client']['group'] == '11')

finish()
