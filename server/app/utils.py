"""
Приведение номеров к единому виду.

Повторяет то же, что делает программа в цеху. Сделано отдельной копией
намеренно: сервер должен разворачиваться сам по себе, без исходников
настольной программы рядом. Но правила обязаны совпадать буква в букву —
иначе один и тот же человек станет двумя записями, а машина потеряется
при обмене.
"""

import re

_LATIN_TO_CYRILLIC = str.maketrans({
    'A': 'А', 'B': 'В', 'E': 'Е', 'K': 'К', 'M': 'М', 'H': 'Н',
    'O': 'О', 'P': 'Р', 'C': 'С', 'T': 'Т', 'Y': 'У', 'X': 'Х',
})

_PLATE_JUNK = ' \t\xa0-–—−_.,/\\|'


_PLATE_LETTERS = 'АВЕКМНОРСТУХ'
# Обычный номер целиком — с частыми опечатками: ноль вместо «О» и наоборот,
# лишний ноль в регионе («077»), «RUS» в конце
_FULL_PLATE = re.compile(
    rf'^([{_PLATE_LETTERS}])([\dО]{{3}})([{_PLATE_LETTERS}0]{{2}})([\dО]{{2,3}})(?:RUS|РУС)?$')


def _fix_full_plate(plate):
    """«А123ВВ077» -> «А123ВВ77», «АО12ВВ77» -> «А012ВВ77». Не похоже на обычный номер — как есть."""
    found = _FULL_PLATE.match(plate)
    if not found or found.group(3) == '00':   # «АО100077» — прицеп, а не опечатка
        return plate
    first, digits, letters, region = found.groups()
    digits, letters, region = digits.replace('О', '0'), letters.replace('0', 'О'), region.replace('О', '0')
    # Трёхзначных регионов с нуля не бывает
    if len(region) == 3 and region[0] == '0':
        region = region[1:]
    return first + digits + letters + region


def normalize_plate(plate):
    """«а123бв 777», «A123BB777» -> «А123БВ777»."""
    if not plate:
        return ''

    result = str(plate).strip().upper()
    for char in _PLATE_JUNK:
        result = result.replace(char, '')

    return _fix_full_plate(result.translate(_LATIN_TO_CYRILLIC))


def plate_entered(plate):
    """
    Похоже ли вписанное на номер машины (19.12.2026, «Контроль»): от пяти
    знаков, есть буква и хотя бы две цифры, не одни нули. То же правило,
    что в программе цеха (utils.plate_entered).
    """
    plate = normalize_plate(plate)
    digits = [ch for ch in plate if ch.isdigit()]
    if len(plate) < 5 or len(digits) < 2 or len(digits) == len(plate):
        return False
    return not re.match(r'^\D*0+(\D|$)', plate)


def normalize_phone(phone):
    """«+7 (909) 901-89-31», «8 909 901 89 31» -> «79099018931»."""
    if not phone:
        return ''

    digits = ''.join(char for char in str(phone) if char.isdigit())

    if len(digits) == 11 and digits[0] == '8':
        digits = '7' + digits[1:]
    elif len(digits) == 10:
        digits = '7' + digits

    return digits


def format_phone(phone):
    """«79099018931» -> «+7 (909) 901-89-31»."""
    digits = normalize_phone(phone)
    if len(digits) == 11 and digits[0] == '7':
        return (f"+7 ({digits[1:4]}) {digits[4:7]}-"
                f"{digits[7:9]}-{digits[9:11]}")
    return phone or ''


def is_valid_phone(phone):
    """
    Годится ли номер.

    Проверяем длину российского номера: по нему клиент находится
    в базе цеха, и «12345» там не найдётся никогда.
    """
    digits = normalize_phone(phone)
    return len(digits) == 11 and digits[0] == '7'


def normalize_email(email):
    """
    Привести почту к единому виду.

    «Ivan@Mail.RU » и «ivan@mail.ru» — один ящик, но для базы это две
    разные строки, и человек завёлся бы дважды. Регистр убираем целиком:
    почтовые службы, которыми пользуются в России, его не различают.
    """
    if not email:
        return ''
    return str(email).strip().lower()


def is_valid_email(email):
    """
    Похоже ли это на почтовый ящик.

    Проверяем грубо и намеренно: строгая проверка адреса по стандарту
    отвергает существующие живые ящики, а настоящая проверка тут одна —
    дошло письмо с кодом или нет.
    """
    email = normalize_email(email)
    if len(email) < 5 or len(email) > 254:
        return False
    if email.count('@') != 1:
        return False

    name, domain = email.split('@')
    if not name or not domain:
        return False
    if '.' not in domain or domain.startswith('.') or domain.endswith('.'):
        return False

    return not any(char.isspace() for char in email)


# ----------------------------------------------------------------------
# Время
# ----------------------------------------------------------------------
#
# Всё время в системе — московское. Всегда, на любой машине.
#
# Сервер почти всегда стоит в UTC, компьютер в цеху — по местным часам,
# которые кто-то может сбить. Если каждый возьмёт время у себя, наряд,
# смена и запись получат разное, и сходиться перестанет всё сразу:
# «сегодня в 18:00» на сервере в UTC означало бы 21:00 в цеху, и клиент
# записался бы на время, когда уже закрыто.
#
# Поэтому время считается от всемирного, а не от настроек машины:
# всемирное время на любом компьютере одно. Пояс не настраивается —
# настройку выставили бы неверно ровно один раз, и искали бы причину
# неделю.
#
# Исключение одно — срок жизни токена: он считается по UTC, потому что
# так его проверяет библиотека, и человеку это время не показывают.

from datetime import datetime as _datetime, timedelta as _timedelta

MOSCOW_OFFSET_HOURS = 3


def now():
    """Текущее московское время. Без пояса — как и всё, что шлёт цех."""
    return _datetime.utcnow() + _timedelta(hours=MOSCOW_OFFSET_HOURS)


def today():
    return now().date()
