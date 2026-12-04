"""
Хранение из старой программы (просьба владельца 04.12.2026).

Новую программу начали с чистой базы, а шины на складе приняты в старой.
Берём оттуда только хранение: комплекты, их хозяев и номера машин.
Нарядов, денег и зарплаты не касаемся.

Номер комплекта сохраняется: он напечатан на наклейках, что висят на
шинах. Занят — комплекту даётся новый, прежний пишем в комментарий.

Старую базу не меняем: читаем её копию во временной папке. Копируем
вместе с журналом (-wal): последние записи лежат в нём, пока программа
открыта. Повторный перенос добавляет только то, чего ещё нет.
"""
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime

from logger import log
from utils import as_naive, get_moscow_time, normalize_phone, normalize_plate

DB_NAME = 'tire_shop.db'


class OldBaseError(ValueError):
    pass


def _current():
    from config import get_db_file_path
    path = get_db_file_path()
    return os.path.normcase(os.path.abspath(path)) if path else ''


def _is_current(path):
    return os.path.normcase(os.path.abspath(path)) == _current()


def _resolve(path):
    path = str(path or '').strip().strip('"').strip()
    if not path:
        raise OldBaseError('Укажите папку старой программы')
    if os.path.isdir(path):
        path = os.path.join(path, DB_NAME)
    elif path.lower().endswith('.exe'):
        path = os.path.join(os.path.dirname(path), DB_NAME)
    if not os.path.isfile(path):
        raise OldBaseError(f'Здесь нет базы старой программы: {path}')
    if _is_current(path):
        raise OldBaseError('Это база этой программы. Нужна папка старой')
    return path


def _moment(value):
    if not value:
        return None
    try:
        return as_naive(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def _rows(base, table):
    try:
        return [dict(row) for row in base.execute(f'SELECT * FROM {table}')]
    except sqlite3.Error:
        return []


def _owners(base):
    """Чья машина по старой базе: хозяин из карточки, нет — клиент последнего наряда."""
    people = {row['id']: row for row in _rows(base, 'clients')}
    cars = {row['id']: row for row in _rows(base, 'cars')}

    def real(client_id):
        row = people.get(client_id)
        # «Хранение (А111АА77)» — служебные записи самых старых версий
        if row is None or str(row.get('name') or '').startswith('Хранение ('):
            return None
        return row if row.get('phone') or row.get('name') else None

    owners = {}
    for order in sorted(_rows(base, 'work_orders'), key=lambda row: row['id']):
        car, person = cars.get(order.get('car_id')), real(order.get('client_id'))
        if car and person and not order.get('is_deleted'):
            owners[normalize_plate(car.get('license_plate'))] = person
    for car in cars.values():
        person = real(car.get('client_id'))
        if person:
            owners[normalize_plate(car.get('license_plate'))] = person
    return owners, people


def read(path):
    """Комплекты старой базы — словарями, с хозяином в client_name / client_phone."""
    path = _resolve(path)
    folder = tempfile.mkdtemp(prefix='old_storage_')
    try:
        copy = os.path.join(folder, DB_NAME)
        for tail in ('', '-wal', '-shm'):
            if os.path.isfile(path + tail):
                try:
                    shutil.copyfile(path + tail, copy + tail)
                except OSError:
                    if not tail:
                        raise
        base = sqlite3.connect(copy)
        try:
            base.row_factory = sqlite3.Row
            try:
                rows = [dict(row) for row in base.execute('SELECT * FROM tire_storage ORDER BY id')]
            except sqlite3.Error:
                raise OldBaseError('В этом файле нет хранения шин')
            owners, people = _owners(base)
        finally:
            base.close()
    except OSError as e:
        raise OldBaseError(f'Старая база не читается: {e}')
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    for row in rows:
        row['car_number'] = normalize_plate(row.get('car_number')) or '—'
        owner = people.get(row.get('client_id')) or owners.get(row['car_number']) or {}
        row['client_name'] = (row.get('client_name') or owner.get('name') or '').strip() or None
        row['client_phone'] = normalize_phone(row.get('client_phone') or owner.get('phone') or '') or None
        for name in ('accepted_date', 'expires_at', 'released_date', 'created_at', 'warehouse_due'):
            row[name] = _moment(row.get(name))
    return rows


def summary(path):
    rows = read(path)
    stored = [row for row in rows if row.get('status') == 'stored']
    last = max((row['accepted_date'] for row in rows if row['accepted_date']), default=None)
    return {'path': _resolve(path), 'stored': len(stored), 'released': len(rows) - len(stored),
            'owners': sum(1 for row in stored if row['client_phone']),
            'last': last.strftime('%d.%m.%Y') if last else '—', 'stamp': last.isoformat() if last else ''}


COPY = ('storage_type', 'sizes', 'brand', 'damage', 'wear', 'comments', 'wheel_type', 'vehicle_type',
        'client_name', 'client_phone', 'accepted_date', 'expires_at', 'released_date',
        'warehouse_state', 'warehouse_due')


def take(db, path):
    """Перенести хранение. Возвращает, сколько комплектов добавили и сколько уже было."""
    from models import Car, Client, TireStorage
    from services.client_service import ClientService
    from services.tire_storage_service import TireStorageService

    rows = read(path)
    if not rows:
        raise OldBaseError('В старой программе нет ни одного комплекта')
    storage, people = TireStorageService(db), ClientService(db)

    def same(plate, accepted):
        return plate, accepted.replace(microsecond=0) if accepted else None

    have = {same(row.car_number, as_naive(row.accepted_date)) for row in db.query(TireStorage).all()}
    taken = {row[0] for row in db.query(TireStorage.id).all()}
    new = [row for row in rows if same(row['car_number'], row['accepted_date']) not in have]
    # Сначала те, чей номер свободен: иначе новый номер занял бы чужой старый
    new.sort(key=lambda row: (row['id'] in taken, row['id']))

    moved, renumbered = 0, 0
    for row in new:
        item = TireStorage(car_number=row['car_number'][:20], diameter=str(row.get('diameter') or '—')[:10],
                           price=float(row.get('price') or 0), status=row.get('status') or 'stored')
        for name in COPY:
            if row.get(name) is not None:
                setattr(item, name, row[name])
        item.storage_type = item.storage_type or 'Шины'
        item.accepted_date = item.accepted_date or row['created_at'] or get_moscow_time()
        if item.expires_at is None:
            item.expires_at = storage.deadline_for(item.accepted_date)
        if row['id'] in taken:
            note = f"В старой программе комплект №{row['id']}"
            item.comments = f'{item.comments}. {note}' if item.comments else note
            renumbered += 1
        else:
            item.id = row['id']

        if row['client_phone']:
            client = db.query(Client).filter(Client.phone == row['client_phone']).first()
            if client is None:
                client, _ = people.get_or_create(row['client_name'], row['client_phone'])
            item.client_id = client.id
            # Машину тоже узнаём по номеру; чужого хозяина не меняем
            car = db.query(Car).filter(Car.license_plate == row['car_number']).first()
            if car is None:
                car = Car(license_plate=row['car_number'], vehicle_type=row.get('vehicle_type'))
                db.add(car)
            if car.client_id is None:
                car.client_id = client.id
        db.add(item)
        db.flush()
        moved += 1
    db.commit()

    log.info(f'Хранение из старой программы: перенесли {moved}, уже было {len(rows) - moved}')
    from services import sync_nudge
    sync_nudge.request('взяли хранение из старой программы')
    return {'moved': moved, 'stored': sum(1 for row in new if (row.get('status') or 'stored') == 'stored'),
            'had': len(rows) - moved, 'renumbered': renumbered}
