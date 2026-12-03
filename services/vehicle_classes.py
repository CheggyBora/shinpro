"""
Классы машин — свои у точки (решение владельца 03.12.2026).

Раздельные: у шиномонтажа свой список (Легковой, Джип, Категория С), у мойки
свой (Седан, Кроссовер, Джип, Минивэн). Общие: один список, класс в наряде
выбирают один раз — от него цены и шиномонтажа, и мойки. Названия, порядок и
состав владелец меняет сам: «Настройки» → «Классы машин».

Где лежат цены. Шиномонтаж — строка услуги на класс (Service.vehicle_type —
ключ класса). Мойка — цена и минуты по ключу класса (Service.wash_price).

Что не теряется:
  · убранный класс прячется, а не стирается: старые наряды показывают его
    название; машины этого класса переходят в тот, что выбрал владелец («to»);
  · переключили «Раздельные / Общие» — строки цен другого режима остаются в
    базе и ждут: вернули — цены на месте. Новых услуг, заведённых в другом
    режиме, не хватает — они копируются с похожего класса (sync_rows).
"""
import json
import re
import secrets

KEY = 'vehicle_classes'
TIRE, WASH, COMMON = 'tire', 'wash', 'common'
LISTS = (TIRE, WASH, COMMON)
MAX_CLASSES = 12
MAX_TITLE = 30

DEFAULTS = {
    TIRE: [{'key': 'car', 'title': 'Легковой'}, {'key': 'suv', 'title': 'Джип/Кроссовер'},
           {'key': 'truck', 'title': 'Категория С', 'truck': True}],
    WASH: [{'key': 'sedan', 'title': 'Седан'}, {'key': 'crossover', 'title': 'Кроссовер'},
           {'key': 'jeep', 'title': 'Джип'}, {'key': 'minivan', 'title': 'Минивэн'}],
}
# Какой класс другого списка ближе: машина, которую знали «легковой», на
# мойке и в общем списке — седан, и наоборот
NEAR = {TIRE: {'sedan': 'car', 'crossover': 'suv', 'jeep': 'suv', 'minivan': 'suv'},
        WASH: {'car': 'sedan', 'suv': 'jeep'},
        COMMON: {'car': 'sedan', 'suv': 'jeep'}}


class ClassError(ValueError):
    """Не подходит. Текст — для человека."""


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def _row(raw):
    return {'key': str(raw['key']), 'title': str(raw.get('title') or raw['key']), 'truck': bool(raw.get('truck')),
            'hidden': bool(raw.get('hidden')), 'to': raw.get('to') or None, 'like': raw.get('like') or None}


def config(db):
    """{'mode': 'separate'|'common', 'tire': [...], 'wash': [...], 'common': [...]}; кривое — как из коробки."""
    try:
        saved = json.loads(_settings(db).get(KEY, '') or '{}')
    except ValueError:
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    out = {'mode': COMMON if saved.get('mode') == COMMON else 'separate'}
    for name in LISTS:
        rows = saved.get(name)
        rows = [r for r in rows if isinstance(r, dict) and r.get('key')] if isinstance(rows, list) else []
        out[name] = [_row(r) for r in (rows or DEFAULTS.get(name, []))]
    if out['mode'] == COMMON and not _visible(out[COMMON]):
        out['mode'] = 'separate'
    return out


def _save(db, cfg):
    _settings(db).set(KEY, json.dumps(cfg, ensure_ascii=False))


def _visible(rows):
    return [r for r in rows if not r['hidden']]


def _find(rows, key):
    return next((r for r in rows if r['key'] == key), None)


def _active(cfg, direction):
    """Какой список сейчас отвечает за направление."""
    return COMMON if cfg['mode'] == COMMON else (WASH if direction == WASH else TIRE)


# ----------------------------------------------------------------------
# Чтение
# ----------------------------------------------------------------------

def is_common(db):
    return config(db)['mode'] == COMMON


def classes(db, direction=TIRE):
    """Классы направления по порядку: [{'key', 'title', 'truck'}]."""
    cfg = config(db)
    return _visible(cfg[_active(cfg, direction)])


def options(db, direction=TIRE):
    """[[ключ, название]] — для списков выбора."""
    return [[r['key'], r['title']] for r in classes(db, direction)]


def keys(db, direction=TIRE):
    return [r['key'] for r in classes(db, direction)]


def title(db, key, direction=TIRE):
    """Название класса; убранный или из другого режима — тоже узнаём."""
    if not key:
        return '—'
    cfg = config(db)
    first = _active(cfg, direction)
    second = WASH if direction == WASH else TIRE
    for name in dict.fromkeys((first, second) + LISTS):
        row = _find(cfg[name], key)
        if row is not None:
            return row['title']
    return next((r['title'] for rows in DEFAULTS.values() for r in rows if r['key'] == key), key)


def is_truck(db, key):
    """Грузовой: диаметры R15–R19 и спаренные задние колёса."""
    cfg = config(db)
    for name in dict.fromkeys((_active(cfg, TIRE),) + (TIRE, COMMON)):
        row = _find(cfg[name], key)
        if row is not None:
            return row['truck']
    return key == 'truck'


def _resolve(cfg, name, key):
    """Ключ → действующий класс списка name; не знаем, на что похож, — None."""
    seen = set()
    while key and key not in seen:
        seen.add(key)
        row = _find(cfg[name], key)
        if row is not None and not row['hidden']:
            return key
        if row is not None and row['to']:
            key = row['to']
            continue
        near = NEAR[name].get(key)
        if near and _find(cfg[name], near):
            key = near
            continue
        # Свой класс: помним, с какого его завели
        key = next((r['like'] for other in LISTS for r in cfg[other] if r['key'] == key and r['like']), None)
    return None


def _default(cfg, name):
    rows = _visible(cfg[name])
    return next((r['key'] for r in rows if not r['truck']), rows[0]['key'] if rows else 'car')


def tire_class(db, key):
    """Класс для цен шиномонтажа — всегда какой-нибудь есть."""
    cfg = config(db)
    name = _active(cfg, TIRE)
    return _resolve(cfg, name, key) or _default(cfg, name)


def wash_class(db, key):
    """Класс для цен мойки; не выяснен — None: его надо спросить."""
    cfg = config(db)
    return _resolve(cfg, _active(cfg, WASH), key) if key else None


def pair(db, vehicle, wash, known=None):
    """
    Класс нового наряда: (шиномонтаж, мойка). В общем режиме это один и тот
    же класс: выбрали для мойки — он и для шиномонтажа. known — что помним о
    машине (её класс мойки), когда в этот раз не спрашивали.
    """
    if not is_common(db):
        return tire_class(db, vehicle), wash_class(db, wash)
    picked = wash_class(db, wash)
    if picked is None:
        # «car» приходит и тогда, когда класс не спрашивали: верим тому, что помним
        exact = vehicle in keys(db, TIRE)
        picked = (vehicle if exact else None) or wash_class(db, known) or tire_class(db, vehicle)
    return picked, picked


def public_wash(db):
    """
    Классы для записи на мойку из кабинета клиента. Грузовой без цены мойки
    клиенту не предлагаем: в общем списке он есть ради шиномонтажа.
    """
    from models import Service
    rows = classes(db, WASH)
    priced = None
    out = []
    for row in rows:
        if row['truck']:
            if priced is None:
                priced = db.query(Service).filter(Service.direction == 'wash', Service.is_active.isnot(False)).all()
            if not any(s.wash_price(row['key']) for s in priced):
                continue
        out.append({'key': row['key'], 'title': row['title']})
    return out


# ----------------------------------------------------------------------
# Цены: копируем с класса на класс
# ----------------------------------------------------------------------

def _copy_row(db, row, target):
    from models import Service
    from models.stock import ServiceMaterial
    values = {c.name: getattr(row, c.name) for c in Service.__table__.columns if c.name not in ('id', 'vehicle_type')}
    clone = Service(vehicle_type=target, **values)
    db.add(clone)
    db.flush()
    for m in db.query(ServiceMaterial).filter(ServiceMaterial.service_id == row.id).all():
        db.add(ServiceMaterial(service_id=clone.id, item_id=m.item_id, quantity=m.quantity))


def copy_tire(db, source, target):
    """Услуги шиномонтажа, которых у класса нет, — с ценами, временем и расходом похожего класса."""
    from models import Service
    if source == target:
        return 0
    rows = db.query(Service).filter(Service.direction != 'wash', Service.is_deleted.isnot(True),
                                    Service.vehicle_type.in_([source, target])).all()
    have = {(r.direction, r.name) for r in rows if r.vehicle_type == target}
    made = 0
    for row in [r for r in rows if r.vehicle_type == source]:
        if (row.direction, row.name) not in have:
            have.add((row.direction, row.name))
            _copy_row(db, row, target)
            made += 1
    return made


def copy_wash(db, source, target):
    from models import Service
    for row in db.query(Service).filter(Service.direction == 'wash', Service.is_goods.isnot(True)).all():
        row.set_wash(target, row.wash_price(source), row.wash_minutes(source))


def sync_rows(db, cfg, target, source):
    """Переключили режим: у каждого класса списка target должны быть строки прайса."""
    for row in _visible(cfg[target]):
        like = _resolve(cfg, source, row['key']) or _default(cfg, source)
        copy_tire(db, like, row['key'])


# ----------------------------------------------------------------------
# Правка
# ----------------------------------------------------------------------

def _list(cfg, name):
    if name not in LISTS or (name == COMMON) != (cfg['mode'] == COMMON):
        raise ClassError('Список классов изменился — откройте настройки заново')
    return cfg[name]


def _title(rows, text, skip=None):
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not text:
        raise ClassError('Впишите название класса')
    if len(text) > MAX_TITLE:
        raise ClassError(f'Название — не длиннее {MAX_TITLE} букв')
    if any(r['title'].casefold() == text.casefold() and r['key'] != skip for r in _visible(rows)):
        raise ClassError(f'Класс «{text}» уже есть')
    return text


def set_mode(db, common):
    """Общие или раздельные. Первый раз общий список — классы мойки и грузовые шиномонтажа."""
    cfg = config(db)
    mode = COMMON if common else 'separate'
    if cfg['mode'] == mode:
        return
    if common:
        have = {r['key'] for r in cfg[COMMON]}
        for row in _visible(cfg[WASH]) + [r for r in _visible(cfg[TIRE]) if r['truck']]:
            if row['key'] not in have:
                have.add(row['key'])
                cfg[COMMON].append(dict(row))
        sync_rows(db, cfg, COMMON, TIRE)
    else:
        sync_rows(db, cfg, TIRE, COMMON)
    cfg['mode'] = mode
    _save(db, cfg)


def add(db, name, text, like=None):
    """Новый класс: цены — как у like. Был убранный с таким названием — возвращается со своими ценами."""
    cfg = config(db)
    rows = _list(cfg, name)
    text = _title(rows, text)
    if len(_visible(rows)) >= MAX_CLASSES:
        raise ClassError(f'Классов — не больше {MAX_CLASSES}')
    source = like if like in [r['key'] for r in _visible(rows)] else _default(cfg, name)
    row = next((r for r in rows if r['hidden'] and r['title'].casefold() == text.casefold()), None)
    if row is not None:
        rows.remove(row)
        row.update(title=text, hidden=False, to=None)
    else:
        base = _find(rows, source)
        row = _row({'key': 'c' + secrets.token_hex(4), 'title': text, 'truck': bool(base and base['truck']), 'like': source})
        if name != TIRE:
            copy_wash(db, source, row['key'])
    rows.append(row)
    if name != WASH:
        copy_tire(db, source, row['key'])
    _save(db, cfg)
    return row


def rename(db, name, key, text):
    cfg = config(db)
    rows = _list(cfg, name)
    row = _find(_visible(rows), key)
    if row is None:
        raise ClassError('Класс не найден')
    row['title'] = _title(rows, text, skip=key)
    _save(db, cfg)


def move(db, name, key, step):
    cfg = config(db)
    rows = _list(cfg, name)
    shown = _visible(rows)
    at = next((i for i, r in enumerate(shown) if r['key'] == key), None)
    if at is None:
        raise ClassError('Класс не найден')
    to = at + (1 if step > 0 else -1)
    if 0 <= to < len(shown):
        shown[at], shown[to] = shown[to], shown[at]
        cfg[name] = shown + [r for r in rows if r['hidden']]
        _save(db, cfg)


def set_truck(db, name, key, on):
    cfg = config(db)
    row = _find(_visible(_list(cfg, name)), key)
    if row is None or name == WASH:
        raise ClassError('Класс не найден')
    row['truck'] = bool(on)
    _save(db, cfg)


def remove(db, name, key, to):
    """Убрать из выбора; машины этого класса дальше считаются классом to."""
    cfg = config(db)
    rows = _list(cfg, name)
    row = _find(_visible(rows), key)
    if row is None:
        raise ClassError('Класс не найден')
    if len(_visible(rows)) < 2:
        raise ClassError('Нужен хотя бы один класс')
    if to == key or _find(_visible(rows), to) is None:
        raise ClassError('Выберите, в какой класс перевести эти машины')
    row.update(hidden=True, to=to)
    _save(db, cfg)
