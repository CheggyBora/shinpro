"""
Размер шин комплекта на хранении (решение владельца 02.12.2026).

Комплект — одна или две строки размера: обычный — «225/45 R17 ×4»,
разноширокий — «перёд 245/40 R19 ×2 + зад 275/35 R19 ×2». У каждой строки
свои штуки и, если надо, своя марка шин.

Пишут как удобно: «2254517», «225/45r17», «225 45 17», «R17» (ширину не
знают — можно только диаметр), «195/75 R16C» (грузовые). Храним списком
в JSON: [{'size': '225/45 R17', 'd': 'R17', 'qty': 4, 'brand': 'Nokian'}].
Цена хранения — по диаметру, у разных диаметров — по большему.
"""
import json
import re

MIN_D, MAX_D = 13, 24
AXLES = ('Перёд', 'Зад')


def parse(text):
    """
    Текст размера → {'size': '225/45 R17', 'd': 'R17'}; не понять — ValueError
    с подсказкой. Пусто — None.
    """
    raw = re.sub(r'\s+', ' ', str(text or '').strip().upper().replace('Р', 'R').replace('С', 'C'))
    if not raw:
        return None
    # Только диаметр: «R17», «17»
    m = re.fullmatch(r'R? ?(\d{2})(C?)', raw)
    if m:
        return _done(None, None, m.group(1), m.group(2))
    # Слитно: «2254517», «22545R17», «1957516C»
    m = re.fullmatch(r'(\d{3}) ?[/ ]? ?(\d{2}) ?Z?R? ?(\d{2})(C?)', raw)
    if m:
        return _done(m.group(1), m.group(2), m.group(3), m.group(4))
    # Без профиля (бывает у старых грузовых): «185 R14C»
    m = re.fullmatch(r'(\d{3}) ?R ?(\d{2})(C?)', raw)
    if m:
        return _done(m.group(1), None, m.group(2), m.group(3))
    raise ValueError(f'Размер «{text}» не понятен. Пишите как на шине: 225/45 R17 (можно 2254517)')


def _done(width, profile, d, c):
    n = int(d)
    if not MIN_D <= n <= MAX_D:
        raise ValueError(f'Диаметр R{n}: хранение считается от R{MIN_D} до R{MAX_D}')
    if width and not 125 <= int(width) <= 355:
        raise ValueError(f'Ширина {width}: такой не бывает, проверьте размер')
    if profile and not 25 <= int(profile) <= 85:
        raise ValueError(f'Профиль {profile}: такого не бывает, проверьте размер')
    head = width + ('/' + profile if profile else '') + ' ' if width else ''
    return {'size': f'{head}R{n}{c}', 'd': f'R{n}'}


def clean(rows):
    """
    Строки формы → список для базы. rows: [{'size', 'qty', 'brand'}], одна
    или две (разноширокие). Ошибки — понятным текстом (ValueError).
    """
    out = []
    rows = [r for r in (rows or []) if isinstance(r, dict)][:2]
    for i, row in enumerate(rows):
        parsed = parse(row.get('size'))
        name = AXLES[i] if len(rows) > 1 else 'Размер'
        if parsed is None:
            raise ValueError(f'{name}: впишите размер шин, например 225/45 R17' if len(rows) > 1
                             else 'Впишите размер шин, например 225/45 R17 (или хотя бы R17)')
        try:
            qty = int(str(row.get('qty') or '').strip() or (2 if len(rows) > 1 else 4))
        except ValueError:
            raise ValueError(f'{name}: сколько штук — числом')
        if not 1 <= qty <= 12:
            raise ValueError(f'{name}: штук — от 1 до 12')
        brand = re.sub(r'\s+', ' ', str(row.get('brand') or '')).strip()[:60]
        out.append(dict(parsed, qty=qty, brand=brand))
    if not out:
        raise ValueError('Впишите размер шин, например 225/45 R17 (или хотя бы R17)')
    return out


def load(value):
    """Из базы: JSON → список; пусто или испорчено — []."""
    if not value:
        return []
    try:
        rows = json.loads(value)
    except (TypeError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get('size')] if isinstance(rows, list) else []


def dump(rows):
    return json.dumps(rows, ensure_ascii=False) if rows else None


def max_diameter(rows):
    """Для цены: у разноширокого с разными диаметрами — больший."""
    ds = [int(r['d'][1:]) for r in rows if str(r.get('d') or '').startswith('R')]
    return f'R{max(ds)}' if ds else None


def brands(rows):
    """Марки шин комплекта одной строкой: «Nokian» или «Michelin / Pirelli»."""
    return ' / '.join(dict.fromkeys(r['brand'] for r in rows if r.get('brand'))) or None


def text(rows, brand=True):
    """
    «225/45 R17 ×4» · разноширокий: «245/40 R19 ×2 + 275/35 R19 ×2».
    brand — дописать марку к строке, когда у осей она разная.
    """
    if not rows:
        return ''
    many = len(rows) > 1 and len({r.get('brand') for r in rows}) > 1
    parts = []
    for r in rows:
        part = f"{r['size']} ×{r.get('qty') or 4}"
        if brand and many and r.get('brand'):
            part += f" {r['brand']}"
        parts.append(part)
    return ' + '.join(parts)


def of_storage(storage):
    """Строки размера комплекта; у старых записей — только диаметр."""
    rows = load(getattr(storage, 'sizes', None))
    if rows:
        return rows
    d = getattr(storage, 'diameter', None)
    return [{'size': d, 'd': d, 'qty': None, 'brand': storage.brand or ''}] if d else []


def label(storage):
    """Как показать размер комплекта: новые — со штуками, старые — диаметр."""
    rows = load(getattr(storage, 'sizes', None))
    return text(rows) if rows else (getattr(storage, 'diameter', None) or '')
