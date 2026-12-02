"""
Свои способы оплаты (решение владельца 02.12.2026).

Раньше способов было жёстко два — наличные и карта (плюс «раздельно» и «с
депозита»). Теперь владелец заводит свои: «СБП», «Терминал Альфа»,
«Перевод на карту», «Безнал по счёту» — с видом, комиссией и правилами.

Устройство. В наряде вид оплаты остаётся прежним (payment_method: cash /
card / mixed / deposit) — от него считаются касса смены, возвраты, депозит,
дашборд. Способ добавляет к наряду название на момент оплаты (pay_name),
комиссию в рублях (pay_fee), номер операции (pay_ref) и чей способ
(pay_method_id). Переименовали способ — история не меняется.

Вид способа:
  cash    — наличные: в кассу смены
  card    — карта (терминал)
  sbp     — перевод по QR / СБП
  invoice — безнал по счёту
Всё, кроме наличных, идёт мимо кассы смены.
"""
import json
import re

KEY = 'payment_methods'

KINDS = {'cash': 'Наличные', 'card': 'Карта', 'sbp': 'Перевод (СБП)', 'invoice': 'Безнал по счёту'}
DIRECTIONS = ('tire', 'wash', 'shop')

# Наличные и карта есть всегда: удалить нельзя, переименовать и скрыть — можно
BUILTIN = (
    {'id': 'cash', 'name': 'Наличные', 'kind': 'cash'},
    {'id': 'card', 'name': 'Карта', 'kind': 'card'},
)

MAX_METHODS = 20
MAX_FEE_PCT = 30


class MethodError(ValueError):
    """Не подходит. Текст — для человека."""


def _clean(item, builtin=False):
    def num(value, top):
        try:
            value = round(float(str(value if value not in (None, '') else 0).replace(',', '.')), 2)
        except ValueError:
            raise MethodError('Комиссия — число, например 1,8')
        if value < 0 or value > top:
            raise MethodError(f'Комиссия — от 0 до {top}')
        return value

    name = re.sub(r'\s+', ' ', str(item.get('name') or '')).strip()[:40]
    if not name:
        raise MethodError('У способа оплаты нет названия')
    kind = item.get('kind') if item.get('kind') in KINDS else 'card'
    out = {
        'id': str(item.get('id') or ''),
        'name': name,
        'kind': kind,
        'fee_pct': num(item.get('fee_pct'), MAX_FEE_PCT),
        'fee_rub': num(item.get('fee_rub'), 10000),
        # Зарплата — от суммы после комиссии банка
        'salary_net': bool(item.get('salary_net')),
        # Спросить номер чека терминала / операции
        'ask_ref': bool(item.get('ask_ref')),
        # Где доступен: пусто — везде
        'directions': [d for d in (item.get('directions') or []) if d in DIRECTIONS],
        'shown': item.get('shown') is not False,
        'default': bool(item.get('default')),
        'builtin': builtin,
    }
    if kind == 'cash':
        # У наличных банка нет
        out['fee_pct'] = out['fee_rub'] = 0.0
        out['salary_net'] = False
    return out


def all_methods(db):
    """Все способы по порядку: встроенные + свои. Пустая настройка — как раньше."""
    from services.settings_service import SettingsService
    raw = SettingsService(db).get(KEY, '') or ''
    try:
        saved = json.loads(raw) if raw else []
    except ValueError:
        saved = []
    by_id = {str(m.get('id')): m for m in saved if isinstance(m, dict)}
    out, seen = [], set()
    for item in saved if saved else []:
        if not isinstance(item, dict):
            continue
        mid = str(item.get('id') or '')
        base = next((b for b in BUILTIN if b['id'] == mid), None)
        try:
            row = _clean({**(base or {}), **item, 'id': mid,
                          'kind': base['kind'] if base else item.get('kind')}, builtin=base is not None)
        except MethodError:
            continue
        if mid and mid not in seen:
            out.append(row)
            seen.add(mid)
    for base in BUILTIN:
        if base['id'] not in seen:
            out.insert(BUILTIN.index(base), _clean({**base, **by_id.get(base['id'], {})}, builtin=True))
    if not any(m['default'] and m['shown'] for m in out):
        for m in out:
            m['default'] = m['id'] == 'cash'
    return out


def save(db, items):
    """Сохранить список целиком (порядок — как прислали). Вернуть сохранённое."""
    from services.settings_service import SettingsService
    if not isinstance(items, list):
        raise MethodError('Список способов не прочитан')
    if len(items) > MAX_METHODS:
        raise MethodError(f'Способов не больше {MAX_METHODS}')
    known = {m['id'] for m in all_methods(db)}
    rows, ids, names = [], set(), set()
    for item in items:
        mid = str(item.get('id') or '')
        builtin = mid in {b['id'] for b in BUILTIN}
        if not mid or (not builtin and mid not in known and not re.fullmatch(r'm[0-9]{1,6}', mid)):
            mid = _new_id(ids | known)
        base = next((b for b in BUILTIN if b['id'] == mid), {})
        row = _clean({**item, 'id': mid, 'kind': base.get('kind', item.get('kind'))}, builtin=builtin)
        if mid in ids:
            continue
        if row['name'].lower() in names:
            raise MethodError(f'Способ «{row["name"]}» уже есть')
        rows.append(row)
        ids.add(mid)
        names.add(row['name'].lower())
    for base in BUILTIN:
        if base['id'] not in ids:
            raise MethodError(f'«{base["name"]}» убрать нельзя — только скрыть или переименовать')
    if not any(r['shown'] for r in rows):
        raise MethodError('Хотя бы один способ должен показываться')
    defaults = [r for r in rows if r['default'] and r['shown']]
    for r in rows:
        r['default'] = bool(defaults) and r is defaults[0]
    if not defaults:
        next(r for r in rows if r['shown'])['default'] = True
    stored = [{k: v for k, v in r.items() if k != 'builtin'} for r in rows]
    SettingsService(db).set(KEY, json.dumps(stored, ensure_ascii=False))
    return all_methods(db)


def _new_id(taken):
    n = 1
    while f'm{n}' in taken:
        n += 1
    return f'm{n}'


def get(db, method_id):
    return next((m for m in all_methods(db) if m['id'] == str(method_id or '')), None)


def for_payment(db, direction=None):
    """Что показать в окне оплаты: видимые и доступные этому направлению."""
    return [m for m in all_methods(db)
            if m['shown'] and (not m['directions'] or not direction or direction in m['directions'])]


def fee(method, amount):
    """Комиссия банка в рублях с суммы, прошедшей этим способом."""
    if not method or method['kind'] == 'cash' or not amount or amount <= 0:
        return 0.0
    return round(float(amount) * method['fee_pct'] / 100 + method['fee_rub'], 2)


def out(m):
    return {**m, 'kind_title': KINDS[m['kind']]}
