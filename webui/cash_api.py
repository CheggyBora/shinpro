"""
Раздел «Касса» в новом виде: остаток наличных за смену, приходные и
расходные ордера, отмена ошибочного ордера, оплата партнёрам. Действия —
те же, что в старом экране (ui/cash_tab.py и окна ui/partner_ui.py):
считают и проверяют services (CashService, PartnerService), здесь только
данные для JSON и тексты для человека.
"""
from models import Employee, Shift
from models.cash import CashOrder, KIND_IN, KIND_OUT, KIND_TITLES, METHOD_CASH, METHOD_NONCASH
from utils import as_naive
from webui.api import ApiError, _db
from webui.settings_api import money, money_pin_on

# Главное окно может поставить сюда «касса поменялась» (как в booking_api)
on_changed = None


def _changed(what='cash'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _money(value):
    from services.cash_service import money
    return money(value)


def _int(value, what='Номер'):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _kind(kind):
    if kind not in (KIND_IN, KIND_OUT):
        raise ApiError('Приходный или расходный?')
    return kind


# ---------------------------------------------------------------------------
# Касса за смену
# ---------------------------------------------------------------------------

def _shift_title(shift):
    start = as_naive(shift.start_time)
    when = start.strftime('%d.%m.%Y %H:%M') if start else ''
    return f'Смена №{shift.id} · {when}' + (' · открыта' if shift.status == 'open' else '')


def _on_shift(db):
    """[(id, имя)] — кто сейчас на смене: выдаёт и вносит один из них."""
    try:
        from services.employee_service import EmployeeService
        return [(e.id, e.title) for e in EmployeeService(db)._on_shift()]
    except Exception:
        db.rollback()
        return []


def _on_shift_default(db):
    people = _on_shift(db)
    return people[0][0] if len(people) == 1 else None


def _tile(title, value, tone=None, main=False):
    return {'title': title, 'value': value, 'tone': tone, 'main': main}


def cash(shift_id=None):
    """Смены для выбора, плитки остатка и всё, что было в кассе за смену."""
    from services.cash_service import CashService
    db = _db()
    try:
        service = CashService(db)
        shifts = db.query(Shift).order_by(Shift.id.desc()).limit(40).all()
        current = service.current_shift()
        shift = None
        if shift_id not in (None, ''):
            wanted = _int(shift_id, 'Смена')
            shift = next((s for s in shifts if s.id == wanted), None)
        if shift is None:
            shift = current or (shifts[0] if shifts else None)
        result = {'shifts': [{'id': s.id, 'title': _shift_title(s)} for s in shifts],
                  'shift_id': shift.id if shift else None, 'open': current is not None,
                  'tiles': [], 'lines': []}
        if shift is None:
            result['empty'] = 'Смен ещё не было — откройте смену в «Сотрудниках».'
            return result
        totals = service.totals(shift)
        tiles = [_tile('На начало смены', _money(totals['start']) if shift.cash_start is not None else 'не вводили'),
                 _tile('Пришло наличными', '+ ' + _money(totals['came']), 'ok'),
                 _tile('Ушло', '− ' + _money(totals['went']), 'bad')]
        if shift.status == 'open':
            tiles.append(_tile('Должно быть в кассе', _money(totals['expected']), 'accent', True))
        elif shift.cash_counted is not None:
            diff = shift.cash_diff or 0
            text = _money(shift.cash_counted) + (
                f' ({"+" if diff > 0 else "−"} {_money(abs(diff))})' if diff else ' · сошлось')
            tiles.append(_tile('Пересчитали при закрытии', text,
                               'bad' if diff < 0 else ('warn' if diff > 0 else 'ok'), True))
        else:
            tiles.append(_tile('Должно было быть', _money(totals['expected']), None, True))
        result['tiles'] = tiles
        for line in service.lines(shift):
            effect = line['effect']
            if line['tag'] == 'start':
                amount, tone = _money(line['amount']), None
            elif effect > 0:
                amount, tone = '+ ' + _money(effect), 'ok'
            elif effect < 0:
                amount, tone = '− ' + _money(-effect), 'bad'
            else:
                amount, tone = _money(line['amount']), 'muted'
            order = line['order']
            result['lines'].append({'time': line['time'].strftime('%H:%M') if line['time'] else '',
                                    'what': line['what'], 'text': line['text'], 'amount': amount,
                                    'tone': tone, 'order_id': order.id if order is not None else None})
        return result
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Приходный и расходный ордер
# ---------------------------------------------------------------------------

def order_form(kind):
    """Что нужно окну ордера: номер, статьи, кто на смене."""
    from services.cash_service import CashService
    kind = _kind(kind)
    db = _db()
    try:
        service = CashService(db)
        if service.current_shift() is None:
            raise ApiError('Сначала откройте смену')
        people = _on_shift(db)
        out = kind == KIND_OUT
        return {'kind': kind, 'title': f'{KIND_TITLES[kind]} ордер №{service._next_number(kind)}',
                'categories': service.categories(kind),
                'methods': [[METHOD_CASH, 'Наличные из кассы' if out else 'Наличные в кассу'],
                            [METHOD_NONCASH, 'Безнал — касса не меняется']],
                'note_label': 'Кому / за что' if out else 'От кого / за что',
                'who_label': 'Кто выдал' if out else 'Кто принял',
                'people': [{'id': pid, 'name': name} for pid, name in people],
                'who': people[0][0] if len(people) == 1 else None}
    finally:
        db.close()


def create_order(kind, category, amount, method, note=None, employee_id=None, own=False, keep=False):
    """own — статью вписали сами, в списке её нет (04.12.2026); keep — оставить её в списке."""
    from services.cash_service import CashService, CashError
    kind = _kind(kind)
    db = _db()
    try:
        who = None
        if employee_id not in (None, ''):
            who = _int(employee_id, 'Сотрудник')
            if who not in {pid for pid, _ in _on_shift(db)}:
                raise ApiError('Этого сотрудника нет на смене')
        service = CashService(db)
        if own:
            category = ' '.join(str(category or '').split())[:60]
            if not category:
                raise ApiError('Впишите название статьи')
            # Вписали то, что в списке уже есть, — это та же статья
            category = next((c for c in service.categories(kind) if c.lower() == category.lower()), category)
        try:
            row = service.create(kind, category, '' if amount is None else amount,
                                 method or METHOD_CASH, note=note, employee_id=who, check_category=not own)
            if own and keep:
                service.set_categories(kind, service.categories(kind) + [category])
        except CashError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'id': row.id,
                'message': f'{KIND_TITLES[kind]} ордер №{row.number} проведён: {_money(row.amount)}'}
    finally:
        db.close()


def _cash_order(db, order_id):
    row = db.query(CashOrder).filter(CashOrder.id == int(order_id)).first()
    if row is None:
        raise ApiError('Ордер не найден')
    return row


def _why_not_reverse(service, row):
    if row.reverses_id:
        return 'Это отмена ордера — её не отменяют.'
    if service.is_reversed(row):
        return f'Ордер №{row.number} уже отменён.'
    if row.payout_id:
        return 'Это выдача зарплаты. Отменить её можно в «Сотрудниках» — ордер отменится сам.'
    return None


def order_info(order_id):
    """Двойной щелчок по ордеру: можно ли отменить и что спросить."""
    from services.cash_service import CashService
    db = _db()
    try:
        service = CashService(db)
        row = _cash_order(db, order_id)
        why = _why_not_reverse(service, row)
        if why:
            return {'id': row.id, 'reversible': False, 'message': why}
        return {'id': row.id, 'reversible': True, 'title': f'{KIND_TITLES[row.kind]} ордер №{row.number}',
                'text': f'{row.category}, {_money(row.amount)}' + (f' · {row.note}' if row.note else ''),
                'question': 'Отменить? Будет проведён обратный ордер, в списке останутся оба.'}
    finally:
        db.close()


def reverse_order(order_id):
    from services.cash_service import CashService, CashError
    db = _db()
    try:
        service = CashService(db)
        row = _cash_order(db, order_id)
        why = _why_not_reverse(service, row)
        if why:
            raise ApiError(why)
        try:
            back = service.reverse(row, employee_id=_on_shift_default(db))
        except CashError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'message': f'Ордер №{row.number} отменён: проведён обратный №{back.number}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Оплата партнёрам и работы у партнёров (ui/partner_ui.py)
# ---------------------------------------------------------------------------

def _price(value):
    return None if value is None else round(float(value), 2)


def _g(value):
    """Число в поле — как в старом окне (f'{x:g}'): 3500, а не 3500.0."""
    return '' if value is None else f'{value:g}'


def _people(db):
    """
    Кто может оформить и кому начислять — как people_on_shift в ui/shop_tab.py:
    сначала на смене, администратор первым. Тот модуль — окно Tk, отсюда его
    не берём, повторяем тот же запрос.
    """
    from models import WorkShift
    from services.employee_role_service import EmployeeRoleService
    roles = EmployeeRoleService(db)
    on_shift = {s.employee_id for s in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()}
    people = db.query(Employee).filter(Employee.is_active.isnot(False)).order_by(Employee.id).all()
    return sorted(people, key=lambda e: (e.id not in on_shift, not roles.is_admin(e), e.id))


def _task(db, task_id):
    from models import CalendarTask
    task = db.query(CalendarTask).filter(CalendarTask.id == int(task_id),
                                         CalendarTask.partner_kind.isnot(None),
                                         CalendarTask.deleted.is_(False)).first()
    if task is None:
        raise ApiError('Работа не найдена')
    return task


def _tone(status):
    from services import partner_service as ps
    return {ps.ST_AGREE: 'wait', ps.ST_CLIENT: 'wait', ps.ST_WORK: 'work', ps.ST_WAIT: 'late',
            ps.ST_PAID: 'free', ps.ST_REFUSED: 'muted'}.get(status, 'muted')


def _margin(task):
    return (task.our_price or 0) - task.partner_price if task.partner_price is not None else None


def _partner_money(value):
    return '—' if value is None else _money(value)


def partners(all_jobs=False):
    """«Оплата партнёрам»: что ждёт оплаты (или все работы) и сколько должны."""
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    from services.partner_service import PartnerService
    db = _db()
    try:
        service = PartnerService(db)
        calendar = CalendarService(db)
        rows = service.jobs() if all_jobs else service.to_pay()
        result = []
        for task in rows:
            party = calendar.counterparty(task.counterparty_uid)
            result.append({'id': task.id, 'num': ps.number_of(task), 'title': task.title,
                           'party': party.name if party else '—', 'our': _partner_money(task.our_price),
                           'theirs': _money(task.partner_price) if task.partner_price is not None else 'не указана',
                           'margin': _partner_money(_margin(task)), 'status': task.partner_status,
                           'status_title': ps.STATUS_TITLES.get(task.partner_status, ''),
                           'tone': _tone(task.partner_status),
                           'payable': task.partner_status == ps.ST_WAIT})
        waiting = sum(t.partner_price or 0 for t in service.to_pay())
        return {'total': f'Оплата партнёрам: {_money(waiting)}', 'rows': result}
    finally:
        db.close()


def job_card(task_id):
    """Карточка работы: статус, цены, что можно сделать дальше."""
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    from services.salary_service import ids_of
    db = _db()
    try:
        task = _task(db, task_id)
        party = CalendarService(db).counterparty(task.counterparty_uid)
        status = task.partner_status
        actions = []
        if status == ps.ST_CLIENT:
            actions += [{'do': 'client_yes', 'title': 'Клиент согласен', 'main': True},
                        {'do': 'client_no', 'title': 'Клиент отказался'}]
        if status == ps.ST_WORK:
            actions.append({'do': 'finish', 'title': 'Партнёр сделал', 'main': True})
        if status == ps.ST_WAIT:
            actions.append({'do': 'pay', 'title': 'Оплатить партнёру…', 'main': True})
        if status in (ps.ST_AGREE, ps.ST_CLIENT, ps.ST_WORK):
            actions.append({'do': 'refuse', 'title': 'Отказ партнёра'})
        paid = None
        if task.pay_method:
            paid = f'Оплачено: {ps.PAY_TITLES.get(task.pay_method, "")}' + (
                f' · {task.pay_note}' if task.pay_note else '')
        return {'id': task.id, 'title': f'{ps.number_of(task)} · {task.title}', 'num': ps.number_of(task),
                'status': status, 'status_title': ps.STATUS_TITLES.get(status, ''), 'tone': _tone(status),
                'info': (f'{ps.KIND_TITLES.get(task.partner_kind, "")} · партнёр: {party.name if party else "—"}'
                         f' · наряд №{task.order_id or "—"}'),
                'our': f'{task.our_price or 0:g}', 'theirs': _g(task.partner_price),
                'margin': f'маржа {_partner_money(_margin(task))}',
                'prices': status not in (ps.ST_PAID, ps.ST_REFUSED), 'paid': paid, 'actions': actions,
                # Кто делает и кому зарплата — правятся в карточке (04.12.2026)
                'party': task.counterparty_uid or '', 'paint': task.partner_kind == ps.KIND_PAINT,
                'parties': [{'uid': p.uid, 'title': p.name} for p in CalendarService(db).counterparties()
                            if p.is_executor is not False or p.uid == task.counterparty_uid],
                'people': [{'id': p.id, 'title': p.title, 'name': p.name or f'№{p.id}'} for p in _people(db)],
                'salary_to': [[k, t] for k, t in ps.SALARY_TO_TITLES.items()],
                'modes': [[k, t] for k, t in ps.MODE_TITLES.items()],
                'salary': {'to': task.salary_to or ps.SAL_NONE, 'mode': task.salary_mode or ps.MODE_PRICE_PCT,
                           'value': _g(task.salary_value) if task.salary_value else '',
                           'people': list(ids_of(task.salary_people)) if task.salary_people else [],
                           'creator': task.creator_id}}
    finally:
        db.close()


def _partner_run(task_id, action):
    from services.partner_service import PartnerError
    db = _db()
    try:
        task = _task(db, task_id)
        try:
            action(db, task)
        except (PartnerError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        _changed('partners')
        return {'ok': True}
    finally:
        db.close()


def job_prices(task_id, our, theirs):
    """«Сохранить цены»: меняем только то, что поправили (как в старом окне)."""
    from services.partner_service import PartnerService

    def run(db, task):
        service = PartnerService(db)
        our_text = str(our if our is not None else '').strip()
        if (our_text or '0') != f'{task.our_price or 0:g}':
            service.set_our_price(task, our_text)
        theirs_text = str(theirs if theirs is not None else '').strip()
        if theirs_text != _g(task.partner_price):
            service.set_partner_price(task, theirs_text or None)
    result = _partner_run(task_id, run)
    result['message'] = 'Цены сохранены'
    return result


def job_rule(task_id, body):
    """Партнёр и зарплата с этой работы — поправили в карточке (04.12.2026)."""
    from services.partner_service import PartnerService
    salary = body.get('salary') or {}
    people = [_int(p, 'Сотрудник') for p in (salary.get('people') or [])]
    creator = _int(salary.get('creator'), 'Кто оформил') if salary.get('creator') not in (None, '') else None
    result = _partner_run(task_id, lambda db, task: PartnerService(db).set_rule(
        task, (body.get('party') or '').strip() or None,
        {'salary_to': salary.get('to'), 'salary_mode': salary.get('mode'),
         'salary_value': str(salary.get('value') or '').strip() or None, 'salary_people': people}, creator))
    result['message'] = 'Сохранено'
    return result


def job_client(task_id, yes):
    from services.partner_service import PartnerService
    result = _partner_run(task_id, lambda db, task: PartnerService(db).client_answer(task, bool(yes)))
    result['message'] = 'Клиент согласен — в работе у партнёра' if yes else 'Клиент отказался — работа закрыта'
    return result


def job_finish(task_id):
    from services.partner_service import PartnerService
    result = _partner_run(task_id, lambda db, task: PartnerService(db).finish(task))
    result['message'] = 'Готово — ждёт оплаты партнёру'
    return result


def job_refuse(task_id):
    from services.partner_service import PartnerService
    result = _partner_run(task_id, lambda db, task: PartnerService(db).refuse(task, 'партнёр не взялся'))
    result['message'] = 'Отказ партнёра: работа закрыта'
    return result


def _tasks(db, ids):
    if not isinstance(ids, (list, tuple)) or not ids:
        raise ApiError('Отметьте работы в списке.')
    return [_task(db, _int(i, 'Работа')) for i in ids]


def _ids_from(text):
    return [part for part in str(text or '').split(',') if part.strip()]


def pay_info(ids):
    """Окно «Оплатить партнёру»: какие работы, сумма, чем платим."""
    from services import partner_service as ps
    db = _db()
    try:
        tasks = _tasks(db, ids)
        hints = {ps.PAY_CASH: 'проводится РКО, остаток в кассе уменьшится',
                 ps.PAY_NONCASH: 'расход по безналу записывается, наличные не трогаем',
                 ps.PAY_OTHER: 'ни касса, ни безнал не меняются — например, взаимозачёт'}
        return {'ids': [t.id for t in tasks],
                'what': ', '.join(f'{ps.number_of(t)} {t.title}' for t in tasks),
                'total': f'Сумма: {_money(sum(t.partner_price or 0 for t in tasks))}',
                'methods': [{'key': key, 'title': title, 'hint': hints[key]}
                            for key, title in ps.PAY_TITLES.items()]}
    finally:
        db.close()


def pay(ids, method, note=None):
    from services.partner_service import PartnerService, PartnerError
    db = _db()
    try:
        tasks = _tasks(db, ids)
        try:
            made = PartnerService(db).pay(tasks, method, (note or '').strip() or None)
        except (PartnerError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        _changed('partners')
        text = 'Оплачено' + (f': проведено ордеров — {len(made)}' if made else '')
        return {'ok': True, 'message': text}
    finally:
        db.close()


def job_form():
    """Окно «+ Работа у партнёра»: партнёры, виды, кто оформил, правила зарплаты."""
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    db = _db()
    try:
        # Работу отдают исполнителю; заказчик сам привозит машины (29.11.2026)
        parties = [p for p in CalendarService(db).counterparties() if p.is_executor is not False]
        if not parties:
            return {'parties': [], 'message': 'Исполнителей нет — заведите партнёра в «Настройки» → «Контрагенты» '
                                              'и отметьте «Исполнитель».'}
        people = _people(db)
        return {'parties': [{'uid': p.uid, 'title': p.name + (f' — {p.kind}' if p.kind else '')} for p in parties],
                'kinds': [[k, t] for k, t in ps.KIND_TITLES.items()],
                'needs_client': [ps.KIND_PAINT, ps.KIND_TIRES],
                'people': [{'id': p.id, 'title': p.title, 'name': p.name or f'№{p.id}'} for p in people],
                'creator': people[0].id if len(people) == 1 else None,
                'salary_to': [[k, t] for k, t in ps.SALARY_TO_TITLES.items()],
                'modes': [[k, t] for k, t in ps.MODE_TITLES.items()],
                'default_mode': ps.MODE_MARGIN_PCT, 'sal_none': ps.SAL_NONE, 'sal_people': ps.SAL_PEOPLE,
                'sal_creator': ps.SAL_CREATOR}
    finally:
        db.close()


def offerings(party_uid):
    """Постоянные услуги партнёра — выбрали, и цены с зарплатой подставились."""
    from services.partner_service import PartnerService
    from services.salary_service import ids_of
    db = _db()
    try:
        rows = PartnerService(db).offerings(party_uid) if party_uid else []
        return {'offerings': [{'name': o.name, 'kind': o.kind, 'our': _g(o.our_price), 'theirs': _g(o.partner_price),
                               'salary_to': o.salary_to, 'salary_mode': o.salary_mode,
                               'salary_value': _g(o.salary_value) if o.salary_value else '',
                               'salary_people': list(ids_of(o.salary_people)) if o.salary_people else []}
                              for o in rows]}
    finally:
        db.close()


def create_job(body):
    """«Оформить»: работа у партнёра отдельно от наряда — наряд заведётся сам."""
    from services import partner_service as ps
    from services.calendar_service import CalendarService
    from services.partner_service import PartnerService, PartnerError
    db = _db()
    try:
        people = {p.id: p for p in _people(db)}
        creator = None
        if body.get('creator_id') not in (None, ''):
            creator = people.get(_int(body.get('creator_id'), 'Кто оформил'))
        try:
            party = CalendarService(db).counterparty(body.get('party')) if body.get('party') else None
            if party is None or party.deleted:
                raise PartnerError('Выберите партнёра')
            salary = body.get('salary') or {}
            rule = {'salary_to': salary.get('to') or ps.SAL_NONE, 'salary_mode': salary.get('mode'),
                    'salary_value': str(salary.get('value') or '').strip() or None,
                    'salary_people': [_int(p, 'Сотрудник') for p in (salary.get('people') or [])]}
            if rule['salary_to'] == ps.SAL_CREATOR and creator is None:
                raise PartnerError('Выберите, кто оформил: ему начисляется')
            text = lambda key: (str(body.get(key) or '')).strip() or None
            # Из наряда («+ Работа у партнёра» в «Нарядах») — в этот наряд
            order_id = _int(body.get('order_id'), 'Наряд') if body.get('order_id') not in (None, '') else None
            task = PartnerService(db).create_job(
                party.uid, body.get('name') or '', body.get('our') or '', text('theirs'),
                kind=body.get('kind') or ps.KIND_WORK, salary=rule, order_id=order_id,
                creator_id=creator.id if creator else None, needs_client=bool(body.get('needs_client')),
                created_by=creator.title if creator else None,
                plate=text('plate'), client_name=text('client'), client_phone=text('phone'))
        except (PartnerError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        _changed('partners')
        return {'ok': True, 'id': task.id, 'message': f'Оформлено: {ps.number_of(task)} · {task.title}'}
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'cash', 'pin'), lambda p, b, q: {'need': money_pin_on()}),
    ('GET', ('api', 'cash'), lambda p, b, q: cash(q.get('shift'))),
    ('GET', ('api', 'cash', 'form'), lambda p, b, q: order_form(q.get('kind'))),
    ('POST', ('api', 'cash', 'order'), lambda p, b, q: create_order(
        b.get('kind'), b.get('category'), b.get('amount'), b.get('method'), b.get('note'), b.get('employee_id'),
        b.get('own') is True, b.get('keep') is True)),
    ('GET', ('api', 'cash', 'order', '{id}'), lambda p, b, q: order_info(p[3])),
    ('POST', ('api', 'cash', 'order', '{id}', 'reverse'), lambda p, b, q: reverse_order(p[3])),
    ('GET', ('api', 'cash', 'partners'), lambda p, b, q: partners(q.get('all') == '1')),
    ('GET', ('api', 'cash', 'partners', '{id}'), lambda p, b, q: job_card(p[3])),
    ('POST', ('api', 'cash', 'partners', '{id}', 'prices'), lambda p, b, q: job_prices(
        p[3], b.get('our'), b.get('theirs'))),
    ('POST', ('api', 'cash', 'partners', '{id}', 'rule'), lambda p, b, q: job_rule(p[3], b)),
    ('POST', ('api', 'cash', 'partners', '{id}', 'client'), lambda p, b, q: job_client(p[3], b.get('yes'))),
    ('POST', ('api', 'cash', 'partners', '{id}', 'finish'), lambda p, b, q: job_finish(p[3])),
    ('POST', ('api', 'cash', 'partners', '{id}', 'refuse'), lambda p, b, q: job_refuse(p[3])),
    ('GET', ('api', 'cash', 'partners', 'pay'), lambda p, b, q: pay_info(_ids_from(q.get('ids')))),
    ('POST', ('api', 'cash', 'partners', 'pay'), money(lambda p, b, q: pay(b.get('ids'), b.get('method'), b.get('note')))),
    ('GET', ('api', 'cash', 'partners', 'form'), lambda p, b, q: job_form()),
    ('GET', ('api', 'cash', 'partners', 'offerings'), lambda p, b, q: offerings(q.get('party'))),
    ('POST', ('api', 'cash', 'partners', 'job'), lambda p, b, q: create_job(b)),
]
PAGES = {'/cash': 'cash.html'}
NAV = {'Касса': '/cash'}
