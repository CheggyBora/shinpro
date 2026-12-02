"""
Быстрые кнопки (решение владельца 02.12.2026).

«Забрать на покраску», «Отвезти на хранение» — одной кнопкой из наряда или
календаря: номер и размер машины подставляются из наряда, количество —
кнопками 1·2·3·4. Нажали «Отправить» — задача в своём разделе календаря
(Покраска, Хранение…) и сообщение в Telegram тем, кто отмечен у раздела
(Настройки → Telegram → «Что кому отправлять»).

Кнопки свои у точки: Настройки → Telegram → «Быстрые кнопки» — добавить,
переименовать, убрать, порядок; у каждой — раздел, что спрашивать и текст.
"""
import json
import re

KEY = 'quick_buttons'
MAX_BUTTONS = 12
ASK = ('plate', 'size', 'qty', 'note')
ASK_TITLES = {'plate': 'Номер машины', 'size': 'Размер', 'qty': 'Количество', 'note': 'Комментарий'}
# Что подставляется в текст
FIELDS = {'номер': 'plate', 'размер': 'size', 'количество': 'qty', 'комментарий': 'note'}

# Хранения здесь нет (владелец 02.12.2026): «отвезти на склад» ставит сама
# приёмка на хранение, «привезти» — «Заказать со склада»; кнопки бы дублировали
DEFAULTS = [
    {'id': 'paint', 'title': 'Забрать на покраску', 'section': 'paint', 'ask': ['plate', 'size', 'qty', 'note'],
     'text': 'Забрать на покраску: {номер}, {размер} — {количество} шт.'},
]


class QuickError(ValueError):
    """Не подходит. Текст — для человека."""


def _sections(db):
    from services import task_sections
    return {row['key']: row for row in task_sections.load(db)}


def all_buttons(db):
    """Кнопки точки по порядку; ещё не настраивали — готовые."""
    from services.settings_service import SettingsService
    raw = SettingsService(db).get(KEY, '') or ''
    if not raw:
        return [dict(b) for b in DEFAULTS]
    try:
        rows = json.loads(raw)
    except ValueError:
        return [dict(b) for b in DEFAULTS]
    return [r for r in rows if isinstance(r, dict) and r.get('id') and r.get('title')] if isinstance(rows, list) else []


def visible(db, direction='tire'):
    """Что показать: раздел есть, не скрыт и подходит направлению."""
    sections = _sections(db)
    out = []
    for button in all_buttons(db):
        section = sections.get(button.get('section'))
        if section is None or section['hidden'] or direction not in section['directions']:
            continue
        out.append(dict(button, section_title=section['title']))
    return out


def save(db, rows):
    from services.settings_service import SettingsService
    sections = _sections(db)
    clean, seen = [], set()
    for row in (rows or [])[:MAX_BUTTONS + 1]:
        if not isinstance(row, dict):
            continue
        title = re.sub(r'\s+', ' ', str(row.get('title') or '')).strip()[:40]
        if not title:
            raise QuickError('У кнопки нет названия')
        section = str(row.get('section') or '')
        if section not in sections:
            raise QuickError(f'«{title}»: выберите раздел — от него зависит, кому уйдёт')
        ask = [a for a in ASK if a in (row.get('ask') or [])]
        text = re.sub(r'\s+', ' ', str(row.get('text') or '')).strip()[:200] or title
        bid = re.sub(r'[^a-z0-9_]', '', str(row.get('id') or '').lower())[:20]
        while not bid or bid in seen:
            bid = 'q' + str(len(seen) + len(clean) + 1) + (bid[:3] if bid else '')
        seen.add(bid)
        clean.append({'id': bid, 'title': title, 'section': section, 'ask': ask, 'text': text})
    if len(clean) > MAX_BUTTONS:
        raise QuickError(f'Кнопок — не больше {MAX_BUTTONS}: иначе они перестанут быть быстрыми')
    SettingsService(db).set(KEY, json.dumps(clean, ensure_ascii=False))
    return clean


def render(button, values):
    """
    Текст по шаблону: «Забрать на покраску: {номер}, {размер} — {количество} шт.»
    Чего не указали — убираем вместе с запятой или тире перед ним и «шт.» после.
    """
    text = button.get('text') or button['title']
    for word, field in FIELDS.items():
        value = str(values.get(field) or '').strip()
        if value:
            text = text.replace('{' + word + '}', value)
        else:
            text = re.sub(r'\s*[,:—–-]?\s*\{' + word + r'\}(\s*шт\.?)?', '', text)
    text = re.sub(r'\s{2,}', ' ', text).strip(' ,—–-:')
    return text or button['title']


def fire(db, button_id, values, direction='tire', created_by='Цех'):
    """
    «Отправить»: задача в разделе кнопки на сегодня + Telegram тем, кто
    отмечен у раздела. Возвращает (задача, сколько получателей).
    """
    from services import telegram_outbox
    from services.calendar_service import CalendarService, TaskError
    from utils import get_moscow_time, normalize_plate
    button = next((b for b in all_buttons(db) if b['id'] == button_id), None)
    if button is None:
        raise QuickError('Такой кнопки нет — обновите страницу')
    sections = _sections(db)
    section = sections.get(button['section'])
    if section is None:
        raise QuickError('Раздел этой кнопки убрали — поправьте её в настройках')
    if direction not in section['directions']:
        direction = section['directions'][0]
    values = dict(values or {})
    plate = normalize_plate(values.get('plate') or '') if 'plate' in button['ask'] else ''
    values['plate'] = plate
    qty = str(values.get('qty') or '').strip()
    if qty and (not qty.isdigit() or not 0 < int(qty) <= 99):
        raise QuickError('Количество — числом, например 4')
    values['note'] = str(values.get('note') or '').strip()[:300]
    text = render(button, values)
    try:
        task = CalendarService(db).create(
            text, get_moscow_time().date(), category=button['section'], license_plate=plate or None,
            note=values['note'] if values['note'] and '{комментарий}' not in (button.get('text') or '') else None,
            created_by=created_by, direction=direction)
        CalendarService(db).announce(task)
    except TaskError as e:
        raise QuickError(str(e))
    people = len(telegram_outbox.recipients(db, telegram_outbox.task_kind(button['section'])))
    return task, people, section['title']
