"""
Чей комплект на хранении (решение владельца 04.12.2026).

Раньше на приёмке телефон не записывали, и в кабинете клиент своих шин не
видел. Теперь комплект без хозяина находится сам — по телефону с приёмки и
машинам клиента — или по номеру машины, который он впишет.

Комплект с другим телефоном или уже чужой так не получить: его отдают
только по звонку. Сами шины выдаёт человек в шиномонтаже.
"""
from app.models import Car, Shop, StoredSet, Visit
from app.services import plates
from app.utils import normalize_plate


class NotFound(Exception):
    """По номеру ничего нет — или нужно уточнить."""


class Taken(Exception):
    """Комплект записан на другого человека."""


def _stored(db, client):
    return db.query(StoredSet).join(Shop, Shop.id == StoredSet.shop_id).filter(
        Shop.account_id == client.account_id, StoredSet.status == 'stored')


def link(db, client):
    """Привязать к клиенту ничьи комплекты, которые точно его. Вернёт, сколько."""
    rows = _stored(db, client).filter(StoredSet.client_id.is_(None)).all()
    if not rows:
        return 0
    mine = {plate for (plate,) in db.query(Car.license_plate).filter(Car.client_id == client.id)}
    mine |= {plate for (plate,) in db.query(Visit.license_plate).filter(Visit.client_id == client.id).distinct()}
    count = 0
    for row in rows:
        if (row.client_phone == client.phone) if row.client_phone else (row.license_plate in mine):
            row.client_id = client.id
            count += 1
    if count:
        db.commit()
    return count


def _same(stored, typed):
    """Один номер — или у одного из двух не вписан регион."""
    if not stored:
        return False
    if stored == typed:
        return True
    short, full = sorted((stored, typed), key=len)
    return plates.is_main_part(short) and plates.is_valid(full) and full.startswith(short)


def find(db, client, text):
    """Найти комплекты по номеру машины в любом написании и привязать к клиенту."""
    typed = normalize_plate(text)
    if len(typed) < 6:
        raise NotFound('Впишите номер машины полностью, например А123ВВ77')
    rows = _stored(db, client).all()
    found = [row for row in rows if row.license_plate == typed] \
        or [row for row in rows if _same(row.license_plate, typed)]
    if len({row.license_plate for row in found}) > 1:
        raise NotFound('Впишите номер вместе с регионом, например А123ВВ77')
    if not found:
        raise NotFound('Шин по этому номеру не нашли. Проверьте номер или позвоните нам')
    free = [row for row in found if row.client_id == client.id
            or (row.client_id is None and row.client_phone in (None, client.phone))]
    if not free:
        raise Taken('Этот комплект записан на другой телефон. Позвоните нам — поможем')
    for row in free:
        row.client_id = client.id
    db.commit()
    return free
