"""Деньги и люди: касса, смена, зарплата, история нарядов, клиенты, отчёты."""
import json
import os
import random
from datetime import timedelta

import demo_program as D

KIND = 'program'

# Вымышленные клиенты: последние цифры телефона «4567» — у троих (поиск)
CLIENTS = [
    ('Сергей Петров', '+79161234567', ['А123ВС77']),
    ('Ольга Смирнова', '+79035554567', ['Х500ХХ77']),
    ('Алексей Иванов', '+79267778899', ['В200ВВ77']),
    ('Наталья Кузнецова', '+79851234567', ['Т321ОР199', 'М808КА750']),
    ('Игорь Волков', '+79997654567', ['Е777КХ777']),
    ('Дмитрий Соколов', '+79031112233', ['О456НЕ77']),
    ('Анна Морозова', '+79154445566', ['Р909СТ197']),
    ('Павел Новиков', '+79268889900', ['К150МР77']),
    ('Марина Лебедева', '+79057770011', ['Н612АУ799']),
    ('Виктор Егоров', '+79163332211', ['С404ТТ77']),
]
RECOS = ['Задние колодки — на 20%, заменить к весне', 'Шина ПП — грыжа, лучше заменить',
         'Диск ЗЛ — бордюрка, можно отполировать', 'Протектор зимних — 5 мм, на сезон хватит']


def _at(day, hh, mm=0):
    D.NOW = (D.NOW_TODAY - timedelta(days=day)).replace(hour=hh, minute=mm, second=0)


def seed(db, ctx):
    from models import Service, Shift, WorkOrder, Client
    from services import OrderService, EmployeeService
    from services.shift_service import ShiftService
    from services.cash_service import CashService
    from services.client_service import ClientService
    from services.payout_service import PayoutService
    from services.calendar_service import CalendarService
    from services.partner_service import PartnerService
    from webui import api as wapi

    rnd = random.Random(7)
    # Выгрузки (ведомость) — во временную папку, не в папку программы
    import tempfile
    from services.settings_service import SettingsService
    SettingsService(db).set('export_folder', os.path.join(tempfile.gettempdir(), 'zaezd_shots_exports'))
    D.NOW_TODAY = D.NOW
    staff = EmployeeService(db)
    from services.employee_role_service import EmployeeRoleService
    roles = {r.title: r.id for r in EmployeeRoleService(db).roles()}
    staff.register_employee(5, name='Дмитрий', role_id=roles.get('Сезонный мастер'))
    staff.start_shift(5)
    ids = ctx['people']
    masters = [ids['Иван'], ids['Пётр'], 5]

    def svc(name, **kw):
        s = db.query(Service).filter_by(name=name).first()
        if s is None:
            s = Service(name=name, vehicle_type='car', **kw)
            db.add(s)
            db.commit()
        return s

    S = {k: db.get(Service, v) for k, v in ctx['services'].items()}
    S['repair'] = svc('Ремонт жгутом', price_r16=500, price_r17=600, duration_minutes=15)
    S['valve'] = svc('Замена вентиля', price_r16=150, price_r17=150, duration_minutes=5)
    S['wash'] = svc('Мойка колёс', price_r16=400, price_r17=500, duration_minutes=10)

    # Клиенты, машины, вод. удостоверение
    cs = ClientService(db)
    clients = []
    for name, phone, plates in CLIENTS:
        c = cs.get_or_create(name=name, phone=phone)[0]
        for p in plates:
            try:
                cs.attach_car(p, c.id)
            except Exception:
                pass
        clients.append((c, plates))
    kuz = clients[3][0]
    cs.update_client(kuz.id, driver_license='77 12 345678')
    cs.update_car('М808КА750', vehicle_type='suv', wheel_diameter='R18')
    db.commit()
    from models import Employee
    from models.work_shift import WorkShift
    for i, e in enumerate(db.query(Employee).order_by(Employee.id).all()):
        e.created_at = D.NOW.replace(month=3 + i, day=10 + i)
    for i, w in enumerate(db.query(WorkShift).filter(WorkShift.end_time.is_(None)).order_by(WorkShift.id).all()):
        w.start_time = D.NOW.replace(hour=8, minute=50 + i * 2)
    db.commit()

    # Сегодняшнюю смену откроем заново в 09:00, а до неё — неделя закрытых
    base = ShiftService(db).get_current_shift()
    for o in db.query(WorkOrder).filter(WorkOrder.shift_id == base.id).all():
        o.shift_id = None
    db.delete(base)
    db.commit()

    orders = OrderService(db)
    shifts = ShiftService(db)
    cash = CashService(db)
    combos = [('mount', 'balance'), ('mount', 'balance', 'tire'), ('repair',), ('mount', 'balance', 'valve'),
              ('mount', 'balance', 'valve', 'wash'), ('mount', 'balance', 'wash'), ('tire', 'valve', 'balance')]
    made = []

    def pay_one(day, hh, mm, client, plate, combo, method, master, discount=0, reco=''):
        _at(day, hh, mm)
        dia = rnd.choice(['R16', 'R17'])
        o = orders.create_order(plate, dia, 'car', client_id=client.id)
        for key in combo:
            orders.add_service_to_order(o.id, S[key].id)
        orders.set_order_masters(o.id, [master])
        if discount:
            orders.update_general_discount(o.id, discount)
        if reco:
            o.recommendations = reco
        o.started_at = D.NOW - timedelta(minutes=35)
        db.commit()
        orders.save_order_composition(o.id)
        db.commit()
        total = orders.calculate_total(o.id)
        _at(day, hh, mm + 2)
        if method == 'mixed' and total < 1500:
            method = 'cash'
        cash_part = round(total * 0.6 / 500) * 500 if method == 'mixed' else None
        wapi.pay(o.id, method, cash=cash_part)
        db.expire_all()
        made.append(o.id)
        return o

    # Работы у партнёров: две ждут оплаты, одна в работе, одна оплачена
    cal = CalendarService(db)
    welder = cal.save_counterparty(name='Сварка «Аргон-Про»', direction='tire', kind='Аргонная сварка дисков',
                                   phone='+79001112233')
    painter = cal.save_counterparty(name='Покраска «Колор»', direction='tire', kind='Порошковая покраска')
    db.commit()
    ps = PartnerService(db)
    jobs = [
        (welder, 'Сварка диска', 3500, 2000, 'Т321ОР199', 'wait'),
        (painter, 'Покраска 4 дисков R17', 14000, 9000, 'Е777КХ777', 'wait'),
        (welder, 'Правка диска', 1500, 800, 'О456НЕ77', 'work'),
        (painter, 'Покраска 2 дисков R16', 6000, 4000, 'К150МР77', 'paid'),
    ]

    FLOAT = 5000.0          # столько оставляют в кассе на утро, остальное — инкассация
    for day in range(6, 0, -1):
        _at(day, 9, 0)
        sh = shifts.open_shift(open_posts=2, cash_start=FLOAT if day != 2 else FLOAT - 300)
        n = rnd.randint(6, 9)
        for k in range(n):
            client, plates = clients[(day * 3 + k) % len(clients)]
            hh, mm = 9 + (k * 80) // 60, (k * 80) % 60 + 5
            method = ['cash', 'card', 'card', 'mixed', 'cash', 'card'][(k + day) % 6]
            pay_one(day, hh, mm, client, plates[0], combos[(k + day) % len(combos)], method,
                    masters[(k + day) % 3], discount=20 if (day == 3 and k == 2) else 0,
                    reco=RECOS[(day // 2) % 4] if client is kuz else '')
        _at(day, 15, 10)
        if day in (5, 2):
            cash.create('out', 'Расходники', 1800, note='Грузики, вентили')
        if day == 4:
            PayoutService(db).pay(ids['Иван'], 3000, 'card', pin='0000', comment='аванс по договорённости',
                                  allow_advance=True)
        if day == 2:
            PayoutService(db).pay(ids['Пётр'], 2500, 'cash', pin='0000')
            _at(day, 13, 0)
            gone = orders.create_order('У818ЕН77', 'R16', 'car', client_id=clients[6][0].id)
            orders.add_service_to_order(gone.id, S['mount'].id)
            db.commit()
            orders.delete_work_order(gone.id, 'клиент передумал и уехал')
            _at(day, 11, 0)
            for party, name, our, theirs, plate, state in jobs:
                task = ps.create_job(party.uid, name, our, theirs, plate=plate, needs_client=False)
                if state in ('wait', 'paid'):
                    ps.finish(task)
                if state == 'paid':
                    ps.pay([task], 'noncash')
            db.commit()
        _at(day, 20, 50)
        db.refresh(sh)
        left = cash.expected(sh)
        if left > FLOAT:
            cash.create('out', 'Инкассация', round(left - FLOAT, 2), note='Сдали владельцу')
        counted = FLOAT - 300 if day == 3 else FLOAT
        cash.count(sh, counted, 'не нашли чек на 300 ₽' if day == 3 else None)
        _at(day, 21, 0)
        shifts.close_shift(sh.id)

    # Сегодня: смена с 09:00, утренние оплаты, «Вода» и размен
    _at(0, 9, 0)
    today = shifts.open_shift(open_posts=2, cash_start=FLOAT)
    for o in db.query(WorkOrder).filter(WorkOrder.status != 'paid', WorkOrder.is_deleted.isnot(True)).all():
        o.shift_id = today.id
    db.commit()
    plan = [(9, 10, 4, 'cash'), (9, 50, 5, 'card'), (10, 35, 6, 'mixed'), (11, 40, 7, 'cash'), (12, 15, 8, 'card'),
            (12, 30, 9, 'cash')]
    for i, (hh, mm, ci, method) in enumerate(plan):
        client, plates = clients[ci]
        pay_one(0, hh, mm, client, plates[-1], combos[(i + 1) % len(combos)], method, masters[i % 3])
    # Гарантийная переделка — видна в «По мастерам»
    try:
        _at(0, 10, 50)
        source = next(o for o in made if db.get(WorkOrder, o).employee_ids == str(ids['Иван']))
        redo = orders.create_warranty(source, 'Спускает колесо после ремонта')
        orders.set_order_masters(redo.id, [ids['Иван']])
        db.commit()
        _at(0, 11, 5)
        wapi.pay(redo.id, 'cash')
        db.expire_all()
    except Exception as e:
        print('гарантия не вышла:', e)
    _at(0, 11, 15)
    cash.create('out', 'Вода', 1000, note='Вода для клиентов, 20 бутылей', employee_id=ids['Иван'])
    _at(0, 11, 50)
    cash.create('in', 'Внесение', 2000, note='Размен от владельца')

    # Возврат по наряду Кузнецовой (одна услуга) — вчера
    kuz_orders = [o for o in made if db.get(WorkOrder, o).client_id == kuz.id]
    ctx['kuz_order'] = kuz_orders[-1]
    refunded = made[-3]
    o = db.get(WorkOrder, refunded)
    item = next(i for i in orders.get_order_items(o.id) if i.service and i.service.name == 'Балансировка')
    _at(0, 12, 20)
    orders.refund_order(o.id, reason='Клиент недоволен балансировкой — вернули за неё', items=[item.id])
    D.NOW = D.NOW_TODAY
    ctx['refunded'] = refunded


SEEDS = [seed]


# ----------------------------------------------------------------------
# Сцены
# ----------------------------------------------------------------------

def fresh(s, path, wait=1.5):
    """Открыть раздел заново (тот же адрес с другим ключом не перезагружает страницу)."""
    s.b.go('about:blank', 0.1)
    return s.page(path, wait)


def modal(s, pad=16, callouts=()):
    s.b.until('!document.getElementById("modal").hidden')
    return s.grab('#modal .modal', pad, callouts)


def close_modal(s):
    s.b.js('try { closeModal(); } catch (e) {}', 0.3)


def cash_tiles(s):
    fresh(s, 'cash', 2)
    s.b.until('document.querySelectorAll("#tiles > *").length >= 3')
    s.b.js('''(() => { const r = [...document.querySelectorAll('#rows tr')].find(x => /в кассу не идёт/.test(x.innerText));
      if (r) r.cells[1].setAttribute('data-co', 'grey'); })()''')
    return s.grab(callouts=['#tiles > :nth-child(1)', '#tiles > :nth-child(2)', '#tiles > :nth-child(4)',
                            '[data-co=grey]'])


def cash_out(s):
    fresh(s, 'cash', 1.5)
    s.b.click('#outBtn', 1)
    s.b.click('Вода', 0.3, within='document.getElementById("modal")')
    s.b.fill('#modal .cs-amount', '1000')
    s.b.fill('#modal input[maxlength="300"]', 'Вода для клиентов, 20 бутылей')
    s.b.js('''(() => { const sel = document.querySelector('#modal select');
      const opt = [...sel.options].find(o => /^Иван/.test(o.text)); if (opt) sel.value = opt.value; })()''')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    img = modal(s)
    close_modal(s)
    return img


def cash_partners(s):
    fresh(s, 'cash', 1.5)
    s.b.click('#partnersBtn', 1.2)
    s.b.click('#onlyWait', 1.2)
    s.b.js('''(() => { const rows = [...document.querySelectorAll('#modal .cs-plist tbody tr')];
      rows.filter(r => /ждёт оплаты/.test(r.innerText)).forEach(r => r.click()); })()''', 0.4)
    img = modal(s)
    close_modal(s)
    return img


def staff_list(s):
    fresh(s, 'staff', 2)
    s.b.js('''(() => { const w = document.getElementById('salaryWho');
      const o = [...w.options].find(x => /Пётр/.test(x.text)); w.value = o.value;
      w.dispatchEvent(new Event('change')); document.getElementById('salaryForm').requestSubmit(); })()''', 1.2)
    return s.grab(callouts=['#onShift', '#people', '#shiftSalaryBtn'])


def staff_salary(s):
    fresh(s, 'staff', 1.5)
    s.b.click('#shiftSalaryBtn', 1.2)
    img = modal(s)
    close_modal(s)
    return img


def staff_close(s):
    fresh(s, 'staff', 1.5)
    s.b.click('#shiftBtn', 1)
    s.b.until('!document.getElementById("modal").hidden')
    s.b.js('''(() => { const b = [...document.querySelectorAll('#modal button')].find(x => x.innerText.trim() === 'Закрыть смену');
      b.click(); })()''', 1)
    expected = s.b.js('''(() => { const t = document.querySelector('#modal .st-big').innerText;
      return Number(t.replace(/[^0-9,]/g, '').replace(',', '.')); })()''')
    s.b.fill('#modal input[aria-label="Пересчитали, ₽"]', str(int(expected - 300)))
    s.b.fill('#modal input[aria-label="Причина расхождения"]', 'Сдача клиенту — разберёмся утром')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    img = modal(s)
    close_modal(s)
    return img


def staff_payout(s):
    fresh(s, 'staff', 1.5)
    s.b.click('#payoutBtn', 1.2)
    s.b.js('''(() => { const r = [...document.querySelectorAll('#modal tbody tr')].find(x => /Пётр/.test(x.innerText));
      r && r.click(); })()''', 0.3)
    s.b.fill('#modal input[aria-label="Сумма, ₽"]', '5000')
    s.b.fill('#modal input[aria-label="Комментарий"]', 'за неделю')
    s.b.js('''(() => { const p = document.querySelector('#modal input[type=password]'); if (p) { p.value = '0000'; } })()''')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    out = modal(s, 16, ['#modal tbody', '#modal input[aria-label="Сумма, ₽"]', '#modal input[type=password]',
                        '#modal .st-pay-acts button:nth-child(2)'])
    close_modal(s)
    return out


def staff_statement(s):
    """Ведомость: настоящий xlsx программы, показанный таблицей, и окно «Ведомость сохранена»."""
    fresh(s, 'staff', 1.5)
    s.b.click('#statementBtn', 1.5)
    s.b.until('!document.getElementById("modal").hidden')
    path = s.b.js('document.querySelector("#modal .st-path").innerText')
    # На снимке — папка программы, а не временная папка этого компьютера
    shown = json.dumps('C:\\Заезд\\exports\\' + os.path.basename(path))
    s.b.js(f'document.querySelector("#modal .st-path").innerText = {shown}')
    import csv
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = [r for r in csv.reader(f, delimiter=';') if any(x.strip() for x in r)]

    def num(v):
        try:
            return float(v.replace(',', '.'))
        except ValueError:
            return None

    def cell(v):
        n = num(v)
        if n is not None:
            return f'{n:,.2f}'.replace(',', ' ').replace('.', ',')
        return v
    width = max(len(r) for r in rows)
    letters = 'ABCDEFGHIJ'[:width]
    head = ''.join(f'<th>{x}</th>' for x in letters)
    body = ''
    for i, r in enumerate(rows, 1):
        r = list(r) + [''] * (width - len(r))
        cls = ' class="b"' if i <= 2 or 'ИТОГО' in str(r[0]).upper() else ''
        body += f'<tr{cls}><td class="n">{i}</td>' + ''.join(
            f'<td{" class=num" if num(v) is not None else ""}>{cell(v)}</td>' for v in r) + '</tr>'
    name = os.path.basename(path)
    sheet = f'''<div id="xl" style="position:fixed;left:24px;top:24px;width:1040px;background:#fff;border:1px solid #c8ccd2;
      border-radius:10px;box-shadow:0 20px 50px rgba(0,0,0,.18);font:13px 'Segoe UI',Arial;z-index:9999;overflow:hidden">
      <div style="background:#1f7244;color:#fff;padding:9px 14px;font-weight:600">{name}</div>
      <table style="border-collapse:collapse;width:100%">
      <tr style="background:#f3f3f3"><th style="width:34px"></th>{head}</tr>{body}</table>
      <style>#xl td,#xl th{{border:1px solid #e1e3e6;padding:5px 8px;text-align:left;white-space:nowrap}}
      #xl th{{color:#555;font-weight:400;text-align:center}} #xl td.n{{background:#f3f3f3;color:#555;text-align:center}}
      #xl td.num{{text-align:right}} #xl tr.b td{{font-weight:700}}</style></div>'''
    s.b.js(f'document.body.insertAdjacentHTML("beforeend", {json.dumps(sheet)})', 0.4)
    # Окно программы — справа снизу поверх
    s.b.js('''(() => { const m = document.querySelector('#modal .modal'); m.style.position = 'fixed';
      m.style.right = '30px'; m.style.bottom = '40px'; m.style.left = 'auto'; m.style.top = 'auto'; m.style.zIndex = 10000;
      document.getElementById('modal').style.zIndex = 10000; document.getElementById('modal').style.background = 'transparent'; })()''', 0.3)
    xl = s.b.rect('#xl')
    m = s.b.rect('#modal .modal')
    x2 = max(xl['x'] + xl['w'], m['x'] + m['w']) + 24
    y2 = max(xl['y'] + xl['h'], m['y'] + m['h']) + 24
    img = s.grab((0, 0, x2, y2))
    s.b.js('document.getElementById("xl").remove()')
    return img


def history_page(s, query=None):
    fresh(s, 'clients', 1.5)
    s.b.click('[data-page="history"]', 1.2)
    s.b.until('document.querySelectorAll("#historyRows tr").length > 0')
    return s


def pick_history(s, order_id):
    s.b.js(f'''(() => {{ const r = [...document.querySelectorAll('#historyRows tr')]
      .find(x => x.children[3] && x.children[3].innerText.trim() === '{order_id}'); r.click(); }})()''', 0.4)


def history_list(s):
    history_page(s)
    rows = s.b.js('[...document.querySelectorAll("#historyRows tr")].slice(0,4).map(r => r.children[3].innerText.trim())')
    pick_history(s, rows[2])
    return s.grab()


def refund(s):
    history_page(s)
    oid = s.ctx['kuz_order']
    pick_history(s, oid)
    s.b.click('#hRefund', 1.2)
    s.b.until('!document.getElementById("modal").hidden')
    # Возвращаем одну услугу из трёх
    s.b.js('''(() => { [...document.querySelectorAll('#modal .cl-lines label')].forEach(l => {
      const b = l.querySelector('input'); b.checked = /Балансировка/.test(l.innerText); b.dispatchEvent(new Event('change')); }); })()''', 0.3)
    s.b.fill('#modal input[aria-label="Причина"]', 'Вибрация на руле — балансировка не помогла')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    out = modal(s, 16, ['#modal .cl-kind', '#modal .cl-lines', '#modal input[aria-label="Причина"]',
                        '#modal .cl-form > p.cl-note:last-of-type'])
    close_modal(s)
    return out


def warranty(s):
    history_page(s)
    oid = s.b.js('[...document.querySelectorAll("#historyRows tr")].map(r => r.children[3].innerText.trim())[1]')
    pick_history(s, oid)
    s.b.click('#hWarranty', 1.5)
    s.b.until('!document.getElementById("modal").hidden')
    s.b.fill('#modal input', 'Спускает колесо ПП после ремонта жгутом')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    img = modal(s)
    close_modal(s)
    return img


def clients_search(s):
    fresh(s, 'clients', 1.5)
    s.b.click('[data-page="clients"]', 0.6)
    s.b.fill('#clientQuery', '4567')
    s.b.js('document.getElementById("clientForm").requestSubmit()', 1.2)
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    box = s.b.js('''(() => { const a = document.getElementById('clientForm').closest('.card').getBoundingClientRect();
      const t = document.getElementById('clientRows').closest('.card').getBoundingClientRect();
      return [a.left, a.top, a.width, t.top - a.top]; })()''')
    x, y, w, gap = box
    rows = s.b.js('document.getElementById("clientRows").getBoundingClientRect().bottom')
    h = min(s.b.height - y, rows - y + 20)
    return s.grab((x - 12, y - 12, w + 24, h + 12))


def clients_card(s):
    fresh(s, 'clients', 1.5)
    s.b.click('[data-page="clients"]', 0.6)
    s.b.fill('#clientQuery', 'Кузнецова')
    s.b.js('document.getElementById("clientForm").requestSubmit()', 1.2)
    s.b.js('document.querySelector("#clientRows tr").click()', 0.3)
    s.b.click('#clientOpen', 1.5)
    s.b.until('!document.getElementById("cardBack").hidden')
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    return s.grab(callouts=['#cardForm', '#carRows', '#visitRows', '#cRecs'])


def reports_page(s, tab):
    fresh(s, 'reports', 1.5)
    s.b.js(f'''(() => {{ const t = new Date('{D.NOW.date().isoformat()}');
      const f = new Date(t); f.setDate(f.getDate() - 13);
      document.getElementById('dateFrom').value = f.toISOString().slice(0, 10);
      document.getElementById('dateTo').value = t.toISOString().slice(0, 10);
      document.getElementById('periodForm').requestSubmit(); }})()''', 1.5)
    if tab != 'summary':
        s.b.click(f'[data-tab="{tab}"]', 1)
    return s


def reports_summary(s):
    reports_page(s, 'summary')
    return s.grab(callouts=['#dateFrom', '#page-summary .rp-stat', '#tabs', '#excelBtn'])


def reports_orders(s):
    reports_page(s, 'orders')
    s.b.js('document.querySelector("#ordersRows tr:nth-child(3)").dispatchEvent(new MouseEvent("dblclick", {bubbles: true}))', 0.3)
    s.b.js('document.querySelector("#ordersRows tr:nth-child(3)").click()', 1)
    s.b.until('!document.getElementById("modal").hidden')
    return s.grab()


def reports_masters(s):
    reports_page(s, 'masters')
    return s.grab()


def reports_control(s):
    reports_page(s, 'control')
    return s.grab()


def staff_open(s):
    """Последним: закрываем смену по-настоящему, чтобы открыть новую."""
    from config import SessionLocal
    from services.shift_service import ShiftService
    db = SessionLocal()
    try:
        sh = ShiftService(db).get_current_shift()
        if sh:
            from services.cash_service import CashService
            cs_ = CashService(db)
            left = cs_.expected(sh)
            if left > 5000:
                cs_.create('out', 'Инкассация', round(left - 5000, 2), note='Сдали владельцу')
            cs_.count(sh, 5000)
            ShiftService(db).close_shift(sh.id)
    finally:
        db.close()
    fresh(s, 'staff', 1.5)
    s.b.click('#shiftBtn', 1.2)
    s.b.js('document.activeElement && document.activeElement.blur()', 0.2)
    img = modal(s)
    close_modal(s)
    return img


SCENES = {
    'cash-shift-tiles': cash_tiles,
    'cash-order-out': cash_out,
    'cash-partners-pay': cash_partners,
    'staff-list': staff_list,
    'staff-shift-salary': staff_salary,
    'staff-payout': staff_payout,
    'staff-statement': staff_statement,
    'history-list': history_list,
    'history-refund-dialog': refund,
    'history-warranty': warranty,
    'clients-search': clients_search,
    'clients-card': clients_card,
    'reports-summary': reports_summary,
    'reports-orders': reports_orders,
    'reports-masters': reports_masters,
    'reports-control': reports_control,
    'staff-shift-close-count': staff_close,
    'staff-shift-open': staff_open,
}
