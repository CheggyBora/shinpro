"""
Раздел «Отчёты» в новом виде. Те же подразделы и действия, что в старом
экране (ui/statistics_tab.py): Сводка, По нарядам, По мастерам, Контроль,
Нормативы времени; «Сохранить в Excel» и «Отправить в Telegram».

Считают services (StatisticsService, control_service, export_service):
день — это смены, открытые в этот день (решение владельца 27.10.2026,
services/workday.py), здесь только данные для JSON.
"""
import threading
from datetime import datetime, timedelta

from utils import get_moscow_time, as_naive, format_phone, span_text
from webui.api import ApiError, _db

SECTIONS = ('summary', 'orders', 'masters', 'control', 'norms')

# Выгруженные файлы: номер → путь. Открыть можно только то, что сами
# выгрузили, — чужой путь из запроса не откроется
_exports = {}
_exports_lock = threading.Lock()


def _money(value):
    return round(float(value or 0), 2)


def _date(text, name):
    try:
        return datetime.strptime(text or '', '%Y-%m-%d').date()
    except ValueError:
        raise ApiError(f'Дата «{name}» — как 2026-11-28')


def _period(q):
    first, last = _date(q.get('from'), 'С'), _date(q.get('to'), 'По')
    if first > last:
        raise ApiError('«С» позже, чем «По» — поменяйте даты местами')
    return datetime.combine(first, datetime.min.time()), datetime.combine(last, datetime.max.time())


def _period_title(start, end):
    return f"Период: {start:%d.%m.%Y} — {end:%d.%m.%Y}"


def _stamp(moment):
    moment = as_naive(moment)
    return moment.strftime('%d.%m.%Y %H:%M') if moment is not None else '—'


def _run(fn):
    db = _db()
    try:
        try:
            return fn(db)
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось построить отчёт: {e}')
    finally:
        db.close()


# ----------------------------------------------------------------------
# Период по умолчанию
# ----------------------------------------------------------------------

def period():
    """С — месяц назад, По — рабочий день (открыта смена со вчера — её день)."""
    from services import workday

    def build(db):
        today = as_naive(get_moscow_time()).date()
        return {'from': (today - timedelta(days=30)).isoformat(),
                'to': workday.work_day(db).isoformat()}
    return _run(build)


# ----------------------------------------------------------------------
# Подразделы
# ----------------------------------------------------------------------

def _summary(db, start, end):
    from services.statistics_service import StatisticsService
    return StatisticsService(db).get_sales_statistics(start, end)


def summary(q):
    start, end = _period(q)

    def build(db):
        stats = _summary(db, start, end)
        return {'cars': stats['total_cars'], 'services_count': stats['total_services'],
                'average_check': _money(stats['average_check']), 'revenue': _money(stats['total_revenue']),
                'profit': _money(stats['profit']), 'consumables': _money(stats['total_consumables']),
                'salary': _money(stats['total_salary']), 'refunds': _money(stats.get('total_refunds')),
                'warranty': int(stats.get('warranty_count') or 0),
                'fees': _money(stats.get('total_fees')), 'partners': _money(stats.get('total_partners')),
                'expenses': [{'name': k, 'amount': v} for k, v in stats['expenses'].items()],
                'income': [{'name': k, 'amount': v} for k, v in stats['income'].items()],
                'payments': [{'name': p['name'], 'amount': _money(p['amount'])} for p in stats.get('by_payment') or []],
                'services': [{'name': s['name'], 'count': s['count'], 'revenue': _money(s['revenue']),
                              'consumables': _money(s['consumables']), 'margin': _money(s['margin'])}
                             for s in stats['services']]}
    return _run(build)


def _orders(db, start, end):
    from services.statistics_service import StatisticsService
    return StatisticsService(db).get_orders_report(start, end)


def _marks(item):
    marks = []
    if item['refunded']:
        marks.append('возврат' if item['refund_type'] != 'reversal' else 'сторно')
    if item['is_warranty']:
        marks.append('гарантия')
    return marks


def orders(q):
    """Каждый наряд периода; состав и разбивка зарплаты — сразу, для окна наряда."""
    from models import Employee
    from services.order_service import OrderService
    start, end = _period(q)

    def build(db):
        data = _orders(db, start, end)
        people = {e.id: e.title for e in db.query(Employee).all()}
        rows = []
        for item in data:
            spent = span_text(item.get('created_at'), item['paid_at'])
            rows.append({
                'id': item['id'], 'marks': _marks(item),
                'created': _stamp(item.get('created_at')), 'paid': _stamp(item['paid_at']), 'spent': spent,
                'plate': item['license_plate'], 'client': item['client_name'] or '',
                'phone': format_phone(item['client_phone']) if item['client_phone'] else '',
                'services_count': item['services_count'],
                'full_price': _money(item['full_price']), 'discount': _money(item['discount']),
                'total': _money(item['total']), 'refunded': _money(item['refunded']), 'net': _money(item['net']),
                'consumables': _money(item['consumables']), 'salary_total': _money(item['salary_total']),
                'partners': _money(item['partners']), 'margin': _money(item['margin']), 'payment': item['payment_method'],
                'items': [{'name': line.service.name if line.service else '—', 'quantity': line.quantity,
                           'price': _money(line.price), 'discount_percent': int(line.discount_percent or 0),
                           'total': _money(OrderService.item_total(line)),
                           'consumables': _money(OrderService.item_consumables(line))}
                          for line in item['items']],
                'salaries': [{'name': people.get(s['employee_id'], f"№{s['employee_id']}"),
                              'amount': _money(s['amount'])} for s in item['salaries']],
            })
        return {'rows': rows, 'count': len(rows),
                'sum': _money(sum(i['net'] for i in data)),
                'margin': _money(sum(i['margin'] for i in data))}
    return _run(build)


def _masters(db, start, end):
    from services.statistics_service import StatisticsService
    return StatisticsService(db).get_masters_report(start, end)


def masters(q):
    start, end = _period(q)

    def build(db):
        return {'rows': [{'name': m.get('name') or f"№{m['employee_id']}", 'orders': m['orders'],
                          'revenue': _money(m['revenue']), 'average_check': _money(m.get('average_check')),
                          'salary': _money(m['salary']), 'warranty': int(m.get('warranty') or 0)}
                         for m in _masters(db, start, end)]}
    return _run(build)


def _control(db, start, end):
    from services import control_service
    return control_service.control(db, start, end)


def _control_rows(report):
    """Строки «Контроля» — как в старом экране: что, наряд или смена, сумма, подробно."""
    rows = []
    for r in report['discounts']:
        rows.append({'what': f"Скидка {r['percent']}%", 'tone': 'wait', 'where': f"№{r['order_id']} {r['plate']}",
                     'amount': -_money(r['amount']), 'minus': True, 'detail': f"порог — {report['threshold']}%"})
    for r in report['prices']:
        rows.append({'what': 'Цена изменена', 'tone': 'wait', 'where': f"№{r['order_id']} {r['plate']}",
                     'amount': _money(r['amount']), 'minus': r['amount'] < 0,
                     'detail': f"{r['service']}: по прайсу {r['was']:.0f} ₽, в наряде {r['now']:.0f} ₽"})
    for r in report['no_plate']:
        rows.append({'what': 'Нет номера машины', 'tone': 'late', 'where': f"№{r['order_id']}",
                     'amount': _money(r['total']), 'detail': f"вписано «{r['plate']}»"})
    for r in report['deleted']:
        rows.append({'what': 'Удалён наряд', 'tone': 'late', 'where': f"№{r['order_id']} {r['plate']}",
                     'amount': _money(r['total']), 'detail': 'был оплачен' if r['paid'] else 'не оплачен'})
    for r in report['refunds']:
        rows.append({'what': 'Возврат', 'tone': 'wait', 'where': f"№{r['order_id']} {r['plate']}",
                     'amount': _money(r['amount']), 'detail': r['reason']})
    for r in report['cash']:
        rows.append({'what': 'Недостача' if r['diff'] < 0 else 'Излишек', 'tone': 'late' if r['diff'] < 0 else 'wait',
                     'where': f"смена №{r['shift_id']}", 'amount': _money(r['diff']), 'detail': r['reason']})
    for r in report.get('salary', []):
        rows.append({'what': 'Корректировка зарплаты', 'tone': 'wait', 'where': r['employee'],
                     'amount': _money(r['amount']), 'minus': r['amount'] < 0,
                     'detail': f"{r['at']:%d.%m %H:%M} · {r['reason']}" if r['at'] else r['reason']})
    return rows


def control(q):
    start, end = _period(q)

    def build(db):
        report = _control(db, start, end)
        return {'rows': _control_rows(report), 'threshold': report['threshold']}
    return _run(build)


def _norms(db):
    from services.statistics_service import StatisticsService
    return StatisticsService(db).get_duration_accuracy(min_orders=5)


def norms(q=None):
    def build(db):
        return {'rows': [{'service': n['service'], 'planned': n['planned_minutes'], 'actual': n['actual_minutes'],
                          'difference': n['difference'], 'measurements': n['measurements']}
                         for n in _norms(db)]}
    return _run(build)


# ----------------------------------------------------------------------
# Выгрузка: тот отчёт, что открыт, — одинаково для файла и для Telegram
# ----------------------------------------------------------------------

def _build_export(db, section, start, end):
    from services.export_service import export_rows
    if section not in SECTIONS:
        raise ApiError('Непонятно, какой отчёт выгрузить')
    period_title = _period_title(start, end)
    if section == 'summary':
        stats = _summary(db, start, end)
        headers = ['Услуга', 'Количество', 'Выручка', 'Расходники', 'Маржа']
        rows = [[s['name'], s['count'], s['revenue'], s['consumables'], s['margin']] for s in stats['services']]
        rows.append([])
        rows.append(['ИТОГО', stats['total_services'], stats['total_revenue'], stats['total_consumables'],
                     stats['margin']])
        rows += [[k, '', '', '', -v] for k, v in stats['expenses'].items()]
        rows += [[k, '', '', '', v] for k, v in stats['income'].items()]
        rows.append(['ПРИБЫЛЬ', '', '', '', stats['profit']])
        name, title = 'отчёт_по_услугам', 'Отчёт по услугам'
    elif section == 'orders':
        headers = ['Создан', 'Пробит', 'Наряд', 'Автомобиль', 'Клиент', 'Телефон', 'Услуг', 'Сумма без скидки',
                   'Скидка', 'К оплате', 'Расходники', 'Зарплата', 'Маржа', 'Оплата']
        rows = [[o.get('created_at'), o['paid_at'], o['id'], o['license_plate'], o['client_name'],
                 format_phone(o['client_phone']) if o['client_phone'] else '', o['services_count'],
                 o['full_price'], o['discount'], o['total'], o['consumables'], o['salary_total'], o['margin'],
                 o['payment_method']]
                for o in _orders(db, start, end)]
        name, title = 'отчёт_по_нарядам', 'Отчёт по нарядам'
    elif section == 'masters':
        headers = ['Мастер', 'Машин', 'Выручка по нарядам', 'Средний чек', 'Начислено', 'Гарантийных переделок']
        rows = [[m.get('name') or f"№{m['employee_id']}", m['orders'], m['revenue'], m.get('average_check', 0),
                 m['salary'], m.get('warranty', 0)]
                for m in _masters(db, start, end)]
        name, title = 'выработка_мастеров', 'Выработка мастеров'
    elif section == 'control':
        report = _control(db, start, end)
        headers = ['Что', 'Наряд / смена', 'Сумма', 'Подробно']
        rows = [[r['what'], r['where'], r['amount'], r['detail']] for r in _control_rows(report)]
        name, title = 'контроль', 'Контроль'
    else:
        headers = ['Услуга', 'Норматив, мин', 'Фактически, мин', 'Расхождение', 'Замеров']
        rows = [[n['service'], n['planned_minutes'], n['actual_minutes'], n['difference'], n['measurements']]
                for n in _norms(db)]
        name, title = 'нормативы_времени', 'Нормативы времени'
    path = export_rows(name, headers, rows, period_title, db=db)
    return path, f"{title}. {period_title}"


def export(body):
    """«Сохранить в Excel»: файл открытого отчёта; открыть — отдельным действием."""
    import os
    start, end = _period(body)

    def build(db):
        try:
            path, _ = _build_export(db, body.get('section'), start, end)
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось выгрузить отчёт: {e}')
        with _exports_lock:
            number = len(_exports) + 1
            _exports[number] = path
        return {'ok': True, 'id': number, 'path': path, 'file': os.path.basename(path)}
    return _run(build)


def open_export(number):
    from services.export_service import open_file
    with _exports_lock:
        path = _exports.get(int(number))
    if path is None:
        raise ApiError('Файл не найден — выгрузите отчёт ещё раз')
    if not open_file(path):
        raise ApiError(f'Не получилось открыть файл: {path}')
    return {'ok': True}


def telegram(body):
    """
    «Отправить в Telegram» — тот же файл, что «Сохранить в Excel». Ждём
    ответа здесь: сервер многопоточный, окно тем временем пишет «Отправляем…».
    """
    from services import TelegramService, TelegramError
    from services.telegram_service import DeliveryResult
    start, end = _period(body)

    def build(db):
        service = TelegramService(db)
        if not service.is_configured():
            return {'ok': False, 'configured': False}
        try:
            path, caption = _build_export(db, body.get('section'), start, end)
        except ApiError:
            raise
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось собрать отчёт: {e}')
        try:
            result = service.send_document(path, caption)
        except TelegramError as e:
            return {'ok': False, 'configured': True, 'message': str(e)}
        except Exception as e:
            return {'ok': False, 'configured': True, 'message': f'Не удалось отправить: {e}'}
        message = result.summary() if isinstance(result, DeliveryResult) else 'Отправлено в Telegram'
        return {'ok': True, 'configured': True, 'message': message}
    return _run(build)


ROUTES = [
    ('GET', ('api', 'reports', 'period'), lambda p, b, q: period()),
    ('GET', ('api', 'reports', 'summary'), lambda p, b, q: summary(q)),
    ('GET', ('api', 'reports', 'orders'), lambda p, b, q: orders(q)),
    ('GET', ('api', 'reports', 'masters'), lambda p, b, q: masters(q)),
    ('GET', ('api', 'reports', 'control'), lambda p, b, q: control(q)),
    ('GET', ('api', 'reports', 'norms'), lambda p, b, q: norms(q)),
    ('POST', ('api', 'reports', 'export'), lambda p, b, q: export(b)),
    ('POST', ('api', 'reports', 'export', '{id}', 'open'), lambda p, b, q: open_export(p[3])),
    ('POST', ('api', 'reports', 'telegram'), lambda p, b, q: telegram(b)),
]
PAGES = {'/reports': 'reports.html'}
NAV = {'Отчёты': '/reports'}
