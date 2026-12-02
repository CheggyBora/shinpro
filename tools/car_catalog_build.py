"""
Собрать справочник марок и моделей для программы: assets/car_catalog.json.

    .venv/Scripts/python.exe tools/car_catalog_build.py [папка_с_выгрузками]

Источники — только те, что можно использовать в продаваемой программе:
  · Wikidata (CC0): модели автомобилей с маркой или производителем;
  · global-car-models (MIT, github.com/serhatkildaci/global-car-models);
  · дополнение ниже — актуальные модели марок, которых в открытых данных
    мало (китайские и российские), по каталогам производителей.

Марки — только те, что ездят в России (BRANDS); названия моделей чистятся:
без марки в начале, без концептов и прототипов, без служебных Q-номеров.
Выгрузки (wikidata.json, global.json) кладутся в папку заранее — так сборка
не зависит от того, как сегодня отвечает Wikidata.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'assets', 'car_catalog.json')

# Марка как её пишут в цеху → как она называется в источниках
BRANDS = {
    'Acura': [], 'Alfa Romeo': [], 'Aston Martin': [], 'Audi': [], 'BAIC': [], 'Belgee': [], 'Bentley': [],
    'BMW': [], 'Brilliance': [], 'BYD': [], 'Cadillac': [], 'Changan': [], 'Chery': [], 'Chevrolet': [],
    'Chrysler': [], 'Citroen': ['Citroën'], 'Daewoo': [], 'Datsun': [], 'Dodge': [], 'Dongfeng': ['Dongfeng Motor'],
    'Exeed': [], 'FAW': ['First Automobile Works'], 'Ferrari': [], 'Fiat': [], 'Ford': [], 'GAC': ['GAC Group', 'Trumpchi'],
    'Genesis': [], 'Geely': [], 'Great Wall': ['Great Wall Motors'], 'Haval': [], 'Honda': [], 'Hongqi': [],
    'Hummer': [], 'Hyundai': [], 'Infiniti': [], 'Isuzu': [], 'Iveco': [], 'JAC': ['Jianghuai'], 'Jaecoo': [],
    'Jaguar': [], 'Jeep': [], 'Jetour': [], 'Kaiyi': [], 'Kia': [], 'Knewstar': [], 'Lada': ['AvtoVAZ', 'VAZ'],
    'Lamborghini': [], 'Land Rover': [], 'Lexus': [], 'Li Auto': ['Lixiang'], 'Lifan': [], 'Lincoln': [],
    'Livan': [], 'Maserati': [], 'Mazda': [], 'Mercedes-Benz': ['Mercedes'], 'MG': ['MG Motor'], 'Mini': ['MINI'],
    'Mitsubishi': ['Mitsubishi Motors'], 'Moskvich': [], 'Nissan': [], 'Omoda': [], 'Opel': [], 'Peugeot': [],
    'Porsche': [], 'Ravon': [], 'Renault': [], 'Rolls-Royce': [], 'Seat': ['SEAT'], 'Skoda': ['Škoda', 'Škoda Auto'],
    'Smart': ['smart'], 'Solaris': [], 'SsangYong': ['KGM'], 'Subaru': [], 'Suzuki': [], 'Tank': [], 'Tenet': [],
    'Tesla': [], 'Toyota': [], 'Volkswagen': [], 'Volvo': [], 'Voyah': [], 'Zeekr': [],
    'ГАЗ': ['GAZ'], 'УАЗ': ['UAZ'], 'ЗАЗ': ['ZAZ'], 'КамАЗ': ['KAMAZ'], 'ТагАЗ': ['TagAZ'],
}

# Актуальные модели марок, которых в открытых данных мало или нет
EXTRA = {
    'Lada': ['Granta', 'Granta Cross', 'Vesta', 'Vesta SW', 'Vesta Cross', 'Niva Legend', 'Niva Travel', 'Largus',
             'XRAY', 'Iskra', 'Kalina', 'Priora', 'Samara', '2104', '2105', '2106', '2107', '2109', '2110',
             '2112', '2114', '2115', '4x4'],
    'Haval': ['Jolion', 'F7', 'F7x', 'Dargo', 'H6', 'H9', 'M6', 'H3', 'H5', 'H2'],
    'Tank': ['300', '400', '500', '700'],
    'Chery': ['Tiggo 4', 'Tiggo 4 Pro', 'Tiggo 7 Pro', 'Tiggo 7 Pro Max', 'Tiggo 8', 'Tiggo 8 Pro',
              'Tiggo 8 Pro Max', 'Tiggo 9', 'Arrizo 5', 'Arrizo 8', 'Tiggo 2', 'Tiggo 3', 'Tiggo 5'],
    'Geely': ['Coolray', 'Atlas', 'Atlas Pro', 'Monjaro', 'Okavango', 'Tugella', 'Emgrand', 'Emgrand X7',
              'Preface', 'Cityray', 'Belgee X50'],
    'Changan': ['CS35 Plus', 'CS55 Plus', 'CS75 Plus', 'CS85', 'CS95', 'UNI-K', 'UNI-V', 'UNI-T', 'UNI-S',
                'Alsvin', 'Hunter Plus', 'Lamore', 'Eado Plus'],
    'Exeed': ['LX', 'TXL', 'VX', 'RX', 'Exlantix ES', 'Exlantix ET'],
    'Omoda': ['C5', 'S5', 'C7'],
    'Jaecoo': ['J7', 'J8'],
    'Jetour': ['Dashing', 'X70', 'X70 Plus', 'X90 Plus', 'T2', 'Traveller'],
    'Li Auto': ['L6', 'L7', 'L8', 'L9', 'One', 'Mega'],
    'Zeekr': ['001', '007', '009', 'X', '7X'],
    'Voyah': ['Free', 'Dream', 'Passion', 'Courage'],
    'Moskvich': ['3', '3e', '6'],
    'Kaiyi': ['E5', 'X3 Pro', 'X7'],
    'Solaris': ['HS', 'KRS', 'KRX'],
    'Belgee': ['X50', 'X70'],
    'Tenet': ['T4', 'T7', 'T8'],
    'Livan': ['X3 Pro', 'X6 Pro', 'S6 Pro'],
    'GAC': ['GS3', 'GS4', 'GS8', 'GN8', 'M8', 'Emkoo', 'Empow'],
    'FAW': ['Bestune T55', 'Bestune T77', 'Bestune T90', 'Bestune B70'],
    'Hongqi': ['H5', 'H9', 'HS5', 'HS7', 'E-HS9'],
    'BAIC': ['X35', 'X55', 'X7', 'U5 Plus', 'BJ40', 'BJ60'],
    'JAC': ['JS4', 'JS6', 'J7', 'T8', 'T9', 'S3', 'S5'],
    'Knewstar': ['001'],
    'Dongfeng': ['580', 'Shine Max', 'Huge', 'AX7', 'Fengon'],
    'BYD': ['Song Plus', 'Han', 'Tang', 'Seal', 'Atto 3', 'Qin Plus', 'Song L'],
    'ГАЗ': ['Газель', 'Газель Next', 'Газель Бизнес', 'Соболь', 'Волга'],
    'УАЗ': ['Патриот', 'Хантер', 'Буханка', 'Профи', 'Пикап'],
}

BAD = re.compile(r'\b(concept|prototype|show car|study|race car|racing|rally|le mans|gt\d? race|dakar|'
                 r'formula|f1|kit car|one-off|replica|police|ambulance|taxi)\b', re.I)


def clean(brand, aliases, name):
    name = re.sub(r'\s+', ' ', str(name or '')).strip()
    if not name or re.fullmatch(r'Q\d+', name) or BAD.search(name) or len(name) > 40:
        return None
    for prefix in sorted([brand] + aliases, key=len, reverse=True):
        if name.lower().startswith(prefix.lower() + ' '):
            name = name[len(prefix) + 1:].strip()
            break
        if name.lower() == prefix.lower():
            return None
    # «1 Series (F40)» → «1 Series»: кузов в скобках в цеху не пишут
    name = re.sub(r'\s*\([^)]*\)\s*$', '', name).strip()
    if not name or re.fullmatch(r'\(?\d{4}\)?', name):
        return None
    # Подписи на других языках — как пишут у нас: «3 Serisi» → «3 Series»
    name = re.sub(r'\b(Serisi|Reihe|Série)\b', 'Series', name)
    name = re.sub(r'\bKlasse\b', 'Class', name)
    if brand == 'Mercedes-Benz':
        name = name.replace('-Series', '-Class')
    return name


def main(folder):
    wiki = json.load(open(os.path.join(folder, 'wikidata.json'), encoding='utf-8'))
    glob = json.load(open(os.path.join(folder, 'global.json'), encoding='utf-8'))
    lookup = {}
    for brand, aliases in BRANDS.items():
        for name in [brand] + aliases:
            lookup[name.lower()] = brand
    found = {brand: [] for brand in BRANDS}
    common = {brand: [] for brand in BRANDS}
    for brand_label, items in glob.items():
        brand = lookup.get(str(brand_label).lower())
        if brand:
            common[brand].extend(items)
    for brand_label, maker_label, model in wiki:
        brand = lookup.get(str(brand_label or '').lower()) or lookup.get(str(maker_label or '').lower())
        # Только из Wikidata и похоже на заводской код («AA», «AE») — пропускаем
        if brand and not re.fullmatch(r'[A-Z]{1,2}', str(model).strip()):
            found[brand].append(model)
    out = {}
    for brand, items in found.items():
        names, keys = [], set()
        for raw in list(EXTRA.get(brand, [])) + common[brand] + items:
            name = clean(brand, BRANDS[brand], raw)
            key = re.sub(r'[^0-9a-zа-я]', '', (name or '').lower())
            if name and key and key not in keys:
                keys.add(key)
                names.append(name)
        # Свежие (дополнение) и частые (global-car-models) — первыми, остальное по алфавиту
        first = set(EXTRA.get(brand, [])) | {clean(brand, BRANDS[brand], x) for x in common[brand]}
        top = [n for n in names if n in first]
        rest = sorted((n for n in names if n not in first), key=str.lower)
        out[brand] = (top + rest)[:400]
    data = {
        'sources': ['Wikidata (CC0)', 'global-car-models © 2025 Global Car Models, MIT License',
                    'дополнение — каталоги производителей'],
        'brands': dict(sorted(out.items(), key=lambda kv: kv[0].lower())),
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    total = sum(len(v) for v in out.values())
    print(f'Марок: {len(out)}, моделей: {total}, файл: {os.path.getsize(OUT) // 1024} КБ')
    for b in ('Toyota', 'Lada', 'Haval', 'Chery', 'BMW'):
        print(' ', b, len(out[b]), out[b][:12])


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'build', 'car_sources'))
