"""
Сводка по смене и автоматическое закрытие забытой смены.

Смену регулярно забывают закрыть: рабочий день кончился, программу
выключили. Утром её закрывает сама программа, считает итоги и
отправляет сводку владельцу в Telegram.
"""
from datetime import datetime, timedelta

from models import Shift, WorkOrder
from utils import get_moscow_time, as_naive
from logger import log

AUTOCLOSE_ENABLED_KEY = 'shift_autoclose_enabled'
AUTOCLOSE_TIME_KEY = 'shift_autoclose_time'
REPORT_TO_TELEGRAM_KEY = 'shift_report_to_telegram'


class ShiftReportService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Сводка
    # ------------------------------------------------------------------

    def build_summary(self, shift):
        """Собрать цифры по смене: наряды, выручка, материалы, зарплата."""
        from services.statistics_service import StatisticsService

        start = as_naive(shift.start_time)
        end = as_naive(shift.end_time) or get_moscow_time()

        orders = self.db.query(WorkOrder).filter(
            WorkOrder.shift_id == shift.id,
            WorkOrder.status == 'paid',
            WorkOrder.is_deleted == False
        ).all()

        # Если наряды к смене не привязаны (старые записи), берём по времени
        if not orders:
            orders = self.db.query(WorkOrder).filter(
                WorkOrder.paid_at >= start,
                WorkOrder.paid_at <= end,
                WorkOrder.status == 'paid',
                WorkOrder.is_deleted == False
            ).all()

        stats = StatisticsService(self.db)
        salaries = stats._salary_by_order([o.id for o in orders])

        by_master = {}
        for entries in salaries.values():
            for entry in entries:
                by_master[entry['employee_id']] = round(
                    by_master.get(entry['employee_id'], 0) + entry['amount'], 2)

        revenue = sum(float(o.total_amount or 0) for o in orders)
        # Возвраты, проведённые в эту смену (наряд мог быть и вчерашним) —
        # чтобы сводка сходилась с «Отчётами» (решение владельца 26.10.2026)
        refunded_orders = self.db.query(WorkOrder).filter(
            WorkOrder.refunded_at.isnot(None), WorkOrder.is_deleted == False).all()
        refunds = sum(float(o.refunded_amount or 0) for o in refunded_orders
                      if start <= as_naive(o.refunded_at) <= as_naive(end))
        consumables = sum(float(o.consumables_amount or 0) for o in orders)
        # Доплаты до минимума за эту смену — тоже зарплата (владелец 25.12.2026)
        from services import shift_minimum
        minimum = shift_minimum.of_shift(self.db, shift.id)
        for employee_id, amount in minimum.items():
            by_master[employee_id] = round(by_master.get(employee_id, 0) + amount, 2)
        salary_total = round(sum(by_master.values()), 2)

        cash = sum(o.cash_part for o in orders)
        deposit = sum(o.deposit_part for o in orders)
        card = revenue - cash - deposit
        # Безнал по своим способам (02.12.2026): «СБП 3 400, Терминал 12 000» и комиссия банка
        by_way = {}
        fees = 0.0
        for o in orders:
            # Частями (ППР + карта) — каждая часть своим способом
            for name, part in o.noncash_ways:
                by_way[name] = round(by_way.get(name, 0) + part, 2)
            fees += float(getattr(o, 'pay_fee', None) or 0)

        duration = (as_naive(end) - start).total_seconds() / 3600 if start else 0

        # Выручка по направлениям — по строкам: наряд бывает «и то и то».
        # Строки считаем до общих округлений и пересчитываем в доли от
        # итога наряда, чтобы сумма направлений совпала с выручкой
        from services.order_service import OrderService
        # Допродажи и работы у партнёров — тоже в сводке (владелец 04.12.2026)
        from services.partner_service import PartnerService, line_kind
        from services.deposit_service import DepositService
        jobs = PartnerService(self.db).of_orders([o.id for o in orders])
        by_direction, by_kind, extra = {}, {}, 0.0
        for o in orders:
            tasks = {t.uid: t for t in jobs.get(o.id, ())}
            items = [i for i in o.items]
            lines_total = sum(OrderService.item_total(i) for i in items) or 0
            for i in items:
                share = (OrderService.item_total(i) / lines_total * float(o.total_amount or 0)
                         if lines_total else 0)
                key = getattr(i, 'direction', None) or 'tire'
                by_direction[key] = round(by_direction.get(key, 0) + share, 2)
                kind = line_kind(i, tasks.get(getattr(i, 'partner_task_uid', None)))
                by_kind[kind] = round(by_kind.get(kind, 0) + share, 2)
                if i.service is not None and i.service.is_extra:
                    extra += share
        works = [t for group in jobs.values() for t in group]
        partners = sum(t.partner_price or 0 for t in works)
        partner_margin = sum((t.our_price or 0) - t.partner_price for t in works if t.partner_price is not None)

        # Прибыль — без комиссии банка и расходных ордеров: аренда, вода, прочее
        from services.cash_service import CashService, outside
        expenses, income = outside(CashService(self.db).orders(shift))
        # Расходники нарядов — только база зарплаты, не расход: расход —
        # закупка, расходным ордером «Расходники» (владелец 10.12.2026)
        margin = round(revenue - refunds - salary_total - partners, 2)

        return {
            'shift': shift,
            'start': start,
            'end': end,
            'duration_hours': round(duration, 1),
            'orders_count': len(orders),
            'revenue': round(revenue, 2),
            'refunds': round(refunds, 2),
            'net_revenue': round(revenue - refunds, 2),
            'cash': round(cash, 2),
            'card': round(card, 2),
            'card_by_way': by_way,
            'fees': round(fees, 2),
            'deposit': round(deposit, 2),
            'deposits': DepositService(self.db).summary(start, as_naive(end)),
            'consumables': round(consumables, 2),
            'salary_total': salary_total,
            'by_master': by_master,
            'minimum': minimum,
            'margin': margin,
            'expenses': expenses,
            'income': income,
            'profit': round(margin - fees - sum(expenses.values()) + sum(income.values()), 2),
            'by_kind': by_kind,
            'extra': round(extra, 2),
            'partners': round(partners, 2),
            'partner_margin': round(partner_margin, 2),
            'partner_unknown': sum(1 for t in works if t.partner_price is None),
            'partner_jobs': len(works),
            'average_check': round(revenue / len(orders), 2) if orders else 0,
            'by_direction': by_direction,
            # Сводка по образцу владельца (10.12.2026)
            'sheet': self._sheet(orders, jobs),
            'cash_rows': self._cash_rows(shift),
        }

    # ------------------------------------------------------------------
    # Сводка по образцу владельца (10.12.2026): все приходы и расходы по
    # всем направлениям, заказчики и партнёры, касса. Пустое — прочерком
    # ------------------------------------------------------------------

    @staticmethod
    def _way(name):
        """«Карта» → «карта», «ППР» и «СБП» — как есть."""
        name = (name or '').strip() or 'карта'
        return name if name[1:2].isupper() else name[:1].lower() + name[1:]

    def _sheet(self, orders, jobs):
        """
        Приход по строкам сводки и по способам оплаты, заказчики, партнёры.
        Строка наряда делится между способами оплаты в тех же долях, что и
        весь наряд (раздельная оплата: ППР + карта + наличные).
        """
        from services import directions
        from services.order_service import OrderService
        from services.partner_service import line_kind, KIND_PAINT, KIND_TIRES
        from models import Service

        titles = {'tire': 'Шиномонтаж', 'wash': directions.title(self.db, directions.WASH),
                  'storage': 'Хранение', 'paint': 'Покраска', 'tires': 'Шины',
                  'shop': directions.title(self.db, directions.SHOP), 'partner': 'Работы у партнёров'}
        fixed = []
        if directions.tire_on(self.db):
            fixed.append(titles['tire'])
        if directions.wash_on(self.db):
            fixed.append(titles['wash'])
        separate = [row.name for row in self.db.query(Service).filter(
            Service.report_line == True, Service.is_deleted.isnot(True)).order_by(Service.id)]
        for name in separate:
            if name not in fixed:
                fixed.append(name)
        fixed += [titles['storage'], titles['paint'], titles['tires']]
        if directions.shop_on(self.db):
            fixed.append(titles['shop'])

        rows, ways_total = {}, {}
        for o in orders:
            ways = [('нал', o.cash_part)] + [(self._way(n), a) for n, a in o.noncash_ways] + [('депозит', o.deposit_part)]
            ways = [(w, float(a)) for w, a in ways if a and float(a) > 0.004]
            paid = sum(a for _w, a in ways)
            for w, a in ways:
                ways_total[w] = ways_total.get(w, 0.0) + a
            items = list(o.items)
            lines_total = sum(OrderService.item_total(i) for i in items) or 0
            tasks = {t.uid: t for t in jobs.get(o.id, ())}
            for i in items:
                share = (OrderService.item_total(i) / lines_total * float(o.total_amount or 0)
                         if lines_total else 0)
                if not share or not paid:
                    continue
                task = tasks.get(getattr(i, 'partner_task_uid', None))
                if i.service is not None and getattr(i.service, 'report_line', False):
                    title = i.service.name
                elif task is not None and task.partner_kind not in (KIND_PAINT, KIND_TIRES):
                    title = (task.title or '').strip() or titles['partner']
                else:
                    title = titles.get(line_kind(i, task), titles['tire'])
                bucket = rows.setdefault(title, {})
                for w, a in ways:
                    bucket[w] = bucket.get(w, 0.0) + share * a / paid
        order = fixed + [t for t in rows if t not in fixed]
        income = [(t, {w: round(a, 2) for w, a in rows.get(t, {}).items() if round(a, 2)}) for t in order]
        if titles['partner'] not in rows and not any(t not in fixed for t in rows):
            income.append((titles['partner'], {}))

        # Заказчики: чьи машины были в смене, сколько и остаток депозита
        from models.calendar import Counterparty
        from services.deposit_service import DepositService
        customers = {}
        for o in orders:
            uid = getattr(o, 'counterparty_uid', None)
            if not uid:
                continue
            row = customers.setdefault(uid, {'cars': 0, 'amount': 0.0, 'deposit': 0.0})
            row['cars'] += 1
            row['amount'] += float(o.total_amount or 0)
            row['deposit'] += o.deposit_part
        names = {p.uid: p.name for p in self.db.query(Counterparty).filter(
            Counterparty.uid.in_(list(customers) or [''])).all()}
        deposits = DepositService(self.db)
        customer_rows = [{'name': names.get(uid, 'заказчик'), 'cars': r['cars'], 'amount': round(r['amount'], 2),
                          'deposit': round(r['deposit'], 2), 'left': deposits.balance(uid)}
                         for uid, r in customers.items()]

        # Партнёры: кто что делал, сколько клиенту, сколько ему, оплачено ли
        works = [t for group in jobs.values() for t in group]
        partner_names = {p.uid: p.name for p in self.db.query(Counterparty).filter(
            Counterparty.uid.in_([t.counterparty_uid for t in works if t.counterparty_uid] or [''])).all()}
        partner_rows = [{'name': partner_names.get(t.counterparty_uid, 'партнёр'), 'what': (t.title or '').strip() or 'работа',
                         'ours': float(t.our_price or 0), 'theirs': t.partner_price,
                         'paid': t.paid_at is not None, 'method': t.pay_method} for t in works]
        return {'income': income, 'ways': {w: round(a, 2) for w, a in ways_total.items() if round(a, 2)},
                'customers': customer_rows, 'partner_rows': partner_rows}

    def format_summary(self, summary):
        """Текст сводки для отправки в мессенджер — по образцу владельца (10.12.2026)."""
        from services.cash_service import money, CashService
        from models.cash import KIND_IN, KIND_OUT, METHOD_CASH
        from models import Employee
        from services.partner_service import PAY_CASH, PAY_NONCASH

        def rub(value):
            return money(value).replace(' ₽', '')

        def paid_by(ways):
            if not ways:
                return '—'
            return ' · '.join(f'{w} {rub(a)}' for w, a in sorted(ways.items(), key=lambda x: -x[1]))

        dash = '—'
        shift = summary['shift']
        start, end = summary['start'], summary['end']
        when = start.strftime('%d.%m.%Y') if start else ''
        hours = f"{start.strftime('%H:%M')}–{end.strftime('%H:%M')}" if start and end else ''
        lines = [f"<b>{when} · смена №{shift.id}</b> · {hours}",
                 f"Машин: {summary['orders_count']} · средний чек {rub(summary['average_check'])}"
                 + (f" · постов {shift.open_posts}" if shift.open_posts else "")]

        # ПРИХОД
        sheet = summary.get('sheet') or {'income': [], 'ways': {}, 'customers': [], 'partner_rows': []}
        # Уже без возвратов — как в «Отчётах»; возвраты строкой ниже
        lines += ["", f"<b>ПРИХОД: {rub(summary['net_revenue'])}</b>"]
        for title, ways in sheet['income']:
            total = sum(ways.values())
            if not total:
                lines.append(f"  {title}: {dash}")
            elif len(ways) == 1:
                lines.append(f"  {title}: {rub(total)} — {next(iter(ways))}")
            else:
                lines.append(f"  {title}: {rub(total)} — {paid_by(ways)}")
        if summary.get('refunds'):
            lines.append(f"  Возвраты: −{rub(summary['refunds'])}")
        lines.append(f"  Всего по оплатам: {paid_by(sheet['ways'])}")
        if summary.get('extra'):
            share = summary['extra'] / summary['revenue'] * 100 if summary['revenue'] else 0
            lines.append(f"  из них допродажи: {rub(summary['extra'])} ({share:.0f}%)")

        # ЗАКАЗЧИКИ
        lines += ["", "<b>ЗАКАЗЧИКИ</b>"]
        if not sheet['customers']:
            lines.append(f"  {dash}")
        for c in sheet['customers']:
            how = f" — с депозита {rub(c['deposit'])}" if c['deposit'] else ''
            lines.append(f"  {c['name']}: машин {c['cars']}, {rub(c['amount'])}{how}")
            lines.append(f"     на депозите осталось {rub(c['left'])}")
        deposits = summary.get('deposits') or {}
        if deposits.get('topup'):
            lines.append(f"  внесли на депозиты: {rub(deposits['topup'])}")
        if deposits.get('withdrawn'):
            lines.append(f"  вернули с депозитов: {rub(deposits['withdrawn'])}")
        if any(deposits.get(k) for k in ('topup', 'spent', 'refunded', 'withdrawn')):
            lines.append(f"  на депозитах всего осталось: {rub(deposits.get('left') or 0)}")

        # ПАРТНЁРЫ
        lines += ["", "<b>ПАРТНЁРЫ (исполняли)</b>"]
        if not sheet['partner_rows']:
            lines.append(f"  {dash}")
        for p in sheet['partner_rows']:
            lines.append(f"  {p['name']} — {p['what']}")
            if p['theirs'] is None:
                lines.append(f"     клиент {rub(p['ours'])} · цена партнёра не вписана")
                continue
            lines.append(f"     клиент {rub(p['ours'])} · партнёру {rub(p['theirs'])} · наша маржа {rub(p['ours'] - p['theirs'])}")
            if p['paid']:
                how = {PAY_CASH: ' нал', PAY_NONCASH: ' безнал'}.get(p['method'], '')
                lines.append(f"     оплачено {rub(p['theirs'])}{how}")
            else:
                lines.append(f"     не оплачено: долг {rub(p['theirs'])}")

        # РАСХОД
        spent = (summary['salary_total'] + summary.get('partners', 0) + summary.get('fees', 0)
                 + sum(summary['expenses'].values()))
        lines += ["", f"<b>РАСХОД: {rub(spent)}</b>", f"  Зарплата: {rub(summary['salary_total']) if summary['salary_total'] else dash}"]
        if summary['by_master']:
            # По имени, а не «мастер №1»: владелец читает сводку с телефона
            people = {row.id: row for row in self.db.query(Employee).filter(
                Employee.id.in_(list(summary['by_master']))).all()}
            for employee_id, amount in sorted(summary['by_master'].items(), key=lambda x: -x[1]):
                person = people.get(employee_id)
                who = person.title if person is not None else f"мастер №{employee_id}"
                extra = summary.get('minimum', {}).get(employee_id)
                lines.append(f"     {who}: {rub(amount)}" + (f" (в т.ч. доплата до минимума {rub(extra)})" if extra else ''))
        lines.append(f"  Партнёрам: {rub(summary['partners']) if summary.get('partners') else dash}")
        if summary.get('partner_unknown'):
            lines.append(f"     без цены партнёра: {summary['partner_unknown']} — впишите в «Покраске» или «Партнёрах»")
        expenses = summary['expenses']
        lines.append(f"  РКО: {rub(sum(expenses.values())) if expenses else dash}")
        rko = [r for r in summary.get('cash_rows', []) if r['kind'] == KIND_OUT and r['expense']]
        for r in rko:
            lines.append(f"     {r['text']}: {rub(r['amount'])}")
        if summary.get('fees'):
            lines.append(f"  Комиссия банка: {rub(summary['fees'])}")
        if summary.get('consumables'):
            lines.append(f"  (Расходники по нарядам {rub(summary['consumables'])} — только для зарплаты, не расход)")

        # ПКО — прочие доходы (металлолом); внесение и размен — только в кассе
        income = summary['income']
        lines += ["", f"<b>ПКО: {rub(sum(income.values())) if income else dash}</b>"]
        for r in summary.get('cash_rows', []):
            if r['kind'] == KIND_IN and r['expense']:
                lines.append(f"     {r['text']}: {rub(r['amount'])}")

        lines += ["", f"<b>ПРИБЫЛЬ: {rub(summary['profit'])}</b>"]

        # КАССА (наличные)
        try:
            cash = CashService(self.db).totals(shift)
            came = [r for r in summary.get('cash_rows', []) if r['kind'] == KIND_IN and r['cash']]
            went = [r for r in summary.get('cash_rows', []) if r['kind'] == KIND_OUT and r['cash']]
            lines += ["", "<b>КАССА (наличные)</b>",
                      f"  На начало смены: {rub(cash['start']) if shift.cash_start is not None else 'не пересчитывали'}",
                      f"  + нал за работы: {rub(cash['paid_cash']) if cash['paid_cash'] else dash}",
                      f"  + ПКО: {rub(sum(r['amount'] for r in came)) if came else dash}"
                      + (f" ({', '.join(r['text'] + ' ' + rub(r['amount']) for r in came)})" if came else ''),
                      f"  − РКО: {rub(sum(r['amount'] for r in went)) if went else dash}"
                      + (f" ({', '.join(r['text'] + ' ' + rub(r['amount']) for r in went)})" if went else ''),
                      f"  <b>НАЛ В КАССЕ: {rub(cash['expected'])}</b>"]
            if shift.cash_counted is not None:
                if shift.cash_diff:
                    word = 'недостача' if shift.cash_diff < 0 else 'излишек'
                    lines.append(f"  Пересчитали: {rub(shift.cash_counted)} · <b>{word} {rub(abs(shift.cash_diff))}</b>")
                    if shift.cash_diff_reason:
                        lines.append(f"  Причина: {shift.cash_diff_reason}")
                else:
                    lines.append(f"  Пересчитали: {rub(shift.cash_counted)} · сошлось")
        except Exception:
            self.db.rollback()

        # Контроль (решение владельца 13.11.2026): скидки, удалённые наряды,
        # возвраты, расхождение кассы — без уведомлений, в отчёте
        try:
            from services import control_service
            found = control_service.lines(control_service.control(
                self.db, summary['start'], summary['end']))
            lines += ["", "<b>Контроль</b>"] + (found or ["  замечаний нет"])
        except Exception:
            self.db.rollback()
        return "\n".join(lines)

    def _cash_rows(self, shift):
        """
        Ордера смены строками «Расходники — Андрей»: kind, сумма, наличными ли
        и считается ли расходом/доходом (зарплата, партнёры, инкассация — нет:
        они уже посчитаны или это перекладывание денег).
        """
        from services.cash_service import CashService, NOT_EXPENSE, NOT_INCOME
        from models.cash import KIND_OUT, METHOD_CASH
        from models import Employee
        result = {}
        for row in CashService(self.db).orders(shift):
            name = row.category or 'Прочее'
            skip = NOT_EXPENSE if row.kind == KIND_OUT else NOT_INCOME
            who = (row.note or '').strip()
            if not who and row.employee_id:
                person = self.db.query(Employee).get(row.employee_id)
                who = person.title if person is not None else ''
            text = f"{name} — {who}" if who else name
            key = (row.kind, text, row.method == METHOD_CASH)
            item = result.setdefault(key, {'kind': row.kind, 'text': text, 'amount': 0.0,
                                           'cash': row.method == METHOD_CASH,
                                           'expense': not name.lower().startswith(skip)})
            item['amount'] += (row.amount or 0) * (-1 if row.reverses_id else 1)
        return [dict(r, amount=round(r['amount'], 2)) for r in result.values() if round(r['amount'], 2)]

    def send_summary(self, shift, on_done=None):
        """Отправить сводку по смене в Telegram, не блокируя интерфейс."""
        from services.settings_service import SettingsService
        from services.telegram_service import TelegramService

        settings = SettingsService(self.db)
        if settings.get(REPORT_TO_TELEGRAM_KEY, '1') != '1':
            return False

        telegram = TelegramService(self.db)
        if not telegram.is_configured('shift'):
            log.info("Сводка по смене не отправлена: Telegram не настроен")
            return False

        text = self.format_summary(self.build_summary(shift))
        telegram.send_async(lambda: telegram.send_message(text, kind='shift'), on_done=on_done)
        return True

    # ------------------------------------------------------------------
    # Автозакрытие
    # ------------------------------------------------------------------

    def get_autoclose_time(self):
        """Час и минута автозакрытия из настроек."""
        from services.settings_service import SettingsService

        raw = SettingsService(self.db).get(AUTOCLOSE_TIME_KEY, '09:05') or '09:05'
        try:
            hours, minutes = raw.split(':')
            return int(hours), int(minutes)
        except (ValueError, AttributeError):
            return 9, 5

    def is_autoclose_enabled(self):
        from services.settings_service import SettingsService
        return SettingsService(self.db).get(AUTOCLOSE_ENABLED_KEY, '1') == '1'

    def find_overdue_shift(self, now=None):
        """
        Найти смену, которую пора закрыть.

        Правило владельца 27.10.2026: смена закрывается каждое утро в
        9:05, когда бы её ни открыли, — в ближайшие 9:05 после открытия.
        Открыли меньше чем за час до них (закрыли вручную и открыли снова
        в 9:02) — до следующего утра: закрывать её через три минуты
        было бы издевательством.
        """
        if not self.is_autoclose_enabled():
            return None

        now = as_naive(now or get_moscow_time())
        hours, minutes = self.get_autoclose_time()

        shift = self.db.query(Shift).filter(Shift.status == 'open').first()
        if not shift:
            return None

        start = as_naive(shift.start_time)
        if not start:
            return None

        # Момент автозакрытия — ближайшее заданное время после открытия
        deadline = datetime(start.year, start.month, start.day, hours, minutes)
        if deadline - start < timedelta(hours=1):
            deadline += timedelta(days=1)

        return shift if now >= deadline else None

    def autoclose_if_needed(self, now=None, on_report_sent=None):
        """
        Закрыть забытую смену и отправить сводку.

        Возвращает закрытую смену или None, если закрывать нечего.
        """
        shift = self.find_overdue_shift(now)
        if not shift:
            return None

        from services.shift_service import ShiftService
        from services.audit_service import AuditService

        try:
            ShiftService(self.db).close_shift(shift.id)
            self.db.refresh(shift)

            AuditService(self.db).log(
                'shift.autoclose',
                f"Смена №{shift.id} закрыта автоматически: её забыли закрыть вручную",
                entity_type='shift', entity_id=shift.id)

            self.send_summary(shift, on_done=on_report_sent)
            return shift
        except Exception as e:
            self.db.rollback()
            log.error(f"Не удалось автоматически закрыть смену: {e}")
            return None
