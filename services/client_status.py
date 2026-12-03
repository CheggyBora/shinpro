"""
Статусы по машине клиенту (решение владельца 03.12.2026): «начали работу»,
«перевели на мойку». «Готова» — отдельно, SyncService.tell_ready.

Уходит в фоне: связь с сервером не должна задерживать «Сохранить». Клиент
ничего не подключил и страницу наряда не открывал — просто никуда не уйдёт.
"""
import threading

from logger import log

START, MOVE = 'start', 'move'


def say(db, order, kind, direction):
    from services.sync_service import SyncService
    if not SyncService(db).is_enabled():
        return None
    client = getattr(order, 'client', None)
    data = {'kind': kind, 'direction': direction, 'order_local_id': order.id,
            'client_phone': getattr(client, 'phone', None) if client else None,
            'license_plate': getattr(order.car, 'license_plate', None)}
    thread = threading.Thread(target=_send, args=(data,), daemon=True)
    thread.start()
    return thread


def _send(data):
    from config import SessionLocal
    from services.sync_service import SyncService
    db = SessionLocal()
    try:
        SyncService(db)._call('POST', '/sync/status', data)
    except Exception as e:
        log.warning(f'Статус клиенту не ушёл ({data["kind"]}): {e}')
    finally:
        db.close()
