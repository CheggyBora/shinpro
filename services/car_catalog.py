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
    return ''.join(ch for ch in str(text or '').lower() if ch.isalnum())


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
    """Модели марки: ваши (вписанные раньше) и из справочника."""
    from models import Car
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
    """«bmw» → «BMW», если такая марка есть в справочнике: одинаково у всех машин."""
    k = _key(brand)
    for name in catalog():
        if _key(name) == k:
            return name
    return brand
