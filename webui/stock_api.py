"""
Раздел «Склад» в новом виде. Раскладка и действия — как в старом экране
(ui/stock_tab.py и его окна):

  · остатки: позиция, вид, где, остаток, минимум, цена, закупка; «мало»
    (меньше минимума) — жёлтым, «в минусе» — красным, сначала минус;
  · фильтры: направление (когда есть мойка или магазин), вид, «только
    мало и минус»; поиск — умный (services/search_service), как везде;
  · «Склад (N)» основного окна — сколько позиций мало или в минусе
    (ui/main_window.py, считается, только когда склад включён);
  · «+ Позиция» и карточка позиции: правка, пересчёт (инвентаризация),
    «Убрать», последние движения;
  · «Приход»: что пришло, закупка за единицу, от кого;
  · «Расход по услугам»: какие материалы и сколько уходит на одно
    выполнение услуги;
  · выгрузка списка в файл (как ведомость в «Сотрудниках»).

Считает и проверяет StockService; здесь только данные для JSON и тексты
для человека. Что жило только в Tk-файле (подписи цены и движений,
список услуг для расхода, общий расход у одноимённых услуг) — повторено
здесь минимально, с пометкой, откуда взято.

Минус → Telegram: сообщение ставит сам StockService при списании по
наряду (write_off_order), отсюда ничего не отправляется.
"""
import os
import threading

from models.stock import GOODS, MATERIAL, KIND_TITLES, UNITS
from utils import as_naive, get_moscow_time
from webui.api import ApiError, _db

# Главное окно может поставить сюда «склад поменялся» — обновить «Склад (N)»
on_changed = None

# Выгруженные файлы: номер → путь (открыть — отдельным действием, как в «Отчётах»)
_exports = {}
_exports_lock = threading.Lock()

# Как в ui/stock_tab.py
DIRECTION_TITLES = {'tire': 'Шиномонтаж', 'wash': 'Мойка', 'shop': 'Магазин'}
MOVE_TITLES = {'receive': 'приход', 'order': 'наряд', 'refund': 'возврат', 'correct': 'пересчёт'}
STATE_TITLES = {'neg': 'в минусе', 'low': 'мало', 'ok': ''}
HISTORY = 50


def _changed(what='stock'):
    if on_changed is not None:
        try:
            on_changed(what)
        except Exception:
            pass


def _int(value, what='Номер'):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError, AttributeError):
        raise ApiError(f'{what} — числом')


def _text(value):
    return '' if value is None else str(value).strip()


def _rub(value):
    return f'{value:,.0f} ₽'.replace(',', ' ')


def _price(item):
    """«150 ₽», у не штучного — «900 ₽/л» (как в ui/stock_tab.py)."""
    text = _rub(item.price or 0)
    return text + (f'/{item.unit}' if item.unit != 'шт' else '')


def _g(value):
    """Число в поле — как в старом окне (f'{x:g}'): 150, а не 150.0."""
    return '' if value is None else f'{value:g}'


def _service(db):
    from services.stock_service import StockService
    return StockService(db)


def _item(db, item_id):
    item = _service(db).get(_int(item_id, 'Позиция'))
    if item is None or item.is_active is False:
        raise ApiError('Позиция не найдена — может, её уже убрали')
    return item


def _directions(db):
    """Фильтр «Направление» — только когда кроме шиномонтажа есть мойка или магазин."""
    from services import directions
    wash, shop = directions.wash_on(db), directions.shop_on(db)
    if not (wash or shop):
        return []
    options = [['', 'Все'], ['tire', 'Шиномонтаж']]
    if wash:
        options.append(['wash', 'Мойка'])
    if shop:
        options.append(['shop', 'Магазин'])
    return options


def _fields(item):
    """Что ищем у позиции: название, артикул и категория магазина."""
    return dict(texts=[item.name, item.sku, item.category])


def _filtered(db, direction, kind, problems, query):
    from services import search_service
    options = _directions(db)
    direction = direction if direction and direction in {o[0] for o in options} else None
    kind = kind if kind in (GOODS, MATERIAL) else None
    items = _service(db).items(direction, kind, bool(problems))
    return direction, kind, search_service.filter_rows(items, query or '', _fields)


def _row(item):
    from services.stock_service import fmt_qty
    return {'id': item.id, 'name': item.name, 'kind': KIND_TITLES.get(item.kind, item.kind),
            'where': DIRECTION_TITLES.get(item.direction, item.direction),
            'qty': fmt_qty(item.quantity, item.unit), 'min': fmt_qty(item.min_quantity),
            'price': _price(item), 'purchase': _rub(item.purchase_price) if item.purchase_price else '—',
            'state': item.state, 'state_title': STATE_TITLES[item.state]}


# ---------------------------------------------------------------------------
# Остатки
# ---------------------------------------------------------------------------

def stock(direction=None, kind=None, problems=False, query=''):
    """Список позиций по фильтрам и поиску, «Склад (N)», фильтры для экрана."""
    db = _db()
    try:
        service = _service(db)
        direction, kind, items = _filtered(db, direction, kind, problems, query)
        enabled = service.enabled()
        return {'enabled': enabled,
                # «Склад (N)» основного окна: мало или в минусе (только когда склад ведут)
                'problems': service.problems_count() if enabled else 0,
                'directions': _directions(db), 'direction': direction or '', 'kind': kind or '',
                'kinds': [['', 'Все'], [GOODS, 'Товары'], [MATERIAL, 'Материалы']],
                'note': None if enabled else 'Склад выключен (Настройки → Склад): остатки ведутся только у магазина.',
                'items': [_row(i) for i in items]}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Позиция: новая и карточка (ItemDialog)
# ---------------------------------------------------------------------------

def _places(db):
    """Где может быть новая позиция — как в ItemDialog: мойка всегда, магазин — когда включён."""
    from services import directions
    places = [['tire', 'Шиномонтаж'], ['wash', 'Мойка']]
    if directions.shop_on(db):
        places.append(['shop', 'Магазин'])
    return places


def item_form(direction=None):
    """Окно «+ Позиция»: где, вид, единицы; где — по выбранному фильтру."""
    db = _db()
    try:
        places = _places(db)
        return {'places': places, 'direction': direction if direction in {p[0] for p in places} else '',
                'kinds': [[GOODS, 'Товар (продаётся)'], [MATERIAL, 'Материал (уходит на услуги)']],
                'units': list(UNITS), 'unit': 'шт'}
    finally:
        db.close()


def item_card(item_id):
    """Карточка позиции: поля для правки, остаток и последние движения."""
    from services.stock_service import fmt_qty
    db = _db()
    try:
        item = _item(db, item_id)
        history = []
        for move in _service(db).history(item, HISTORY):
            when = as_naive(move.created_at)
            history.append({'when': when.strftime('%d.%m %H:%M') if when else '',
                            'what': MOVE_TITLES.get(move.reason, move.reason),
                            'change': ('+' if move.change > 0 else '') + fmt_qty(move.change, item.unit),
                            'tone': 'ok' if move.change > 0 else ('bad' if move.change < 0 else None),
                            # «Пересчёт» без своей заметки — уже сказано в «что»
                            'order_id': move.order_id,
                            'note': '' if move.reason == 'correct' and move.note == 'Пересчёт' else (move.note or '')})
        return {'id': item.id, 'name': item.name, 'where': DIRECTION_TITLES.get(item.direction, ''),
                'kind': KIND_TITLES.get(item.kind, ''), 'unit': item.unit, 'units': list(UNITS),
                'price': _g(item.price), 'purchase_price': _g(item.purchase_price) if item.purchase_price else '',
                'min_quantity': _g(item.min_quantity or 0), 'quantity': fmt_qty(item.quantity, item.unit),
                'state': item.state, 'state_title': STATE_TITLES[item.state], 'history': history}
    finally:
        db.close()


def save_item(item_id, body):
    """«Сохранить»: новая позиция или правка карточки — проверяет StockService."""
    from services.stock_service import StockError
    db = _db()
    try:
        item = _item(db, item_id) if item_id is not None else None
        fields = {key: _text(body.get(key)) for key in ('name', 'price', 'purchase_price', 'min_quantity')}
        fields['unit'] = _text(body.get('unit')) or None
        if item is None:
            fields['quantity'] = _text(body.get('quantity'))
            fields['direction'] = _text(body.get('direction')) or None
            fields['kind'] = _text(body.get('kind')) or None
        else:
            fields['direction'] = fields['kind'] = None
        try:
            saved = _service(db).save_item(item, **fields)
        except StockError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'id': saved.id,
                'message': (f'Сохранено: {saved.name}' if item is not None else f'Позиция заведена: {saved.name}')}
    finally:
        db.close()


def correct(item_id, quantity):
    """«Пересчитать»: сколько фактически на полке — поставить этот остаток."""
    from services.stock_service import StockError, fmt_qty
    db = _db()
    try:
        item = _item(db, item_id)
        value = _text(quantity)
        if not value:
            raise ApiError('Нужно число')
        try:
            _service(db).correct(item, value)
        except (StockError, ValueError):
            db.rollback()
            raise ApiError('Нужно число')
        _changed()
        return {'ok': True, 'message': f'Пересчитано: {item.name} — {fmt_qty(item.quantity, item.unit)}'}
    finally:
        db.close()


def remove_item(item_id):
    """«Убрать»: со склада и из прайса (товар), расход по услугам — тоже."""
    db = _db()
    try:
        item = _item(db, item_id)
        name = item.name
        _service(db).remove_item(item)
        _changed()
        return {'ok': True, 'message': f'Убрано со склада: {name}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Приход (ReceiveDialog)
# ---------------------------------------------------------------------------

def receive_form(item_id=None, query=''):
    """Окно «Приход»: позиции (с поиском) и какая выбрана."""
    from services import search_service
    from services.stock_service import fmt_qty
    db = _db()
    try:
        everything = _service(db).items()
        if not everything:
            return {'items': [], 'message': 'Сначала заведите позиции: «+ Позиция».'}
        items = search_service.filter_rows(everything, query or '', _fields)
        chosen = _int(item_id, 'Позиция') if item_id not in (None, '') else None
        if chosen not in {i.id for i in items}:
            chosen = items[0].id if items else None
        return {'items': [{'id': i.id, 'title': f'{i.name} · сейчас {fmt_qty(i.quantity, i.unit)}',
                           'unit': i.unit, 'purchase': _g(i.purchase_price) if i.purchase_price else ''}
                          for i in items], 'item_id': chosen}
    finally:
        db.close()


def receive(item_id, amount, purchase=None, note=None):
    """«Оприходовать»: привезли — добавить к остатку."""
    from services.stock_service import StockError, fmt_qty
    db = _db()
    try:
        if item_id in (None, ''):
            raise ApiError('Выберите позицию')
        item = _item(db, item_id)
        before = item.quantity or 0
        try:
            _service(db).receive(item, _text(amount), _text(purchase) or None, note=_text(note) or None)
        except StockError as e:
            db.rollback()
            raise ApiError(str(e))
        _changed()
        return {'ok': True, 'message': f'Оприходовано: {item.name} +{fmt_qty((item.quantity or 0) - before, item.unit)}'
                                       f' · теперь {fmt_qty(item.quantity, item.unit)}'}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Расход по услугам (RecipesDialog)
# ---------------------------------------------------------------------------

def _recipe_direction(db, direction):
    """Шиномонтаж или мойка; переключатель — только когда мойка включена (как в старом окне)."""
    from services import directions
    return 'wash' if direction == 'wash' and directions.wash_on(db) else 'tire'


def _price_service(db, service_id):
    from models import Service
    row = db.query(Service).filter(Service.id == _int(service_id, 'Услуга')).first()
    if row is None or row.is_goods:
        raise ApiError('Услуга не найдена')
    return row


def _same_name(db, service):
    """У шиномонтажа одна услуга заведена по типам машин — расход общий (как в RecipesDialog)."""
    from models import Service
    return db.query(Service).filter(Service.name == service.name, Service.direction == service.direction).all()


def recipe_services(direction=None, query=''):
    """Услуги слева: активные, не товары, одна строка на название."""
    from models import Service
    from services import directions, search_service
    db = _db()
    try:
        direction = _recipe_direction(db, direction)
        rows = db.query(Service).filter(
            Service.is_active.isnot(False), Service.is_goods.isnot(True),
            Service.direction == direction).order_by(Service.name).all()
        seen, services = set(), []
        for row in rows:
            if row.name not in seen:
                seen.add(row.name)
                services.append(row)
        services = search_service.filter_rows(services, query or '', lambda s: dict(texts=[s.name]))
        return {'wash': directions.wash_on(db), 'direction': direction,
                'services': [{'id': s.id, 'name': s.name} for s in services]}
    finally:
        db.close()


def recipe(service_id):
    """Справа: какие материалы и сколько на одно выполнение, итог в рублях."""
    from services.stock_service import fmt_qty
    db = _db()
    try:
        service = _price_service(db, service_id)
        stock = _service(db)
        rows = [{'item_id': item.id, 'name': item.name, 'qty': fmt_qty(row.quantity, item.unit),
                 'cost': f'{row.quantity * (item.price or 0):.0f}'} for row, item in stock.recipe(service.id)]
        return {'id': service.id, 'name': service.name, 'rows': rows,
                'total': f'Итого расходник: {stock.recipe_cost(service.id):.0f} ₽'}
    finally:
        db.close()


def recipe_materials(service_id):
    """«+ материал»: материалы того же направления, что и услуга."""
    db = _db()
    try:
        service = _price_service(db, service_id)
        materials = _service(db).items(service.direction, MATERIAL)
        if not materials:
            raise ApiError('Нет материалов этого направления — заведите на складе')
        return {'service': service.name,
                'materials': [{'id': m.id, 'title': f'{m.name} ({m.unit})', 'unit': m.unit} for m in materials]}
    finally:
        db.close()


def set_material(service_id, item_id, quantity):
    from services.stock_service import StockError
    db = _db()
    try:
        service = _price_service(db, service_id)
        if item_id in (None, ''):
            raise ApiError('Выберите материал')
        item = _item(db, item_id)
        if item.kind != MATERIAL or item.direction != service.direction:
            raise ApiError('Этот материал не подходит к услуге')
        value = _text(quantity)
        if not value:
            raise ApiError('Нужно число больше нуля')
        stock = _service(db)
        try:
            for same in _same_name(db, service):
                stock.set_material(same.id, item.id, value)
        except (StockError, ValueError):
            db.rollback()
            raise ApiError('Нужно число больше нуля')
        _changed()
        return {'ok': True, 'message': f'{service.name}: {item.name} — {value} {item.unit} на раз'}
    finally:
        db.close()


def remove_material(service_id, item_id):
    db = _db()
    try:
        service = _price_service(db, service_id)
        wanted = _int(item_id, 'Материал')
        stock = _service(db)
        for same in _same_name(db, service):
            stock.remove_material(same.id, wanted)
        _changed()
        return {'ok': True}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Выгрузка списка в файл
# ---------------------------------------------------------------------------

def export(body):
    """Список как на экране (те же фильтры и поиск) — в файл для Excel."""
    from services.export_service import export_rows
    db = _db()
    try:
        direction, kind, items = _filtered(db, body.get('direction'), body.get('kind'),
                                           body.get('problems'), body.get('q'))
        if not items:
            raise ApiError('Список пуст — выгружать нечего')
        rows = [[i.name, KIND_TITLES.get(i.kind, i.kind), DIRECTION_TITLES.get(i.direction, i.direction),
                 float(i.quantity or 0), i.unit, float(i.min_quantity or 0), float(i.price or 0),
                 float(i.purchase_price) if i.purchase_price else None, STATE_TITLES[i.state]] for i in items]
        parts = [DIRECTION_TITLES[direction]] if direction else []
        if kind:
            parts.append('товары' if kind == GOODS else 'материалы')
        if body.get('problems'):
            parts.append('только мало и минус')
        if _text(body.get('q')):
            parts.append(f'поиск «{_text(body.get("q"))}»')
        title = f'Склад на {as_naive(get_moscow_time()):%d.%m.%Y %H:%M}' + (f' ({", ".join(parts)})' if parts else '')
        try:
            path = export_rows('sklad', ['Позиция', 'Вид', 'Где', 'Остаток', 'Ед.', 'Минимум', 'Цена, ₽',
                                         'Закупка, ₽', 'Отметка'], rows, title=title, db=db)
        except Exception as e:
            raise ApiError(f'Не удалось сохранить: {e}')
        with _exports_lock:
            number = len(_exports) + 1
            _exports[number] = path
        return {'ok': True, 'id': number, 'path': path, 'file': os.path.basename(path), 'count': len(rows)}
    finally:
        db.close()


def open_export(number):
    from services.export_service import open_file
    with _exports_lock:
        path = _exports.get(int(number))
    if path is None:
        raise ApiError('Файл не найден — выгрузите ещё раз')
    if not open_file(path):
        raise ApiError(f'Не получилось открыть файл: {path}')
    return {'ok': True}


ROUTES = [
    ('GET', ('api', 'stock'), lambda p, b, q: stock(q.get('direction'), q.get('kind'), q.get('problems') == '1',
                                                     q.get('q', ''))),
    ('GET', ('api', 'stock', 'form'), lambda p, b, q: item_form(q.get('direction'))),
    ('POST', ('api', 'stock', 'item'), lambda p, b, q: save_item(None, b)),
    ('GET', ('api', 'stock', 'item', '{id}'), lambda p, b, q: item_card(p[3])),
    ('PATCH', ('api', 'stock', 'item', '{id}'), lambda p, b, q: save_item(p[3], b)),
    ('POST', ('api', 'stock', 'item', '{id}', 'correct'), lambda p, b, q: correct(p[3], b.get('quantity'))),
    ('POST', ('api', 'stock', 'item', '{id}', 'remove'), lambda p, b, q: remove_item(p[3])),
    ('GET', ('api', 'stock', 'receive'), lambda p, b, q: receive_form(q.get('item'), q.get('q', ''))),
    ('POST', ('api', 'stock', 'receive'), lambda p, b, q: receive(
        b.get('item_id'), b.get('amount'), b.get('purchase'), b.get('note'))),
    ('GET', ('api', 'stock', 'recipes'), lambda p, b, q: recipe_services(q.get('direction'), q.get('q', ''))),
    ('GET', ('api', 'stock', 'recipes', '{id}'), lambda p, b, q: recipe(p[3])),
    ('GET', ('api', 'stock', 'recipes', '{id}', 'materials'), lambda p, b, q: recipe_materials(p[3])),
    ('POST', ('api', 'stock', 'recipes', '{id}'), lambda p, b, q: set_material(
        p[3], b.get('item_id'), b.get('quantity'))),
    ('DELETE', ('api', 'stock', 'recipes', '{id}', '{id}'), lambda p, b, q: remove_material(p[3], p[4])),
    ('POST', ('api', 'stock', 'export'), lambda p, b, q: export(b)),
    ('POST', ('api', 'stock', 'export', '{id}', 'open'), lambda p, b, q: open_export(p[3])),
]
PAGES = {'/stock': 'stock.html'}
NAV = {'Склад': '/stock'}
