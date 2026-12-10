"""
Аналитика по направлениям (решение владельца 04.12.2026): шиномонтаж,
мойка, покраска, работы у партнёров, заказ шин, хранение, магазин —
каждое отдельно, и всё это скачивается в Excel.

Цех присылает строку наряда с направлением «шиномонтаж / мойка /
магазин». Покраску и работы у партнёров узнаём по задаче этого наряда
(она же хранит, сколько отдали партнёру), хранение — по услуге
«Хранение шин». Поэтому разбивка есть и за прошлые месяцы.
"""
from sqlalchemy.orm import selectinload

from app.models import Task, Visit
from app.services.dashboard_service import DashboardService, _line_direction

KINDS = (('tire', 'Шиномонтаж'), ('wash', 'Мойка'), ('paint', 'Покраска'),
         ('partner', 'Работы у партнёров'), ('tires', 'Заказ шин'),
         ('storage', 'Хранение шин'), ('shop', 'Магазин'))
TITLES = dict(KINDS)
PARTNER_KIND = {'paint': 'paint', 'tires': 'tires'}   # остальное — «работы у партнёров»
PAYMENTS = {'cash': 'Наличные', 'card': 'Карта', 'mixed': 'Раздельно', 'deposit': 'С депозита'}


class Analytics(DashboardService):
    """Та же считалка, что у сводки, — поэтому и итоги сходятся с ней."""

    def jobs_of(self, orders):
        """Работы у партнёров по нарядам: {(точка, наряд): [задача, …]}."""
        ids = {order.local_id for order in orders}
        if not ids:
            return {}
        found = {}
        query = self.db.query(Task).filter(
            Task.partner_kind.isnot(None), Task.deleted.is_(False), Task.order_local_id.isnot(None),
            Task.shop_id.in_({order.shop_id for order in orders}))
        for task in query.all():
            if task.order_local_id in ids and task.partner_status != 'refused':
                found.setdefault((task.shop_id, task.order_local_id), []).append(task)
        return found

    @staticmethod
    def lines(order, jobs):
        """Строки наряда: [(строка, вид, задача партнёра или None)]."""
        left = list(jobs.get((order.shop_id, order.local_id), ()))
        result = []
        for item in order.items:
            name = (item.service_name or '').strip()
            direction = _line_direction(item)
            task = next((t for t in left if (t.title or '').startswith(name)), None) if name and direction != 'shop' else None
            if task is not None:
                left.remove(task)
                kind = PARTNER_KIND.get(task.partner_kind, 'partner')
            elif direction != 'tire':
                kind = direction
            elif name.lower().startswith('хранение'):
                kind = 'storage'
            elif 'покраск' in name.lower():
                kind = 'paint'
            else:
                kind = 'tire'
            result.append((item, kind, task))
        return result

    def shares(self, order, lines):
        """Какая часть денег наряда у каждого вида: {вид: доля}."""
        if not lines:
            return {(order.directions or 'tire').split(',')[0] or 'tire': 1.0}
        whole = sum(item.total or 0.0 for item, _k, _t in lines)
        result = {}
        for item, kind, _task in lines:
            part = (item.total or 0.0) / whole if whole > 0 else 1.0 / len(lines)
            result[kind] = result.get(kind, 0.0) + part
        return result

    @staticmethod
    def _salary_kind(direction, shares):
        """Начисление «за шиномонтаж» — в наряде могла быть только покраска."""
        if direction != 'tire' or 'tire' in shares:
            return direction
        own = {k: v for k, v in shares.items() if k not in ('wash', 'shop')}
        return max(own, key=own.get) if own else 'tire'

    def analytics(self, day_from, day_to):
        period = self._period(day_from, day_to)
        orders = self._orders_query(period).options(
            selectinload(Visit.items), selectinload(Visit.accruals)).all()
        refunds = self._refunds_in(period)
        jobs = self.jobs_of(orders + refunds)

        rows = {key: {'key': key, 'title': title, 'revenue': 0.0, 'refunded': 0.0, 'orders': 0, 'paid': 0,
                      'extra': 0.0, 'consumables': 0.0, 'partner': 0.0, 'margin': 0.0, 'partner_unknown': 0, 'salary': 0.0, 'services': {}}
                for key, title in KINDS}
        days = {}
        for order in orders:
            lines = self.lines(order, jobs)
            shares = self.shares(order, lines)
            total = order.total_amount or 0.0
            day = period.day(order.shop_id, order.shift_local_id, order.visited_at)
            bucket = days.setdefault(day, {'orders': 0})
            bucket['orders'] += 1
            costs = sum(item.consumable_cost or 0.0 for item, _k, _t in lines)
            for kind, share in shares.items():
                row = rows[kind]
                row['revenue'] += total * share
                row['orders'] += 1
                row['paid'] += total * share > 0
                bucket[kind] = bucket.get(kind, 0.0) + total * share
                own = sum(item.consumable_cost or 0.0 for item, k, _t in lines if k == kind)
                row['consumables'] += (order.consumables_amount or 0.0) * (own / costs if costs > 0 else share)
            for item, kind, task in lines:
                service = rows[kind]['services'].setdefault(item.service_name, [0, 0.0])
                service[0] += item.quantity or 1
                service[1] += item.total or 0.0
                if item.is_extra:
                    rows[kind]['extra'] += item.total or 0.0
                if task is not None:
                    rows[kind]['partner'] += task.partner_price or 0.0
                    rows[kind]['partner_unknown'] += task.partner_price is None
                    if task.partner_price is not None:
                        rows[kind]['margin'] += (item.total or 0.0) - task.partner_price
            for accrual in order.accruals:
                rows[self._salary_kind(accrual.direction or 'tire', shares)]['salary'] += accrual.amount or 0.0
        for order in refunds:
            day = period.moment_day(order.shop_id, order.refunded_at)
            for kind, share in self.shares(order, self.lines(order, jobs)).items():
                back = (order.refunded_amount or 0.0) * share
                rows[kind]['refunded'] += back
                bucket = days.setdefault(day, {'orders': 0})
                bucket[kind] = bucket.get(kind, 0.0) - back

        result = []
        for key, _title in KINDS:
            row = rows[key]
            if not row['orders'] and not row['refunded']:
                continue
            paid = row.pop('paid')
            row['average'] = row['revenue'] / paid if paid else 0.0
            # Расходники нарядов — только база зарплаты; расход — закупка ордером (10.12.2026)
            row['left'] = row['revenue'] - row['refunded'] - row['salary'] - row['partner']
            row['services'] = [{'name': name, 'quantity': qty, 'amount': round(amount, 2)}
                               for name, (qty, amount) in sorted(row['services'].items(), key=lambda kv: -kv[1][1])]
            result.append({k: round(v, 2) if isinstance(v, float) else v for k, v in row.items()})
        total = {key: round(sum(row[key] for row in result), 2)
                 for key in ('revenue', 'refunded', 'extra', 'consumables', 'partner', 'margin', 'salary', 'left')}
        total['orders'] = len(orders)
        expenses, income = self.outside(period)
        total.update(fees=round(self._by_method(orders)[1], 2), expenses=expenses, income=income)
        total['profit'] = round(total['left'] - total['fees'] - sum(expenses.values()) + sum(income.values()), 2)
        return {'from': day_from, 'to': day_to, 'rows': result, 'total': total,
                'days': [{'day': day, **{k: round(v, 2) for k, v in values.items()}}
                         for day, values in sorted((d, v) for d, v in days.items() if d is not None)]}

    def deposits(self, cash_orders, day_from, day_to):
        """
        Депозиты заказчиков. Внесённые деньги — ещё не выручка: выручкой они
        становятся, когда наряд оплатили с депозита. left — остаток сейчас.
        """
        from app.services import shop_settings
        moved = {'Пополнение депозита': 0.0, 'Возврат депозита': 0.0}
        for row in cash_orders:
            if row['category'] in moved:
                moved[row['category']] += -row['amount'] if row['reverses_uid'] else row['amount']
        spent = sum(o.deposit_amount or 0.0 for o in self._orders_query(self._period(day_from, day_to)))
        ids = self.shop_ids if self.shop_ids is not None else list(self._shop_titles())
        left = sum(float(shop_settings.get(self.db, 'deposit_total', '0', shop=i) or 0) for i in ids)
        return {'came': round(moved['Пополнение депозита'], 2), 'spent': round(spent, 2),
                'returned': round(moved['Возврат депозита'], 2), 'left': round(left, 2)}

    # ------------------------------------------------------------------
    # Листы Excel
    # ------------------------------------------------------------------

    def money_sheets(self, day_from, day_to, tidy=None):
        data = self.analytics(day_from, day_to)
        if tidy:
            tidy(data['total'])
        head = ['Направление', 'Нарядов', 'Выручка', 'Допродажи', 'Возвраты', 'Средний чек', 'Зарплата', 'Расходники',
                'Отдали партнёрам', 'Наша маржа', 'Прибыль']
        total = data['total']
        rows = [head] + [[r['title'], r['orders'], r['revenue'], r['extra'] or None, r['refunded'], r['average'], r['salary'],
                          r['consumables'], r['partner'], r['margin'] or None, r['left']] for r in data['rows']]
        rows.append(['Всего', total['orders'], total['revenue'], total['extra'] or None, total['refunded'], None, total['salary'],
                     total['consumables'], total['partner'], total['margin'] or None, total['left']])
        # Общие расходы — после направлений, внизу прибыль
        extra = [('Комиссия банка', -total['fees'])] + [(k, -v) for k, v in total['expenses'].items()] + list(total['income'].items())
        rows += [[name] + [None] * 9 + [value] for name, value in extra if value]
        rows.append(['Прибыль'] + [None] * 9 + [total['profit']])
        kinds = [r['key'] for r in data['rows']]
        days = [['День', 'Нарядов'] + [TITLES[k] for k in kinds] + ['Всего']]
        days += [[f"{d['day']:%d.%m.%Y}", d['orders']] + [d.get(k, 0.0) for k in kinds]
                 + [round(sum(d.get(k, 0.0) for k in kinds), 2)] for d in data['days']]
        services = [['Направление', 'Услуга или товар', 'Сколько', 'Сумма']]
        services += [[r['title'], s['name'], s['quantity'], s['amount']] for r in data['rows'] for s in r['services']]
        return [('По направлениям', rows, True), ('По дням', days, False), ('Услуги', services, False)]

    def orders_sheet(self, day_from, day_to):
        orders = self._orders_query(self._period(day_from, day_to)).options(
            selectinload(Visit.items), selectinload(Visit.accruals)).order_by(Visit.visited_at).all()
        jobs, people, shops = self.jobs_of(orders), self._people(), self._shop_titles()
        rows = [['Наряд', 'Оплачен', 'Машина', 'Что было', 'Сумма', 'Оплата', 'Возврат', 'Мастера', 'Услуги', 'Точка']]
        for order in orders:
            lines = self.lines(order, jobs)
            masters = []
            for accrual in order.accruals:
                person = people.get((order.shop_id, accrual.employee_local_id))
                name = person.title if person else f'№{accrual.employee_local_id}'
                if name not in masters:
                    masters.append(name)
            rows.append([order.local_id, f'{order.visited_at:%d.%m.%Y %H:%M}', order.license_plate,
                         ', '.join(TITLES.get(k, k) for k in self.shares(order, lines)), order.total_amount or 0.0,
                         getattr(order, 'pay_name', None) or PAYMENTS.get(order.payment_method, ''),
                         order.refunded_amount or None, ', '.join(masters),
                         (order.services or '').replace('\n', ', '), shops.get(order.shop_id)])
        return ('Наряды', rows, False)

    def masters_sheet(self, day_from, day_to):
        rows = [['Сотрудник', 'Нарядов', 'Выработка', 'Средний чек', 'Начислено', 'Точка']]
        rows += [[r['title'], r['orders'], r['revenue'], r['average_check'], r['salary'], r['shop_name']]
                 for r in self.masters(day_from, day_to)]
        return ('Сотрудники', rows, False)


def cash_sheet(orders):
    """Приходные и расходные ордера. Отмена — с минусом, как в итогах."""
    rows = [['Когда', 'Ордер', 'Номер', 'Статья', 'Приход', 'Расход', 'Чем', 'Пометка', 'Кто', 'Точка']]
    for row in reversed(orders):
        sign = -1 if row['reverses_uid'] else 1
        amount = row['amount'] * sign
        came = row['kind'] == 'in'
        rows.append([f"{row['created_at']:%d.%m.%Y %H:%M}",
                     ('Отмена: ' if sign < 0 else '') + ('Приходный' if came else 'Расходный'), row['number'],
                     row['category'], amount if came else None, None if came else amount,
                     'Безнал' if row['method'] == 'noncash' else 'Наличные', row['note'], row['employee_title'],
                     row['shop_name']])
    return ('Приход и расход', rows, False)
