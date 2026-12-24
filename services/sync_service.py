"""
Обмен с сервером приложения.

Наверх уходит копия того, что клиент видит в приложении: клиенты,
машины, история визитов, шины на хранении и загрузка цеха. Вниз
спускаются заявки «привезите мой комплект к дате» и выплаты зарплаты,
которые владелец отметил переводом на карту.

Записи здесь нет намеренно: она живёт на сервере в одном экземпляре,
и программа обращается к ней напрямую — см. services/booking_api.py.

Наряды, оплата, зарплата, смены, прайс, печать — интернета не касаются
вообще и продолжают работать, даже когда связи нет неделю.

Пропала связь — обмен просто не удался, ошибка ушла в журнал, программа
работает дальше. Связь вернулась — накопленное уходит наверх. Заявка
висит на сервере, пока цех её не подтвердит: лучше повторить дважды,
чем потерять один раз.
"""
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from logger import log
from utils import get_moscow_time, as_naive

URL_KEY = 'sync_server_url'
KEY_KEY = 'sync_server_key'
ENABLED_KEY = 'sync_enabled'
LAST_OK_KEY = 'sync_last_success'

# Сколько ждать ответа. Больше — и обмен подвиснет вместе с интерфейсом,
# если сервер отвечает медленно
TIMEOUT_SECONDS = 20

# Как часто выходить на связь. Раз в десять минут: здесь ездят копии —
# клиенты, машины, визиты, хранение, — и отстать на десять минут им
# нечем повредить. Записи этим обменом не идут: за ними программа
# ходит на сервер в тот же миг, когда приёмщик сохраняет, иначе цех
# и приложение разошлись бы в том, какое время свободно
INTERVAL_MINUTES = 10

# Насколько назад отдавать историю визитов при первом обмене
HISTORY_DAYS = 730

# Куда стучаться с кодом подключения, если адрес сервера ещё не задан.
# Код из 8 цифр выдают в дашборде («Заказчики» или «Точки»), по нему
# сервер сам отдаёт ключ обмена — вписывать его руками не нужно
# Адрес «Заезда» (01.12.2026): setup.ДОМЕН есть на сервере всегда, там же
# страница ввода кода. Подключённые раньше точки хранят свой адрес в
# настройках — их это не касается
DEFAULT_URL = 'https://setup.zaezd.app'


class SyncError(Exception):
    pass


def _people_of(order):
    """Чья машина: мастера шиномонтажа и мойщики — номерами через запятую."""
    from services.salary_service import ids_of
    people = ids_of(order.employee_ids)
    people += [n for n in ids_of(order.wash_employee_ids) if n not in people]
    return ','.join(str(n) for n in people)


PAYOUTS_LOCK = threading.Lock()


class SyncService:
    def __init__(self, db):
        self.db = db

    # ------------------------------------------------------------------
    # Настройки
    # ------------------------------------------------------------------

    def _settings(self):
        from services.settings_service import SettingsService
        return SettingsService(self.db)

    def get_url(self):
        return (self._settings().get(URL_KEY, '') or '').strip().rstrip('/')

    def get_key(self):
        return (self._settings().get(KEY_KEY, '') or '').strip()

    def is_enabled(self):
        from config import offline_test_mode
        if offline_test_mode():
            return False
        settings = self._settings()
        return (settings.get(ENABLED_KEY, '0') == '1'
                and bool(self.get_url()) and bool(self.get_key()))

    def save_settings(self, url, key, enabled):
        settings = self._settings()
        settings.set(URL_KEY, (url or '').strip().rstrip('/'), commit=False)
        settings.set(KEY_KEY, (key or '').strip(), commit=False)
        settings.set(ENABLED_KEY, '1' if enabled else '0')

    def last_success(self):
        raw = self._settings().get(LAST_OK_KEY, '') or ''
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None

    # ------------------------------------------------------------------
    # Запросы
    # ------------------------------------------------------------------

    def _call(self, method, path, payload=None, raw=False, timeout=TIMEOUT_SECONDS):
        from config import offline_test_mode
        if offline_test_mode():
            raise SyncError('Тестовый режим без связи')
        url = self.get_url()
        if not url:
            raise SyncError('Не задан адрес сервера')

        request = urllib.request.Request(
            f'{url}{path}',
            data=json.dumps(payload, ensure_ascii=False, default=_encode).encode('utf-8')
            if payload is not None else None,
            headers={
                'Content-Type': 'application/json',
                'X-Sync-Key': self.get_key(),
            },
            method=method)

        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
                from services import updater
                updater.heard(response.headers.get('X-Program'))
                # raw — файл (снимок машины), а не ответ JSON
                return body if raw else json.loads(body.decode('utf-8'))
        except urllib.error.HTTPError as e:
            detail = ''
            try:
                detail = json.loads(e.read().decode('utf-8')).get('detail', '')
            except Exception:
                pass
            raise SyncError(f'Сервер отклонил запрос: {detail or e}')
        except urllib.error.URLError as e:
            raise SyncError(f'Нет связи с сервером: {e.reason}')
        except Exception as e:
            raise SyncError(f'Ошибка обмена: {e}')

    def connect_by_code(self, code, url=None):
        """
        Подключить точку по коду из дашборда: сервер отдаёт ключ обмена,
        программа сохраняет его и включает обмен. Код срабатывает один
        раз. Возвращает, чья это точка и куда идти в дашборд.
        """
        from config import offline_test_mode
        if offline_test_mode():
            raise SyncError('Тестовый режим без связи')
        url = (url or self.get_url() or DEFAULT_URL).strip().rstrip('/')
        digits = ''.join(ch for ch in (code or '') if ch.isdigit())
        if len(digits) != 8:
            raise SyncError('В коде 8 цифр')

        request = urllib.request.Request(
            f'{url}/connect',
            data=json.dumps({'code': digits}).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST')
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
                answer = json.loads(response.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            detail = ''
            try:
                detail = json.loads(e.read().decode('utf-8')).get('detail', '')
            except Exception:
                pass
            raise SyncError(detail or f'Сервер отказал: {e.code}')
        except urllib.error.URLError as e:
            raise SyncError(f'Нет связи с сервером: {e.reason}')
        except Exception as e:
            raise SyncError(f'Не получилось подключиться: {e}')

        key = answer.pop('key', '')
        if not key:
            raise SyncError('Сервер не прислал ключ обмена')
        self.save_settings(url, key, True)
        log.info(f"Точка подключена по коду: {answer.get('account')} — {answer.get('shop')}")
        return answer

    # ------------------------------------------------------------------
    # Кабинет мастера: «Начал» / «Готово» и ответы клиентов
    # ------------------------------------------------------------------

    def master_exchange(self):
        """
        Забрать, что нажали мастера на телефонах и что ответили клиенты
        на их предложения. Применяет сам: начинает и заканчивает работу,
        ставит согласованные услуги в наряд.

        Возвращает {'changed': наряды изменились, 'notes': [(заголовок,
        текст)]} — что сказать приёмщику окном.
        """
        from models import WorkOrder
        from services.order_service import OrderService
        from services.shift_service import ShiftService

        # Без открытой смены наряд не меняется (правило владельца
        # 27.10.2026): нажатия и ответы ждут на сервере, пока смену откроют
        if ShiftService(self.db).get_current_shift() is None:
            return {'changed': False, 'orders': set(), 'notes': []}

        orders = OrderService(self.db)
        changed = False
        touched = set()
        notes = []

        for event in self._call('GET', '/sync/master-events').get('events', []):
            order = self.db.query(WorkOrder).filter(
                WorkOrder.id == event.get('order_local_id')).first()
            try:
                if order is not None and order.status != 'paid':
                    if event.get('kind') == 'start' and order.started_at is None:
                        orders.start_work(order.id)
                        changed = True
                        touched.add(order.id)
                    elif event.get('kind') == 'done' and order.finished_at is None:
                        if order.started_at is None:
                            orders.start_work(order.id)
                        orders.finish_work(order.id)
                        if event.get('told') and order.client_told_at is None:
                            order.client_told_at = get_moscow_time()
                            self.db.commit()
                        changed = True
                        touched.add(order.id)
            except Exception as e:
                self.db.rollback()
                log.warning(f"Нажатие мастера по наряду №{event.get('order_local_id')} "
                            f"не применилось: {e}")
            self._call('POST', f"/sync/master-events/{event['id']}/done", {})

        for offer in self._call('GET', '/sync/offers').get('offers', []):
            note = self._apply_offer(offer, orders)
            if note:
                notes.append(note)
                if offer.get('state') == 'yes' and offer.get('kind') == 'answer':
                    changed = True
                    touched.add(offer.get('order_local_id'))
            self._call('POST', f"/sync/offers/{offer['id']}/taken", {})

        for note in self._chat_notes():
            text = '\n'.join(note.get('texts') or [])
            notes.append(('Клиент пишет', f"{note.get('license_plate')} · наряд №{note.get('order_local_id')}\n\n"
                                          f"{text}\n\nОтветить можно с телефона или позвонить клиенту"))
        return {'changed': changed, 'orders': touched, 'notes': notes}

    def _chat_notes(self):
        """Клиент написал на странице наряда, а с телефона не прочитали (03.12.2026)."""
        from models import Employee
        if self.db.query(Employee).filter(Employee.can_orders.is_(True)).first() is None:
            return []
        try:
            return self._call('GET', '/sync/chat-notes').get('notes') or []
        except SyncError as e:
            log.warning(f'Сообщения клиентов не получены: {e}')
            return []

    def _apply_offer(self, offer, orders):
        """Согласие — услуги в наряд; остальное — что сказать приёмщику."""
        from models import WorkOrder

        who = offer.get('client_name') or 'Клиент'
        phone = offer.get('client_phone') or ''
        plate = offer.get('license_plate') or ''
        master = offer.get('author') or 'мастер'
        what = ', '.join(f"{item['name']} — {int(item['price'])} ₽" for item in offer.get('items', []))
        head = f"{plate} · наряд №{offer.get('order_local_id')}"

        offered = f"{head}\nМастер {master} предложил: {what}"
        if offer.get('kind') == 'silent':
            return ('Клиент молчит',
                    f"{offered}\n{who} 10 минут не отвечает.\n\nПозвоните: {phone}")
        if offer.get('state') == 'call':
            return ('Клиент просит позвонить',
                    f"{offered}\n{who} просит позвонить.\n\nТелефон: {phone}")
        if offer.get('state') == 'no':
            return ('Клиент отказался', f"{offered}\n{who} отказался.")
        if offer.get('state') != 'yes':
            return None

        order = self.db.query(WorkOrder).filter(
            WorkOrder.id == offer.get('order_local_id')).first()
        added, failed = [], []
        for item in offer.get('items', []):
            if order is None or order.status == 'paid':
                failed.append(item['name'])
                continue
            try:
                orders.add_service_to_order(order.id, item['local_id'])
                added.append(item['name'])
            except Exception as e:
                self.db.rollback()
                failed.append(f"{item['name']} ({e})")
        text = f"{offered}\n{who} согласен."
        if added:
            text += "\n\nДобавлено в наряд: " + ', '.join(added)
        if failed:
            text += "\n\nДобавьте вручную: " + ', '.join(failed)
        return ('Клиент согласен', text)

    def test_connection(self):
        """Проверить адрес и ключ. Возвращает сводку с сервера."""
        return self._call('GET', '/sync/state')

    def master_link(self):
        """
        Ключ для QR, которым подключается телефон мастера.

        Адрес страницы собираем здесь: мы и так знаем, по какому адресу
        стучимся на сервер. Второе место, где хранится имя домена, —
        это второе место, где оно однажды разойдётся.
        """
        answer = self._call('POST', '/sync/master-link')
        return {
            'url': f"{self.get_url()}/m/k/{answer['link']}",
            'minutes': answer.get('minutes', 15),
        }

    # ------------------------------------------------------------------
    # Живая очередь: места по QR (docs/live_queue.md)
    # ------------------------------------------------------------------

    def live_exchange(self):
        """
        Забрать новые места по QR и отдать серверу, что с каждым: место,
        примерное время, вызов и пост. Возвращает, сколько мест пришло.

        Новые места сервер узнает своими только со следующего обмена —
        поэтому, если пришли новые, сразу выходим на связь ещё раз: иначе
        человек у въезда полминуты видел бы «передаём в шиномонтаж».
        """
        from services.live_queue_service import LiveQueueService

        queue = LiveQueueService(self.db)
        enabled = queue.live_queue_on()
        answer = self._call('POST', '/sync/live',
                            {'entries': queue.server_payload(), 'enabled': enabled})
        added = queue.apply_server(answer)
        if added or queue.rejected:
            queue.apply_server(self._call('POST', '/sync/live', {
                'entries': queue.server_payload(), 'enabled': enabled,
                'rejected': queue.rejected}))
        return added

    # ------------------------------------------------------------------
    # Календарь задач и контрагенты (docs/calendar.md)
    # ------------------------------------------------------------------

    TASKS_SINCE_KEY = 'tasks_sync_since'

    def tasks_exchange(self):
        """
        Отдать серверу задачи и контрагентов, поправленных в цеху, и забрать
        поправленные в дашборде. Идёт вместе с живой очередью: задача,
        поставленная владельцем из дома, должна появиться в цеху сразу.
        Возвращает, сколько строк пришло с сервера.
        """
        from services.calendar_service import CalendarService

        calendar = CalendarService(self.db)
        tasks, parties = calendar.unsent()
        since = self._settings().get(self.TASKS_SINCE_KEY, '') or None
        answer = self._call('POST', '/sync/tasks', {
            'since': since,
            'tasks': [calendar.task_payload(t) for t in tasks],
            'counterparties': [calendar.counterparty_payload(c) for c in parties],
        })
        changed = calendar.apply_server(answer, tasks, parties)
        if answer.get('now'):
            self._settings().set(self.TASKS_SINCE_KEY, answer['now'])
        return changed

    # Снимок склада уходит, только когда поменялся — держим отпечаток
    # последнего отправленного (на время работы программы)
    _stock_sent = None

    def stock_exchange(self):
        """Остатки для дашборда (docs/stock.md): полный снимок, когда поменялся."""
        from services.stock_service import StockService
        stock = StockService(self.db)
        snapshot = stock.snapshot()
        mark = stock.fingerprint(snapshot)
        if mark == SyncService._stock_sent:
            return False
        self._call('POST', '/sync/stock', snapshot)
        SyncService._stock_sent = mark
        return True

    # --- Машина с телефона (docs/order_photo.md) -----------------------

    def arrivals(self):
        return self._call('GET', '/sync/arrivals').get('arrivals') or []

    def arrival_photo(self, arrival_id):
        return self._call('GET', f'/sync/arrivals/{int(arrival_id)}/photo', raw=True)

    def arrival_done(self, arrival_id, order_local_id=None):
        return self._call('POST', f'/sync/arrivals/{int(arrival_id)}/done',
                          {'order_local_id': order_local_id})

    def order_photos(self, order_local_id):
        """Что мастера прислали по этому наряду."""
        return self._call('GET', f'/sync/photos?order_local_id={order_local_id}')

    # --- Фото колёс при сдаче на хранение (29.11.2026) -----------------

    def storage_photos(self, storage_id):
        """Снимки колёс комплекта: {enabled, photos: [...]}."""
        return self._call('GET', f'/sync/storage-photos?local_id={int(storage_id)}')

    def storage_photo_file(self, photo_id):
        return self._call('GET', f'/sync/storage-photos/{int(photo_id)}/file', raw=True)

    def tell_ready(self, order):
        """
        Сказать клиенту, что машина готова.

        Идёт сразу, отдельным запросом, а не ждёт обмена: человек ждёт
        машину сейчас, и сообщение через десять минут он прочтёт уже
        у ворот.

        Возвращает (получилось, чем сказали или почему нет). Не
        получилось — это не ошибка программы, а повод снять трубку:
        у клиента может не быть ни Телеграма, ни кабинета.
        """
        if not self.is_enabled():
            return False, 'Обмен с сервером не настроен — позвоните клиенту'

        client = getattr(order, 'client', None)
        phone = getattr(client, 'phone', None) if client else None
        try:
            # Без телефона тоже спрашиваем: клиент мог открыть страницу
            # наряда по ссылке с телефона сотрудника (03.12.2026)
            answer = self._call('POST', '/sync/ready', {
                'client_phone': phone,
                'license_plate': getattr(order.car, 'license_plate', None),
                'order_local_id': order.id,
            })
        except SyncError as e:
            return False, str(e) if phone else 'У клиента не записан телефон'

        if answer.get('sent'):
            return True, answer.get('channel') or ''
        return False, answer.get('reason') or 'Не доставлено'

    # ------------------------------------------------------------------
    # Наверх
    # ------------------------------------------------------------------

    def collect_push(self, changed_since=None):
        """
        Собрать то, что уходит наверх.

        changed_since — отметка сервера: наряды до неё у него уже есть.
        Без неё отдаём всю историю: сервер либо новый, либо его подняли
        заново из пустой базы.
        """
        from models import Client, Car, Employee, Shift

        clients = [{'local_id': row.id, 'phone': row.phone, 'name': row.name,
                    'phone2': getattr(row, 'phone2', None)}
                   for row in self.db.query(Client).all()]

        cars = [{'local_id': row.id,
                 'license_plate': row.license_plate,
                 'client_local_id': row.client_id,
                 'vehicle_type': row.vehicle_type,
                 'wheel_diameter': row.wheel_diameter,
                 'wheels_assembled': row.wheels_assembled}
                for row in self.db.query(Car).all()]

        employees = [{'local_id': row.id,
                      'name': row.name,
                      'salary_percent': row.salary_percent,
                      'wash_percent': getattr(row, 'wash_percent', None),
                      'is_active': bool(row.is_active),
                      # Кабинет мастера: пусто — ПИН снят, телефон выйдет
                      'pin_hash': getattr(row, 'phone_pin_hash', None) or '',
                      'can_partners': bool(getattr(row, 'can_partners', False)),
                      'can_orders': bool(getattr(row, 'can_orders', False)),
                      'calendar_access': int(getattr(row, 'calendar_access', 0) or 0)}
                     for row in self.db.query(Employee).all()]

        # Касса: у открытой смены «должно быть» — текущий остаток
        from services.cash_service import CashService
        cash = CashService(self.db)
        try:
            cash.refresh_expected()
        except Exception as e:
            self.db.rollback()
            log.warning(f"Остаток кассы не посчитан: {e}")

        shifts = [{'local_id': row.id,
                   'started_at': as_naive(row.start_time),
                   'ended_at': as_naive(row.end_time),
                   'status': row.status,
                   'open_posts': row.open_posts,
                   'total_salary': row.total_salary or 0.0,
                   'cash_start': row.cash_start,
                   'cash_expected': row.cash_expected,
                   'cash_counted': row.cash_counted,
                   'cash_diff': row.cash_diff,
                   'cash_diff_reason': row.cash_diff_reason}
                  for row in self._recent_shifts(changed_since)]

        return {
            'clients': clients,
            'cars': cars,
            'visits': self._collect_visits(changed_since),
            'employees': employees,
            'shifts': shifts,
            'payouts': self._collect_payouts(changed_since),
            'cash_orders': cash.payload(changed_since),
            'storage': self._collect_storage(),
            'queue': self._collect_queue(),
            # Прайс — мастер предлагает клиенту работу по этим ценам
            'services': self._collect_services(),
            'settings': self._collect_settings(),
            'settings_changed_at': self._settings_changed_at(),
        }

    def _class_list(self, direction):
        from services import vehicle_classes
        rows = (vehicle_classes.public_wash(self.db) if direction == 'wash'
                else [{'key': r['key'], 'title': r['title']} for r in vehicle_classes.classes(self.db)])
        return json.dumps(rows, ensure_ascii=False)

    def _collect_services(self):
        """
        Прайс для кабинета мастера: цены по радиусам и классам мойки.
        Какую взять, сервер решит по наряду. Скидки цех применит сам,
        когда услуга встанет в наряд.
        """
        from models import Service
        from services import vehicle_classes

        # Строки прайса другого режима классов («Раздельные / Общие») ждут своего часа
        shown = set(vehicle_classes.keys(self.db, 'tire')) | {'all', None, ''}
        wash = vehicle_classes.keys(self.db, 'wash')

        result = []
        for row in self.db.query(Service).filter(Service.is_active == True).all():  # noqa: E712
            if row.vehicle_type not in shown:
                continue
            prices = {}
            for size in range(13, 25):
                value = getattr(row, f'price_r{size}', None)
                if value:
                    prices[f'R{size}'] = float(value)
            for kind in wash:
                value = row.wash_price(kind)
                if value:
                    prices[kind] = float(value)
            result.append({'local_id': row.id, 'name': row.name,
                           'direction': getattr(row, 'direction', None) or 'tire',
                           'prices': prices,
                           'editable': bool(getattr(row, 'editable_price', False))})
        return result

    def _collect_payouts(self, changed_since):
        """
        Выданная зарплата.

        Отдаём и те выплаты, что пришли из дашборда: сервер по local_id
        поймёт, что его же запись доехала до цеха и учтена.
        """
        from models import SalaryPayout

        query = self.db.query(SalaryPayout)
        if changed_since is not None:
            # Отменённую позже — тоже: серверу надо её убрать
            query = query.filter((SalaryPayout.paid_at >= changed_since)
                                 | (SalaryPayout.cancelled_at >= changed_since))

        return [{'local_id': row.id,
                 'employee_local_id': row.employee_id,
                 'amount': row.amount or 0.0,
                 'method': row.method,
                 'paid_at': as_naive(row.paid_at),
                 'comment': row.comment,
                 'is_advance': bool(row.is_advance),
                 'source': row.source,
                 'server_id': row.server_id,
                 'cancelled': row.cancelled_at is not None}
                for row in query.all()]

    def _recent_shifts(self, changed_since):
        """Смены, которые могли измениться: открытые и свежезакрытые."""
        from models import Shift

        query = self.db.query(Shift)
        if changed_since is not None:
            # Открытую смену шлём всегда: её итог растёт с каждой оплатой
            query = query.filter(
                (Shift.status == 'open') |
                (Shift.start_time >= changed_since - timedelta(days=2)))
        return query.all()

    def _collect_visits(self, changed_since=None):
        """
        Оплаченные наряды: для кабинета клиента и для дашборда владельца.

        Клиенту из этого покажут дату, услуги и рекомендации. Владельцу —
        ещё и деньги, расходники и начисления. Наряд один, поэтому и
        строка одна: две — «для клиента» и «для владельца» — разошлись бы
        после первого возврата.

        Уходят только наряды, изменившиеся после changed_since. Менять
        оплаченный наряд можно ровно тремя способами — возврат, сторно,
        удаление, — и каждый оставляет свою отметку времени.
        """
        from models import WorkOrder, SalaryTransaction
        from services.order_service import OrderService

        since = get_moscow_time() - timedelta(days=HISTORY_DAYS)
        query = self.db.query(WorkOrder).filter(
            WorkOrder.status == 'paid',
            WorkOrder.paid_at.isnot(None),
            WorkOrder.paid_at >= since)

        orders = query.all()

        service = OrderService(self.db)
        visits = []
        for order in orders:
            changed_at = _changed_at(order)

            if changed_since is not None and changed_at is not None \
                    and changed_at < changed_since:
                continue

            try:
                items = service.get_order_items(order.id)
                services = '\n'.join(
                    f"{item.service.name}"
                    + (f" x{item.quantity}" if item.quantity > 1 else '')
                    for item in items if item.service)
                lines = [{
                    'local_id': item.id,
                    'service_name': item.service.name if item.service else '—',
                    'quantity': item.quantity or 1,
                    'unit_price': service.item_unit_price(item),
                    'discount_percent': item.discount_percent or 0,
                    # Для «Контроля» на дашборде: работа партнёра — не по прайсу
                    'list_price': None if item.partner_task_uid else item.list_price,
                    'price': item.price,
                    'total': service.item_total(item),
                    'consumable_cost': service.item_consumables(item),
                    'comment': item.comment,
                    # Основная услуга или допродажа. Запоминаем, чем она
                    # была в день продажи: разметят прайс иначе — прошлые
                    # наряды от этого меняться не должны
                    'is_extra': bool(item.service.is_extra) if item.service else False,

                    # Товар или работа. Снимок с позиции наряда, а не
                    # взгляд в прайс: позицию могли переделать после
                    'is_goods': bool(getattr(item, 'is_goods', False)),

                    # Шиномонтаж или мойка — дашборд мойки считает по
                    # строкам; у мойки — кто делал
                    'direction': getattr(item, 'direction', None) or 'tire',
                    'employee_local_id': getattr(item, 'employee_id', None),
                } for item in items]
            except Exception as e:
                log.warning(f"Наряд №{order.id} не попал в обмен: {e}")
                continue

            # Начисление человеку — по направлениям: дашборд мойки
            # считает зарплату мойки отдельно
            from services.salary_service import by_direction
            accruals = [{
                'employee_local_id': row.employee_id,
                'amount': part,
                'direction': direction,
                'accrued_at': as_naive(row.transaction_date),
            } for row, parts in by_direction(self.db.query(SalaryTransaction).filter(
                SalaryTransaction.work_order_id == order.id).order_by(SalaryTransaction.id).all())
                for direction, part in parts.items()]

            visits.append({
                'local_id': order.id,
                'client_local_id': order.client_id,
                'license_plate': order.car.license_plate if order.car else None,
                'visited_at': as_naive(order.paid_at),
                # Когда наряд создан — для дашборда: «10:12 → 11:05»
                'opened_at': as_naive(order.created_at),
                'total_amount': order.total_amount or 0.0,
                'services': services or None,
                'recommendations': order.recommendations,
                'is_warranty': bool(getattr(order, 'is_warranty', False)),
                'ask_review': bool(getattr(order, 'ask_review', False)),
                'warranty_of_local_id': getattr(order, 'warranty_of_id', None),

                'changed_at': as_naive(changed_at),
                'shift_local_id': order.shift_id,
                'directions': getattr(order, 'directions', None) or 'tire',
                'wash_class': getattr(order, 'wash_class', None),
                'vehicle_type': order.vehicle_type,
                'wheel_diameter': order.wheel_diameter,
                'payment_method': order.payment_method,
                'cash_amount': order.cash_amount,
                # Свой способ оплаты (02.12.2026): название, комиссия банка, номер операции
                'pay_name': getattr(order, 'pay_name', None),
                'pay_fee': getattr(order, 'pay_fee', None),
                'pay_ref': getattr(order, 'pay_ref', None),
                'pay_parts': [{'name': p['name'], 'kind': p.get('kind') or 'card',
                               'amount': float(p.get('amount') or 0), 'fee': float(p.get('fee') or 0)}
                              for p in order.parts] or None,
                'deposit_amount': getattr(order, 'deposit_amount', None),
                'consumables_amount': order.consumables_amount or 0.0,
                'salary_base': order.salary_base or 0.0,
                'general_discount': order.general_discount or 0,
                'rim_discount': order.rim_discount or 0,
                'auto_discount': bool(order.auto_discount),
                'refunded_amount': order.refunded_amount or 0.0,
                'refunded_at': as_naive(order.refunded_at),
                'refund_type': order.refund_type,
                'refund_reason': order.refund_reason,
                'is_deleted': bool(order.is_deleted),
                'planned_minutes': order.planned_minutes or 0,
                'started_at': as_naive(order.started_at),
                'finished_at': as_naive(order.finished_at),

                'items': lines,
                'accruals': accruals,
            })
        return visits

    def _collect_storage(self):
        from models import TireStorage, Car

        # И выданные за последние полгода: сервер узнаёт, что комплект
        # забрали, — иначе в кабинете он висел бы «на хранении» навсегда,
        # с напоминаниями о сроке (ревью 26.10.2026)
        from datetime import timedelta
        edge = get_moscow_time() - timedelta(days=183)
        rows = self.db.query(TireStorage).filter(
            (TireStorage.status == 'stored')
            | ((TireStorage.status != 'stored') & (TireStorage.released_date >= edge))).all()

        storage = []
        for row in rows:
            # У хранения свой номер машины строкой — владельца ищем по нему
            car = self.db.query(Car).filter(
                Car.license_plate == row.car_number).first()
            storage.append({
                'local_id': row.id,
                'client_local_id': self._storage_owner(row, car),
                # Телефон с приёмки: по нему комплект найдёт кабинет клиента
                'client_phone': row.client_phone or None,
                'license_plate': row.car_number,
                'storage_type': row.storage_type,
                'wheel_type': row.wheel_type,
                'diameter': row.diameter,
                'brand': row.brand,
                'accepted_at': as_naive(row.accepted_date),
                'expires_at': as_naive(row.expires_at),
                'status': row.status,
                # «Приехало» — сервер скажет клиенту «колёса приехали»
                'arrived_at': as_naive(row.arrived_at) if row.delivery_state == 'arrived' else None,
                # Когда выдали: сервер держит фото колёс ещё 3 месяца после
                'released_at': as_naive(row.released_date) if row.status != 'stored' else None,
            })
        return storage

    def _storage_owner(self, row, car):
        """
        Чей комплект (04.12.2026): телефон с приёмки, выбранный клиент,
        владелец машины, клиент её последнего наряда.
        """
        from models import Client, WorkOrder
        if row.client_phone:
            found = self.db.query(Client.id).filter(Client.phone == row.client_phone).first()
            return found[0] if found else None
        if row.client_id:
            return row.client_id
        if car is None:
            return None
        if car.client_id:
            return car.client_id
        last = self.db.query(WorkOrder.client_id).join(Client, Client.id == WorkOrder.client_id).filter(
            WorkOrder.car_id == car.id, WorkOrder.is_deleted.isnot(True),
            Client.phone.isnot(None), Client.phone != '').order_by(WorkOrder.id.desc()).first()
        return last[0] if last else None

    def _collect_queue(self):
        """
        Что сейчас в цеху.

        Считаем по нарядам: начатые и незакрытые — в работе, сохранённые
        но не начатые — ждут. Прогноз освобождения даём только когда
        есть за что зацепиться, иначе лучше промолчать.
        """
        from models import WorkOrder
        from services.shift_service import ShiftService

        shift = ShiftService(self.db).get_current_shift()
        if shift is None:
            return {'cars_in_work': 0, 'cars_waiting': 0, 'open_posts': 0,
                    'free_in_minutes': None, 'shift_is_open': False}

        in_work = self.db.query(WorkOrder).filter(
            WorkOrder.status != 'paid',
            WorkOrder.started_at.isnot(None),
            WorkOrder.finished_at.is_(None)).all()

        waiting_orders = self.db.query(WorkOrder).filter(
            WorkOrder.status != 'paid',
            WorkOrder.started_at.is_(None)).all()
        waiting = len(waiting_orders)

        posts = shift.open_posts or 1
        if not self._no_posts():
            # Закрытый сегодня пост (заболел, ремонт) не считаем
            from services.live_queue_service import LiveQueueService
            posts = LiveQueueService(self.db).posts_working()
        free_in = None
        if len(in_work) >= posts and in_work:
            # Ближайший освободится, когда закончится самый ранний наряд
            now = get_moscow_time()
            remaining = []
            for order in in_work:
                planned = order.planned_minutes or 0
                started = as_naive(order.started_at)
                spent = (now - started).total_seconds() / 60 if started else 0
                remaining.append(max(0, planned - spent))
            free_in = int(min(remaining)) if remaining else None
        elif len(in_work) < posts:
            free_in = 0
        # Без постов «ближайший пост освободится через…» обещать нечего
        if self._no_posts():
            free_in = None

        return {
            'cars_in_work': len(in_work),
            'cars_waiting': waiting,
            'open_posts': posts,
            'free_in_minutes': free_in,
            'shift_is_open': True,

            # Сами машины, а не только их число. Нужны мастеру: он
            # открывает страницу на телефоне и тыкает в свою машину,
            # вместо того чтобы набирать госномер пальцем в перчатке
            'cars': self._open_cars(in_work, waiting_orders + self._finished()),
        }

    def _finished(self):
        """Законченные и ещё не оплаченные: с телефона их ведут до расчёта."""
        from models import WorkOrder
        since = as_naive(get_moscow_time()) - timedelta(days=1)
        return [row for row in self.db.query(WorkOrder).filter(
            WorkOrder.status != 'paid', WorkOrder.started_at.isnot(None),
            WorkOrder.finished_at.isnot(None)).all() if as_naive(row.finished_at) >= since]

    def open_cars(self):
        """Машины в цеху — телефону сразу после команды (services/phone_desk.py)."""
        self.db.expire_all()
        return self._collect_queue().get('cars') or []

    @staticmethod
    def _open_cars(in_work, waiting_orders):
        cars = []
        for order, state in ([(row, 'work') for row in in_work]
                             + [(row, 'waiting') for row in waiting_orders]):
            plate = getattr(order.car, 'license_plate', None) if order.car else None
            if not plate:
                continue
            client = getattr(order, 'client', None)
            names = []
            for item in getattr(order, 'items', None) or []:
                service = getattr(item, 'service', None)
                name = getattr(service, 'name', None) or getattr(item, 'name', None)
                if name and name not in names:
                    names.append(name)
            cars.append({
                'local_id': order.id,
                'license_plate': plate,
                'state': state,
                'started_at': as_naive(order.started_at) if order.started_at else None,

                # Сколько ещё займёт работа — по этому видно, когда
                # освободится пост
                'planned_minutes': order.planned_minutes or 0,

                # Кабинет мастера: чьи это машины и что с ними делают
                'masters': _people_of(order),
                'client_name': getattr(client, 'name', None),
                'wheel_diameter': order.wheel_diameter,
                'wash_class': order.wash_class or getattr(order.car, 'wash_class', None),
                'directions': order.directions,
                'services': '\n'.join(names[:8]),
                'post': order.post_number,
                'finished_at': as_naive(order.finished_at) if order.finished_at else None,
                'told_at': as_naive(order.client_told_at) if order.client_told_at else None,
            })
        return cars

    def _no_posts(self):
        from services.live_queue_service import LiveQueueService
        return LiveQueueService(self.db).no_posts()

    def _posts_limits(self):
        from services.wash_timing import booking_limits
        limits = booking_limits(self.db)
        return json.dumps(limits) if limits else ''

    def _live_queue_on(self):
        """Живой очереди нет (02.12.2026): сервер прячет «Я на месте» и место по QR."""
        from services.live_queue_service import LiveQueueService
        return LiveQueueService.live_queue_on()

    def _collect_settings(self):
        """Настройки, по которым приложение должно считать так же, как цех."""
        from services.settings_service import SettingsService
        from services.company_service import get_company

        settings = SettingsService(self.db)
        company = get_company(self.db)

        from services.telegram_service import TelegramService
        from services import telegram_outbox

        from services import directions as _directions
        from services.deposit_service import DepositService
        telegram = TelegramService(self.db)
        chats = ','.join(r.chat_id for r in telegram.get_active_recipients())

        return {
            'booking_minutes_assembled': settings.get('booking_minutes_assembled'),
            'booking_minutes_tires': settings.get('booking_minutes_tires'),
            'booking_minutes_unknown': settings.get('booking_minutes_unknown'),
            'booking_slot_step': settings.get('booking_slot_step'),
            'booking_lead_hours': settings.get('booking_lead_hours') or '2',
            # Классы машин — свои у точки (03.12.2026): запись на мойку и кабинет
            # мастера показывают их названия
            'wash_classes': self._class_list('wash'), 'tire_classes': self._class_list('tire'),
            'booking_opens_at': settings.get('booking_opens_at'),
            'booking_closes_at': settings.get('booking_closes_at'),

            # Постов под запись на дни, которые приёмщик не настраивал
            # отдельно. Кабинет должен обещать столько же, сколько цех
            'booking_posts': settings.get('booking_posts'),

            # Чем клиент подтверждает номер при первом входе в кабинет.
            # Ключи задаёт владелец здесь, в программе: менять их должен
            # он, а не тот, у кого есть доступ к серверу
            'call_provider': settings.get('call_provider'),
            'call_token': settings.get('call_token'),
            'sms_provider': settings.get('sms_provider'),
            'sms_key': settings.get('sms_key'),
            'sms_sender': settings.get('sms_sender'),

            # По этим числам сервер сам предупреждает владельцев: что
            # заканчивается хранение и что пора переобуваться. Считать
            # их должен цех — сроки и сезон у каждого свои
            'booking_enabled': settings.get('booking_enabled'),
            # Запись «по сезону» (02.12.2026): вне сезона сервер её не принимает
            'booking_season': settings.get('booking_season') or '0',
            'live_queue_autumn_from': settings.get('live_queue_autumn_from') or '01.10',
            'live_queue_spring_from': settings.get('live_queue_spring_from') or '01.04',
            'live_queue_season_days': settings.get('live_queue_season_days') or '45',
            # Посты и живая очередь на сезон: выключено — по QR не встать,
            # «Я на месте» в кабинете не показывается
            'live_queue_enabled': '1' if self._live_queue_on() else '0',
            # Мойка включена — в дашборде календарь с переключателем
            'direction_wash': settings.get('direction_wash'),
            # Шиномонтаж выключен — в «Доступе» дашборда нет «Хранения шин»
            'direction_tire': settings.get('direction_tire'),
            # Магазин — третья кнопка направлений в дашборде
            'direction_shop': settings.get('direction_shop'),
            'stock_enabled': settings.get('stock_enabled'),
            # Сколько денег заказчиков лежит на депозитах — для «Аналитики» дашборда
            'deposit_total': str(round(sum(DepositService(self.db).balances().values()), 2)),
            # Видят ли мастера свой заработок в кабинете на телефоне
            'master_salary_visible': settings.get('master_salary_visible') or '0',
            # Без постов запись — «N машин в час» (решение 28.10.2026)
            'booking_mode': 'hourly' if self._no_posts() else 'posts',
            # Наряд по фото: телефон предлагает только включённые направления
            'arrival_photo_tire': '1' if _directions.photo_on(self.db, 'tire') else '0',
            'arrival_photo_wash': '1' if _directions.photo_on(self.db, 'wash') else '0',
            # Фото колёс при сдаче на хранение и показ клиенту (29.11.2026)
            'storage_photo_enabled': '1' if settings.get('storage_photo_enabled', '0') == '1' else '0',
            'storage_photo_client': '1' if settings.get('storage_photo_client', '0') == '1' else '0',
            'wash_booking_enabled': settings.get('wash_booking_enabled'),
            'wash_booking_posts': settings.get('wash_booking_posts'),
            # Закрыли пост — клиентам меньше окон (03.12.2026)
            'posts_limits': self._posts_limits(),
            'wash_booking_opens_at': settings.get('wash_booking_opens_at'),
            'wash_booking_closes_at': settings.get('wash_booking_closes_at'),
            'wash_booking_slot_step': settings.get('wash_booking_slot_step'),
            'wash_booking_minutes': settings.get('wash_booking_minutes'),
            'storage_warn_days': settings.get('storage_warn_days'),
            'storage_lead_days': settings.get('storage_lead_days'),
            'season_autumn_at': settings.get('season_autumn_at'),
            'season_spring_at': settings.get('season_spring_at'),
            'season_reminders_enabled': settings.get('season_reminders_enabled'),

            'shop_name': company.name,
            'shop_phone': company.phone,
            'shop_address': company.address,

            # Бот и получатели — те же, что для сводки по смене. Иначе
            # настраивать Telegram пришлось бы дважды, в программе и на
            # сервере, и они бы разъехались
            'telegram_token': telegram.get_token(),
            'telegram_chats': chats,
            # Склад и покраска могут уходить не всем: водителю — склад,
            # маляру — покраска. Пусто — тем же, что сводка по смене
            'telegram_chats_storage': telegram_outbox.chats_for_server(self.db, 'storage'),
            'telegram_chats_paint': telegram_outbox.chats_for_server(self.db, 'paint'),
            'telegram_chats_digest': telegram_outbox.chats_for_server(self.db, 'digest'),
            'telegram_chats_task': telegram_outbox.chats_for_server(self.db, 'task'),
            # Ник → чат тех, кто писал боту: задачу из дашборда с
            # контрагентом сервер шлёт и ему лично
            'telegram_usernames': json.dumps(telegram.usernames(), ensure_ascii=False,
                                             sort_keys=True),
            'task_digest_enabled': settings.get('task_digest_enabled'),
            'task_digest_morning': settings.get('task_digest_morning'),
            'task_digest_evening': settings.get('task_digest_evening'),

            # Калькулятор покраски: кабинет должен считать ровно так же,
            # как приёмщик. Строкой, а не отдельным запросом — состав
            # меняется редко, а лишний путь обмена это лишнее место,
            # где цены могут разъехаться
            'paint_config': self._paint_config(),
            **self._task_sections_settings(),
        }

    def _task_sections_settings(self):
        """
        Разделы задач и кому уходят задачи каждого (решение 30.10.2026):
        дашборд показывает те же разделы, а сервер шлёт задачу из дашборда
        тем же людям, что и цех.
        """
        from services import task_sections, telegram_outbox
        result = {'task_sections': task_sections.for_server(self.db)}
        for section in task_sections.load(self.db):
            kind = telegram_outbox.task_kind(section['key'])
            result[f'telegram_chats_{kind}'] = telegram_outbox.chats_for_server(self.db, kind)
        return result

    # Настройки, которые владелец меняет и из дашборда. Для них
    # смотрим, кто поставил позже; остальные цех задаёт один и
    # спорить о них не с кем
    SHARED_SETTINGS = ('booking_enabled', 'booking_posts',
                       'booking_opens_at', 'booking_closes_at')

    def _settings_changed_at(self):
        """Когда каждую из спорных настроек поменяли в цеху."""
        from services.settings_service import SettingsService

        settings = SettingsService(self.db)
        stamps = {}
        for key in self.SHARED_SETTINGS:
            when = settings.changed_at(key)
            if when is not None:
                stamps[key] = when.isoformat()
        return stamps

    def connect_bot(self, token):
        """Подключить бота организации на сервере прямо из программы (02.12.2026)."""
        answer = self._call('POST', '/sync/bot', {'token': token})
        self._adopt_org_bot(answer)
        return answer

    def disconnect_bot(self):
        answer = self._call('DELETE', '/sync/bot')
        self._adopt_org_bot(answer)
        return answer

    def _adopt_org_bot(self, pushed):
        """Бот организации на сервере — токен и кто ему писал (13.11.2026)."""
        if 'org_bot' not in (pushed or {}):
            return
        from services.telegram_service import TelegramService
        try:
            TelegramService(self.db).adopt_org_bot(pushed.get('org_bot'), pushed.get('telegram_people'))
        except Exception as e:
            self.db.rollback()
            log.warning(f"Бот организации не принят: {e}")

    def _adopt_brand(self, info):
        """Свой бренд партнёра (02.12.2026): значок окна и ярлык из логотипа."""
        if not isinstance(info, dict):
            return
        from services import brand_service
        try:
            if brand_service.adopt(self.db, info, lambda: self._call('GET', '/sync/brand-logo', raw=True)):
                brand_service.refresh_shortcut(self.db)
        except Exception as e:
            self.db.rollback()
            log.warning(f"Свой бренд не принят: {e}")

    def _adopt_call_usage(self, calls):
        """Сколько входов по звонку за месяц — для строки у ключа flashcall."""
        if not isinstance(calls, dict) or 'count' not in calls:
            return
        try:
            self._settings().set('call_usage', json.dumps(
                {key: calls.get(key) for key in ('month', 'count', 'sum')}, ensure_ascii=False))
        except Exception as e:
            self.db.rollback()
            log.debug(f"Расход звонков не сохранён: {e}")

    def _adopt_plan(self, plan):
        """Тариф организации (30.11.2026): что открыто в программе."""
        from services import tariff, directions
        try:
            changed = tariff.adopt(self.db, plan)
        except Exception as e:
            self.db.rollback()
            log.warning(f"Тариф не принят: {e}")
            return
        if changed and directions.ON_CHANGE is not None:
            # Открылось или закрылось — окно перерисовывает разделы
            try:
                directions.ON_CHANGE()
            except Exception:
                pass

    def _adopt_staff_reports(self, plan):
        """
        Кому из «Доступа» дашборда какие отчёты слать. Если среди них есть
        ник, чьего чата мы ещё не знаем, — спрашиваем бота, кто ему писал:
        человек мог нажать «Старт» уже после прошлого обмена.
        """
        if plan is None:
            return
        from services.telegram_service import TelegramService, STAFF_REPORTS_KEY
        value = json.dumps(plan if isinstance(plan, dict) else {}, ensure_ascii=False,
                           sort_keys=True)
        settings = self._settings()
        if (settings.get(STAFF_REPORTS_KEY, '') or '') != value:
            settings.set(STAFF_REPORTS_KEY, value)
        telegram = TelegramService(self.db)
        if telegram.get_token() and telegram.unknown_staff_nicks():
            try:
                telegram.fetch_people()
                self.db.commit()
            except Exception as e:
                log.warning(f"Не удалось спросить бота, кто ему писал: {e}")

    def _adopt_settings(self, rows):
        """
        Принять настройки, которые владелец поставил позже нас.

        Приходят в ответе на отправку: сервер сравнил время правки и
        вернул то, что новее нашего. Пишем с его меткой времени, иначе
        цех всегда оказывался бы прав последним.
        """
        if not rows:
            return 0

        from services.settings_service import SettingsService

        settings = SettingsService(self.db)
        taken = 0
        for row in rows:
            key = row.get('key')
            if key not in self.SHARED_SETTINGS:
                # Принимаем только то, что сами считаем спорным: сервер
                # не должен иметь возможности переписать цеху что угодно
                continue

            when = _decode_time(row.get('changed_at'))
            settings.adopt(key, row.get('value'), when or get_moscow_time(),
                           commit=False)
            taken += 1
            log.info(f"Настройка «{key}» принята из дашборда: {row.get('value')}")

        if taken:
            self.db.commit()
        return taken

    def _paint_config(self):
        from services.paint_service import PaintService

        try:
            return json.dumps(PaintService(self.db).config(),
                              ensure_ascii=False)
        except Exception as e:
            log.warning(f"Цены на покраску не ушли в обмен: {e}")
            return ''

    # ------------------------------------------------------------------
    # Вниз
    # ------------------------------------------------------------------

    def payouts_exchange(self):
        """
        Забрать выплаты из дашборда. Зовут двое: обычный обмен и открытый
        запрос к серверу (phone_desk) — он приносит выдачу сразу (владелец
        04.12.2026). Замок — чтобы вдвоём не записали одну выдачу дважды.
        """
        with PAYOUTS_LOCK:
            # corrections=1 — эта программа умеет принимать корректировки (25.12.2026)
            payouts = self._call('GET', '/sync/payouts?corrections=1')
            acks = self.apply_payouts(payouts)
            if acks['payouts']:
                self._call('POST', '/sync/payouts/ack', acks)
        return len(payouts)

    def deposits_exchange(self):
        """
        Депозиты заказчиков в дашборде (владелец 04.12.2026): проводим, что
        пополнили там, и отдаём новые движения. uid у движения один и тот же
        здесь и на сервере — дважды деньги не лягут.
        """
        from models import DepositMove
        from services.deposit_service import DepositService
        with PAYOUTS_LOCK:
            answer = self._call('GET', '/sync/deposits')
            service, refused = DepositService(self.db), []
            pending = answer.get('pending') or []
            for item in pending:
                reason = self._apply_deposit(service, item)
                if reason:
                    refused.append({'uid': item['uid'], 'reason': reason[:250]})
            query = self.db.query(DepositMove).order_by(DepositMove.id)
            fresh = DepositMove.id > (answer.get('last_id') or 0)
            # Базу подняли из копии или очистили — отдаём всё заново
            full = query.filter(~fresh).count() != (answer.get('count') or 0)
            rows = (query if full else query.filter(fresh)).all()
            if rows or refused or full:
                self._call('POST', '/sync/deposits', {'full': full, 'refused': refused, 'moves': [{
                    'uid': m.uid, 'counterparty_uid': m.counterparty_uid, 'local_id': m.id, 'kind': m.kind,
                    'amount': m.amount, 'method': m.method, 'text': service.describe(m),
                    'created_at': as_naive(m.created_at)} for m in rows]})
        return len(pending)

    def _apply_deposit(self, service, item):
        """Провести пополнение из дашборда. Возвращает причину отказа или None."""
        from models import DepositMove
        from models.calendar import Counterparty
        from models.cash import METHOD_NONCASH
        from services.deposit_service import DepositError
        if self.db.query(DepositMove).filter(DepositMove.uid == item['uid']).first():
            return None
        if self.db.query(Counterparty).filter(Counterparty.uid == item['counterparty_uid']).first() is None:
            self.tasks_exchange()       # заказчика завели в дашборде только что
        note = (item.get('text') or '').partition('(')[2].rpartition(')')[0]
        note = ' · '.join(x for x in (note, f"дашборд: {item.get('author') or 'владелец'}") if x)
        try:
            (service.withdraw if item['kind'] == 'withdraw' else service.topup)(
                item['counterparty_uid'], item['amount'], METHOD_NONCASH, note=note, move_uid=item['uid'])
        except DepositError as e:
            self.db.rollback()
            log.error(f'Депозит из дашборда не проведён: {e}')
            return str(e)
        return None

    def apply_payouts(self, payouts):
        """
        Принять выплаты, отмеченные владельцем в дашборде.

        Возвращает подтверждения. Пока цех не подтвердил, выплата
        остаётся на сервере и придёт снова: потерянная выплата — это
        деньги, которые человек получил, а программа об этом не знает.
        """
        from services.payout_service import PayoutService, PayoutError
        from models import SalaryPayout

        service = PayoutService(self.db)
        acks = {'payouts': []}

        for item in payouts:
            server_id = item.get('server_id')
            try:
                # Та же выплата могла прийти дважды — второй раз деньги
                # не выдаём, просто подтверждаем снова
                already = self.db.query(SalaryPayout).filter(
                    SalaryPayout.server_id == server_id).first()

                if already is None and item.get('method') == 'correction':
                    # Корректировка от владельца: знак как у выдачи (−500 = +500 сотруднику)
                    already = service.correct(
                        item['employee_local_id'], -float(item['amount']),
                        item.get('comment') or 'корректировка из дашборда',
                        source='dashboard', server_id=server_id)
                elif already is None:
                    already = service.pay(
                        item['employee_local_id'], item['amount'],
                        item.get('method', 'card'),
                        comment=item.get('comment'),
                        allow_advance=True,
                        source='dashboard',
                        server_id=server_id)

                acks['payouts'].append({'server_id': server_id,
                                        'local_id': already.id,
                                        'accepted': True})
            except (PayoutError, KeyError, TypeError) as e:
                self.db.rollback()
                log.error(f"Выплата с сервера не принята: {e}")
                acks['payouts'].append({'server_id': server_id,
                                        'accepted': False,
                                        'reason': str(e)[:200]})

        return acks

    def apply_pull(self, requests):
        """
        Принять заявки на комплекты. Возвращает подтверждения для сервера.

        Заявка остаётся на сервере, пока цех её не подтвердил: оборвалась
        связь посреди обмена — придёт снова. Лучше повторить дважды,
        чем потерять один раз.
        """
        acks = {'storage_requests': []}

        for item in requests:
            try:
                self._apply_storage_request(item)
                acks['storage_requests'].append(
                    {'server_id': item['server_id'], 'accepted': True})
            except Exception as e:
                self.db.rollback()
                log.error(f"Заявка на комплект не принята: {e}")
                acks['storage_requests'].append(
                    {'server_id': item['server_id'], 'accepted': False,
                     'reason': str(e)[:200]})

        return acks


    def _apply_storage_request(self, item):
        """
        Заявка «привезите комплект к дате».

        Своей таблицы под это нет, и заводить её ради одной строки
        незачем: пишем в комментарий комплекта — там кладовщик и смотрит.
        """
        from models import TireStorage

        if not item.get('storage_local_id'):
            raise ValueError('Заявка без номера комплекта')

        row = self.db.query(TireStorage).filter(
            TireStorage.id == item['storage_local_id']).first()
        if row is None:
            raise ValueError(f"Комплект №{item['storage_local_id']} не найден")

        when = _decode_time(item.get('requested_for'))
        note = (f"Клиент заказал через приложение на "
                f"{when:%d.%m.%Y %H:%M}" if when
                else 'Клиент отменил заявку через приложение')
        # Заказ со склада — комплект «едет», пока не нажмут «Приехало»
        if when:
            row.delivery_for = when
            row.delivery_state = 'ordered'
            row.arrived_at = None
        elif row.delivery_state == 'ordered':
            row.delivery_for = None
            row.delivery_state = None

        existing = (row.comments or '').strip()
        # Прошлые заявки не затираем: по ним видно, что человек уже
        # переносил дату, и это важно при разговоре
        row.comments = f"{existing}\n{note}".strip() if existing else note
        self.db.commit()

    # ------------------------------------------------------------------
    # Один проход обмена
    # ------------------------------------------------------------------

    def run_once(self):
        """
        Отдать своё, забрать чужое, подтвердить приём.

        Возвращает короткую сводку. Все ошибки — SyncError; вызывающий
        решает, показывать их человеку или только записать в журнал.
        """
        if not self.is_enabled():
            raise SyncError('Обмен выключен в настройках')

        # Спрашиваем сервер, что у него уже есть. Отметку держит он, а не
        # цех: сервер могли поднять заново из пустой базы, и своя отметка
        # врала бы, а история так и осталась бы с дырой
        changed_since = None
        try:
            state = self._call('GET', '/sync/state')
            changed_since = _decode_time(state.get('visits_changed_until'))
            if changed_since is not None:
                # Небольшой нахлёст: наряд могли оплатить ровно в тот миг,
                # когда прошлый обмен уже собрал данные
                changed_since -= timedelta(hours=1)
        except SyncError:
            # Не спросили — отдадим всё. Лишний трафик лучше пропажи
            pass

        pushed = self._call('POST', '/sync/push',
                            self.collect_push(changed_since))

        # Что владелец поменял из дашборда позже нас — принимаем сразу,
        # до остальной выкачки: по этим настройкам цех считает посты и
        # часы записи
        adopted = self._adopt_settings(pushed.get('from_server'))
        self._adopt_org_bot(pushed)
        self._adopt_staff_reports(pushed.get('staff_reports'))
        self._adopt_plan(pushed.get('plan'))
        self._adopt_brand(pushed.get('brand'))
        self._adopt_call_usage(pushed.get('calls'))

        requests = self._call('GET', '/sync/storage-requests')
        acks = self.apply_pull(requests)

        if acks['storage_requests']:
            self._call('POST', '/sync/storage-requests/ack', acks)

        # Выплаты, отмеченные владельцем на карту
        payouts = self.payouts_exchange()
        try:
            self.deposits_exchange()
        except SyncError as e:
            log.warning(f'Депозиты не отправлены: {e}')      # сервер ещё не обновили

        self._settings().set(LAST_OK_KEY, get_moscow_time().isoformat())

        return {
            'sent': pushed,
            'new_storage_requests': len(requests),
            'new_payouts': payouts,
            'settings_from_dashboard': adopted,
        }

    def run_in_background(self, on_done=None):
        """Обмен в отдельном потоке: интерфейс не должен замирать."""
        def worker():
            try:
                result = self.run_once()
                if on_done:
                    on_done(True, result)
            except SyncError as e:
                log.warning(f"Обмен не удался: {e}")
                if on_done:
                    on_done(False, str(e))
            except Exception as e:
                log.error(f"Обмен сорвался: {e}")
                if on_done:
                    on_done(False, str(e))

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread


def _changed_at(order):
    """
    Когда наряд последний раз менялся.

    Оплата, возврат, удаление — три события, после которых наряд
    выглядит иначе. Берём последнее из них: по нему сервер понимает,
    что строку надо обновить, а цех — что её пора дослать.
    """
    stamps = [as_naive(order.paid_at), as_naive(order.refunded_at),
              as_naive(order.deleted_at)]
    stamps = [item for item in stamps if item is not None]
    return max(stamps) if stamps else None


def _encode(value):
    """Даты в JSON — строкой ISO."""
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    raise TypeError(f'Не знаю, как отправить {type(value)}')


def _decode_time(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return as_naive(value)
    try:
        return as_naive(datetime.fromisoformat(str(value).replace('Z', '')))
    except ValueError:
        return None
