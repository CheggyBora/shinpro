"""
Цифры дашборда: выручка, услуги, мастера, наряды, смены.

Считается по тем же правилам, что и отчёты в программе цеха. Это не
пожелание, а условие: если дашборд покажет выручку иначе, чем вкладка
«Отчёты», им перестанут пользоваться оба.

Правила, которые легко нарушить и трудно заметить:

  · удалённые наряды не считаются нигде — ни в выручке, ни в зарплате;
  · возврат вычитается из того дня, когда вернули, а не когда работали:
    иначе вчерашняя выручка меняется задним числом, и сходить с кассой
    она перестанет;
  · гарантийные наряды прибавляют машину, но не деньги;
  · зарплата не пересчитывается — берётся начисленная в цеху.

Шиномонтаж и мойка (docs/wash_dashboard.md). Если у точки есть мойка,
владелец смотрит направления по отдельности. Один наряд бывает
смешанным, и делится он по строкам, а не целиком:

  · выручка направления — сумма его позиций; без направления — как
    раньше, сумма наряда;
  · наряд считается в направлении, если в нём есть хоть одна его
    позиция; наряд без позиций — по своему полю directions;
  · возврат, расходники и база зарплаты строками не размечены и
    делятся в доле направления: возврат и база — в доле выручки,
    расходники — в доле себестоимости материалов позиций (если её нет —
    тоже в доле выручки). Так шиномонтаж плюс мойка дают ровно общую
    цифру;
  · зарплата — начисления с этим направлением: их делит цех;
  · остатки и выдача зарплаты не делятся: человеку платят одной суммой.
"""
from datetime import datetime, time, timedelta

from sqlalchemy import func, and_, or_, exists
from sqlalchemy.orm import selectinload

from app.models import (Visit, VisitItem, SalaryAccrual, SalaryPayout,
                        ShopEmployee, ShopShift, PENDING)
from app.utils import now as shop_now, plate_entered

# Продажа магазина без машины: так её шлёт цех (services/shop_service.SALE_PLATE)
SALE_PLATE = 'МАГАЗИН'

TIRE = 'tire'
WASH = 'wash'
# Магазин — строки с товарами магазина и начисления с продаж (08.11.2026)
SHOP = 'shop'
DIRECTIONS = (TIRE, WASH, SHOP)


def clean_direction(value):
    """
    «tire» или «wash». Всё прочее — None, то есть оба направления сразу.

    Непонятное не ругаем: это фильтр экрана, а не деньги, и пустой ответ
    из-за опечатки в адресе был бы хуже общей цифры.
    """
    value = (value or '').strip().lower()
    return value if value in DIRECTIONS else None


def _line_direction(item):
    return item.direction or TIRE


def day_bounds(day_from, day_to):
    """Границы периода: с начала первого дня до конца последнего."""
    start = datetime.combine(day_from, time.min)
    end = datetime.combine(day_to, time.max)
    return start, end



def _parts(order):
    """Части оплаты визита (02.12.2026): [{name, kind, amount, fee}] или []."""
    import json
    raw = getattr(order, 'pay_parts', None)
    if not raw:
        return []
    try:
        rows = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get('name')] if isinstance(rows, list) else []

class DashboardService:
    def __init__(self, db, account_id=None, shop_ids=None, direction=None):
        """
        account_id — чей дашборд. shop_ids — какие точки показывать.
        direction — шиномонтаж или мойка; пусто — оба сразу, как раньше.

        Пусто и то и другое — считаем по всему, что есть: так работает
        сервер с единственным шиномонтажом, где выбирать не из чего.
        """
        self.db = db
        self.account_id = account_id
        # Пустой список — точек нет, показывать нечего. Раньше пустой
        # становился None, и аккаунт без точек видел всех (ревью 26.10.2026)
        self.shop_ids = list(shop_ids) if shop_ids is not None else None
        self.direction = clean_direction(direction)

    def _only_mine(self, query, model=None):
        """Сузить выборку до выбранных точек."""
        model = model or Visit
        if self.shop_ids is not None:
            return query.filter(model.shop_id.in_(self.shop_ids))
        return query

    def _shop_titles(self):
        """Названия точек — чтобы к сотруднику приписать, где он работает."""
        rows = self.db.query(ShopEmployee.shop_id).distinct().all()
        del rows

        from app.models import Shop

        query = self.db.query(Shop)
        if self.account_id is not None:
            query = query.filter(Shop.account_id == self.account_id)

        return {shop.id: shop.name for shop in query.all()}

    # ------------------------------------------------------------------
    # Направление: шиномонтаж или мойка
    # ------------------------------------------------------------------

    def _in_direction(self, query):
        """
        Только наряды, где есть работа выбранного направления.

        Есть позиции — смотрим на них: смешанный наряд попадает в оба
        направления. Позиций нет — на поле наряда directions.
        """
        if self.direction is None:
            return query

        has_line = exists().where(and_(VisitItem.visit_id == Visit.id,
                                       VisitItem.direction == self.direction))
        no_lines = ~exists().where(VisitItem.visit_id == Visit.id)
        return query.filter(or_(
            has_line,
            and_(no_lines, Visit.directions.contains(self.direction))))

    def _with_lines(self, query):
        """Позиции одним запросом: делить наряд будем по ним."""
        if self.direction is None:
            return query
        return query.options(selectinload(Visit.items))

    def _directions_of(self, order):
        """Направления наряда — по позициям, без позиций — по полю наряда."""
        if order.items:
            found = {_line_direction(item) for item in order.items}
        else:
            found = set((order.directions or TIRE).split(','))
        return [name for name in DIRECTIONS if name in found]

    def _share(self, order):
        """
        Доля направления в деньгах наряда, от 0 до 1.

        По суммам позиций. Все позиции бесплатные (гарантия) — по их
        числу. Позиций нет — наряд целиком принадлежит первому из своих
        направлений: делить его не по чему.
        """
        if self.direction is None:
            return 1.0

        items = list(order.items)
        if items:
            whole = sum(item.total or 0.0 for item in items)
            mine = [item for item in items
                    if _line_direction(item) == self.direction]
            if whole > 0:
                return sum(item.total or 0.0 for item in mine) / whole
            return len(mine) / len(items)

        first = (order.directions or TIRE).split(',')[0]
        return 1.0 if first == self.direction else 0.0

    def _revenue(self, order):
        """Выручка наряда в выбранном направлении."""
        if self.direction is None:
            return order.total_amount or 0.0
        if order.items:
            return sum(item.total or 0.0 for item in order.items
                       if _line_direction(item) == self.direction)
        return (order.total_amount or 0.0) * self._share(order)

    def _cash_share(self, order):
        """
        Какая доля наряда пришла наличными: 1, 0 или у раздельной
        оплаты — наличные от итога. Выручку направления делим так же.
        """
        if order.payment_method == 'cash':
            return 1.0
        if order.payment_method in ('mixed', 'deposit') and order.total_amount:
            return min(1.0, (order.cash_amount or 0.0) / order.total_amount)
        return 0.0

    @staticmethod
    def _deposit_share(order):
        """Какая доля наряда списана с депозита заказчика — ни наличные, ни карта."""
        if order.payment_method == 'deposit' and order.total_amount:
            return min(1.0, (getattr(order, 'deposit_amount', None) or 0.0) / order.total_amount)
        return 0.0

    def _consumables(self, order):
        """
        Расходники наряда в выбранном направлении.

        Сумму наряда делим в доле себестоимости материалов позиций, а не
        складываем позиции заново: тогда шиномонтаж плюс мойка дают ровно
        ту цифру, что прислал цех.
        """
        total = order.consumables_amount or 0.0
        if self.direction is None or not total:
            return total

        whole = sum(item.consumable_cost or 0.0 for item in order.items)
        if whole > 0:
            mine = sum(item.consumable_cost or 0.0 for item in order.items
                       if _line_direction(item) == self.direction)
            return total * mine / whole
        return total * self._share(order)

    def _refund(self, order):
        """Возврат в выбранном направлении — в доле его выручки."""
        return (order.refunded_amount or 0.0) * self._share(order)

    def _salary_base(self, order):
        """База зарплаты в выбранном направлении — в доле его выручки."""
        return (order.salary_base or 0.0) * self._share(order)

    def _accruals_only(self, query):
        """Начисления выбранного направления."""
        if self.direction is None:
            return query
        return query.filter(SalaryAccrual.direction == self.direction)

    # ------------------------------------------------------------------
    # Общее
    # ------------------------------------------------------------------

    def _period(self, day_from, day_to):
        """
        Выбранные дни как смены (app/services/workday.py): день — это
        смены, открытые в этот день, решение владельца 27.10.2026.
        """
        from app.services.workday import Period
        return Period(self.db, day_from, day_to, self.shop_ids)

    def _in_period(self, period):
        """Наряд из смен периода: оплачен в одной из них."""
        return period.where(Visit.shop_id, Visit.shift_local_id, Visit.visited_at)

    def _orders_query(self, period):
        """Наряды периода: оплаченные, не удалённые, из выбранных точек."""
        return self._with_lines(self._in_direction(self._only_mine(
            self.db.query(Visit).filter(
                Visit.is_deleted.is_(False),
                self._in_period(period)))))

    def _refunds_in(self, period):
        """
        Возвраты, проведённые в сменах периода.

        Отдельным запросом: сам наряд мог быть месяц назад, а деньги
        вернули сегодня — и вычесть их надо из сегодняшней смены. Своей
        смены у возврата нет, есть время — по нему и ищем смену.
        """
        rows = self._with_lines(self._in_direction(self._only_mine(
            self.db.query(Visit).filter(
                Visit.is_deleted.is_(False),
                Visit.refunded_amount > 0,
                Visit.refunded_at.isnot(None),
                Visit.refunded_at >= period.wide_start,
                Visit.refunded_at <= period.wide_end)))).all()
        return [row for row in rows if period.has_moment(row.shop_id, row.refunded_at)]

    # ------------------------------------------------------------------
    # Сводка
    # ------------------------------------------------------------------

    def outside(self, period):
        """
        Аренда, вода и прочие ордера мимо нарядов. По направлениям они не
        делятся: у выбранной мойки или шиномонтажа их нет.
        """
        from app.services import cash
        if self.direction:
            return {}, {}
        ids = self.shop_ids if self.shop_ids is not None else list(self._shop_titles())
        return cash.outside(self.db, ids, period)

    def summary(self, day_from, day_to):
        period = self._period(day_from, day_to)
        orders = self._orders_query(period).all()

        # Без направления каждая из этих функций — ровно прежнее поле
        # наряда: total_amount, refunded_amount, consumables_amount
        revenue = sum(self._revenue(order) for order in orders)
        refunded = sum(self._refund(order)
                       for order in self._refunds_in(period))

        # Раздельная оплата делится: наличная часть — в наличные, остаток
        # — в карту. Наряд без способа оплаты не идёт ни туда, ни туда
        cash = sum(self._revenue(order) * self._cash_share(order) for order in orders)
        card = sum(self._revenue(order) * max(0.0, 1 - self._cash_share(order) - self._deposit_share(order))
                   for order in orders if order.payment_method in ('card', 'mixed', 'deposit'))

        consumables = sum(self._consumables(order) for order in orders)
        warranty = [order for order in orders if order.is_warranty]
        methods, fees = self._by_method(orders)

        salary = self._accruals_only(self._only_mine(
            self.db.query(func.sum(SalaryAccrual.amount)).join(
                Visit, SalaryAccrual.visit_id == Visit.id).filter(
                Visit.is_deleted.is_(False),
                self._in_period(period)))).scalar() or 0.0

        # Отдали партнёрам за покраску, сварку, шины (04.12.2026) — это не
        # деньги цеха, в «осталось» их быть не должно
        from app.services.analytics import Analytics
        jobs = Analytics.jobs_of(self, orders)
        partners = sum(
            task.partner_price or 0.0 for order in orders if jobs
            for item, _kind, task in Analytics.lines(order, jobs)
            if task is not None and self.direction in (None, _line_direction(item)))

        expenses, income = self.outside(period)
        # Расходники нарядов — только база зарплаты; расход — закупка ордером (10.12.2026)
        left = round(revenue - refunded - float(salary) - partners, 2)

        paid_orders = [order for order in orders if self._revenue(order) > 0]
        average = round(revenue / len(paid_orders), 2) if paid_orders else 0.0

        return {
            'from': day_from,
            'to': day_to,
            'direction': self.direction or 'all',
            'revenue': round(revenue, 2),
            'refunded': round(refunded, 2),
            # Чистая выручка: за вычетом возвратов этого периода
            'net_revenue': round(revenue - refunded, 2),
            'cars': len(orders),
            'warranty_cars': len(warranty),
            'average_check': average,
            'cash': round(cash, 2),
            'card': round(card, 2),
            # Свои способы оплаты (02.12.2026): выручка по названиям,
            # комиссия банка и «чистыми» после неё
            'by_method': methods,
            'fees': round(fees, 2),
            'after_fees': round(revenue - refunded - fees, 2),
            'consumables': round(consumables, 2),
            'salary': round(float(salary), 2),
            'partners': round(partners, 2),
            # left — после зарплаты, материалов и партнёров; прибыль — ещё без
            # комиссии банка, аренды и прочих расходных ордеров (04.12.2026)
            'left': left,
            'expenses': expenses,
            'income': income,
            'profit': round(left - fees - sum(expenses.values()) + sum(income.values()), 2),
            'by_day': self.by_day(day_from, day_to, period),
            'control': self.control(orders, period),
        }

    def _by_method(self, orders):
        """
        Выручка по способам оплаты: наличные, безнал по названию способа
        (у старых нарядов — «Карта»), с депозита. Раздельная делится, как
        наличные/карта выше. Комиссия — в доле выбранного направления.
        """
        sums, fees = {}, 0.0
        for order in orders:
            revenue = self._revenue(order)
            if not order.payment_method or revenue <= 0:
                continue
            cash = revenue * self._cash_share(order)
            deposit = revenue * self._deposit_share(order)
            other = max(0.0, revenue - cash - deposit)
            if order.payment_method == 'cash':
                other = 0.0
            ways = [((getattr(order, 'pay_name', None) or 'Карта'), other)]
            parts = _parts(order)
            noncash = [p for p in parts if p['kind'] != 'cash']
            if noncash:
                # Частями (02.12.2026): безнал — по долям частей «ППР + карта»
                whole = sum(p['amount'] for p in noncash) or 1.0
                ways = [(p['name'], other * p['amount'] / whole) for p in noncash]
            for name, amount in [('Наличные', cash), ('С депозита', deposit)] + ways:
                if amount > 0.004:
                    sums[name] = sums.get(name, 0.0) + amount
            fee = getattr(order, 'pay_fee', None) or 0.0
            if fee and order.total_amount:
                fees += fee * min(1.0, revenue / order.total_amount)
        rows = [{'name': name, 'amount': round(amount, 2)}
                for name, amount in sorted(sums.items(), key=lambda kv: (kv[0] != 'Наличные', -kv[1]))]
        return rows, fees

    def control(self, orders, period):
        """
        Контроль (решение владельца 13.11.2026): крупные скидки, изменённые
        цены, наряды без номера машины (19.12.2026), возвраты,
        расхождения кассы за период — показать, а не будить.
        """
        from app.models import ShopShift
        from app.services import shop_settings
        edge = 15
        for shop_id in (self.shop_ids or []):
            try:
                edge = int(shop_settings.get(self.db, 'control_discount_percent', shop=shop_id) or edge)
            except (TypeError, ValueError):
                pass
            break
        titles = self._shop_titles()
        discounts, prices, no_plate = [], [], []
        for order in orders:
            row = {'local_id': order.local_id, 'plate': order.license_plate or '', 'shop': titles.get(order.shop_id)}
            if order.license_plate != SALE_PLATE and not plate_entered(order.license_plate):
                no_plate.append({**row, 'amount': round(order.total_amount or 0, 2)})
            for i in order.items:
                was, now = i.list_price or 0, i.price
                if was > 0 and now is not None and abs(now - was) / was * 100 >= edge:
                    prices.append({**row, 'service': i.service_name, 'was': was, 'now': now,
                                   'amount': round((now - was) * (i.quantity or 1), 2)})
            biggest = max([int(order.general_discount or 0)]
                          + [int(i.discount_percent or 0) for i in order.items])
            if biggest >= edge:
                full = sum((i.unit_price or 0) * (i.quantity or 1) for i in order.items)
                discounts.append({'local_id': order.local_id, 'plate': order.license_plate or '',
                                  'percent': biggest, 'shop': titles.get(order.shop_id),
                                  'amount': round(max(0.0, full - (order.total_amount or 0)), 2)})
        refunds = [{'local_id': o.local_id, 'plate': o.license_plate or '', 'shop': titles.get(o.shop_id),
                    'amount': round(o.refunded_amount or 0, 2), 'reason': o.refund_reason or ''}
                   for o in self._refunds_in(period)]
        shifts = self.db.query(ShopShift).filter(ShopShift.cash_diff.isnot(None),
                                                 ShopShift.started_at >= period.wide_start,
                                                 ShopShift.started_at <= period.wide_end)
        if self.shop_ids is not None:
            shifts = shifts.filter(ShopShift.shop_id.in_(self.shop_ids))
        cash = [{'local_id': s.local_id, 'shop': titles.get(s.shop_id), 'diff': round(s.cash_diff, 2),
                 'reason': s.cash_diff_reason or ''}
                for s in shifts.all() if abs(s.cash_diff or 0) >= 0.01]
        return {'threshold': edge, 'discounts': discounts, 'prices': prices, 'no_plate': no_plate,
                'refunds': refunds, 'cash': cash}

    def by_day(self, day_from, day_to, period=None):
        """
        Выручка и машины по рабочим дням — для графика. Смена, открытая
        вечером и закрытая ночью, — один столбик, день её открытия.
        """
        period = period or self._period(day_from, day_to)

        buckets = {}
        day = day_from
        while day <= day_to:
            buckets[day.isoformat()] = {'day': day.isoformat(),
                                        'revenue': 0.0, 'cars': 0}
            day += timedelta(days=1)

        for order in self._orders_query(period).all():
            day = period.day(order.shop_id, order.shift_local_id, order.visited_at)
            key = day.isoformat() if day else None
            if key not in buckets:
                continue
            buckets[key]['revenue'] += self._revenue(order)
            buckets[key]['cars'] += 1

        for order in self._refunds_in(period):
            key = period.moment_day(order.shop_id, order.refunded_at).isoformat()
            if key in buckets:
                buckets[key]['revenue'] -= self._refund(order)

        rows = list(buckets.values())
        for row in rows:
            row['revenue'] = round(row['revenue'], 2)
        return rows

    # ------------------------------------------------------------------
    # Услуги
    # ------------------------------------------------------------------

    def services(self, day_from, day_to):
        """
        Что продавалось: услуга, сколько раз, на какую сумму.

        Суммы позиций берём как есть: все скидки — общая, автоматическая,
        на диски — уже сидят в цене позиции, и вычитать их второй раз
        значило бы занизить выручку.
        """
        period = self._period(day_from, day_to)

        rows = self.db.query(
            VisitItem.service_name,
            func.sum(VisitItem.quantity),
            func.sum(VisitItem.total),
            # Цех присылает расходник строки целиком, уже на всё количество
            func.sum(VisitItem.consumable_cost),
            VisitItem.is_extra,
            VisitItem.is_goods,
        ).join(Visit, VisitItem.visit_id == Visit.id).filter(
            Visit.is_deleted.is_(False),
            self._in_period(period),
        )
        if self.direction is not None:
            rows = rows.filter(VisitItem.direction == self.direction)
        rows = self._only_mine(rows).group_by(
            VisitItem.service_name, VisitItem.is_extra,
            VisitItem.is_goods).all()

        total = sum(float(row[2] or 0) for row in rows) or 1.0

        result = [{
            'service_name': row[0],
            'quantity': int(row[1] or 0),
            'amount': round(float(row[2] or 0), 2),
            'consumables': round(float(row[3] or 0), 2),
            'share': round(float(row[2] or 0) / total * 100, 1),
            'is_extra': bool(row[4]),
            'is_goods': bool(row[5]),
        } for row in rows]

        result.sort(key=lambda item: item['amount'], reverse=True)
        return result

    def sales(self, day_from, day_to):
        """
        Сводка по продажам: основное отдельно, допродажи отдельно.

        Доля допов — показатель работы приёмки, а не бухгалтерии. Машин
        за день приезжает примерно одинаково; разница в выручке между
        хорошим месяцем и плохим обычно сидит именно в том, предложили
        человеку что-то сверх или просто перекинули колёса.
        """
        rows = self.services(day_from, day_to)

        main = [row for row in rows if not row['is_extra']]
        extra = [row for row in rows if row['is_extra']]

        # Товары — разрез поперёк: вентиль и допродажа, и товар. Поэтому
        # отдельным списком, а не третьей корзиной: иначе суммы «основное
        # плюс допы» перестали бы сходиться с выручкой
        goods = [row for row in rows if row['is_goods']]
        goods_sum = round(sum(row['amount'] for row in goods), 2)
        goods_cost = round(sum(row['consumables'] for row in goods), 2)

        main_sum = round(sum(row['amount'] for row in main), 2)
        extra_sum = round(sum(row['amount'] for row in extra), 2)
        total = main_sum + extra_sum

        return {
            'main': main,
            'extra': extra,
            'main_amount': main_sum,
            'extra_amount': extra_sum,

            # Продажа товара — это оборот, а прибыль с него — наценка.
            # Показывать выручку с перепродажи без закупки значит
            # считать чужие деньги своими
            'goods': goods,
            'goods_amount': goods_sum,
            'goods_cost': goods_cost,
            'goods_margin': round(goods_sum - goods_cost, 2),
            'total_amount': round(total, 2),

            # Сколько рублей из ста принесли допродажи
            'extra_share': round(extra_sum / total * 100, 1) if total else 0.0,

            # Пока прайс не размечен, допов нет вовсе — и показывать
            # «доля допродаж: 0%» значит врать: их не ноль, их просто
            # не отличили
            'marked': bool(extra),
        }

    # ------------------------------------------------------------------
    # Мастера
    # ------------------------------------------------------------------

    def masters(self, day_from, day_to):
        """
        Выработка и начисления по мастерам за период.

        Наряды считаем разными нарядами, а не строками начислений: цех
        присылает человеку по строке на направление, да ещё откат при
        возврате, — и один наряд иначе посчитался бы дважды вместе с
        его базой и выручкой.
        """
        period = self._period(day_from, day_to)

        query = self._accruals_only(self._only_mine(self.db.query(
            SalaryAccrual, Visit,
        ).join(Visit, SalaryAccrual.visit_id == Visit.id).filter(
            Visit.is_deleted.is_(False),
            self._in_period(period),
        )))
        if self.direction is not None:
            query = query.options(selectinload(Visit.items))

        groups = {}
        for accrual, visit in query.all():
            key = (visit.shop_id, accrual.employee_local_id)
            group = groups.setdefault(key, {'salary': 0.0, 'visits': {}})
            group['salary'] += accrual.amount or 0.0
            group['visits'][visit.id] = visit

        # Гарантийные переделки — по чьей работе: мастера исходного наряда
        redo = {}
        warranty_visits = self._only_mine(self.db.query(Visit).filter(
            Visit.is_deleted.is_(False), Visit.is_warranty.is_(True),
            Visit.warranty_of_local_id.isnot(None), self._in_period(period))).all()
        for visit in warranty_visits:
            first = self.db.query(Visit).filter(Visit.shop_id == visit.shop_id,
                                                Visit.local_id == visit.warranty_of_local_id).first()
            if first is None:
                continue
            for person in {a.employee_local_id for a in first.accruals if (a.amount or 0) > 0}:
                redo[(visit.shop_id, person)] = redo.get((visit.shop_id, person), 0) + 1

        rows = [(shop_id, local_id, len(group['visits']), group['salary'],
                 sum(self._salary_base(visit)
                     for visit in group['visits'].values()),
                 sum(self._revenue(visit)
                     for visit in group['visits'].values()))
                for (shop_id, local_id), group in groups.items()]

        people = self._people()
        titles = self._shop_titles()

        result = []
        for shop_id, local_id, orders, salary, base, revenue in rows:
            person = people.get((shop_id, local_id))
            result.append({
                'shop_id': shop_id,
                'shop_name': titles.get(shop_id),
                'employee_local_id': local_id,
                'title': person.title if person else f'№{local_id}',
                'name': person.name if person else None,
                'salary_percent': person.salary_percent if person else None,
                'orders': int(orders or 0),
                'salary': round(float(salary or 0), 2),
                # База — сумма по нарядам, где мастер участвовал. Если
                # работали вдвоём, она у обоих одна и та же: это объём
                # работы, а не его доля в деньгах
                'salary_base': round(float(base or 0), 2),
                'revenue': round(float(revenue or 0), 2),
                'average_check': round(float(revenue or 0) / orders, 2) if orders else 0.0,
                'warranty': redo.get((shop_id, local_id), 0),
            })

        result.sort(key=lambda item: item['salary'], reverse=True)
        return result

    def _people(self):
        """
        Сотрудники по паре «точка и номер».

        Именно паре: номер сотрудника уникален в своём цеху, и мастер
        №1 из соседней точки — другой человек.
        """
        query = self.db.query(ShopEmployee)
        if self.shop_ids is not None:
            query = query.filter(ShopEmployee.shop_id.in_(self.shop_ids))

        return {(row.shop_id, row.local_id): row for row in query.all()}

    # ------------------------------------------------------------------
    # Зарплата: сколько начислено, сколько выдано, сколько осталось
    # ------------------------------------------------------------------

    def salary_balances(self):
        """
        Остатки по всем сотрудникам за всё время.

        Считается от начала работы, а не за период: невыданный хвост
        прошлого месяца — такой же долг, как и сегодняшний.

        Выплаты, отмеченные владельцем и ещё не забранные цехом, в
        остаток уже входят — иначе владелец, отметив перевод, увидит
        прежний долг и переведёт второй раз.
        """
        # К выдаче — только закрытые смены (владелец 25.12.2026); открытая — отдельно
        from app.services.salary_ready import CORRECTION, MINIMUM, NOT_PAID, in_open_shift, ready

        def by_person(condition):
            return dict(((shop_id, local_id), total) for shop_id, local_id, total
                        in self._only_mine(self.db.query(
                            Visit.shop_id,
                            SalaryAccrual.employee_local_id,
                            func.sum(SalaryAccrual.amount),
                        ).join(Visit, SalaryAccrual.visit_id == Visit.id).filter(
                            Visit.is_deleted.is_(False), condition,
                        )).group_by(Visit.shop_id,
                                    SalaryAccrual.employee_local_id).all())
        accrued = by_person(ready())
        in_shift = by_person(in_open_shift())

        # Корректировка из цеха лежит как выдача со знаком выдачи (+500
        # сотруднику = −500): в остаток входит, в «выдано» — нет (25.12.2026)
        def payouts(condition):
            return dict(((shop_id, local_id), total) for shop_id, local_id, total
                        in self._only_mine(self.db.query(
                            SalaryPayout.shop_id,
                            SalaryPayout.employee_local_id,
                            func.sum(SalaryPayout.amount),
                        ).filter(condition), SalaryPayout).group_by(
                            SalaryPayout.shop_id,
                            SalaryPayout.employee_local_id).all())
        paid = payouts(SalaryPayout.method.notin_(NOT_PAID))
        fixes = payouts(SalaryPayout.method == CORRECTION)
        extras = payouts(SalaryPayout.method == MINIMUM)

        waiting = dict(((shop_id, local_id), total) for shop_id, local_id, total
                       in self._only_mine(self.db.query(
                           SalaryPayout.shop_id,
                           SalaryPayout.employee_local_id,
                           func.sum(SalaryPayout.amount),
                       ).filter(SalaryPayout.sync_state == PENDING),
                           SalaryPayout).group_by(
                           SalaryPayout.shop_id,
                           SalaryPayout.employee_local_id).all())

        titles = self._shop_titles()

        query = self.db.query(ShopEmployee).filter(
            ShopEmployee.is_active.is_(True))
        if self.shop_ids is not None:
            query = query.filter(ShopEmployee.shop_id.in_(self.shop_ids))

        rows = []
        for person in query.order_by(ShopEmployee.shop_id,
                                     ShopEmployee.local_id).all():
            key = (person.shop_id, person.local_id)
            earned = round(float(accrued.get(key, 0) or 0), 2)
            given = round(float(paid.get(key, 0) or 0), 2)
            fixed = round(-float(fixes.get(key, 0) or 0), 2) + 0.0
            extra = round(-float(extras.get(key, 0) or 0), 2) + 0.0

            rows.append({
                'shop_id': person.shop_id,
                'shop_name': titles.get(person.shop_id),
                'employee_local_id': person.local_id,
                'title': person.title,
                'accrued': earned,
                'paid': given,
                'correction': fixed,
                'minimum': extra,
                'balance': round(earned + fixed + extra - given, 2),
                # Начислено в открытой смене: к выдаче после её закрытия
                'shift': round(float(in_shift.get(key, 0) or 0), 2),
                # Отмечено владельцем, но цех ещё не забрал
                'waiting': round(float(waiting.get(key, 0) or 0), 2),
            })

        return rows

    def payout_history(self, limit=100):
        rows = self._only_mine(
            self.db.query(SalaryPayout), SalaryPayout).order_by(
            SalaryPayout.paid_at.desc().nullslast(),
            SalaryPayout.id.desc()).limit(limit).all()

        people = self._people()
        titles = self._shop_titles()

        return [{
            'shop_id': row.shop_id,
            'shop_name': titles.get(row.shop_id),
            'employee_local_id': row.employee_local_id,
            'title': (people[(row.shop_id, row.employee_local_id)].title
                      if (row.shop_id, row.employee_local_id) in people
                      else f'№{row.employee_local_id}'),
            'amount': round(row.amount or 0.0, 2),
            'method': row.method,
            'paid_at': row.paid_at,
            'comment': row.comment,
            'is_advance': row.is_advance,
            'source': row.source,
            # Выплата из дашборда живёт с отметкой, пока цех её не забрал
            'waiting': row.sync_state == PENDING,
        } for row in rows]

    def pay_to_card(self, employee_local_id, amount, comment=None,
                    author_id=None, shop_id=None):
        """
        Отметить перевод зарплаты на карту.

        Запись рождается здесь и ждёт цеха: до обмена остаток в базе
        шиномонтажа ещё прежний. Показываем это честно, отметкой «ждёт
        цеха», а не делаем вид, что деньги уже учтены везде.
        """
        query = self.db.query(ShopEmployee).filter(
            ShopEmployee.local_id == employee_local_id)

        # Точку из запроса проверяем по своим: выдать зарплату в чужую
        # сеть нельзя (ревью 26.10.2026)
        if shop_id is not None and self.shop_ids is not None \
                and int(shop_id) not in self.shop_ids:
            raise ValueError('Такой точки нет')
        if shop_id is not None:
            query = query.filter(ShopEmployee.shop_id == shop_id)
        elif self.shop_ids is not None:
            query = query.filter(ShopEmployee.shop_id.in_(self.shop_ids))

        people = query.all()
        if not people:
            raise ValueError('Такого сотрудника нет')
        if len(people) > 1:
            # Номер сотрудника уникален только внутри своей точки:
            # выдать деньги «мастеру №1» вообще — значит выдать наугад
            raise ValueError('Укажите точку: сотрудник с таким номером '
                             'есть не в одной')

        person = people[0]

        try:
            amount = round(float(amount), 2)
        except (TypeError, ValueError):
            raise ValueError('Сумма должна быть числом')

        if amount <= 0:
            raise ValueError('Сумма должна быть больше нуля')

        payout = SalaryPayout(
            shop_id=person.shop_id,
            employee_local_id=employee_local_id,
            amount=amount,
            method='card',
            paid_at=shop_now(),
            comment=(comment or '').strip() or None,
            source='dashboard',
            sync_state=PENDING,
            created_by_id=author_id)

        self.db.add(payout)
        self.db.commit()
        self.db.refresh(payout)
        return payout

    # ------------------------------------------------------------------
    # Наряды
    # ------------------------------------------------------------------

    def orders(self, day_from, day_to, employee_local_id=None,
               payment_method=None, limit=500):
        query = self._orders_query(self._period(day_from, day_to))

        if payment_method:
            # Раздельная оплата — и в «наличных», и в «карте»
            methods = [payment_method]
            if payment_method in ('cash', 'card'):
                methods.append('mixed')
            query = query.filter(Visit.payment_method.in_(methods))

        if employee_local_id is not None:
            # Подзапросом, а не соединением: строк начислений у человека
            # в наряде бывает несколько, и наряд задвоился бы в списке
            mine = self._accruals_only(self.db.query(
                SalaryAccrual.visit_id).filter(
                SalaryAccrual.employee_local_id == employee_local_id))
            query = query.filter(Visit.id.in_(mine))

        # Позиции нужны каждой строке — для метки направления
        rows = query.options(selectinload(Visit.items)).order_by(
            Visit.visited_at.desc()).limit(limit).all()
        covers = self._covers(rows)
        return [self._order_row(order, covers) for order in rows]

    def _covers(self, orders):
        """
        Обложки нарядов (docs/order_photo.md): снимок машины с телефона.
        Одним запросом на весь список; у наряда — последняя обложка.
        """
        from app.models import OrderPhoto

        if not orders:
            return {}
        shop_ids = {order.shop_id for order in orders}
        local_ids = {order.local_id for order in orders}
        # Снимок позже самого наряда — не его: цех начал с чистой базы, и
        # номера нарядов пошли заново (случай РИФ, 04.12.2026)
        closed = {(order.shop_id, order.local_id): order.visited_at for order in orders}
        rows = self.db.query(OrderPhoto.id, OrderPhoto.shop_id,
                             OrderPhoto.order_local_id, OrderPhoto.created_at).filter(
            OrderPhoto.kind == 'cover',
            OrderPhoto.shop_id.in_(shop_ids),
            OrderPhoto.order_local_id.in_(local_ids)).order_by(
            OrderPhoto.created_at, OrderPhoto.id).all()
        return {(shop_id, local_id): photo_id
                for photo_id, shop_id, local_id, taken in rows
                if not (taken and closed.get((shop_id, local_id))
                        and taken > closed[(shop_id, local_id)] + timedelta(days=2))}

    def _order_row(self, order, covers=None):
        masters = []
        for accrual in order.accruals:
            if self.direction is not None and \
                    (accrual.direction or TIRE) != self.direction:
                continue
            title = self._master_title(accrual.employee_local_id, order.shop_id)
            # Строк у человека бывает несколько — по направлению и откат
            # при возврате, — а имя в списке нужно одно
            if title not in masters:
                masters.append(title)

        row = {
            'local_id': order.local_id,
            # Номера нарядов у каждой точки свои: карточку открываем вместе
            # с точкой, иначе при «Все точки» №7 одной путался с №7 другой
            'shop_id': order.shop_id,
            'visited_at': order.visited_at,
            'opened_at': order.opened_at,
            'license_plate': order.license_plate,
            'total_amount': round(order.total_amount or 0.0, 2),
            'payment_method': order.payment_method,
            'cash_amount': (round(order.cash_amount or 0.0, 2)
                            if order.payment_method in ('mixed', 'deposit') else None),
            'deposit_amount': (round(order.deposit_amount or 0.0, 2)
                               if order.payment_method == 'deposit' else None),
            # Свой способ оплаты: название, комиссия, номер операции (02.12.2026)
            'pay_name': getattr(order, 'pay_name', None),
            'pay_fee': round(order.pay_fee, 2) if getattr(order, 'pay_fee', None) else None,
            'pay_ref': getattr(order, 'pay_ref', None),
            'pay_parts': _parts(order) or None,
            'is_warranty': order.is_warranty,
            'refunded_amount': round(order.refunded_amount or 0.0, 2),
            # В отчёты удалённый наряд не идёт, но открыть его карточку
            # можно: «почему выручка меньше, чем я помню» разбирается
            # именно по таким
            'is_deleted': order.is_deleted,
            'masters': masters,
            'services': order.services,
            # Метка в списке: что было в наряде — шиномонтаж, мойка, оба
            'directions': self._directions_of(order),
            'cover_url': None,
        }
        if covers is None:
            covers = self._covers([order])
        cover = covers.get((order.shop_id, order.local_id))
        if cover is not None:
            from app.security import staff_photo_url

            row['cover_url'] = staff_photo_url(cover)
        if self.direction is not None:
            # Сколько из суммы наряда пришлось на выбранное направление
            row['direction_amount'] = round(self._revenue(order), 2)
        return row

    def _master_title(self, local_id, shop_id=None):
        query = self.db.query(ShopEmployee).filter(
            ShopEmployee.local_id == local_id)
        if shop_id is not None:
            query = query.filter(ShopEmployee.shop_id == shop_id)
        elif self.shop_ids is not None:
            query = query.filter(ShopEmployee.shop_id.in_(self.shop_ids))

        person = query.first()
        return person.title if person else f'№{local_id}'

    def order_card(self, local_id):
        """Наряд целиком: позиции, расходники, время, начисления."""
        order = self._only_mine(self.db.query(Visit).filter(
            Visit.local_id == local_id)).first()
        if order is None:
            return None

        accruals = list(order.accruals)

        minutes = None
        if order.started_at and order.finished_at:
            minutes = int((order.finished_at - order.started_at).total_seconds() // 60)

        card = self._order_row(order)
        card.update({
            'vehicle_type': order.vehicle_type,
            'wheel_diameter': order.wheel_diameter,
            'consumables_amount': round(order.consumables_amount or 0.0, 2),
            'salary_base': round(order.salary_base or 0.0, 2),
            'general_discount': order.general_discount,
            'rim_discount': order.rim_discount,
            'auto_discount': order.auto_discount,
            'refund_type': order.refund_type,
            'refund_reason': order.refund_reason,
            'recommendations': order.recommendations,
            'planned_minutes': order.planned_minutes,
            'actual_minutes': minutes,
            'shift_local_id': order.shift_local_id,
            'wash_class': order.wash_class,
            'items': [{
                'service_name': item.service_name,
                'quantity': item.quantity,
                'unit_price': round(item.unit_price or 0.0, 2),
                'discount_percent': item.discount_percent,
                'total': round(item.total or 0.0, 2),
                'consumable_cost': round(item.consumable_cost or 0.0, 2),
                'comment': item.comment,
                'direction': _line_direction(item),
                # Кто мыл: мойку делает один человек, и видно это по строке
                'employee_local_id': item.employee_local_id,
                'employee_title': (
                    self._master_title(item.employee_local_id, order.shop_id)
                    if item.employee_local_id is not None else None),
            } for item in order.items],
            'accruals': [{
                'employee_local_id': row.employee_local_id,
                'title': self._master_title(row.employee_local_id,
                                            order.shop_id),
                'amount': round(row.amount or 0.0, 2),
                'direction': row.direction or TIRE,
            } for row in accruals],
        })
        return card

    # ------------------------------------------------------------------
    # Смены
    # ------------------------------------------------------------------

    def shifts(self, day_from, day_to):
        start, end = day_bounds(day_from, day_to)
        rows = self._only_mine(self.db.query(ShopShift).filter(
            ShopShift.started_at >= start,
            ShopShift.started_at <= end,
        ), ShopShift).order_by(ShopShift.started_at.desc()).all()

        titles = self._shop_titles()

        # Смена у шиномонтажа и мойки общая, а итог начислений цех
        # присылает один на всех. По направлению считаем его сами — из
        # начислений этого направления в нарядах смены
        parts = None
        if self.direction is not None and rows:
            found = self._accruals_only(self.db.query(
                Visit.shop_id, Visit.shift_local_id,
                func.sum(SalaryAccrual.amount),
            ).join(Visit, SalaryAccrual.visit_id == Visit.id).filter(
                Visit.is_deleted.is_(False),
                Visit.shift_local_id.in_({row.local_id for row in rows}),
                Visit.shop_id.in_({row.shop_id for row in rows}),
            )).group_by(Visit.shop_id, Visit.shift_local_id).all()
            parts = {(shop_id, shift_id): total
                     for shop_id, shift_id, total in found}

        def salary_of(row):
            if parts is None:
                return row.total_salary or 0.0
            return parts.get((row.shop_id, row.local_id)) or 0.0

        return [{
            'local_id': row.local_id,
            'shop_id': row.shop_id,
            'shop_name': titles.get(row.shop_id),
            'started_at': row.started_at,
            'ended_at': row.ended_at,
            'status': row.status,
            'open_posts': row.open_posts,
            'total_salary': round(float(salary_of(row)), 2),
        } for row in rows]

    def shift_salary(self, shift_local_id, shop_id=None):
        """
        Начисления за смену — то, что открывается кнопкой.

        По каждому сотруднику: итог и строки нарядов. В строке только
        номер наряда, машина и сумма: этого хватает, чтобы мастер узнал
        свою работу, а разбираться в составе наряда надо не здесь.
        """
        query = self.db.query(ShopShift).filter(
            ShopShift.local_id == shift_local_id)
        if shop_id is not None:
            query = query.filter(ShopShift.shop_id == shop_id)
        else:
            query = self._only_mine(query, ShopShift)
        shift = query.first()

        # Номер смены тоже свой у каждой точки: без сужения сюда попадут
        # чужие наряды с тем же номером смены
        orders = self.db.query(SalaryAccrual, Visit).join(
            Visit, SalaryAccrual.visit_id == Visit.id).filter(
            Visit.shift_local_id == shift_local_id,
            Visit.is_deleted.is_(False),
        )
        if shift is not None:
            orders = orders.filter(Visit.shop_id == shift.shop_id)
        else:
            orders = self._only_mine(orders)
        orders = self._accruals_only(orders)

        rows = orders.order_by(Visit.local_id, SalaryAccrual.id).all()

        people = {}
        lines = {}
        for accrual, order in rows:
            emp_id = accrual.employee_local_id
            if emp_id not in people:
                people[emp_id] = {
                    'employee_local_id': emp_id,
                    'title': self._master_title(emp_id, order.shop_id),
                    'salary': 0.0,
                    'orders': [],
                }
            people[emp_id]['salary'] += accrual.amount or 0.0

            # Одно начисление цех присылает частями — шиномонтаж и мойка
            # отдельно, с одним и тем же временем. Человеку это одна
            # строка наряда; откат при возврате — другое время, своя строка
            key = (emp_id, order.id, accrual.accrued_at)
            if key in lines:
                lines[key]['amount'] = round(
                    lines[key]['amount'] + (accrual.amount or 0.0), 2)
                continue
            lines[key] = {
                'order_id': order.local_id,
                'license_plate': order.license_plate,
                'amount': round(accrual.amount or 0.0, 2),
            }
            people[emp_id]['orders'].append(lines[key])

        for person in people.values():
            person['salary'] = round(person['salary'], 2)

        return {
            'shift': {
                'local_id': shift_local_id,
                'shop_id': shift.shop_id if shift else None,
                'started_at': shift.started_at if shift else None,
                'ended_at': shift.ended_at if shift else None,
                'status': shift.status if shift else None,
                'open_posts': shift.open_posts if shift else None,
            },
            # Пока смена открыта, сумма растёт с каждой оплатой. Говорим
            # об этом прямо: иначе мастер запомнит промежуточную цифру
            'is_final': bool(shift and shift.status == 'closed'),
            'employees': sorted(people.values(),
                                key=lambda item: item['salary'], reverse=True),
            'total': round(sum(item['salary'] for item in people.values()), 2),
        }

    def current_shift(self):
        return self._only_mine(self.db.query(ShopShift).filter(
            ShopShift.status == 'open'), ShopShift).order_by(
            ShopShift.started_at.desc()).first()
