import os
import re
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from logger import log


def make_output_safe():
    """
    Сделать печать в консоль устойчивой к её кодировке.

    Консоль Windows работает в cp1251, а в отладочных сообщениях программы
    есть символы вроде «✓», «⚠» и «₽». Попытка их напечатать выбрасывает
    UnicodeEncodeError, и программа падала прямо при запуске — обработчик
    ошибки печатал «✗» и падал следом.

    Ошибка вывода отладочного сообщения не должна ронять программу,
    поэтому непечатаемые символы просто заменяются на «?».

    Вызывается один раз при старте, до создания окна.
    """
    for stream in (sys.stdout, sys.stderr):
        # В оконном режиме PyInstaller потоков вывода может не быть вовсе
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            # Поток не поддерживает перенастройку — не страшно
            pass

MOSCOW_OFFSET_HOURS = 3


def get_moscow_time():
    """
    Текущее московское время. Всегда, откуда бы ни запустили программу.

    Раньше время бралось у самого компьютера, и на машине с правильными
    часами это работало. Но часы на компьютере в цеху — обычная вещь,
    которую кто-то может сбить или выставить с другим поясом, а сервер
    в интернете почти всегда стоит в UTC. Тогда наряд, смена и запись
    получают разное время, и сходиться перестаёт всё сразу: зарплата
    попадает не в ту смену, запись предлагается на уже закрытый цех.

    Поэтому время считается от всемирного (UTC+3), а не от настроек
    машины. Всемирное время на любом компьютере одно.

    Возвращает naive datetime (без часового пояса).

    ВАЖНО: раньше функция возвращала aware datetime (с tzinfo). SQLite при записи
    всё равно отбрасывает часовой пояс, поэтому в базе время всегда лежало без него.
    Из-за этого любая арифметика вида "время из БД - get_moscow_time()" падала с
    TypeError: can't subtract offset-naive and offset-aware datetimes.
    Теперь функция возвращает время в том же виде, в каком оно хранится в базе.
    """
    return datetime.utcnow() + timedelta(hours=MOSCOW_OFFSET_HOURS)


def as_naive(value):
    """
    Привести время к naive-виду для безопасного сравнения.

    Нужно для старых записей в базе, созданных до исправления: они могли
    сохраниться с часовым поясом. Возвращает None без изменений.
    """
    if value is not None and getattr(value, 'tzinfo', None) is not None:
        return value.replace(tzinfo=None)
    return value


# Латинские буквы, визуально неотличимые от кириллических.
# На клавиатуре легко набрать "A123BC" латиницей вместо "А123ВС" кириллицей —
# для базы это два РАЗНЫХ номера, и история машины теряется.
_LATIN_TO_CYRILLIC = str.maketrans({
    'A': 'А', 'B': 'В', 'E': 'Е', 'K': 'К', 'M': 'М', 'H': 'Н',
    'O': 'О', 'P': 'Р', 'C': 'С', 'T': 'Т', 'Y': 'У', 'X': 'Х',
})

# Символы, которые люди вставляют в номер, но которые ничего не значат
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
    """
    Привести госномер к единому виду.

    "а123бв 777", "А123БВ-777", "a123bb777" -> "А123БВ777"

    Приводит к верхнему регистру, убирает разделители и заменяет латинские
    буквы на кириллические двойники. Только эти 12 букв используются
    в российских номерах, поэтому замена безопасна.

    Возвращает пустую строку для пустого ввода.
    """
    if not plate:
        return ''

    result = str(plate).strip().upper()
    for char in _PLATE_JUNK:
        result = result.replace(char, '')

    return _fix_full_plate(result.translate(_LATIN_TO_CYRILLIC))


def plate_entered(plate):
    """
    Похоже ли вписанное на номер машины (19.12.2026, «Контроль»). Наряд без
    номера не завести, поэтому вместо него пишут «1», «777», «БЕЗ НОМЕРА».
    Номер — от пяти знаков, есть и буква, и хотя бы две цифры, и это не
    одни нули: так проходят и прицепы, и мотоциклы, и иностранные.
    """
    plate = normalize_plate(plate)
    digits = [ch for ch in plate if ch.isdigit()]
    if len(plate) < 5 or len(digits) < 2 or len(digits) == len(plate):
        return False
    return not re.match(r'^\D*0+(\D|$)', plate)


def normalize_phone(phone):
    """
    Привести номер телефона к единому виду для поиска и сравнения.

    "+7 (909) 901-89-31", "8 909 901 89 31", "9099018931" -> "79099018931"

    Хранит только цифры. Российские номера приводятся к формату 7XXXXXXXXXX,
    чтобы один и тот же человек не заводился в базе дважды.
    Иностранные номера сохраняются как есть (только цифры).

    Возвращает пустую строку для пустого ввода.
    """
    if not phone:
        return ''

    digits = ''.join(char for char in str(phone) if char.isdigit())

    if len(digits) == 11 and digits[0] == '8':
        # 8 909 ... -> 7 909 ...
        digits = '7' + digits[1:]
    elif len(digits) == 10:
        # 909 ... -> 7 909 ...
        digits = '7' + digits

    return digits


def retry_after_rollback(db, operation):
    """
    Выполнить операцию с базой, а при сбое откатить сессию и повторить один раз.

    Программа держит одну сессию на всё время работы. Если какой-то запрос
    падает, сессия остаётся в сорванном состоянии, и все последующие запросы
    падают следом, пока не сделать откат. Раньше этот приём был скопирован
    в интерфейсе одиннадцать раз; теперь он один.

    Если операция не удалась и со второго раза, ошибка передаётся наверх —
    её должен показать вызывающий код.
    """
    try:
        return operation()
    except Exception as first_error:
        log.info(f"Запрос к базе не удался ({first_error}), откатываем и повторяем")
        try:
            db.rollback()
        except Exception as rollback_error:
            log.error(f"Не удалось откатить сессию: {rollback_error}")
        return operation()


def money_round(value):
    """
    Округлить сумму до целого рубля. Половина округляется ВВЕРХ.

    Встроенная функция round() для этого не годится: она округляет
    половину к чётному, то есть round(332.5) даёт 332, а не 333,
    как ожидает и кассир, и клиент.

    Возвращает float, чтобы значение без проблем ложилось в базу.
    """
    if value is None:
        return 0.0
    return float(Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def short_stamp(value, today=None):
    """
    Время наряда коротко: сегодняшнее — «10:12», другого дня —
    «28.10 18:40», другого года — «28.10.2025 18:40». Пусто — «—».
    """
    if not value:
        return '—'
    value = as_naive(value)
    today = today or as_naive(get_moscow_time()).date()
    if value.date() == today:
        return value.strftime('%H:%M')
    if value.year == today.year:
        return value.strftime('%d.%m %H:%M')
    return value.strftime('%d.%m.%Y %H:%M')


def span_text(start, end):
    """Сколько прошло от создания наряда до оплаты: «53 мин», «2 ч 05 мин», «1 дн 3 ч»."""
    if not start or not end:
        return ''
    minutes = int((as_naive(end) - as_naive(start)).total_seconds() // 60)
    if minutes < 0:
        return ''
    if minutes < 60:
        return f'{minutes} мин'
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f'{hours} ч {minutes:02d} мин'
    days, hours = divmod(hours, 24)
    return f'{days} дн {hours} ч'


def format_phone(phone):
    """
    Отформатировать номер для показа человеку: "79099018931" -> "+7 (909) 901-89-31".

    Номера не российского формата возвращаются без изменений.
    """
    digits = normalize_phone(phone)

    if len(digits) == 11 and digits[0] == '7':
        return f"+7 ({digits[1:4]}) {digits[4:7]}-{digits[7:9]}-{digits[9:11]}"

    return phone or ''
