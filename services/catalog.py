"""
Удалить услугу или товар — в шиномонтаже, мойке и магазине одинаково
(решение владельца 29.11.2026: «любые товары и услуги могут быть скрыты,
добавлены и удалены»).

Скрыть — убрать из прайса и кнопок наряда, но вернуть можно («Скрытые»).
Удалить — насовсем:
  · по позиции не было ни одного наряда — строки стираются из базы целиком
    (вместе с расходом по услугам и складской позицией без движений);
  · наряды были — стереть нельзя (развалились бы старые наряды, отчёты и
    зарплата), поэтому позиция помечается удалённой: её нет ни в прайсе, ни в
    «Скрытых», вернуть нельзя, а в старых нарядах она остаётся со своим именем.
"""
from models import Service, WorkOrderItem
from models.stock import StockItem, ServiceMaterial, StockMove


def _used(db, service_id):
    return db.query(WorkOrderItem.id).filter(WorkOrderItem.service_id == service_id).first() is not None


def _drop_item(db, item):
    """Складская позиция: без движений — стереть, с движениями — пометить удалённой."""
    db.query(ServiceMaterial).filter(ServiceMaterial.item_id == item.id).delete()
    if db.query(StockMove.id).filter(StockMove.item_id == item.id).first() is None:
        db.delete(item)
        return True
    item.is_active = False
    item.is_deleted = True
    return False


def delete_services(db, rows):
    """
    Удалить строки услуги/товара (например, «Балансировку» у всех типов машин).
    Возвращает (сколько стёрто, сколько оставлено в истории).
    """
    erased = kept = 0
    for row in list(rows):
        for item in db.query(StockItem).filter(StockItem.service_id == row.id).all():
            _drop_item(db, item)
        db.query(ServiceMaterial).filter(ServiceMaterial.service_id == row.id).delete()
        if _used(db, row.id):
            row.is_active = False
            row.is_deleted = True
            kept += 1
        else:
            db.delete(row)
            erased += 1
    db.commit()
    return erased, kept


def delete_stock_item(db, item):
    """Карточка магазина (или товар склада) вместе со своей строкой услуги."""
    service = db.query(Service).filter(Service.id == item.service_id).first() if item.service_id else None
    _drop_item(db, item)
    if service is not None:
        return delete_services(db, [service])
    db.commit()
    return (0, 0)


def message(name, kept):
    """Что сказать человеку после удаления."""
    if kept:
        return f'«{name}» удалена. В старых нарядах она остаётся — по ней уже работали'
    return f'«{name}» удалена'
