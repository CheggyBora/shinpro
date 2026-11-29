"""
Фото колёс при сдаче на хранение (решение владельца 29.11.2026).

Комплект приняли на хранение — он появляется у мастеров в кабинете на
телефоне, вкладка «Хранение». Мастер снимает каждое колесо и ставит
отметку одним нажатием: «Без повреждений», «Царапина на диске»… Это не
обязательно: хранение оформляется и без фото. Всё включается в цеху
выключателем, второй выключатель — показывать ли фото клиенту.

Снимок — строка order_photos с kind='storage' и ссылкой на комплект:
так он живёт по тем же правилам, что и снимки мастеров (файл на диске,
в базе путь). Клиенту по каждому снимку не пишем — он видит их в
кабинете, если цех это разрешил.

Срок: пока комплект на хранении и ещё 3 месяца после выдачи.
"""
import os
from datetime import timedelta

from app.models import OrderPhoto, StoredSet
from app.models.photo import STORAGE
from app.services import photos, shop_settings
from app.utils import now as shop_now, normalize_plate


class StoragePhotoError(Exception):
    """Понятная причина по-русски."""


# Колёса по порядку, как на листе хранения
WHEELS = [('fl', 'Перед. левое'), ('fr', 'Перед. правое'),
          ('rl', 'Задн. левое'), ('rr', 'Задн. правое')]
WHEEL_TITLES = dict(WHEELS)
EXTRA = ''                       # «Ещё фото»: протектор, секретка…
MARKS = ['Без повреждений', 'Царапина на диске', 'Скол', 'Бордюрка', 'Грыжа',
         'Порез', 'Износ']
KEEP_AFTER_RELEASE_DAYS = 90
# Выданный комплект, у которого цех не прислал дату выдачи (старая
# программа): держим снимки год от съёмки, как обычные фото
KEEP_WITHOUT_DATE_DAYS = 365


def wheel_title(wheel):
    return WHEEL_TITLES.get(wheel or '', 'Ещё фото')


def _need_on(db, shop):
    if not shop_settings.storage_photo_on(db, shop):
        raise StoragePhotoError('Фото колёс при хранении выключено в программе цеха')


def _set(db, shop, set_id):
    row = db.query(StoredSet).filter(StoredSet.id == int(set_id),
                                     StoredSet.shop_id == shop.id).first()
    if row is None:
        raise StoragePhotoError('Комплект не найден — обновите список')
    return row


def _photos_of(db, set_ids):
    found = {}
    if not set_ids:
        return found
    for photo in db.query(OrderPhoto).filter(OrderPhoto.kind == STORAGE,
                                             OrderPhoto.stored_set_id.in_(list(set_ids))) \
            .order_by(OrderPhoto.created_at).all():
        found.setdefault(photo.stored_set_id, []).append(photo)
    return found


def _title(row):
    parts = [row.storage_type, row.diameter and f'R{str(row.diameter).lstrip("Rr")}',
             row.wheel_type, row.brand]
    return ' · '.join(str(p) for p in parts if p)


def _client_name(row):
    client = row.client
    if client is None:
        return None
    return getattr(client, 'name', None) or None


def _day_text(moment, now):
    if moment is None:
        return ''
    day = moment.date()
    if day == now.date():
        return 'сегодня ' + moment.strftime('%H:%M')
    if day == (now - timedelta(days=1)).date():
        return 'вчера'
    return moment.strftime('%d.%m')


def sets(db, shop, view='nophoto', query=''):
    """
    Список для вкладки «Хранение»: на хранении сейчас.
    view: nophoto — ещё без фото, today — сдали сегодня, all — все.
    Сверху — свежие.
    """
    _need_on(db, shop)
    now = shop_now()
    rows = db.query(StoredSet).filter(StoredSet.shop_id == shop.id,
                                      StoredSet.status == 'stored') \
        .order_by(StoredSet.accepted_at.is_(None), StoredSet.accepted_at.desc(),
                  StoredSet.id.desc()).all()
    found = _photos_of(db, [row.id for row in rows])

    text = (query or '').strip().lower()
    plate = normalize_plate(query) if text else ''
    result = []
    counts = {'nophoto': 0, 'today': 0, 'all': len(rows)}
    for row in rows:
        shots = found.get(row.id, [])
        today = row.accepted_at is not None and row.accepted_at.date() == now.date()
        counts['nophoto'] += 0 if shots else 1
        counts['today'] += 1 if today else 0
        if text:
            name = (_client_name(row) or '').lower()
            if not ((plate and plate in (row.license_plate or '')) or text in name
                    or text == str(row.local_id)):
                continue
        elif view == 'nophoto' and shots:
            continue
        elif view == 'today' and not today:
            continue
        authors = sorted({p.author for p in shots if p.author})
        result.append({
            'id': row.id,
            'number': row.local_id,
            'plate': row.license_plate or '—',
            'title': _title(row),
            'client': _client_name(row),
            'accepted': _day_text(row.accepted_at, now),
            'until': row.expires_at.strftime('%d.%m.%Y') if row.expires_at else None,
            'photos': len(shots),
            'by': ', '.join(authors) or None,
        })
        if len(result) >= 100:
            break
    return {'sets': result, 'counts': counts}


def _photo_json(photo, url):
    return {
        'id': photo.id,
        'wheel': photo.wheel or EXTRA,
        'wheel_title': wheel_title(photo.wheel),
        'mark': photo.mark,
        'comment': photo.comment,
        'author': photo.author,
        'at': photo.created_at.isoformat() if photo.created_at else None,
        'url': url(photo),
    }


def card(db, shop, set_id):
    """Лист хранения на телефоне: колёса со снимками и «ещё фото»."""
    _need_on(db, shop)
    row = _set(db, shop, set_id)
    shots = _photos_of(db, [row.id]).get(row.id, [])
    url = lambda p: f'/m/storage/photo/{p.id}'
    by_wheel = {}
    extra = []
    for photo in shots:
        if photo.wheel in WHEEL_TITLES:
            by_wheel[photo.wheel] = photo      # последний снимок колеса — верный
        else:
            extra.append(photo)
    return {
        'id': row.id,
        'number': row.local_id,
        'plate': row.license_plate or '—',
        'title': _title(row),
        'client': _client_name(row),
        'stored': row.status == 'stored',
        'wheels': [{'wheel': key, 'title': title,
                    'photo': _photo_json(by_wheel[key], url) if key in by_wheel else None}
                   for key, title in WHEELS],
        'extra': [_photo_json(p, url) for p in extra],
        'done': len(by_wheel),
        'marks': MARKS,
    }


def _clean_mark(mark):
    mark = (mark or '').strip()[:60]
    return mark or None


def save(db, shop, set_id, data, content_type, wheel='', mark='', comment='',
         author=None, employee_local_id=None):
    """
    Снимок колеса. Колесо уже снято — старый снимок заменяется («Переснять»);
    «ещё фото» копятся.
    """
    _need_on(db, shop)
    row = _set(db, shop, set_id)
    if row.status != 'stored':
        raise StoragePhotoError('Комплект уже выдан')
    wheel = (wheel or '').strip().lower()
    if wheel and wheel not in WHEEL_TITLES:
        raise StoragePhotoError('Непонятное колесо')
    try:
        photo = photos.save(db, shop, data, content_type, plate=row.license_plate,
                            comment=comment, author=author,
                            employee_local_id=employee_local_id)
    except photos.PhotoError as e:
        raise StoragePhotoError(str(e))
    photo.kind = STORAGE
    photo.stored_set_id = row.id
    photo.wheel = wheel or None
    photo.mark = _clean_mark(mark)
    # Чьё — по комплекту: у него владелец точнее, чем по номеру
    if row.client_id:
        photo.client_id = row.client_id
    db.flush()
    if wheel:
        older = db.query(OrderPhoto).filter(OrderPhoto.kind == STORAGE,
                                            OrderPhoto.stored_set_id == row.id,
                                            OrderPhoto.wheel == wheel,
                                            OrderPhoto.id != photo.id).all()
        _remove(db, older)
    db.commit()
    db.refresh(photo)
    return photo


def _own_photo(db, shop, photo_id):
    photo = db.query(OrderPhoto).filter(OrderPhoto.id == int(photo_id),
                                        OrderPhoto.shop_id == shop.id,
                                        OrderPhoto.kind == STORAGE).first()
    if photo is None:
        raise StoragePhotoError('Снимок не найден')
    return photo


def update(db, shop, photo_id, mark=None, comment=None):
    """Поменять отметку или слова под снимком."""
    _need_on(db, shop)
    photo = _own_photo(db, shop, photo_id)
    if mark is not None:
        photo.mark = _clean_mark(mark)
    if comment is not None:
        photo.comment = (comment or '').strip()[:1000] or None
    db.commit()
    return photo


def delete(db, shop, photo_id):
    _need_on(db, shop)
    photo = _own_photo(db, shop, photo_id)
    set_id = photo.stored_set_id
    _remove(db, [photo])
    db.commit()
    return set_id


def photo_path(db, shop, photo_id):
    """Файл снимка для телефона своей точки."""
    photo = _own_photo(db, shop, photo_id)
    path = photos.full_path(photo)
    if not os.path.exists(path):
        raise StoragePhotoError('Файл не найден')
    return path, photos.media_type(photo)


def for_shop_set(db, shop, local_id):
    """Для программы цеха: снимки комплекта по его номеру в цеху."""
    row = db.query(StoredSet).filter(StoredSet.shop_id == shop.id,
                                     StoredSet.local_id == int(local_id)).first()
    if row is None:
        return []
    shots = _photos_of(db, [row.id]).get(row.id, [])
    order = {key: i for i, (key, _t) in enumerate(WHEELS)}
    shots.sort(key=lambda p: (order.get(p.wheel or '', 9), p.created_at))
    return [{
        'id': p.id,
        'wheel': p.wheel or EXTRA,
        'wheel_title': wheel_title(p.wheel),
        'mark': p.mark,
        'comment': p.comment,
        'author': p.author,
        'created_at': p.created_at.isoformat() if p.created_at else None,
    } for p in shots]


def counts_for_shop(db, shop, local_ids):
    """Сколько снимков у комплектов — для списка в программе."""
    rows = db.query(StoredSet.id, StoredSet.local_id).filter(
        StoredSet.shop_id == shop.id, StoredSet.local_id.in_(list(local_ids))).all()
    by_id = {row.id: row.local_id for row in rows}
    result = {}
    for photo in db.query(OrderPhoto.stored_set_id).filter(
            OrderPhoto.kind == STORAGE, OrderPhoto.stored_set_id.in_(list(by_id))).all():
        local = by_id.get(photo.stored_set_id)
        result[local] = result.get(local, 0) + 1
    return result


def client_caption(photo):
    """Подпись снимка в кабинете клиента."""
    parts = ['Хранение', wheel_title(photo.wheel)]
    if photo.mark:
        parts.append(photo.mark)
    text = ' · '.join(parts)
    if photo.comment:
        text += f' — {photo.comment}'
    return text


def client_may_see(db, photo):
    """Показывать ли снимок хранения клиенту: так решил цех."""
    from app.models import Shop
    shop = db.query(Shop).filter(Shop.id == photo.shop_id).first()
    return shop is not None and shop_settings.storage_photo_client(db, shop)


def client_shop_ids(db, client):
    """Точки клиента, где цех разрешил показывать фото хранения."""
    from app.models import Shop
    ids = set()
    rows = db.query(OrderPhoto.shop_id).filter(OrderPhoto.client_id == client.id,
                                               OrderPhoto.kind == STORAGE).distinct().all()
    for (shop_id,) in rows:
        shop = db.query(Shop).filter(Shop.id == shop_id).first()
        if shop is not None and shop_settings.storage_photo_client(db, shop):
            ids.add(shop_id)
    return ids


def _remove(db, rows):
    for photo in rows:
        try:
            os.remove(photos.full_path(photo))
        except OSError:
            pass
        db.delete(photo)
    db.flush()


def drop_old(db, now=None):
    """
    Убрать снимки выданных комплектов: через 3 месяца после выдачи. Нет
    даты выдачи (старая программа цеха) — год от съёмки. Комплекта на
    сервере нет вовсе — тоже год.
    """
    now = now or shop_now()
    gone = []
    rows = db.query(OrderPhoto).filter(OrderPhoto.kind == STORAGE).all()
    sets_by_id = {row.id: row for row in db.query(StoredSet).filter(
        StoredSet.id.in_({p.stored_set_id for p in rows if p.stored_set_id})).all()} if rows else {}
    for photo in rows:
        row = sets_by_id.get(photo.stored_set_id)
        if row is not None and row.status == 'stored':
            continue
        if row is not None and row.released_at is not None:
            if row.released_at < now - timedelta(days=KEEP_AFTER_RELEASE_DAYS):
                gone.append(photo)
        elif photo.created_at < now - timedelta(days=KEEP_WITHOUT_DATE_DAYS):
            gone.append(photo)
    _remove(db, gone)
    db.commit()
    return len(gone)
