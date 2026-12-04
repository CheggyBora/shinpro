"""
Депозиты заказчиков в дашборде (решение владельца 04.12.2026).

Депозит ведёт программа цеха: сюда приезжает копия движений, остаток —
их сумма. Заказчик оплатил по счёту — владелец пополняет депозит отсюда:
строка рождается здесь с меткой PENDING, программа забирает её сразу
(api/desk.py), проводит своим ордером и присылает обратно тем же uid —
поэтому второй раз деньги не лягут. Наличными — только в программе, там касса.
"""
import uuid

from sqlalchemy import func, or_

from app.models import Counterparty, DepositMove, PENDING, REJECTED
from app.services import shop_settings
from app.utils import now as shop_now

TOPUP, WITHDRAW = 'topup', 'withdraw'
TITLES = {TOPUP: 'Пополнение · безнал', WITHDRAW: 'Вернули заказчику · безнал'}


class DepositError(Exception):
    """Понятная человеку причина."""


def _counted(query):
    """Отклонённое программой в остаток не входит."""
    return query.filter(or_(DepositMove.sync_state.is_(None), DepositMove.sync_state != REJECTED))


def balances(db, shop_ids):
    return {(shop_id, uid): round(total or 0.0, 2) for shop_id, uid, total in _counted(
        db.query(DepositMove.shop_id, DepositMove.counterparty_uid, func.sum(DepositMove.amount)).filter(
            DepositMove.shop_id.in_(shop_ids))).group_by(DepositMove.shop_id, DepositMove.counterparty_uid)}


def customers(db, shops):
    """Заказчики точек с остатками; переставший быть заказчиком виден, пока на нём есть деньги."""
    sums = balances(db, [s.id for s in shops])
    titles = {s.id: shop_settings.title(db, s) for s in shops}
    rows = db.query(Counterparty).filter(Counterparty.shop_id.in_(list(titles))).order_by(Counterparty.name).all()
    return [{'shop_id': p.shop_id, 'shop_name': titles[p.shop_id], 'uid': p.uid, 'name': p.name,
             'discount': int(p.discount_percent or 0), 'balance': sums.get((p.shop_id, p.uid), 0.0)}
            for p in rows if (p.is_customer and not p.deleted) or sums.get((p.shop_id, p.uid))]


def party_of(db, shop_id, uid):
    row = db.query(Counterparty).filter(Counterparty.shop_id == shop_id, Counterparty.uid == uid).first()
    if row is None:
        raise DepositError('Заказчик не найден')
    return row


def card(db, shop, uid):
    party = party_of(db, shop.id, uid)
    rows = db.query(DepositMove).filter(DepositMove.shop_id == shop.id, DepositMove.counterparty_uid == uid).order_by(
        DepositMove.created_at, DepositMove.id).all()
    left, moves = 0.0, []
    for row in rows:
        refused = row.sync_state == REJECTED
        left = left if refused else round(left + row.amount, 2)
        moves.append({'created_at': row.created_at, 'text': row.text or TITLES.get(row.kind, row.kind),
                      'amount': row.amount, 'balance': left, 'author': row.author,
                      'waiting': row.sync_state == PENDING, 'refused': row.reject_reason if refused else None})
    return {'shop_id': shop.id, 'shop_name': shop_settings.title(db, shop), 'uid': uid, 'name': party.name,
            'discount': int(party.discount_percent or 0), 'balance': left,
            'waiting': any(m['waiting'] for m in moves), 'moves': moves[::-1][:200]}


def add(db, shop, uid, kind, amount, note, author):
    """Пополнить или вернуть безналом. Проведёт программа цеха."""
    party = party_of(db, shop.id, uid)
    if kind not in TITLES:
        raise DepositError('Пополнить или вернуть?')
    try:
        amount = round(float(str(amount or '').replace(' ', '').replace('\xa0', '').replace(',', '.')), 2)
    except ValueError:
        raise DepositError('Сумма — числом')
    if not 0 < amount < 1e9:
        raise DepositError('Сумма должна быть больше нуля')
    if kind == TOPUP and (party.deleted or not party.is_customer):
        raise DepositError('Это не заказчик — отметьте «Заказчик» в карточке контрагента')
    if kind == WITHDRAW:
        have = balances(db, [shop.id]).get((shop.id, uid), 0.0)
        if amount > have + 0.004:
            raise DepositError(f'На депозите {have:g} ₽ — больше вернуть нельзя')
    note = ' '.join(str(note or '').split())[:200]
    db.add(DepositMove(shop_id=shop.id, uid=str(uuid.uuid4()), counterparty_uid=uid, kind=kind,
                       amount=amount if kind == TOPUP else -amount, method='noncash',
                       text=TITLES[kind] + (f' ({note})' if note else ''), author=author,
                       created_at=shop_now(), sync_state=PENDING))
    db.commit()


# ----------------------------------------------------------------------
# Обмен с программой цеха
# ----------------------------------------------------------------------

def waiting(db, shop_id):
    return db.query(DepositMove.id).filter(DepositMove.shop_id == shop_id,
                                           DepositMove.sync_state == PENDING).first() is not None


def for_shop(db, shop_id):
    """Что провести и сколько движений мы уже знаем — дошлют только новые."""
    last, count = db.query(func.max(DepositMove.local_id), func.count(DepositMove.local_id)).filter(
        DepositMove.shop_id == shop_id).one()
    rows = db.query(DepositMove).filter(DepositMove.shop_id == shop_id, DepositMove.sync_state == PENDING).order_by(
        DepositMove.id).all()
    return {'last_id': last or 0, 'count': count or 0,
            'pending': [{'uid': r.uid, 'counterparty_uid': r.counterparty_uid, 'kind': r.kind, 'amount': abs(r.amount),
                         'text': r.text, 'author': r.author} for r in rows]}


def accept(db, shop_id, moves, full, refused):
    """moves — движения цеха; full — это все, чего в них нет, того и в цеху нет."""
    known = {r.uid: r for r in db.query(DepositMove).filter(DepositMove.shop_id == shop_id)}
    for item in moves:
        row = known.get(item['uid'])
        if row is None:
            row = known[item['uid']] = DepositMove(shop_id=shop_id, uid=item['uid'])
            db.add(row)
        for key in ('counterparty_uid', 'local_id', 'kind', 'amount', 'method', 'text', 'created_at'):
            setattr(row, key, item[key])
        row.sync_state = row.reject_reason = None
    for item in refused:
        row = known.get(item['uid'])
        if row is not None and row.sync_state == PENDING:
            row.sync_state, row.reject_reason = REJECTED, (item.get('reason') or 'Программа не приняла')[:255]
    if full:
        sent = {item['uid'] for item in moves}
        for uid, row in known.items():
            if row.local_id is not None and uid not in sent:
                db.delete(row)
    db.commit()
