"""
Контроль в отчётах (решение владельца 13.11.2026): без уведомлений —
в отчёте смены, в «Отчётах» и в сводке дашборда видно, что требует
внимания владельца:

  · крупные скидки — общая на наряд или на строку не меньше порога
    (Настройки → «Контроль», по умолчанию 15%);
  · цена в наряде разошлась с прайсом на тот же порог, в любую сторону
    (19.12.2026);
  · пробитые наряды, где вместо номера машины вписано что попало
    (19.12.2026; не пробитый — просто посчитали цену, не замечание);
  · удалённые наряды;
  · возвраты;
  · расхождение кассы при пересчёте на закрытии смены.

Ничего не запрещает и никого не будит — только показывает.
"""
from models import WorkOrder, WorkOrderItem
from models.shift import Shift
from utils import as_naive, plate_entered

THRESHOLD_KEY = 'control_discount_percent'
THRESHOLD_DEFAULT = 15


def threshold(db):
    from services.settings_service import SettingsService
    try:
        return max(1, int(SettingsService(db).get(THRESHOLD_KEY) or THRESHOLD_DEFAULT))
    except (TypeError, ValueError):
        return THRESHOLD_DEFAULT


def _plate(order):
    return order.car.license_plate if order.car else ''


def _within(moment, start, end):
    moment = as_naive(moment) if moment is not None else None
    return moment is not None and as_naive(start) <= moment <= as_naive(end)


def _price_change(item, edge):
    """Цену в строке поправили сильнее порога. Работа партнёра — не по прайсу, её не сверяем."""
    was, now = float(item.list_price or 0), float(item.price or 0)
    if was <= 0 or item.partner_task_uid or abs(now - was) / was * 100 < edge:
        return None
    return {'service': item.service.name if item.service else '—', 'was': was, 'now': now,
            'amount': round((now - was) * (item.quantity or 1), 2)}


def control(db, start, end):
    """Что показать за период: {'discounts', 'prices', 'no_plate', 'deleted', 'refunds', 'cash', 'threshold'}."""
    from services import client_discount
    from services.order_service import OrderService
    from services.shop_service import ShopService
    edge = threshold(db)

    discounts, prices = [], []
    paid = db.query(WorkOrder).filter(WorkOrder.status == 'paid', WorkOrder.paid_at.isnot(None)).all()
    for order in paid:
        if order.is_deleted or not _within(order.paid_at, start, end):
            continue
        items = db.query(WorkOrderItem).filter(WorkOrderItem.work_order_id == order.id).all()
        # Скидку клиента программа ставит сама по правилам точки — это не «крупная скидка руками»
        own = client_discount.of_order(order)
        biggest = max([int(order.general_discount or 0)]
                      + [int(i.discount_percent or 0) for i in items if (i.discount_percent or 0) > own])
        if biggest >= edge:
            full = sum(OrderService.item_total_without_discount(i) for i in items)
            discounts.append({'order_id': order.id, 'plate': _plate(order), 'percent': biggest,
                              'amount': round(full - float(order.total_amount or 0), 2)})
        prices += [{'order_id': order.id, 'plate': _plate(order), **row}
                   for row in map(lambda i: _price_change(i, edge), items) if row]

    no_plate = [{'order_id': o.id, 'plate': _plate(o), 'total': float(o.total_amount or 0)}
                for o in sorted(paid, key=lambda o: o.id)
                if not o.is_deleted and _within(o.paid_at, start, end)
                and not ShopService.is_sale(o) and not plate_entered(_plate(o))]

    deleted = [{'order_id': o.id, 'plate': _plate(o), 'total': float(o.total_amount or 0),
                'paid': o.status == 'paid', 'at': as_naive(o.deleted_at)}
               for o in db.query(WorkOrder).filter(WorkOrder.is_deleted.is_(True),
                                                   WorkOrder.deleted_at.isnot(None)).all()
               if _within(o.deleted_at, start, end)]

    refunds = [{'order_id': o.id, 'plate': _plate(o), 'amount': float(o.refunded_amount or 0),
                'reason': getattr(o, 'refund_reason', None) or ''}
               for o in db.query(WorkOrder).filter(WorkOrder.refunded_at.isnot(None)).all()
               if _within(o.refunded_at, start, end) and (o.refunded_amount or 0) > 0]

    cash = [{'shift_id': s.id, 'diff': round(float(s.cash_diff), 2), 'reason': s.cash_diff_reason or ''}
            for s in db.query(Shift).filter(Shift.cash_diff.isnot(None)).all()
            if abs(float(s.cash_diff or 0)) >= 0.01 and _within(s.end_time or s.start_time, start, end)]

    # Корректировки зарплаты (владелец 25.12.2026): обязательно в отчёте
    from models import Employee, SalaryPayout, METHOD_CORRECTION
    names = {e.id: e.title for e in db.query(Employee).all()}
    salary = [{'employee': names.get(p.employee_id, f'№{p.employee_id}'), 'amount': round(-p.amount, 2),
               'reason': p.comment or '', 'at': as_naive(p.paid_at)}
              for p in db.query(SalaryPayout).filter(SalaryPayout.method == METHOD_CORRECTION,
                                                     SalaryPayout.cancelled_at.is_(None))
              .order_by(SalaryPayout.paid_at).all()
              if _within(as_naive(p.paid_at), start, end)]

    return {'discounts': discounts, 'prices': prices, 'no_plate': no_plate, 'deleted': deleted, 'refunds': refunds, 'cash': cash,
            'salary': salary, 'threshold': edge}


def lines(report):
    """Строки для сводки в Telegram. Пусто — «замечаний нет»."""
    out = []
    for row in report['discounts']:
        out.append(f"  скидка {row['percent']}%: №{row['order_id']} {row['plate']} — −{row['amount']:.0f} ₽")
    for row in report['prices']:
        out.append(f"  цена изменена: №{row['order_id']} {row['plate']} — {row['service']}, "
                   f"{row['was']:.0f} → {row['now']:.0f} ₽")
    for row in report['no_plate']:
        out.append(f"  без номера машины: №{row['order_id']} «{row['plate']}» — {row['total']:.0f} ₽")
    for row in report['deleted']:
        out.append(f"  удалён наряд №{row['order_id']} {row['plate']}"
                   + (f" ({row['total']:.0f} ₽, был оплачен)" if row['paid'] else ''))
    for row in report['refunds']:
        out.append(f"  возврат №{row['order_id']} {row['plate']}: {row['amount']:.0f} ₽"
                   + (f" — {row['reason']}" if row['reason'] else ''))
    for row in report['cash']:
        sign = 'излишек' if row['diff'] > 0 else 'недостача'
        out.append(f"  касса смены №{row['shift_id']}: {sign} {abs(row['diff']):.0f} ₽"
                   + (f" — {row['reason']}" if row['reason'] else ''))
    for row in report.get('salary', []):
        out.append(f"  корректировка зарплаты: {row['employee']} {row['amount']:+.2f} ₽"
                   + (f" — {row['reason']}" if row['reason'] else ''))
    return out
