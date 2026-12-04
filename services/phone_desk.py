"""
Наряды с телефона — связь с сервером (решение владельца 03.12.2026,
docs/phone_orders.md).

Телефон сотрудника просит сервер, сервер держит просьбу, а этот поток
забирает её сразу: он не опрашивает сервер по расписанию, а ждёт ответа
на открытый запрос. Что именно сделать с нарядом, знает webui/phone_api.py.

Тем же запросом приходит и «машина с телефона», которую оформит приёмщик:
раньше её искали, только пока открыт раздел «Наряды».

И выдача зарплаты и депозиты из дашборда (владелец 04.12.2026): раньше они ждали
обмена до десяти минут. Поэтому запрос открыт всегда, когда обмен включён;
если с телефона никто не работает — сервер смотрит только выдачи, пореже.
"""
import threading
import time
from collections import OrderedDict

from logger import log

WAIT_SECONDS = 25
# Никому не включено, нет связи, старый сервер — когда посмотреть снова
IDLE_SECONDS = 20
RETRY_SECONDS = 10
# Сколько ответов помнить: сервер мог не получить ответ и прислать снова
KEEP = 200


_waiting = {}      # машины с телефона, ждущие приёмщика: id → номер


def waiting():
    return dict(_waiting)


def set_waiting(rows):
    _waiting.clear()
    _waiting.update({int(r['id']): r.get('plate') or '' for r in rows})


def arrivals_wanted(db):
    """Машины с телефона цеху нужны: обмен включён и наряд по фото тоже."""
    from services import directions
    from services.sync_service import SyncService
    return SyncService(db).is_enabled() and bool(directions.photo_directions(db))


def wanted(db):
    """Есть кому работать с телефона."""
    from models import Employee
    from services import tariff
    from services.sync_service import SyncService
    if not SyncService(db).is_enabled() or not tariff.allowed(db, 'master'):
        return False
    return db.query(Employee).filter(Employee.can_orders.is_(True) | (Employee.calendar_access > 0),
                                     Employee.is_active.isnot(False),
                                     Employee.phone_pin_hash.isnot(None)).first() is not None


class PhoneDesk(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True, name='phone-desk')
        self.done = OrderedDict()
        self.last_arrival = 0
        self.stopped = threading.Event()

    def run(self):
        while not self.stopped.is_set():
            pause = 0
            try:
                pause = self.turn()
            except Exception as e:
                log.warning(f'Наряды с телефона: нет связи с сервером: {e}')
                pause = RETRY_SECONDS
            if pause:
                self.stopped.wait(pause)

    def turn(self, wait=WAIT_SECONDS):
        """Один заход: дождаться команд и выполнить. Возвращает паузу, секунд."""
        from config import SessionLocal
        from services.sync_service import SyncService
        db = SessionLocal()
        try:
            cars = arrivals_wanted(db)
            phones = cars or wanted(db)
            sync = SyncService(db)
            if not phones and not sync.is_enabled():
                return IDLE_SECONDS
            began = time.monotonic()
            tail = (f'&arrival={self.last_arrival}' if cars else '') + '&payouts=1' + ('' if phones else '&commands=0')
            got = sync._call('GET', f'/sync/desk?wait={wait}{tail}', timeout=wait + 15)
            commands, fresh = got.get('commands') or [], got.get('arrivals') or []
            if fresh:
                set_waiting(fresh)
                self.last_arrival = max(_waiting)
            for command in commands:
                self.serve(sync, command)
            if got.get('payouts'):
                if not sync.payouts_exchange() + sync.deposits_exchange():
                    return RETRY_SECONDS
                self.refresh()
                return 0
            # Сервер ответил сразу и пусто — не крутимся вхолостую
            return 1 if not commands and not fresh and wait and time.monotonic() - began < 1 else 0
        finally:
            db.close()

    @staticmethod
    def refresh():
        """Открытый раздел зарплаты или кассы покажет выдачу сам."""
        from webui import cash_api, staff_api
        staff_api._changed()
        cash_api._changed()

    def serve(self, sync, command):
        number = int(command['id'])
        if number not in self.done:
            self.done[number] = self.execute(command)
            while len(self.done) > KEEP:
                self.done.popitem(last=False)
        body = dict(self.done[number])
        try:
            body['cars'] = sync.open_cars()
        except Exception as e:
            sync.db.rollback()
            log.warning(f'Машины для телефона не собраны: {e}')
        sync._call('POST', f'/sync/desk/{number}', body)

    @staticmethod
    def execute(command):
        from webui import phone_api
        from webui.api import ApiError
        try:
            answer = phone_api.run(command.get('op'), command.get('args') or {},
                                   command.get('employee_local_id'))
            return {'ok': True, 'answer': answer}
        except (ApiError, ValueError) as e:
            return {'ok': False, 'answer': str(e)}
        except Exception as e:
            log.error(f"Команда с телефона «{command.get('op')}» не выполнилась: {e}", exc_info=True)
            return {'ok': False, 'answer': 'Не получилось. Попробуйте ещё раз или сделайте на компьютере'}


_worker = None


def start():
    """Запустить один раз на программу."""
    global _worker
    from config import offline_test_mode
    if offline_test_mode():
        return None
    if _worker is None or not _worker.is_alive():
        _worker = PhoneDesk()
        _worker.start()
    return _worker
