"""
Умный поиск — один на всю программу (решение владельца 08.11.2026,
расширено 15.11.2026: «поиск везде должен быть умным, не только точное
совпадение и один параметр»).

Строка поиска — «что помню», в любом порядке и написании:

  · несколько слов сразу: «иванов к555», «иван иванов», «к555 77»,
    «шина 205» — каждое слово должно найтись хоть где-нибудь у записи
    (в имени, номере машины, телефоне, названии, артикуле…);
  · кусок номера в любом написании: «123», «а123вв», «a123bb», «а 123 вв»;
  · телефон по цифрам в любом виде: «8931», «8 909 901», «+7 909 901»;
  · без учёта регистра и «ё»: «семен» найдёт «Семён»;
  · если точно не нашлось — с поправкой на опечатку в одну букву
    («ивонов»), на неправильную раскладку («bdfyjd» → «иванов») и на
    латиницу/кириллицу («нокиан» → «Nokian»). Такие совпадения идут
    в списке после точных.

Совпадения сверяются в Python: SQLite не сравнивает кириллицу без учёта
регистра, а записей у мастерской немного.
"""
import re

from models import Car, Client
from utils import normalize_plate, normalize_phone

MIN_PLATE = 2
MIN_PHONE_DIGITS = 4

EXACT = 2   # всё нашлось как набрано
FUZZY = 1   # нашлось с поправкой (опечатка, раскладка, транслит)

_NOT_WORD = re.compile(r'[^0-9a-zа-я]+')

# Неправильная раскладка: набрали «bdfyjd» вместо «иванов» и наоборот
_EN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,."
_RU = 'ёйцукенгшщзхъфывапролджэячсмитьбю'
_LAYOUT = str.maketrans(_EN + _RU, _RU + _EN)

# Кириллица → латиница «как слышится»: «нокиан» ↔ «nokian»
_TRANSLIT = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ж': 'zh', 'з': 'z',
    'и': 'i', 'й': 'i', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p',
    'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'ts', 'ч': 'ch',
    'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya',
}
# Латиница, которую пишут по-разному: «michelin»/«mishlen», «yokohama»/«iokogama»
_LATIN_SAME = [('ch', 'sh'), ('ck', 'k'), ('ph', 'f'), ('w', 'v'), ('q', 'k'),
               ('x', 'ks'), ('c', 'k'), ('y', 'i'), ('j', 'i'), ('h', '')]


def fold(text):
    """Для сравнения: нижний регистр, ё→е, знаки препинания — пробелы."""
    text = str(text or '').casefold().replace('ё', 'е')
    return ' '.join(_NOT_WORD.sub(' ', text).split())


def _latin(text):
    """Грубый «звуковой» вид слова латиницей — для транслита."""
    text = ''.join(_TRANSLIT.get(ch, ch) for ch in text)
    for old, new in _LATIN_SAME:
        text = text.replace(old, new)
    return re.sub(r'(.)\1+', r'\1', text)  # «nn» → «n»


def _digits(text):
    return ''.join(ch for ch in str(text or '') if ch.isdigit())


def _has_letters(text):
    return any(ch.isalpha() for ch in str(text or ''))


def _number(text):
    """«№57», «#57», «57» → 57. Иначе None."""
    rest = text.strip().lstrip('№#').strip()
    return int(rest) if rest.isdigit() and len(rest) <= 9 else None


def _close(a, b):
    """Отличаются не больше чем на одну букву (замена, лишняя или пропущенная)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def _phone_hit(digits, stored):
    """Цифры есть в телефоне — с «8», «+7» или без кода страны."""
    if len(digits) < MIN_PHONE_DIGITS or not stored:
        return False
    if digits in stored:
        return True
    # «8 909 901» — восьмёрка вместо кода страны: ищем без неё
    return len(digits) >= 5 and digits[0] in '78' and digits[1:] in stored[1:]


class Query:
    """Разобранная строка поиска: разбираем один раз, сверяем со многими записями."""

    def __init__(self, text, layout=True):
        self.text = (text or '').strip()
        # Неправильная раскладка — вся строка целиком: «;ER» → «жук»
        swapped = self.text.casefold().translate(_LAYOUT) if layout else ''
        self.swapped = Query(swapped, layout=False) if swapped and fold(swapped) != fold(self.text)             else None
        self.words = fold(self.text).split()
        self.plate = normalize_plate(self.text)
        self.digits = _digits(self.text)
        self.letters = _has_letters(self.text)

    def __bool__(self):
        return bool(self.words)

    def score(self, texts=(), plates=(), phones=()):
        """
        Насколько запись подходит: EXACT, FUZZY или 0.
        texts — имена, названия, артикулы; plates — госномера; phones — телефоны.
        """
        if not self.words:
            return 0
        raw = (list(texts), list(plates), list(phones))
        texts = [fold(t) for t in texts if t]
        plates = [normalize_plate(p) for p in plates if p]
        phones = [_digits(p) for p in phones if p]

        # Строка целиком: «а 123 вв 777» — номер с пробелами, «+7 909 901» — телефон
        if len(self.plate) >= MIN_PLATE and (self.letters or len(self.plate) >= 3) \
                and any(self.plate in p for p in plates):
            return EXACT
        if not self.letters and any(_phone_hit(self.digits, p) for p in phones):
            return EXACT

        result = EXACT
        for word in self.words:
            if self._exact(word, texts, plates, phones):
                continue
            if self._fuzzy(word, texts):
                result = FUZZY
                continue
            result = 0
            break
        if not result and self.swapped is not None and self.swapped.score(*raw):
            return FUZZY
        return result

    @staticmethod
    def _exact(word, texts, plates, phones):
        if any(word in t for t in texts):
            return True
        piece = normalize_plate(word)
        if len(piece) >= MIN_PLATE and any(piece in p for p in plates):
            return True
        return any(_phone_hit(_digits(word), p) for p in phones) if word.isdigit() else False

    @staticmethod
    def _fuzzy(word, texts):
        if word.isdigit() or not texts:
            return False
        # Латиница ↔ кириллица: «нокиан» ↔ «nokian»
        if len(word) >= 3:
            sound = _latin(word)
            if any(sound in _latin(t) for t in texts):
                return True
        # Опечатка в одну букву — для слов от пяти букв
        if len(word) >= 5:
            for text in texts:
                for other in text.split():
                    if _close(word, other) or _close(word, other[:len(word)]):
                        return True
        return False


def score(query, texts=(), plates=(), phones=()):
    query = query if isinstance(query, Query) else Query(query)
    return query.score(texts, plates, phones)


def matches(query, texts=(), plates=(), phones=()):
    return score(query, texts, plates, phones) > 0


def filter_rows(rows, query, fields):
    """
    Отобрать подходящие записи: сначала точные, потом с поправкой.
    fields(row) → dict(texts=[...], plates=[...], phones=[...]).
    Пустая строка — все записи как есть.
    """
    query = query if isinstance(query, Query) else Query(query)
    if not query:
        return list(rows)
    scored = []
    for index, row in enumerate(rows):
        value = query.score(**fields(row))
        if value:
            scored.append((-value, index, row))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [row for _, _, row in scored]


# ----------------------------------------------------------------------
# Старые точки входа (история нарядов, хранение) — теперь через Query
# ----------------------------------------------------------------------

def phone_matches(phone, text):
    """Телефон подходит под набранные цифры — по вхождению."""
    digits = _digits(text)
    return _phone_hit(digits, _digits(phone)) or bool(
        normalize_phone(text) and normalize_phone(text) in _digits(phone))


def name_matches(name, text):
    query = Query(text)
    return bool(name and query.letters and len(fold(text)) >= 2
                and query.score(texts=[name]) > 0)


def plate_matches(plate, text):
    piece = normalize_plate(text)
    return bool(plate and len(piece) >= MIN_PLATE and piece in normalize_plate(plate))


def find(db, text):
    """
    Машины, клиенты и номер (наряда или комплекта), подходящие под строку.
    {'car_ids', 'client_ids', 'number'}. Пустая строка — пусто.

    client_ids — клиенты, подошедшие по имени/телефону; car_ids — машины,
    подошедшие по номеру или вместе с владельцем («иванов к555»).
    """
    text = (text or '').strip()
    result = {'car_ids': set(), 'client_ids': set(), 'number': None}
    query = Query(text)
    if not query:
        return result
    result['number'] = _number(text)

    clients = {c.id: c for c in db.query(Client).all()}
    for client in clients.values():
        if query.score(texts=[client.name], phones=[client.phone, getattr(client, 'phone2', None)]):
            result['client_ids'].add(client.id)
    for car in db.query(Car).all():
        owner = clients.get(car.client_id)
        if query.score(texts=[owner.name] if owner else [], plates=[car.license_plate],
                       phones=[owner.phone, getattr(owner, 'phone2', None)] if owner else []):
            result['car_ids'].add(car.id)
    return result


def client_fields(client):
    """Поля клиента для поиска: имя, телефон и номера его машин."""
    return dict(texts=[client.name], phones=[client.phone, getattr(client, 'phone2', None)],
                plates=[car.license_plate for car in (client.cars or [])])


def plate_suggestions(db, plates, typed, limit=30):
    """
    Подсказки номера по набранному: сначала номера, начинающиеся с набранного,
    потом содержащие его, потом — машины, у которых подошёл владелец
    (имя, телефон) или несколько слов («к555 77», «иванов»).
    """
    piece = normalize_plate(typed)
    if not piece:
        return []
    starts = [p for p in plates if normalize_plate(p).startswith(piece)]
    seen = set(starts)
    contains = [p for p in plates if p not in seen and piece in normalize_plate(p)]
    seen.update(contains)
    found = starts + contains
    if len(found) < limit:
        query = Query(typed)
        wanted = set(plates)
        clients = {c.id: c for c in db.query(Client).all()}
        for car in db.query(Car).all():
            if car.license_plate in seen or car.license_plate not in wanted:
                continue
            owner = clients.get(car.client_id)
            if query.score(texts=[owner.name] if owner else [], plates=[car.license_plate],
                           phones=[owner.phone, getattr(owner, 'phone2', None)] if owner else []):
                found.append(car.license_plate)
                seen.add(car.license_plate)
    return found[:limit]
