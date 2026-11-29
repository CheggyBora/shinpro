"""
Раздел «Магазин» в новом виде: карточки товаров, поиск, продажа без
машины и в открытый наряд, карточка товара с фото. Действия — те же,
что в старом экране (ui/shop_tab.py): считают и проверяют services
(ShopService, OrderService, SalaryService, StockService), здесь только
данные для JSON и тексты для человека.
"""
import base64
import io
import os
import tempfile

from logger import log
from webui.api import ApiError, _db, _print_receipt

# Главное окно может поставить сюда «магазин поменялся» (как в cash_api)
on_changed = None

# Фото с компьютера идёт строкой data: в теле запроса (до 64 КБ) — страница
# сама уменьшает снимок; больше не принимаем
PHOTO_MAX = 60 * 1024


def _changed(what='shop'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _money(value):
    return f'{round(float(value or 0)):,}'.replace(',', ' ') + ' ₽'


def _num(value):
    return '' if value in (None, '') else f'{value:g}'


def _int(value, what='Номер'):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ApiError(f'{what} — числом')


def _need_shop(db):
    from services import directions
    if not directions.shop_on(db):
        raise ApiError('Магазин выключен — включите его в Настройках')


def _people(db):
    """
    Кто может продать: сначала на смене, администратор первым. Повтор
    ui/shop_tab.py: people_on_shift — тот модуль тянет за собой Tk.
    """
    from models import Employee, WorkShift
    from services.employee_role_service import EmployeeRoleService
    roles = EmployeeRoleService(db)
    on_shift = {s.employee_id for s in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()}
    people = db.query(Employee).filter(Employee.is_active.isnot(False)).order_by(Employee.id).all()
    return sorted(people, key=lambda e: (e.id not in on_shift, not roles.is_admin(e), e.id))


def _admins(db):
    from services.salary_service import SalaryService
    return SalaryService(db).admins_on_shift()


def _admin_needed(db, admins=None):
    """Администратор продажи — когда ему идёт процент с магазина, а на смене их несколько."""
    from services import directions
    return directions.admin_shop_on(db) and len(admins if admins is not None else _admins(db)) >= 2


def _card_json(card, block):
    qty = card.quantity or 0
    out = qty <= 0
    return {'id': card.id, 'name': card.name, 'meta': ' · '.join(x for x in (card.category, card.sku) if x),
            'price': round(card.price or 0, 2), 'price_text': _money(card.price),
            'stock': f'на складе: {qty:g} {card.unit or "шт"}' + (' — закончился' if out else ''),
            'tone': 'bad' if out else ('warn' if qty <= (card.min_quantity or 0) else None),
            'disabled': bool(block and out), 'photo': card.photo or None}


# ---------------------------------------------------------------------------
# Каталог и кто продаёт
# ---------------------------------------------------------------------------

def shop(text='', category=None):
    """Каталог (поиск — умный, ShopService.cards), категории, продавец, администратор."""
    from services import directions
    from services.order_service import OrderService
    from services.shift_service import ShiftService
    from services.shop_service import ShopService
    db = _db()
    try:
        if not directions.shop_on(db):
            return {'on': False}
        service = ShopService(db)
        categories = service.categories()
        if category not in categories:
            category = None
        block = directions.stock_negative(db) == 'block'
        cards = service.cards(text or '', category)
        people = _people(db)
        admins = _admins(db)
        pay_on = directions.shop_pay_on(db)
        default = OrderService(db)._default_seller() if pay_on else None
        return {'on': True, 'categories': categories, 'category': category,
                'cards': [_card_json(c, block) for c in cards], 'searched': bool((text or '').strip()),
                'shift_open': ShiftService(db).get_current_shift() is not None,
                'seller': {'show': pay_on, 'people': [{'id': p.id, 'name': p.title} for p in people],
                           'default': default if any(p.id == default for p in people) else None},
                'admin': {'show': _admin_needed(db, admins), 'people': [{'id': a.id, 'name': a.title} for a in admins]},
                'hidden': _hidden_count(db)}
    finally:
        db.close()


def photo(card_id):
    """Фото карточки строкой data: — страница показывает его без ключа в адресе."""
    from models.stock import StockItem
    from services.shop_service import ShopService
    db = _db()
    try:
        card = db.query(StockItem).filter(StockItem.id == _int(card_id)).first()
        path = ShopService(db).photo_path(card) if card is not None else None
        return {'photo': _thumb(path, 480, 300) if path else None}
    finally:
        db.close()


def _thumb(path, width, height):
    try:
        from PIL import Image
        with Image.open(path) as image:
            image = image.convert('RGB')
            image.thumbnail((width, height))
            out = io.BytesIO()
            image.save(out, 'JPEG', quality=82)
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')
    except Exception as e:
        log.warning(f'Фото товара {path} не открылось: {e}')
        return None


# ---------------------------------------------------------------------------
# Продажа
# ---------------------------------------------------------------------------

def _lines(db, lines):
    """[[id, сколько]] со страницы → [(карточка, сколько)] — как _cards_in_basket в старом."""
    from models.stock import StockItem
    from services import directions
    result = []
    for row in lines or []:
        try:
            card_id, qty = int(row[0]), int(row[1])
        except (TypeError, ValueError, IndexError):
            raise ApiError('Непонятная строка продажи')
        card = db.query(StockItem).filter(StockItem.id == card_id).first()
        if card is not None and qty > 0 and card.is_active is not False and card.direction == directions.SHOP:
            result.append((card, qty))
    return result


def basket(lines):
    """Строки продажи по нынешним ценам и «Итого»."""
    db = _db()
    try:
        rows, total = [], 0.0
        for card, qty in _lines(db, lines):
            amount = (card.price or 0) * qty
            total += amount
            rows.append({'id': card.id, 'name': card.name, 'qty': qty, 'sum': _money(amount)})
        return {'lines': rows, 'total': round(total, 2), 'total_text': _money(total)}
    finally:
        db.close()


def _who(db, seller_id, admin_id):
    """Проверки старого _seller_ok: процент с продаж — без продавца не продаём."""
    from services import directions
    seller = None
    if directions.shop_pay_on(db):
        people = {p.id for p in _people(db)}
        seller = int(seller_id) if str(seller_id or '').isdigit() and int(seller_id) in people else None
        if seller is None:
            raise ApiError('Выберите, кто продал')
    admin = None
    admins = _admins(db)
    if _admin_needed(db, admins):
        admin = int(admin_id) if str(admin_id or '').isdigit() and int(admin_id) in {a.id for a in admins} else None
        if admin is None:
            raise ApiError('Выберите администратора продажи')
    return seller, admin


def sell(lines, method, cash=None, seller_id=None, admin_id=None, expected_total=None):
    """«Пробить продажу»: те же шаги, что в старом окне, и чек."""
    from services.order_service import OrderService
    from services.salary_service import SalaryService
    from services.shift_service import ShiftService
    from services.shop_service import ShopService
    from services.stock_service import StockError
    db = _db()
    try:
        _need_shop(db)
        rows = _lines(db, lines)
        if not rows:
            raise ApiError('Щёлкните по карточкам — товары встанут в продажу')
        if ShiftService(db).get_current_shift() is None:
            raise ApiError('Откройте смену: продажа проводится в смене')
        seller, admin = _who(db, seller_id, admin_id)
        if method not in ('cash', 'card', 'mixed'):
            raise ApiError('Выберите, чем платят')
        total = round(sum((card.price or 0) * qty for card, qty in rows), 2)
        if expected_total is not None and abs(float(expected_total) - total) > 0.009:
            raise ApiError(f'Цена поменялась: стало {_money(total)}. Проверьте и пробейте снова')
        cash_amount = None
        if method == 'mixed':
            try:
                cash_amount = round(float(str(cash).replace(',', '.').replace(' ', '')), 2)
            except (TypeError, ValueError):
                cash_amount = 0
            if not 0 < cash_amount < total:
                raise ApiError(f'Наличными — больше 0 и меньше {_money(total)}')
        shop_service = ShopService(db)
        try:
            order = shop_service.create_sale(rows, seller_id=seller, admin_id=admin)
        except (StockError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        amount = OrderService(db).calculate_total(order.id)
        try:
            SalaryService(db).process_payment(order.id, method, amount, cash_amount)
        except (StockError, ValueError) as e:
            db.rollback()
            # Не пробилась — неоплаченную продажу убираем (мягко, как
            # удаляют наряд): иначе она висела бы открытым нарядом «МАГАЗИН»
            try:
                OrderService(db).delete_work_order(order.id, 'Продажа не пробилась')
            except Exception:
                db.rollback()
            raise ApiError(str(e))
        printed = _print_receipt(db, order, amount)
        _changed()
        return {'ok': True, 'id': order.id, 'total': _money(amount), 'printed': printed,
                'message': f'Продажа №{order.id} пробита: {_money(amount)}' + ('' if printed else ' · чек не напечатан')}
    finally:
        db.close()


def open_orders():
    """Открытые наряды — куда можно добавить товары (продажи без машины — нет)."""
    from services.order_service import OrderService
    from services.shop_service import ShopService
    from services import directions
    db = _db()
    try:
        rows = [o for o in OrderService(db).unpaid_orders() if not ShopService.is_sale(o)]
        return {'orders': [{'id': o.id, 'title': f'№{o.id} · {o.car.license_plate if o.car else "—"}',
                            'direction': (directions.parse(o.directions) or ['tire'])[0]} for o in rows]}
    finally:
        db.close()


def to_order(order_id, lines, seller_id=None, admin_id=None):
    """Товары продажи — в открытый наряд, продавцом того, кто продал."""
    from models import WorkOrder
    from services.order_service import OrderService
    from services.shop_service import ShopService
    from services.stock_service import StockError
    from services import directions
    db = _db()
    try:
        _need_shop(db)
        rows = _lines(db, lines)
        if not rows:
            raise ApiError('Сначала выберите товары')
        seller, _admin = _who(db, seller_id, admin_id)
        order = db.query(WorkOrder).filter(WorkOrder.id == _int(order_id, 'Наряд')).first()
        if order is None or order.is_deleted or ShopService.is_sale(order):
            raise ApiError('Такого наряда нет')
        if order.status == 'paid':
            raise ApiError('Наряд уже оплачен — выберите другой')
        service = OrderService(db)
        try:
            for card, qty in rows:
                service.add_service_to_order(order.id, card.service_id, employee_id=seller, quantity=qty)
        except (StockError, ValueError) as e:
            db.rollback()
            raise ApiError(str(e))
        _changed('orders')
        plate = order.car.license_plate if order.car else '—'
        return {'ok': True, 'order_id': order.id, 'direction': (directions.parse(order.directions) or ['tire'])[0],
                'message': f'Добавлено в наряд №{order.id} · {plate}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Карточка товара
# ---------------------------------------------------------------------------

FIELDS = ('name', 'category', 'sku', 'price', 'purchase_price', 'min_quantity', 'bonus')


def card(card_id=None):
    """Что нужно окну карточки: поля, категории для подсказки, фото."""
    from models.stock import StockItem
    from services.shop_service import ShopService
    db = _db()
    try:
        service = ShopService(db)
        result = {'categories': service.categories(), 'card': None, 'photo': None}
        if card_id is not None:
            item = db.query(StockItem).filter(StockItem.id == _int(card_id)).first()
            if item is None or item.is_active is False:
                raise ApiError('Такого товара нет')
            result['card'] = {'id': item.id, 'name': item.name or '', 'category': item.category or '',
                              'sku': item.sku or '', 'price': _num(item.price),
                              'purchase_price': _num(item.purchase_price), 'quantity': _num(item.quantity or 0),
                              'min_quantity': _num(item.min_quantity or 0), 'bonus': _num(item.bonus)}
            path = service.photo_path(item)
            result['photo'] = _thumb(path, 360, 220) if path else None
        return result
    finally:
        db.close()


def _photo_file(data):
    """Строка data: со страницы → временный файл для ShopService (он сам уменьшит и проверит)."""
    if not data:
        return None
    if not isinstance(data, str) or not data.startswith('data:image/') or ',' not in data:
        raise ApiError('Это не похоже на фото — выберите картинку (jpg, png)')
    if len(data) > PHOTO_MAX * 4 // 3 + 64:
        raise ApiError('Фото слишком большое')
    try:
        raw = base64.b64decode(data.split(',', 1)[1], validate=True)
    except Exception:
        raise ApiError('Это не похоже на фото — выберите картинку (jpg, png)')
    # Проверяем до сохранения: ShopService заводит карточку раньше, чем
    # смотрит фото, — с кривым фото осталась бы карточка без него
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as image:
            image.verify()
    except ImportError:
        pass
    except Exception:
        raise ApiError('Это не похоже на фото — выберите картинку (jpg, png)')
    handle, path = tempfile.mkstemp(suffix='.img', prefix='shop_')
    with os.fdopen(handle, 'wb') as f:
        f.write(raw)
    return path


def save_card(card_id, body):
    """Завести или поправить карточку; остаток при правке — пересчётом, со следом в истории."""
    from models.stock import StockItem
    from services.shop_service import ShopService
    from services.stock_service import StockError
    db = _db()
    temp = None
    try:
        _need_shop(db)
        service = ShopService(db)
        values = {key: str(body.get(key) if body.get(key) is not None else '').strip() for key in FIELDS}
        quantity = str(body.get('quantity') if body.get('quantity') is not None else '').strip()
        temp = _photo_file(body.get('photo'))
        try:
            if card_id is None:
                item = service.save_card(None, photo_from=temp, quantity=quantity or '0', **values)
            else:
                item = db.query(StockItem).filter(StockItem.id == _int(card_id)).first()
                if item is None or item.is_active is False:
                    raise ApiError('Такого товара нет')
                if body.get('drop_photo') and not temp:
                    service.remove_photo(item)
                item = service.save_card(item, photo_from=temp, **values)
                try:
                    wanted = float(quantity.replace(',', '.')) if quantity else item.quantity
                except ValueError:
                    raise StockError('Остаток — числом')
                if abs((wanted or 0) - (item.quantity or 0)) > 1e-9:
                    service.stock.correct(item, wanted, note='Правка в карточке магазина')
        except StockError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'id': item.id, 'message': f'«{item.name}» сохранён'}
    finally:
        if temp:
            try:
                os.remove(temp)
            except OSError:
                pass
        db.close()


def _hidden_count(db):
    from models.stock import StockItem
    from services import directions
    return db.query(StockItem).filter(StockItem.direction == directions.SHOP, StockItem.is_active.is_(False),
                                      StockItem.is_deleted.isnot(True)).count()


def hidden_cards():
    """Скрытые товары магазина — вернуть или удалить (владелец 29.11.2026)."""
    from models.stock import StockItem
    from services import directions as _dirs
    db = _db()
    try:
        rows = db.query(StockItem).filter(StockItem.direction == _dirs.SHOP, StockItem.is_active.is_(False),
                                          StockItem.is_deleted.isnot(True)).order_by(StockItem.name).all()
        return {'rows': [{'id': r.id, 'name': r.name, 'category': r.category or ''} for r in rows]}
    finally:
        db.close()


def restore_card(card_id):
    """Вернуть скрытый товар в магазин (вместе с его строкой для нарядов)."""
    from models import Service
    from models.stock import StockItem
    db = _db()
    try:
        item = db.query(StockItem).filter(StockItem.id == _int(card_id)).first()
        if item is None or item.is_active is not False or item.is_deleted:
            raise ApiError('Такого скрытого товара нет')
        item.is_active = True
        if item.service_id:
            service = db.query(Service).filter(Service.id == item.service_id).first()
            if service is not None:
                service.is_active = True
        db.commit()
        _changed()
        return {'ok': True, 'message': f'«{item.name}» снова в магазине'}
    finally:
        db.close()


def delete_card(card_id):
    """Удалить товар насовсем: проданный остаётся в старых продажах (services/catalog.py)."""
    from models.stock import StockItem
    from services import catalog
    db = _db()
    try:
        item = db.query(StockItem).filter(StockItem.id == _int(card_id), StockItem.is_deleted.isnot(True)).first()
        if item is None:
            raise ApiError('Такого товара нет')
        name = item.name
        try:
            _erased, kept = catalog.delete_stock_item(db, item)
        except Exception as e:
            db.rollback()
            raise ApiError(f'Не удалось удалить: {e}')
        _changed()
        tail = '. В старых продажах он остаётся — его уже продавали' if kept else ''
        return {'ok': True, 'message': f'«{name}» удалён{tail}'}
    finally:
        db.close()


def remove_card(card_id):
    """Скрыть из магазина (вернуть — в «Скрытых»): проданное остаётся в истории."""
    from models.stock import StockItem
    from services.shop_service import ShopService
    db = _db()
    try:
        item = db.query(StockItem).filter(StockItem.id == _int(card_id)).first()
        if item is None or item.is_active is False:
            raise ApiError('Такого товара нет')
        name = item.name
        ShopService(db).stock.remove_item(item)
        _changed()
        return {'ok': True, 'message': f'«{name}» скрыт — вернуть можно в «Скрытых»'}
    finally:
        db.close()


ROUTES = [
    ('GET', ('api', 'shop', 'hidden'), lambda p, b, q: hidden_cards()),
    ('POST', ('api', 'shop', 'card', '{id}', 'restore'), lambda p, b, q: restore_card(p[3])),
    ('POST', ('api', 'shop', 'card', '{id}', 'delete'), lambda p, b, q: delete_card(p[3])),
    ('GET', ('api', 'shop'), lambda p, b, q: shop(q.get('q', ''), q.get('category') or None)),
    ('POST', ('api', 'shop', 'basket'), lambda p, b, q: basket(b.get('lines'))),
    ('POST', ('api', 'shop', 'sell'), lambda p, b, q: sell(
        b.get('lines'), b.get('method'), b.get('cash'), b.get('seller_id'), b.get('admin_id'), b.get('expected_total'))),
    ('GET', ('api', 'shop', 'orders'), lambda p, b, q: open_orders()),
    ('POST', ('api', 'shop', 'to-order'), lambda p, b, q: to_order(
        b.get('order_id'), b.get('lines'), b.get('seller_id'), b.get('admin_id'))),
    ('GET', ('api', 'shop', 'card'), lambda p, b, q: card(None)),
    ('GET', ('api', 'shop', 'card', '{id}'), lambda p, b, q: card(p[3])),
    ('GET', ('api', 'shop', 'card', '{id}', 'photo'), lambda p, b, q: photo(p[3])),
    ('POST', ('api', 'shop', 'card'), lambda p, b, q: save_card(None, b)),
    ('PATCH', ('api', 'shop', 'card', '{id}'), lambda p, b, q: save_card(p[3], b)),
    ('DELETE', ('api', 'shop', 'card', '{id}'), lambda p, b, q: remove_card(p[3])),
]

PAGES = {'/shop': 'shop.html'}
NAV = {'Магазин': '/shop'}
