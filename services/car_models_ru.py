"""
Модели по-русски — только для поиска (решение владельца 02.12.2026).

Сохраняется модель как в справочнике (Camry, X-Trail, 3 Series), а найти
её можно как говорят в цеху: «камри», «икс трейл», «трёшка», «крузак».

Откуда русское написание:
  · SLANG — как называют популярные модели (с вариантами и сленгом);
  · WORDS — частые слова в названиях: Pro → «про», Cross → «кросс»;
  · остальное — транскрипция по буквам (Tiguan → «тигуан»).
Коды вроде X5, CX-5, A4 русскими буквами («Х5», «СХ-5», «А4») находятся и
так: при поиске похожие русские буквы читаются как латинские (search.js).
"""
import re

# Слова, которые по буквам прочитались бы неправильно
WORDS = {
    'pro': 'про', 'max': 'макс', 'plus': 'плюс', 'cross': 'кросс', 'sport': 'спорт', 'class': 'класс',
    'series': 'серия', 'coupe': 'купе', 'legend': 'легенд', 'travel': 'тревел', 'land': 'ленд',
    'cruiser': 'крузер', 'range': 'рендж', 'rover': 'ровер', 'grand': 'гранд', 'new': 'нью',
    'hybrid': 'гибрид', 'electric': 'электрик', 'wagon': 'вагон', 'van': 'вэн', 'cargo': 'карго',
    'city': 'сити', 'star': 'стар', 'pickup': 'пикап', 'evolution': 'эволюшн', 'allroad': 'олроуд',
    'tiggo': 'тигго', 'arrizo': 'арризо', 'uni': 'юни', 'one': 'уан', 'free': 'фри', 'dream': 'дрим',
    'eclipse': 'эклипс', 'discovery': 'дискавери', 'evoque': 'эвок', 'velar': 'велар', 'freelander': 'фрилендер',
    'defender': 'дефендер', 'outlander': 'аутлендер', 'outback': 'аутбек', 'highlander': 'хайлендер',
    'cayenne': 'кайен', 'prado': 'прадо', 'trail': 'трейл', 'transit': 'транзит', 'connect': 'коннект',
    'custom': 'кастом', 'lancer': 'лансер', 'pajero': 'паджеро', 'logan': 'логан', 'sandero': 'сандеро',
    'stepway': 'степвей', 'duster': 'дастер', 'next': 'некст', 'business': 'бизнес', 'coupé': 'купе',
}

# Модель → как ещё её пишут и называют (через запятую)
SLANG = {
    'Toyota': {'Camry': 'Камри', 'Corolla': 'Королла, Карола', 'Land Cruiser': 'Ленд Крузер, Крузак, Крузер',
               'Land Cruiser Prado': 'Прадо, Ленд Крузер Прадо', 'RAV4': 'Рав 4, Рафик, Рав', 'Highlander': 'Хайлендер',
               'Hilux': 'Хайлюкс, Хайлакс', 'Fortuner': 'Фортунер', 'Yaris': 'Ярис', 'Prius': 'Приус',
               'Alphard': 'Альфард', 'Harrier': 'Харриер', 'C-HR': 'СХР, Си Эйч Ар', 'Mark II': 'Марк 2, Марковник',
               'Crown': 'Краун', 'Venza': 'Венза', 'Sequoia': 'Секвойя', 'Tundra': 'Тундра', 'Avensis': 'Авенсис'},
    'Kia': {'Rio': 'Рио', 'Ceed': 'Сид', 'Cerato': 'Серато', 'Sportage': 'Спортейдж, Спортаж', 'Sorento': 'Соренто',
            'Optima': 'Оптима', 'Seltos': 'Селтос', 'Soul': 'Соул', 'Picanto': 'Пиканто', 'Mohave': 'Мохав, Мохаве',
            'Carnival': 'Карнивал', 'Stinger': 'Стингер', 'Venga': 'Венга', 'Spectra': 'Спектра', 'K5': 'К5, Ка 5'},
    'Hyundai': {'Solaris': 'Солярис, Соларис', 'Creta': 'Крета', 'Tucson': 'Туссан, Тусан, Туксон', 'Santa Fe': 'Санта Фе',
                'Elantra': 'Элантра', 'Sonata': 'Соната', 'i30': 'Ай 30', 'ix35': 'Ай икс 35', 'Getz': 'Гетц, Гетс',
                'Accent': 'Акцент', 'Palisade': 'Палисад', 'Starex': 'Старекс', 'Grand Starex': 'Гранд Старекс',
                'Porter': 'Портер', 'Matrix': 'Матрикс', 'Genesis': 'Генезис'},
    'Lada': {'Granta': 'Гранта', 'Vesta': 'Веста', 'Largus': 'Ларгус', 'XRAY': 'Иксрей, Хрей, Икс рей',
             'Kalina': 'Калина', 'Priora': 'Приора', 'Niva': 'Нива', 'Niva Legend': 'Нива Легенд',
             'Niva Travel': 'Нива Тревел', '4x4': 'Нива 4х4, Четыре на четыре', 'Samara': 'Самара',
             '2107': 'Семёрка', '2106': 'Шестёрка, Шаха', '2109': 'Девятка', '2110': 'Десятка',
             '2114': 'Четырнадцатая, Четырка', '2112': 'Двенашка', '2105': 'Пятёрка', '2104': 'Четвёрка',
             '2115': 'Пятнашка', '2101': 'Копейка', '2108': 'Восьмёрка, Зубило', 'Iskra': 'Искра'},
    'Volkswagen': {'Polo': 'Поло', 'Golf': 'Гольф', 'Passat': 'Пассат', 'Tiguan': 'Тигуан', 'Touareg': 'Туарег',
                   'Jetta': 'Джетта', 'Teramont': 'Терамонт', 'Caddy': 'Кадди', 'Transporter': 'Транспортер',
                   'Multivan': 'Мультивэн', 'Amarok': 'Амарок', 'Crafter': 'Крафтер', 'Taos': 'Таос',
                   'Caravelle': 'Каравелла', 'Passat CC': 'Пассат СС'},
    'Skoda': {'Octavia': 'Октавия', 'Rapid': 'Рапид', 'Kodiaq': 'Кодиак', 'Karoq': 'Карок', 'Superb': 'Суперб',
              'Fabia': 'Фабия', 'Yeti': 'Йети', 'Kamiq': 'Камик'},
    'Renault': {'Logan': 'Логан', 'Sandero': 'Сандеро', 'Duster': 'Дастер', 'Kaptur': 'Каптур', 'Arkana': 'Аркана',
                'Megane': 'Меган', 'Fluence': 'Флюенс', 'Koleos': 'Колеос', 'Symbol': 'Симбол', 'Kangoo': 'Кенгу',
                'Clio': 'Клио', 'Scenic': 'Сценик', 'Laguna': 'Лагуна', 'Master': 'Мастер', 'Trafic': 'Трафик'},
    'Nissan': {'Almera': 'Альмера', 'Qashqai': 'Кашкай', 'X-Trail': 'Икс Трейл, Х-Трейл, Трейл', 'Juke': 'Жук, Джук',
               'Teana': 'Теана', 'Murano': 'Мурано', 'Note': 'Ноут', 'Tiida': 'Тиида', 'Patrol': 'Патрол',
               'Pathfinder': 'Патфайндер', 'Terrano': 'Террано', 'Navara': 'Навара', 'Primera': 'Примера',
               'Leaf': 'Лиф', 'Micra': 'Микра', 'Sentra': 'Сентра', 'Serena': 'Серена', 'Sunny': 'Санни'},
    'Mazda': {'3': 'Мазда 3, Тройка', '6': 'Мазда 6, Шестёрка', 'CX-5': 'СХ-5, Сикс 5', 'CX-7': 'СХ-7', 'CX-9': 'СХ-9',
              'CX-30': 'СХ-30', 'Demio': 'Демио', 'Tribute': 'Трибьют', 'MPV': 'МПВ'},
    'Mitsubishi': {'Lancer': 'Лансер, Ланцер', 'Outlander': 'Аутлендер', 'Pajero': 'Паджеро, Пажеро',
                   'Pajero Sport': 'Паджеро Спорт', 'ASX': 'АСХ, Асикс', 'L200': 'Л200', 'Eclipse Cross': 'Эклипс Кросс',
                   'Galant': 'Галант', 'Colt': 'Кольт', 'Carisma': 'Каризма', 'Delica': 'Делика'},
    'Ford': {'Focus': 'Фокус', 'Mondeo': 'Мондео', 'Fiesta': 'Фиеста', 'Kuga': 'Куга', 'Explorer': 'Эксплорер',
             'Transit': 'Транзит', 'Ecosport': 'Экоспорт', 'Ranger': 'Рейнджер', 'Galaxy': 'Галакси', 'Fusion': 'Фьюжн',
             'Mustang': 'Мустанг', 'Escape': 'Эскейп', 'F-150': 'Ф-150'},
    'Chevrolet': {'Cruze': 'Круз', 'Aveo': 'Авео', 'Lacetti': 'Лачетти, Лачети', 'Niva': 'Нива, Шнива',
                  'Captiva': 'Каптива', 'Spark': 'Спарк', 'Cobalt': 'Кобальт', 'Tahoe': 'Тахо', 'Lanos': 'Ланос',
                  'Orlando': 'Орландо', 'Trailblazer': 'Трейлблейзер', 'Malibu': 'Малибу', 'Camaro': 'Камаро'},
    'Mercedes-Benz': {'E-Class': 'Е класс, Ешка, Е', 'C-Class': 'Ц класс, С класс, Цешка', 'S-Class': 'С класс, Эска, Кабан',
                      'G-Class': 'Гелик, Гелендваген, G класс', 'GLE-Class': 'ГЛЕ', 'GLC-Class': 'ГЛЦ, ГЛС',
                      'GLS-Class': 'ГЛС', 'GL-Class': 'ГЛ', 'M-Class': 'МЛ, М класс', 'A-Class': 'А класс',
                      'B-Class': 'Б класс', 'CLA-Class': 'ЦЛА, СЛА', 'CLS-Class': 'ЦЛС, СЛС', 'Sprinter': 'Спринтер',
                      'Vito': 'Вито', 'V-Class': 'Виано, В класс', 'Viano': 'Виано'},
    'BMW': {'1 Series': 'Единичка, 1 серия', '3 Series': 'Трёшка, 3 серия', '5 Series': 'Пятёрка, 5 серия',
            '7 Series': 'Семёрка, 7 серия', 'X1': 'Икс 1, Х1', 'X3': 'Икс 3, Х3', 'X5': 'Икс 5, Х5',
            'X6': 'Икс 6, Х6', 'X7': 'Икс 7, Х7', 'X4': 'Икс 4, Х4'},
    'Audi': {'A3': 'А3', 'A4': 'А4', 'A6': 'А6', 'A8': 'А8', 'Q3': 'Ку 3', 'Q5': 'Ку 5', 'Q7': 'Ку 7, Кушка',
             'Q8': 'Ку 8', '80': 'Бочка, 80', '100': 'Сотка'},
    'Lexus': {'RX': 'РХ, Эр Икс', 'LX': 'ЛХ, Эл Икс', 'NX': 'НХ, Эн Икс', 'ES': 'ЕС', 'GX': 'ГХ, Джи Икс',
              'IS': 'ИС', 'LS': 'ЛС'},
    'Honda': {'Civic': 'Цивик, Сивик', 'Accord': 'Аккорд', 'CR-V': 'СРВ, Срвшка', 'Fit': 'Фит', 'Jazz': 'Джаз',
              'Pilot': 'Пилот', 'HR-V': 'ХРВ', 'Stepwgn': 'Степвагон', 'Freed': 'Фрид', 'Odyssey': 'Одиссей'},
    'Haval': {'Jolion': 'Джолион, Жолион', 'Dargo': 'Дарго', 'F7': 'Ф7', 'F7x': 'Ф7х', 'H6': 'Аш 6, Н6',
              'H9': 'Аш 9, Н9', 'M6': 'М6'},
    'Geely': {'Coolray': 'Кулрей, Кулрэй', 'Atlas': 'Атлас', 'Atlas Pro': 'Атлас Про', 'Monjaro': 'Монжаро, Монджаро',
              'Tugella': 'Тугела, Тугелла', 'Emgrand': 'Эмгранд', 'Okavango': 'Окаванго', 'Preface': 'Префейс'},
    'Land Rover': {'Range Rover': 'Рендж Ровер, Рейндж', 'Range Rover Sport': 'Рендж Ровер Спорт',
                   'Range Rover Evoque': 'Эвок', 'Range Rover Velar': 'Велар'},
    'Subaru': {'Forester': 'Форестер', 'Outback': 'Аутбек', 'Impreza': 'Импреза', 'Legacy': 'Легаси',
               'XV': 'ХВ, Икс Ви', 'Tribeca': 'Трибека'},
    'Opel': {'Astra': 'Астра', 'Corsa': 'Корса', 'Insignia': 'Инсигния', 'Zafira': 'Зафира', 'Vectra': 'Вектра',
             'Mokka': 'Мокка', 'Antara': 'Антара', 'Meriva': 'Мерива', 'Omega': 'Омега'},
    'Suzuki': {'Grand Vitara': 'Гранд Витара', 'Vitara': 'Витара', 'SX4': 'СХ4', 'Jimny': 'Джимни', 'Swift': 'Свифт'},
    'Porsche': {'Cayenne': 'Кайен', 'Macan': 'Макан', 'Panamera': 'Панамера', '911': '911'},
    'Daewoo': {'Nexia': 'Нексия', 'Matiz': 'Матиз', 'Gentra': 'Джентра', 'Lanos': 'Ланос', 'Lacetti': 'Лачетти'},
    'Ravon': {'Nexia R3': 'Нексия', 'Gentra': 'Джентра', 'Matiz': 'Матиз'},
    'Peugeot': {'308': '308', '408': '408', '3008': '3008', 'Partner': 'Партнер', 'Boxer': 'Боксер'},
    'Citroen': {'C4': 'С4, Ц4', 'C5': 'С5, Ц5', 'Berlingo': 'Берлинго', 'Jumper': 'Джампер', 'C-Elysee': 'Элизе'},
    'Infiniti': {'FX': 'ФХ, Эф Икс', 'QX': 'КуИкс', 'QX50': 'КуИкс 50', 'QX56': 'КуИкс 56', 'QX80': 'КуИкс 80'},
    'Chery': {'Tiggo': 'Тигго, Тиго'},
    'Exeed': {'LX': 'ЛХ, Эл Икс', 'TXL': 'ТХЛ', 'VX': 'ВХ', 'RX': 'РХ'},
    'Changan': {'CS35 Plus': 'ЦС35, СС35', 'CS55 Plus': 'ЦС55, СС55', 'CS75 Plus': 'ЦС75, СС75', 'UNI-K': 'Юни К',
                'UNI-V': 'Юни В', 'Alsvin': 'Алсвин'},
    'ГАЗ': {'Газель': 'Gazelle', 'Газель Next': 'Gazelle Next, Некст', 'Соболь': 'Sobol', 'Волга': 'Volga'},
    'УАЗ': {'Патриот': 'Patriot', 'Хантер': 'Hunter', 'Буханка': 'Bukhanka, 452', 'Профи': 'Profi', 'Пикап': 'Pickup'},
}

_ONE = {'a': 'а', 'b': 'б', 'c': 'к', 'd': 'д', 'e': 'е', 'f': 'ф', 'g': 'г', 'h': 'х', 'i': 'и', 'j': 'дж',
        'k': 'к', 'l': 'л', 'm': 'м', 'n': 'н', 'o': 'о', 'p': 'п', 'q': 'к', 'r': 'р', 's': 'с', 't': 'т',
        'u': 'у', 'v': 'в', 'w': 'в', 'x': 'кс', 'y': 'и', 'z': 'з'}
_TWO = {'sh': 'ш', 'ch': 'ч', 'zh': 'ж', 'kh': 'х', 'ts': 'ц', 'ya': 'я', 'yu': 'ю', 'ph': 'ф', 'th': 'т',
        'oo': 'у', 'ee': 'и', 'ck': 'к', 'qu': 'кв', 'ou': 'у', 'ay': 'ей', 'ey': 'ей', 'ai': 'ай', 'ei': 'ей'}


def _word(word):
    low = word.lower()
    if low in WORDS:
        return WORDS[low]
    # Коды с цифрами (X5, CX-5, i30) и короткие аббревиатуры — не переводим:
    # их находят и латиницей, и похожими русскими буквами
    if any(ch.isdigit() for ch in low) or (len(low) <= 3 and word.isupper()):
        return None
    out, i = [], 0
    while i < len(low):
        pair = low[i:i + 2]
        if pair in _TWO:
            out.append(_TWO[pair])
            i += 2
            continue
        ch = low[i]
        if ch == 'c' and low[i + 1:i + 2] in ('e', 'i', 'y'):
            out.append('с')
        elif ch == 'y' and i == 0:
            out.append('й')
        elif ch == 'e' and i == 0:
            out.append('э')
        else:
            out.append(_ONE.get(ch, ch))
        i += 1
    return ''.join(out)


def translit(name):
    """«Tiggo 7 Pro» → «Тигго 7 про»; нечего переводить — пусто."""
    if re.search('[а-яё]', name, re.I):
        return ''
    parts = re.split(r'(\W+)', name)
    done = [(_word(p) if re.match(r'\w', p or '') else p) for p in parts]
    if all(d is None for d, p in zip(done, parts) if re.match(r'\w', p or '')):
        return ''
    text = ''.join(d if d is not None else p for d, p in zip(done, parts)).strip()
    return text[:1].upper() + text[1:]


def label(brand, model):
    """Русские написания модели для поиска: «Камри» или «Ленд Крузер, Крузак, Крузер»."""
    names = [x.strip() for x in (SLANG.get(brand, {}).get(model) or '').split(',') if x.strip()]
    auto = translit(model)
    if auto and auto.lower() not in (n.lower() for n in names):
        names.append(auto)
    return ', '.join(names)
