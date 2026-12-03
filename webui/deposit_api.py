"""
Заказчики и депозит в новом виде (решения владельца 29.11.2026):
список депозитов в «Кассе», пополнение и возврат денег, история, акт
сверки на печать; в наряде — выбор заказчика и «+ Своя позиция».
Считает и проверяет services/deposit_service.py, здесь — JSON и тексты.
"""
from datetime import date, datetime

from models.cash import METHOD_CASH, METHOD_NONCASH
from utils import as_naive, get_moscow_time
from webui.api import ApiError, _db

on_changed = None


def _changed(what='cash'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def q(name):
    from services.deposit_service import q as quote
    return quote(name)


def _money(value):
    from services.deposit_service import money
    return money(value)


DIRECTION_TITLES = {'tire': 'Шиномонтаж', 'wash': 'Мойка', 'shop': 'Магазин'}


def _run(work, changed=None):
    from services.deposit_service import DepositError
    db = _db()
    try:
        try:
            result = work(db)
        except DepositError as e:
            db.rollback()
            raise ApiError(str(e))
        if changed:
            _changed(changed)
        return result
    finally:
        db.close()


def _row(service, party, balances=None):
    balance = (balances or {}).get(party.uid, 0.0) if balances is not None else service.balance(party.uid)
    return {'uid': party.uid, 'name': party.name, 'kind': party.kind or '',
            'direction': party.direction or 'tire',
            'direction_title': DIRECTION_TITLES.get(party.direction or 'tire', ''),
            'discount': int(party.discount_percent or 0),
            'balance': balance, 'balance_text': _money(balance),
            'open_orders': service.open_orders(party.uid)}


def customers():
    """«Касса» → «Депозиты»: все заказчики с остатками."""
    from services.deposit_service import DepositService

    def work(db):
        service = DepositService(db)
        balances = service.balances()
        rows = [_row(service, p, balances) for p in service.customers()]
        return {'rows': rows, 'total': _money(sum(r['balance'] for r in rows)),
                'shift_open': _shift_open(db)}
    return _run(work)


def _shift_open(db):
    from services.shift_service import ShiftService
    return ShiftService(db).get_current_shift() is not None


def _move_json(service, move):
    when = as_naive(move.created_at)
    return {'id': move.id, 'when': when.strftime('%d.%m.%y %H:%M') if when else '',
            'text': service.describe(move), 'amount': move.amount,
            'amount_text': ('+ ' if move.amount > 0 else '− ') + _money(abs(move.amount)),
            'order_id': move.work_order_id}


def customer(uid):
    """Депозит заказчика: остаток, скидка и история (последние сверху)."""
    from services.deposit_service import DepositService

    def work(db):
        service = DepositService(db)
        party = service.party(uid)
        moves = service.moves(party.uid)
        balance = 0.0
        history = []
        for move in moves:
            balance = round(balance + move.amount, 2)
            item = _move_json(service, move)
            item['balance_text'] = _money(balance)
            history.append(item)
        history.reverse()
        result = _row(service, party)
        result.update(history=history[:200], is_customer=bool(party.is_customer),
                      shift_open=_shift_open(db))
        return result
    return _run(work)


def _method(value):
    if value not in (METHOD_CASH, METHOD_NONCASH):
        raise ApiError('Наличными или безналом?')
    return value


def topup(body):
    from services.deposit_service import DepositService

    def work(db):
        service = DepositService(db)
        move = service.topup(body.get('uid'), body.get('amount'), _method(body.get('method')),
                             note=str(body.get('note') or ''))
        party = service.party(move.counterparty_uid)
        return {'ok': True, 'message': f'Депозит {q(party.name)} пополнен на {_money(move.amount)} · '
                                       f'остаток {_money(service.balance(party.uid))}'}
    return _run(work, changed='cash')


def withdraw(body):
    from services.deposit_service import DepositService

    def work(db):
        service = DepositService(db)
        move = service.withdraw(body.get('uid'), body.get('amount'), _method(body.get('method')),
                                note=str(body.get('note') or ''))
        party = service.party(move.counterparty_uid)
        return {'ok': True, 'message': f'Вернули {q(party.name)} {_money(-move.amount)} · '
                                       f'остаток {_money(service.balance(party.uid))}'}
    return _run(work, changed='cash')


def _day(value, fallback):
    if not value:
        return fallback
    for fmt in ('%Y-%m-%d', '%d.%m.%Y'):
        try:
            return datetime.strptime(str(value), fmt).date()
        except ValueError:
            continue
    raise ApiError('Дата — как 01.11.2026')


def act(uid, day_from=None, day_to=None):
    """Акт сверки за период — страница печати открывает его и печатает (или PDF)."""
    from services.deposit_service import DepositService

    def work(db):
        today = as_naive(get_moscow_time()).date()
        start = _day(day_from, today.replace(day=1))
        end = _day(day_to, today)
        data = DepositService(db).act(uid, start, end)
        party, company = data['party'], data['company']
        ours = [x for x in (getattr(company, 'legal_name', '') or getattr(company, 'name', ''),
                            f'ИНН {company.inn}' if getattr(company, 'inn', '') else '',
                            getattr(company, 'address', ''), getattr(company, 'phone', '')) if x]
        theirs = [x for x in (party.name, f'ИНН {party.inn}' if party.inn else '', party.address or '',
                              party.phone or '') if x]
        return {'title': f'Акт сверки по депозиту · {party.name}',
                'period': f'{data["from"]:%d.%m.%Y} — {data["to"]:%d.%m.%Y}',
                'from': f'{data["from"]:%Y-%m-%d}', 'to': f'{data["to"]:%Y-%m-%d}',
                'ours': ours, 'theirs': theirs, 'party': party.name,
                'company': getattr(company, 'name', '') or '',
                'opening': _money(data['opening']), 'closing': _money(data['closing']),
                'came': _money(data['came']), 'went': _money(data['went']),
                'rows': [{'date': f'{r["date"]:%d.%m.%Y}' if r['date'] else '', 'text': r['text'],
                          'came': _money(r['came']) if r['came'] else '',
                          'went': _money(r['went']) if r['went'] else '',
                          'balance': _money(r['balance'])} for r in data['rows']],
                'closing_day': f'{data["to"]:%d.%m.%Y}'}
    return _run(work)


# ---------------------------------------------------------------------------
# Заказчик в наряде и своя позиция
# ---------------------------------------------------------------------------

def _open_order(db, order_id):
    from models import WorkOrder
    order = db.query(WorkOrder).filter(WorkOrder.id == int(order_id)).first()
    if order is None or order.is_deleted:
        raise ApiError('Наряд не найден')
    if order.status == 'paid':
        raise ApiError('Наряд уже оплачен')
    return order


def order_customers(order_id):
    """
    Кого можно выбрать заказчиком в наряде: сначала заказчики направлений
    наряда, ниже — остальные контрагенты: выбрали — стал заказчиком
    (решение владельца 03.12.2026).
    """
    from services import directions
    from services.calendar_service import CalendarService
    from services.deposit_service import DepositService

    def work(db):
        from models import WorkOrder
        order = db.query(WorkOrder).filter(WorkOrder.id == int(order_id)).first()
        if order is None:
            raise ApiError('Наряд не найден')
        service = DepositService(db)
        have = set(directions.parse(order.directions)) | {'shop'}
        balances = service.balances()
        rows = [_row(service, p, balances) for p in service.customers(have)]
        others = [{'uid': p.uid, 'name': p.name, 'kind': p.kind or '',
                   'direction_title': DIRECTION_TITLES.get(p.direction or 'tire', '')}
                  for p in CalendarService(db).counterparties() if not p.is_customer and (p.direction or 'tire') in have]
        return {'rows': rows, 'others': others, 'current': order.counterparty_uid}
    return _run(work)


def _as_customer(db, order, uid, name):
    """Контрагент становится заказчиком; вписали название — находим или заводим."""
    from models import Counterparty
    from services import directions, tariff
    from services.calendar_service import CalendarService, TaskError
    if not tariff.allowed(db, 'customers'):
        raise ApiError(tariff.lock_text(db, 'customers'))
    calendar = CalendarService(db)
    dirs = list(directions.parse(order.directions)) or ['tire']
    party = calendar.counterparty(uid) if uid else None
    name = ' '.join(str(name or '').split())[:200]
    if party is None and name:
        party = next((p for p in db.query(Counterparty).filter(Counterparty.deleted.is_(False))
                      if (p.name or '').strip().lower() == name.lower() and (p.direction or 'tire') in dirs + ['shop']), None)
    try:
        if party is None:
            if not name:
                raise ApiError('Впишите название заказчика')
            party = calendar.save_counterparty(None, name=name, direction=dirs[0], is_executor=False, is_customer=True)
        elif not party.is_customer:
            calendar.save_counterparty(party, name=party.name, is_customer=True)
    except TaskError as e:
        raise ApiError(str(e))
    return party.uid


def set_customer(order_id, uid, name=None):
    from services.deposit_service import DepositService

    def work(db):
        from webui.api import _order_json
        order = _open_order(db, order_id)
        if uid or name:
            DepositService(db).set_order_customer(order, _as_customer(db, order, uid, name))
        else:
            DepositService(db).set_order_customer(order, None)
        db.refresh(order)
        return _order_json(db, order)
    return _run(work)


def add_custom(order_id, body):
    from services.deposit_service import DepositService

    def work(db):
        from webui.api import _order_json
        order = _open_order(db, order_id)
        DepositService(db).add_custom_item(order, body.get('name'), body.get('price'),
                                           body.get('direction'), body.get('quantity') or 1)
        db.refresh(order)
        return _order_json(db, order)
    return _run(work)


ROUTES = [
    ('GET', ('api', 'deposits'), lambda p, b, q: customers()),
    ('GET', ('api', 'deposit'), lambda p, b, q: customer(q.get('uid'))),
    ('POST', ('api', 'deposit', 'topup'), lambda p, b, q: topup(b)),
    ('POST', ('api', 'deposit', 'withdraw'), lambda p, b, q: withdraw(b)),
    ('GET', ('api', 'deposit', 'act'), lambda p, b, q: act(q.get('uid'), q.get('from'), q.get('to'))),
    ('GET', ('api', 'order', '{id}', 'customers'), lambda p, b, q: order_customers(p[2])),
    ('POST', ('api', 'order', '{id}', 'customer'), lambda p, b, q: set_customer(p[2], b.get('uid'), b.get('name'))),
    ('POST', ('api', 'order', '{id}', 'custom'), lambda p, b, q: add_custom(p[2], b)),
]
PAGES = {'/deposit_act': 'deposit_act.html'}
NAV = {}
