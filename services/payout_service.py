"""
Выдача зарплаты.

Начисление и выдача — разные события, и путать их нельзя. Начисление
появляется само, когда наряд оплачен. Выдача — когда деньги отдали
человеку в руки или перевели на карту. Остаток к выдаче это разница,
и считается он от начала работы, а не за период: иначе прошлый
невыданный хвост просто потеряется при смене месяца.

К выдаче — только закрытые смены (владелец 25.12.2026): начисленное в
открытой смене показываем отдельно («за открытую смену»), выдать его
нельзя, пока смену не закроют. Иначе выдали днём часть смены, а вечером
её же посчитали целиком ещё раз.

Выдать может только тот, кто знает админский PIN: деньги уходят из
кассы, и след о том, кто их выдал, должен остаться.

Выплату на карту может отметить владелец из дашборда. Такая выдача
приходит в цех при обмене — со своим номером на сервере, чтобы
повторная присылка не создала вторую запись.
"""
from sqlalchemy import func

from models import SalaryTransaction
from utils import get_moscow_time


class PayoutError(Exception):
    """Понятная человеку причина, почему выдать не вышло."""


class PayoutService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Сколько человеку причитается
    # ------------------------------------------------------------------

    def _open_shifts(self):
        from models.shift import Shift
        return [row.id for row in self.db.query(Shift.id).filter(Shift.status == 'open').all()]

    def accrued(self, employee_id, since=None, until=None, closed_only=False, open_only=False):
        """
        Начислено по нарядам. Удалённые наряды не в счёт.

        closed_only — только закрытые смены (и наряды без смены): это и
        есть «к выдаче»; open_only — только то, что в открытой смене.
        """
        from models import WorkOrder

        query = self.db.query(func.sum(SalaryTransaction.amount)).join(
            WorkOrder, SalaryTransaction.work_order_id == WorkOrder.id
        ).filter(
            SalaryTransaction.employee_id == employee_id,
            WorkOrder.is_deleted.is_(False))
        if closed_only or open_only:
            opened = self._open_shifts()
            if open_only:
                if not opened:
                    return 0.0
                query = query.filter(WorkOrder.shift_id.in_(opened))
            elif opened:
                query = query.filter(WorkOrder.shift_id.is_(None) | WorkOrder.shift_id.notin_(opened))

        if since is not None:
            query = query.filter(SalaryTransaction.transaction_date >= since)
        if until is not None:
            query = query.filter(SalaryTransaction.transaction_date <= until)

        return round(float(query.scalar() or 0.0), 2)

    def paid(self, employee_id, since=None, until=None):
        """Сколько уже выдано на руки. Корректировки — не выдача."""
        return self._payouts(employee_id, since, until, corrections=False)

    def correction(self, employee_id, since=None, until=None):
        """Сумма корректировок: плюс — в пользу сотрудника, минус — удержали."""
        return round(-self._payouts(employee_id, since, until, corrections=True), 2) + 0.0

    def minimum(self, employee_id, since=None, until=None):
        """Доплаты до минимума за смену — в пользу сотрудника."""
        return round(-self._payouts(employee_id, since, until, corrections='minimum'), 2) + 0.0

    def _payouts(self, employee_id, since, until, corrections):
        from models import SalaryPayout, METHOD_CORRECTION, METHOD_MINIMUM, NOT_PAID

        query = self.db.query(func.sum(SalaryPayout.amount)).filter(
            SalaryPayout.employee_id == employee_id,
            SalaryPayout.cancelled_at.is_(None))
        if corrections == 'minimum':
            query = query.filter(SalaryPayout.method == METHOD_MINIMUM)
        elif corrections:
            query = query.filter(SalaryPayout.method == METHOD_CORRECTION)
        else:
            query = query.filter(SalaryPayout.method.notin_(NOT_PAID))

        if since is not None:
            query = query.filter(SalaryPayout.paid_at >= since)
        if until is not None:
            query = query.filter(SalaryPayout.paid_at <= until)

        return round(float(query.scalar() or 0.0), 2)

    def balance(self, employee_id):
        """
        Остаток к выдаче: начислено в закрытых сменах минус выданное.
        Открытая смена сюда не входит — её выдают после закрытия.

        Отрицательный остаток — долг сотрудника: ему выдали вперёд.
        """
        return round(self.accrued(employee_id, closed_only=True) + self.correction(employee_id)
                     + self.minimum(employee_id) - self.paid(employee_id), 2)

    def summary(self, employee_id):
        accrued = self.accrued(employee_id, closed_only=True)
        paid = self.paid(employee_id)
        correction = self.correction(employee_id)
        minimum = self.minimum(employee_id)
        return {
            'employee_id': employee_id,
            'accrued': accrued,
            'paid': paid,
            'correction': correction,
            'minimum': minimum,
            'balance': round(accrued + correction + minimum - paid, 2),
            # Начислено в открытой смене: видно, но к выдаче ещё нет
            'shift': self.accrued(employee_id, open_only=True),
        }

    def everyone(self, only_active=True):
        """Остатки по всем сотрудникам — для экрана выдачи и ведомости."""
        from models import Employee

        query = self.db.query(Employee)
        if only_active:
            query = query.filter(Employee.is_active.is_(True))

        rows = []
        for employee in query.order_by(Employee.id).all():
            row = self.summary(employee.id)
            row['employee'] = employee
            row['title'] = employee.title
            rows.append(row)
        return rows

    # ------------------------------------------------------------------
    # Сама выдача
    # ------------------------------------------------------------------

    def pay(self, employee_id, amount, method, pin=None, comment=None,
            allow_advance=False, source='shop', server_id=None):
        """
        Выдать зарплату. Возвращает запись о выдаче.

        Сумму больше остатка принимаем только с allow_advance: это аванс,
        и человек должен подтвердить, что понимает это. Молча выдавать
        вперёд нельзя — через месяц никто не вспомнит, почему остаток
        отрицательный.
        """
        from models import Employee, SalaryPayout, METHOD_CASH, METHOD_CARD
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        employee = self.db.query(Employee).filter(
            Employee.id == employee_id).first()
        if employee is None:
            raise PayoutError(f"Сотрудник №{employee_id} не найден")

        try:
            amount = round(float(amount), 2)
        except (TypeError, ValueError):
            raise PayoutError("Сумма выдачи должна быть числом")

        if amount <= 0:
            raise PayoutError("Сумма выдачи должна быть больше нуля")

        if method not in (METHOD_CASH, METHOD_CARD):
            raise PayoutError(f"Неизвестный способ выплаты: {method}")

        # Наличные выдаются из кассы, а касса считается по сменам: без
        # открытой смены выдача не попала бы ни в одну (docs/cash.md)
        from services.cash_service import CashService
        cash = CashService(self.db)
        if method == METHOD_CASH and cash.current_shift() is None:
            raise PayoutError("Откройте смену: наличные выдаются из кассы")

        # Выплату из дашборда PIN-кодом подтверждать не у кого: её уже
        # подтвердил владелец, войдя в дашборд под своим ПИНом
        if source == 'shop':
            if not AuthService(self.db).verify_pin(pin):
                AuditService(self.db).log(
                    AuditService.PIN_FAILED,
                    f"Неверный PIN при выдаче зарплаты: {employee.title}")
                raise PayoutError("Неверный PIN-код")

        balance = self.balance(employee_id)
        is_advance = amount > balance + 0.009

        if is_advance and not allow_advance:
            # Разряды разделяем сами: пробел вместо запятой, иначе
            # запятая из формата съедает знаки препинания в тексте
            left = f"{balance:,.0f}".replace(',', ' ')
            asked = f"{amount:,.0f}".replace(',', ' ')
            shift = self.accrued(employee_id, open_only=True)
            tail = (f" За открытую смену начислено {shift:,.0f} руб. — их выдают после закрытия смены.".replace(',', ' ')
                    if shift >= 0.5 else '')
            raise PayoutError(
                f"К выдаче {left} руб., а выдаётся {asked}.{tail} "
                f"Это аванс — подтвердите отдельно")

        payout = SalaryPayout(
            employee_id=employee_id,
            amount=amount,
            method=method,
            comment=(comment or '').strip() or None,
            is_advance=is_advance,
            source=source,
            server_id=server_id)
        self.db.add(payout)
        self.db.flush()
        # Выдача и её расходный ордер — одной записью в базу: по отдельности
        # сбой между ними разводил ведомость и кассу навсегда
        cash.from_payout(payout, commit=False)
        self.db.commit()
        self.db.refresh(payout)

        way = 'наличными' if method == METHOD_CASH else 'на карту'
        AuditService(self.db).log(
            AuditService.SALARY_PAYOUT,
            f"Выдана зарплата {employee.title}: {amount:.2f} руб. {way}"
            + (', аванс' if is_advance else '')
            + (', отметил владелец в дашборде' if source == 'dashboard' else ''),
            entity_type='salary_payout',
            entity_id=payout.id,
            employee_id=employee_id)

        return payout

    def correct(self, employee_id, amount, reason, pin=None, source='shop', server_id=None):
        """
        Корректировка остатка: плюс — добавить сотруднику, минус — удержать.

        Денег не выдаём, касса не меняется. Причина обязательна: через
        месяц иначе никто не вспомнит, откуда у человека другая сумма.
        Запись видна в истории выплат, ведомости, «Контроле» и сводке смены.
        """
        from models import Employee, SalaryPayout, METHOD_CORRECTION
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        employee = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if employee is None:
            raise PayoutError(f"Сотрудник №{employee_id} не найден")
        try:
            amount = round(float(str(amount).replace(' ', '').replace(',', '.')), 2)
        except (TypeError, ValueError):
            raise PayoutError("Сумма корректировки должна быть числом")
        if abs(amount) < 0.01:
            raise PayoutError("Сумма корректировки не может быть нулём")
        reason = (reason or '').strip()
        if not reason:
            raise PayoutError("Напишите причину корректировки")
        # С сервера (владелец в дашборде) PIN подтверждать некому — как у выплаты на карту
        if source == 'shop' and not AuthService(self.db).verify_pin(pin):
            AuditService(self.db).log(
                AuditService.PIN_FAILED,
                f"Неверный PIN при корректировке зарплаты: {employee.title}")
            raise PayoutError("Неверный PIN-код")

        row = SalaryPayout(employee_id=employee_id, amount=-amount, method=METHOD_CORRECTION,
                           comment=reason[:500], is_advance=False, source=source, server_id=server_id)
        self.db.add(row)
        self.db.commit()
        self.db.refresh(row)

        AuditService(self.db).log(
            AuditService.SALARY_CORRECTION,
            f"Корректировка зарплаты {employee.title}: {amount:+.2f} руб. — {reason}",
            entity_type='salary_payout', entity_id=row.id, employee_id=employee_id)
        return row

    def cancel(self, payout_id, pin):
        """
        Отменить выдачу — если ошиблись суммой или сотрудником.

        Запись удаляем, а не помечаем: выдачи не было, и в ведомости ей
        взяться неоткуда. След остаётся в журнале действий.
        """
        from models import SalaryPayout
        from services.auth_service import AuthService
        from services.audit_service import AuditService

        if not AuthService(self.db).verify_pin(pin):
            raise PayoutError("Неверный PIN-код")

        payout = self.db.query(SalaryPayout).filter(
            SalaryPayout.id == payout_id, SalaryPayout.cancelled_at.is_(None)).first()
        if payout is None:
            raise PayoutError("Выдача не найдена")

        from models import METHOD_CASH, METHOD_CORRECTION
        from services.cash_service import CashService
        cash = CashService(self.db)
        from models import NOT_PAID
        if payout.method in NOT_PAID:
            amount, employee_id = payout.amount, payout.employee_id
            payout.cancelled_at = get_moscow_time()
            self.db.commit()
            AuditService(self.db).log(
                AuditService.SALARY_PAYOUT_CANCEL,
                f"Отменена {'корректировка' if payout.method == METHOD_CORRECTION else 'доплата до минимума'} "
                f"№{payout_id}: {-amount:+.2f} руб.",
                entity_type='salary_payout', entity_id=payout_id, employee_id=employee_id)
            return True
        # Отмена наличной выдачи возвращает деньги в кассу — в открытую смену
        if payout.method == METHOD_CASH and cash.current_shift() is None:
            raise PayoutError("Откройте смену: деньги возвращаются в кассу")

        amount, employee_id = payout.amount, payout.employee_id
        payout.cancelled_at = get_moscow_time()
        # Ордер о выдаче не удаляем — проводим обратный, одной записью с отменой
        cash.payout_cancelled(payout_id, commit=False)
        self.db.commit()

        AuditService(self.db).log(
            AuditService.SALARY_PAYOUT_CANCEL,
            f"Отменена выдача №{payout_id}: {amount:.2f} руб.",
            entity_type='salary_payout',
            entity_id=payout_id,
            employee_id=employee_id)

        return True

    # ------------------------------------------------------------------
    # История и ведомость
    # ------------------------------------------------------------------

    def history(self, employee_id=None, since=None, until=None, limit=500):
        from models import SalaryPayout

        query = self.db.query(SalaryPayout).filter(SalaryPayout.cancelled_at.is_(None))
        if employee_id is not None:
            query = query.filter(SalaryPayout.employee_id == employee_id)
        if since is not None:
            query = query.filter(SalaryPayout.paid_at >= since)
        if until is not None:
            query = query.filter(SalaryPayout.paid_at <= until)

        return query.order_by(SalaryPayout.paid_at.desc()).limit(limit).all()

    def statement(self, since, until):
        """
        Ведомость за период: по каждому сотруднику начислено и выдано.

        Начислено берём за период, остаток — за всё время: в ведомости
        нужны обе цифры. «Начислено в марте» отвечает на вопрос, сколько
        человек заработал, а остаток — сколько ему ещё должны.
        """
        from datetime import timedelta

        from models import Employee, METHOD_CASH, METHOD_CARD, METHOD_CORRECTION, METHOD_MINIMUM, NOT_PAID, WorkOrder
        from services import workday

        # Дни — это смены (решение владельца 27.10.2026): начислено — по
        # нарядам, оплаченным в сменах этих дней; выдано — в сменах, которые
        # шли в момент выдачи
        first, last = since.date(), until.date()
        windows = workday.shift_windows(self.db)
        in_days = workday.orders_filter(self.db, since, until)

        rows = []
        for employee in self.db.query(Employee).order_by(Employee.id).all():
            accrued = round(float(self.db.query(func.sum(SalaryTransaction.amount)).join(
                WorkOrder, SalaryTransaction.work_order_id == WorkOrder.id).filter(
                SalaryTransaction.employee_id == employee.id,
                WorkOrder.is_deleted.is_(False), in_days).scalar() or 0.0), 2)
            found = [item for item in self.history(employee.id, since - timedelta(days=3),
                                                   until + timedelta(days=4))
                     if first <= workday.moment_day(self.db, item.paid_at, windows) <= last]
            payouts = [item for item in found if item.method not in NOT_PAID]
            corrections = [item for item in found if item.method == METHOD_CORRECTION]
            minimums = [item for item in found if item.method == METHOD_MINIMUM]
            paid = round(sum(item.amount for item in payouts), 2)
            correction = round(-sum(item.amount for item in corrections), 2) + 0.0
            minimum = round(-sum(item.amount for item in minimums), 2) + 0.0

            if not accrued and not paid and not corrections and not minimums:
                continue

            rows.append({
                'employee_id': employee.id,
                'title': employee.title,
                'accrued': accrued,
                'paid': paid,
                'correction': correction,
                'corrections': corrections,
                'minimum': minimum,
                'cash': round(sum(item.amount for item in payouts
                                  if item.method == METHOD_CASH), 2),
                'card': round(sum(item.amount for item in payouts
                                  if item.method == METHOD_CARD), 2),
                'balance': self.balance(employee.id),
                'payouts': payouts,
            })

        return rows
