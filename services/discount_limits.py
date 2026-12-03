"""
Скидка в наряде «от … до … %» (решение владельца 03.12.2026): границы точка
вписывает сама, «Настройки» → «Смена и касса». Действуют на то, что ставят в
наряде руками: общую скидку, на диски и на строку. Без скидки (0%) — можно
всегда. У услуги в прайсе есть и свой максимум — работает меньший.
Автоскидку клиента и скидку заказчика границы не трогают: их задал владелец.
"""
MIN_KEY, MAX_KEY = 'discount_min', 'discount_max'
USUAL = (5, 10, 15, 20)


def limits(db):
    from services.settings_service import SettingsService
    settings = SettingsService(db)
    high = min(100, max(0, settings.get_int(MAX_KEY, 100)))
    return min(high, max(0, settings.get_int(MIN_KEY, 0))), high


def save(db, name, value):
    """name — 'min' или 'max'."""
    from services.settings_service import SettingsService
    text = str(value if value is not None else '').strip().rstrip('%').strip()
    if not text.isdigit() or int(text) > 100:
        raise ValueError('Скидка — целым числом от 0 до 100')
    number = int(text)
    low, high = limits(db)
    if name == 'min' and number > high:
        raise ValueError(f'«От» не больше «до» — сейчас до {high}%')
    if name == 'max' and number < low:
        raise ValueError(f'«До» не меньше «от» — сейчас от {low}%')
    SettingsService(db).set(MIN_KEY if name == 'min' else MAX_KEY, str(number))
    return number


def for_line(db, service_max):
    """Границы для строки наряда: общие и максимум услуги из прайса."""
    low, high = limits(db)
    high = min(high, service_max)
    return min(low, high), high


def check(value, low, high):
    if value == 0 or low <= value <= high:
        return
    raise ValueError(f'Скидка — от {low} до {high}%' if high else 'Скидки в наряде выключены')


def choices(db, usual=USUAL):
    """Что предложить в списке «Скидка» наряда: обычные проценты в границах и сами границы."""
    low, high = limits(db)
    edges = {v for v, free in ((low, 0), (high, 100)) if v != free}
    return sorted({0} | {v for v in usual if low <= v <= high} | edges)
