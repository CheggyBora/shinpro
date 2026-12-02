"""
Справочник марок и моделей (02.12.2026): поиск без интернета, марка как в
справочнике, модели марки, вписанное руками — запоминается и подсказывается.
"""
import _setup
from _setup import use_temp_db, check, finish

import os

use_temp_db('car_catalog')
os.chdir(_setup.PROJECT_DIR)

from config import init_db, SessionLocal
from services import OrderService, car_catalog
from webui import orders_api

init_db()
db = SessionLocal()
cat = car_catalog.catalog()
check('справочник вшит: больше 50 марок', len(cat) > 50, str(len(cat)))
for brand in ('Toyota', 'Lada', 'Haval', 'Chery', 'Geely', 'BMW', 'Kia', 'УАЗ'):
    check(f'марка {brand} есть', brand in cat)
check('Haval: свежие модели первыми', cat['Haval'][:3] == ['Jolion', 'F7', 'F7x'], str(cat['Haval'][:5]))
check('BMW без турецких подписей', '3 Series' in cat['BMW'] and not any('Serisi' in m for m in cat['BMW']))
check('марка как в справочнике: bmw → BMW', car_catalog.canonical_brand('bmw') == 'BMW')
check('своя марка остаётся как вписали', car_catalog.canonical_brand('Москвич-412') == 'Москвич-412')

service = OrderService(db)
order = service.create_order('А100АА77', 'R16', 'car', create_client=False, car_brand='haval', car_model='Jolion')
check('марка записана как в справочнике', order.car.brand == 'Haval' and order.car.model == 'Jolion', order.car.title)
mine = service.create_order('В200ВВ77', 'R16', 'car', create_client=False, car_brand='Haval', car_model='H6 Hybrid Особая')
models = orders_api.car_models('HAVAL')['models']
check('модели марки: вписанные у вас — первыми', set(models[:2]) == {'H6 Hybrid Особая', 'Jolion'} and 'F7' in models, str(models[:4]))
own = service.create_order('С300СС77', 'R16', 'car', create_client=False, car_brand='Самоделкин', car_model='1')
brands = orders_api.car_brands()['brands']
check('своя марка — в подсказках, наравне со справочником', 'Самоделкин' in brands and 'Toyota' in brands)
check('пустая марка — моделей нет', orders_api.car_models('')['models'] == [])

finish()
