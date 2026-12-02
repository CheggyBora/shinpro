"""
Справочник марок и моделей (решение владельца 02.12.2026).

Вшит в программу (assets/car_catalog.json): поиск работает без интернета,
мгновенно, и номера и клиенты никуда не уходят. Собран из открытых данных,
которые разрешено использовать в продаваемой программе: Wikidata (CC0) и
global-car-models (MIT) — tools/car_catalog_build.py.

Чего нет в справочнике, вписывают руками: марка и модель запоминаются за
машиной и дальше подсказываются наравне со справочником.
"""
import json
import os
import sys

_FILE = 'car_catalog.json'
_cache = None


def _path():
    base = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, 'assets', _FILE)


def catalog():
    """{марка: [модели]} из справочника; нет файла — пусто (вписывают руками)."""
    global _cache
    if _cache is None:
        try:
            with open(_path(), encoding='utf-8') as f:
                data = json.load(f)
            _cache = {str(k): [str(m) for m in v] for k, v in (data.get('brands') or {}).items()}
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _key(text):
    return ''.join(ch for ch in str(text or '').lower().replace('ё', 'е') if ch.isalnum())


def brands(db):
    """Марки: сначала встречавшиеся у ваших машин (чаще — выше), потом справочник."""
    from sqlalchemy import func
    from models import Car
    seen = [b for (b,) in db.query(Car.brand).filter(Car.brand.isnot(None))
            .group_by(Car.brand).order_by(func.count(Car.id).desc()).limit(200).all()]
    out, keys = [], set()
    for name in seen + sorted(catalog(), key=str.lower):
        k = _key(name)
        if k and k not in keys:
            keys.add(k)
            out.append(name)
    return out


def models(db, brand):
    """Модели марки: ваши (вписанные раньше) и из справочника. Марку можно по-русски."""
    from models import Car
    brand = canonical_brand(brand)
    k = _key(brand)
    if not k:
        return []
    known = next((v for name, v in catalog().items() if _key(name) == k), [])
    seen = [m for (m,) in db.query(Car.model).filter(Car.brand.isnot(None), Car.model.isnot(None))
            .filter(Car.brand.ilike(str(brand).strip())).distinct().all()]
    out, keys = [], set()
    for name in seen + list(known):
        mk = _key(name)
        if mk and mk not in keys:
            keys.add(mk)
            out.append(name)
    return out


def canonical_brand(brand):
    """
    «bmw» → «BMW», «тойота» → «Toyota», «мерс» → «Mercedes-Benz»: марка
    пишется одинаково у всех машин. Нет в справочнике — как вписали.
    """
    k = _key(brand)
    if not k:
        return brand
    for name in catalog():
        if _key(name) == k:
            return name
    return _aliases().get(k, brand)


_alias_cache = None


def _aliases():
    """Русские (и прочие) написания → марка справочника (services/car_brands_ru)."""
    global _alias_cache
    if _alias_cache is None:
        from services.car_brands_ru import RU
        known = set(catalog())
        _alias_cache = {}
        for brand, names in RU.items():
            if known and brand not in known:
                continue
            for name in names:
                _alias_cache.setdefault(_key(name), brand)
    return _alias_cache


def model_labels(brand, names):
    """Русские написания моделей для поиска: {'Camry': 'Камри'} (services/car_models_ru)."""
    from services.car_models_ru import label
    brand = canonical_brand(brand)
    out = {}
    for name in names:
        text = label(brand, name)
        if text:
            out[name] = text
    return out


def canonical_model(brand, model):
    """
    Вписали модель по-русски целиком и не выбрали из списка: «камри» →
    Camry, «крузак» → Land Cruiser. Не узнали — как вписали.
    """
    k = _key(model)
    if not k:
        return model
    brand = canonical_brand(brand)
    known = next((v for name, v in catalog().items() if _key(name) == _key(brand)), [])
    for name in known:
        if _key(name) == k:
            return name
    labels = model_labels(brand, known)
    for name, text in labels.items():
        if any(_key(x) == k for x in text.split(',')):
            return name
    return model


def ru_labels():
    """Подписи к маркам в подсказке: {'Toyota': 'Тойота, Таёта, Тоёта'} — по ним ищется по-русски."""
    from services.car_brands_ru import RU
    known = set(catalog())
    return {brand: ', '.join(dict.fromkeys(names)) for brand, names in RU.items() if not known or brand in known}
