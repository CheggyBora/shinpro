"""
Заказчики и их депозит (решения владельца 29.11.2026).

- В долг не работаем: пока наряд не оплачен, он открыт. Юрлицо вносит
  деньги вперёд — пополняем депозит, его машины обслуживаются с него.
- Пополнение наличными — приходный ордер в кассу смены; безналом
  (по счёту) — ордер «безнал»: виден в кассе, наличные не меняет.
- Не хватает на депозите — списываем, сколько есть, остальное наличными
  или картой. Взаимозачётов нет.
- Скидка у каждого заказчика своя — сама встаёт в наряд, где он выбран.
- Акт сверки за период: пополнения, списания по нарядам, остаток.
- Деньги с депозита можно вернуть: наличными из кассы или безналом.
"""
import uuid
from datetime import datetime, timedelta

from sqlalchemy import func

from models import WorkOrder, WorkOrderItem
from models.calendar import Counterparty
from models.cash import KIND_IN, KIND_OUT, METHOD_CASH, METHOD_NONCASH
from models.deposit import (DepositMove, MOVE_TOPUP, MOVE_ORDER, MOVE_REFUND, MOVE_WITHDRAW,
                            MOVE_TITLES)
from utils import get_moscow_time, as_naive

TOPUP_CATEGORY = 'Пополнение депозита'
WITHDRAW_CATEGORY = 'Возврат депозита'
METHOD_TITLES = {METHOD_CASH: 'наличными', METHOD_NONCASH: 'безнал'}


class DepositError(Exception):
    pass


def q(name):
    """Название в кавычках — если своих кавычек в нём нет: «Ромашка», но ООО «Ромашка»."""
    name = name or ''
    return name if any(c in name for c in '«»"') else f'«{name}»'


def money(value):
    return f'{float(value or 0):,.2f}'.replace(',', ' ').replace('.00', '') + ' ₽'


def _amount(value):
    try:
        number = round(float(str(value if value is not None else '').replace(',', '.').replace(' ', '')), 2)
    except ValueError:
        raise DepositError('Сумма — числом')
    if number <= 0:
        raise DepositError('Сумма должна быть больше нуля')
    return number


def clean_discount(value):
    try:
        number = int(float(str(value if value not in (None, '') else 0).replace(',', '.')))
    except ValueError:
        raise DepositError('Скидка — числом от 0 до 100')
    if not 0 <= number <= 100:
        raise DepositError('Скидка — от 0 до 100%')
    return number


class DepositService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Заказчики
    # ------------------------------------------------------------------

    def customers(self, directions=None):
        """Заказчики — для выбора в наряде и в кассе. directions — каких направлений."""
        from services import tariff
        if not tariff.allowed(self.db, 'customers'):
            return []
        query = self.db.query(Counterparty).filter(Counterparty.deleted.is_(False),
                                                   Counterparty.is_customer.is_(True))
        if directions:
            query = query.filter(Counterparty.direction.in_(list(directions)))
        return query.order_by(Counterparty.name).all()

    def party(self, uid):
        row = self.db.query(Counterparty).filter(Counterparty.uid == uid).first() if uid else None
        if row is None or row.deleted:
            raise DepositError('Заказчик не найден')
        return row

    def balance(self, uid):
        value = self.db.query(func.sum(DepositMove.amount)).filter(
            DepositMove.counterparty_uid == uid).scalar()
        return round(float(value or 0), 2)

    def balances(self):
        rows = self.db.query(DepositMove.counterparty_uid, func.sum(DepositMove.amount)).group_by(
            DepositMove.counterparty_uid).all()
        return {uid: round(float(total or 0), 2) for uid, total in rows}

    def summary(self, since, until):
        """Депозиты всех заказчиков за время: внесли, списали, вернули; left — остаток сейчас."""
        sums = dict(self.db.query(DepositMove.kind, func.sum(DepositMove.amount)).filter(
            DepositMove.created_at >= since, DepositMove.created_at <= until).group_by(DepositMove.kind).all())
        result = {'topup': sums.get(MOVE_TOPUP), 'spent': -(sums.get(MOVE_ORDER) or 0),
                  'refunded': sums.get(MOVE_REFUND), 'withdrawn': -(sums.get(MOVE_WITHDRAW) or 0),
                  'left': sum(self.balances().values())}
        return {key: round(float(value or 0), 2) for key, value in result.items()}

    def moves(self, uid, since=None, until=None):
        query = self.db.query(DepositMove).filter(DepositMove.counterparty_uid == uid)
        if since is not None:
            query = query.filter(DepositMove.created_at >= since)
        if until is not None:
            query = query.filter(DepositMove.created_at < until)
        return query.order_by(DepositMove.created_at, DepositMove.id).all()

    def open_orders(self, uid):
        return self.db.query(WorkOrder).filter(WorkOrder.counterparty_uid == uid,
                                               WorkOrder.status != 'paid',
                                               WorkOrder.is_deleted.isnot(True)).count()

    # ------------------------------------------------------------------
    # Деньги на депозит и обратно
    # ------------------------------------------------------------------

    def _move(self, party, kind, amount, method=None, order=None, cash_order=None, note=None,
              employee_id=None, uid=None):
        row = DepositMove(uid=str(uuid.uuid4()), counterparty_uid=party.uid if party else order.counterparty_uid,
                          kind=kind, amount=round(amount, 2), method=method,
                          work_order_id=order.id if order is not None else None,
                          cash_order_id=cash_order.id if cash_order is not None else None,
                          note=(note or '').strip()[:300] or None, employee_id=employee_id,
                          created_at=get_moscow_time())
        if uid:
            row.uid = uid
        self.db.add(row)
        return row

    def _cash(self, kind, category, amount, method, note, employee_id):
        from services.cash_service import CashService, CashError
        register = CashService(self.db)
        if method == METHOD_CASH and register.current_shift() is None:
            raise DepositError('Откройте смену: наличные проходят через кассу')
        try:
            return register.create(kind, category, amount, method, note=note, employee_id=employee_id,
                                   check_category=False, commit=False)
        except CashError as e:
            raise DepositError(str(e))

    def topup(self, uid, amount, method=METHOD_CASH, note=None, employee_id=None, move_uid=None):
        """Заказчик внёс деньги — депозит больше, в кассе приходный ордер."""
        party = self.party(uid)
        if not party.is_customer:
            raise DepositError(f'{q(party.name)} не заказчик — отметьте «Заказчик» в карточке')
        amount = _amount(amount)
        if method not in METHOD_TITLES:
            raise DepositError('Наличными или безналом?')
        text = f'{party.name}' + (f' · {note.strip()}' if note and note.strip() else '')
        try:
            order = self._cash(KIND_IN, TOPUP_CATEGORY, amount, method, text, employee_id)
            move = self._move(party, MOVE_TOPUP, amount, method, cash_order=order, note=note,
                              employee_id=employee_id, uid=move_uid)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self._log('deposit.topup', f'Депозит {q(party.name)}: пополнение {money(amount)} '
                                   f'{METHOD_TITLES[method]}, остаток {money(self.balance(party.uid))}', party)
        return move

    def withdraw(self, uid, amount, method=METHOD_CASH, note=None, employee_id=None, move_uid=None):
        """Отдали заказчику деньги с депозита — наличными из кассы или безналом."""
        party = self.party(uid)
        amount = _amount(amount)
        if method not in METHOD_TITLES:
            raise DepositError('Наличными или безналом?')
        have = self.balance(party.uid)
        if amount > have + 0.004:
            raise DepositError(f'На депозите {money(have)} — больше вернуть нельзя')
        text = f'{party.name}' + (f' · {note.strip()}' if note and note.strip() else '')
        try:
            order = self._cash(KIND_OUT, WITHDRAW_CATEGORY, amount, method, text, employee_id)
            move = self._move(party, MOVE_WITHDRAW, -amount, method, cash_order=order, note=note,
                              employee_id=employee_id, uid=move_uid)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self._log('deposit.withdraw', f'Депозит {q(party.name)}: вернули {money(amount)} '
                                      f'{METHOD_TITLES[method]}, остаток {money(self.balance(party.uid))}', party)
        return move

    def charge(self, order, amount):
        """Списать за наряд — вызывает оплата, commit — её."""
        if not order.counterparty_uid:
            raise DepositError('В наряде не выбран заказчик')
        party = self.party(order.counterparty_uid)
        amount = round(float(amount or 0), 2)
        have = self.balance(party.uid)
        if amount <= 0:
            raise DepositError(f'На депозите {q(party.name)} {money(have)} — списывать нечего')
        if amount > have + 0.004:
            raise DepositError(f'На депозите {q(party.name)} {money(have)}, а списать нужно {money(amount)}')
        plate = order.car.license_plate if order.car else ''
        return self._move(party, MOVE_ORDER, -amount, order=order, note=f'Наряд №{order.id} {plate}'.strip())

    def refund_order(self, order, amount):
        """Вернули услугу по наряду, оплаченному с депозита, — деньги обратно на депозит."""
        plate = order.car.license_plate if order.car else ''
        return self._move(None, MOVE_REFUND, round(amount, 2), order=order,
                          note=f'Возврат по наряду №{order.id} {plate}'.strip())

    def cash_order_locked(self, cash_order):
        """Ордер пополнения или возврата депозита — из кассы его не отменить."""
        return self.db.query(DepositMove).filter(DepositMove.cash_order_id == cash_order.id).first() is not None

    # ------------------------------------------------------------------
    # Заказчик в наряде
    # ------------------------------------------------------------------

    def refresh_discount(self, party):
        """Скидку заказчика поменяли — в его открытых нарядах она тоже новая."""
        from models import WorkOrder
        from services.order_service import OrderService
        value = int(party.discount_percent or 0) or None
        rows = [o for o in self.db.query(WorkOrder).filter(
            WorkOrder.counterparty_uid == party.uid, WorkOrder.status != 'paid', WorkOrder.is_deleted.isnot(True))
            if (o.party_discount or None) != value]
        for order in rows:
            order.party_discount = value
            OrderService(self.db)._apply_order_discounts(order)
        if rows:
            self.db.commit()

    def set_order_customer(self, order, uid):
        """Выбрать заказчика в наряде (или убрать: uid пустой). Скидка заказчика — сама."""
        from services.order_service import OrderService
        if order.status == 'paid':
            raise DepositError('Наряд уже оплачен')
        if uid:
            party = self.party(uid)
            if not party.is_customer:
                raise DepositError(f'{q(party.name)} не заказчик')
            order.counterparty_uid = party.uid
            order.party_discount = int(party.discount_percent or 0) or None
        else:
            order.counterparty_uid = None
            order.party_discount = None
        OrderService(self.db)._apply_order_discounts(order)
        self.db.commit()
        return order

    # ------------------------------------------------------------------
    # Своя позиция
    # ------------------------------------------------------------------

    def add_custom_item(self, order, name, price, direction=None, quantity=1):
        """«+ Своя позиция»: любое название и сумма — строка только этого наряда."""
        from models import Service
        from services import directions as _directions
        from services.order_service import OrderService
        if order.status == 'paid':
            raise DepositError('Наряд уже оплачен')
        name = (name or '').strip()
        if not name:
            raise DepositError('Напишите, что за позиция')
        price = _amount(price)
        try:
            quantity = max(1, int(quantity or 1))
        except (TypeError, ValueError):
            raise DepositError('Количество — целым числом')
        have = [d for d in _directions.parse(order.directions) if d in (_directions.TIRE, _directions.WASH)]
        if direction not in have:
            direction = have[0] if have else _directions.TIRE
        service = Service(name=name[:200], vehicle_type='all', flat_price=price, direction=direction,
                          is_active=False, is_custom=True, editable_price=True)
        self.db.add(service)
        self.db.commit()
        orders = OrderService(self.db)
        item = orders.add_service_to_order(order.id, service.id)
        item.price = price
        item.quantity = quantity
        orders._apply_order_discounts(order)
        self.db.commit()
        return item

    # ------------------------------------------------------------------
    # Акт сверки
    # ------------------------------------------------------------------

    def act(self, uid, day_from, day_to):
        """
        Акт за период: остаток на начало, движения (наряды — с услугами),
        пополнено, списано, остаток на конец.
        """
        from services.company_service import get_company
        party = self.party(uid)
        if day_to < day_from:
            day_from, day_to = day_to, day_from
        since = datetime.combine(day_from, datetime.min.time())
        until = datetime.combine(day_to + timedelta(days=1), datetime.min.time())
        opening = round(sum(m.amount for m in self.db.query(DepositMove).filter(
            DepositMove.counterparty_uid == party.uid, DepositMove.created_at < since).all()), 2)
        rows = []
        came = went = 0.0
        balance = opening
        for move in self.moves(party.uid, since, until):
            balance = round(balance + move.amount, 2)
            if move.amount > 0:
                came += move.amount
            else:
                went -= move.amount
            rows.append({'date': as_naive(move.created_at), 'kind': move.kind,
                         'text': self.describe(move), 'came': move.amount if move.amount > 0 else None,
                         'went': -move.amount if move.amount < 0 else None, 'balance': balance})
        company = get_company(self.db)
        return {'party': party, 'company': company, 'from': day_from, 'to': day_to,
                'opening': opening, 'rows': rows, 'came': round(came, 2), 'went': round(went, 2),
                'closing': balance}

    def describe(self, move):
        """Строка истории: «Пополнение · безнал (по счёту №14)», «Наряд №52 · А123ВВ77 · …»."""
        if move.kind in (MOVE_ORDER, MOVE_REFUND) and move.work_order_id:
            order = self.db.query(WorkOrder).filter(WorkOrder.id == move.work_order_id).first()
            plate = order.car.license_plate if order is not None and order.car else ''
            items = self.db.query(WorkOrderItem).filter(
                WorkOrderItem.work_order_id == move.work_order_id).order_by(WorkOrderItem.id).all()
            names = []
            for item in items:
                if item.service is None:
                    continue
                names.append(item.service.name + (f' ×{item.quantity}' if (item.quantity or 1) > 1 else ''))
            head = ('Возврат по наряду' if move.kind == MOVE_REFUND else 'Наряд') + f' №{move.work_order_id}'
            return ' · '.join(x for x in (head, plate, ', '.join(names)) if x)
        text = MOVE_TITLES.get(move.kind, move.kind)
        if move.method:
            text += ' · ' + METHOD_TITLES.get(move.method, move.method)
        if move.note:
            text += f' ({move.note})'
        return text

    # ------------------------------------------------------------------

    def _log(self, action, text, party):
        try:
            from services.audit_service import AuditService
            AuditService(self.db).log(action, text, entity_type='counterparty', entity_id=None)
        except Exception:
            self.db.rollback()
        try:
            from services import sync_nudge
            sync_nudge.request('депозит')
        except Exception:
            pass
