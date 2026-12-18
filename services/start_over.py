"""
«Начать с чистого листа, кроме хранения» (решение владельца 04.12.2026).

Рядом с программой кладут папку «старая» с базой старой программы.
Сама программа её не ищет (владелец 18.12.2026): только кнопкой в
«Настройках» → «Хранение шин», под ПИН администратора. Тогда стираем наряды, смены, кассу, зарплату,
клиентов, записи и задачи здесь и на сервере. Остаются сотрудники, прайс
и настройки, а хранение берём из старой базы (services/old_storage).

Срабатывает, только если очистку этой точки разрешили на сервере:
положить папку может любой, кто сидит за компьютером. До очистки копия
базы уходит на сервер и в папку backups; не ушла — ничего не стираем.
"""
import glob
import os

from logger import log

FOLDER = 'старая'
KEEP = {'employees', 'employee_roles', 'services', 'service_materials', 'stock_items', 'settings',
        'paint_options', 'partner_offerings', 'counterparties', 'client_groups', 'booking_posts',
        'tire_storage'}


def find(app_dir=None):
    """База старой программы, которую положили рядом с нашей."""
    from config import get_app_dir
    from services.old_storage import DB_NAME
    app_dir = app_dir or get_app_dir()
    path = os.path.join(app_dir, FOLDER, DB_NAME)
    if os.path.isfile(path):
        return path
    rows = [p for p in glob.glob(os.path.join(glob.escape(app_dir), 'tire_shop*.db'))
            if os.path.basename(p).lower() != DB_NAME]
    return rows[0] if rows else None


def wipe(db):
    """Стереть всё, кроме KEEP. Номера начнутся с единицы."""
    from sqlalchemy import text
    from config import Base
    import models  # noqa: F401 — чтобы все таблицы были в списке

    db.execute(text('UPDATE tire_storage SET work_order_id = NULL, client_id = NULL'))
    for table in reversed(Base.metadata.sorted_tables):
        if table.name not in KEEP:
            db.execute(table.delete())
    db.flush()
    db.expire_all()


def run(db, path, call=None):
    """Очистить точку и взять хранение. Ошибка до очистки — ничего не изменилось."""
    from config import get_db_file_path
    from services import cloud_backup, old_storage
    from services.backup_service import create_backup
    from services.sync_service import SyncService

    info = old_storage.summary(path)         # не читается — узнаем до очистки
    base = get_db_file_path()
    cloud_backup.upload(base, force=True)
    create_backup(base, force=True)
    (call or SyncService(db)._call)('POST', '/sync/start-over')
    try:
        wipe(db)
        result = old_storage.take(db, path)
    except Exception:
        db.rollback()
        raise
    log.info(f"Точка начата с чистого листа, хранение: {result}")
    result['info'] = info
    return result


def put_away(path):
    """Сделано — чтобы не спрашивать при каждом запуске."""
    folder = os.path.dirname(path)
    target = folder if os.path.basename(folder).lower() == FOLDER else path
    new = target + ' — перенесено'
    number = 2
    while os.path.exists(new):
        new, number = f'{target} — перенесено {number}', number + 1
    os.rename(target, new)
