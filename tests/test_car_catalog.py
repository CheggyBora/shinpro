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

# Марки по-русски (02.12.2026)
for ru, brand in (('тойота', 'Toyota'), ('Хендай', 'Hyundai'), ('хундай', 'Hyundai'), ('мерс', 'Mercedes-Benz'),
                  ('ВАЗ', 'Lada'), ('шкода', 'Skoda'), ('фольксваген', 'Volkswagen'), ('Хавал', 'Haval'),
                  ('джили', 'Geely'), ('uaz', 'УАЗ'), ('ленд ровер', 'Land Rover')):
    check(f'«{ru}» → {brand}', car_catalog.canonical_brand(ru) == brand, car_catalog.canonical_brand(ru))
ru_order = service.create_order('Е400ЕЕ77', 'R16', 'car', create_client=False, car_brand='тойота', car_model='Камри')
check('вписали по-русски — сохранилось Toyota', ru_order.car.brand == 'Toyota', ru_order.car.title)
check('модели по русской марке', 'Camry' in orders_api.car_models('тойота')['models'])
ru = orders_api.car_brands()['ru']
check('у марок русские подписи для поиска', 'Тойота' in ru['Toyota'] and 'Хундай' in ru['Hyundai'], str(ru.get('Hyundai')))
# Модели по-русски — только для поиска; сохраняется как в справочнике
res = orders_api.car_models('Toyota')
check('у моделей русские написания для поиска', 'Камри' in res['ru']['Camry'] and 'Крузак' in res['ru']['Land Cruiser'],
      str(res['ru'].get('Land Cruiser')))
check('и у тех, что не размечены вручную, — по буквам', res['ru'].get('Avalon') == 'Авалон', res['ru'].get('Avalon'))
for brand, ru, model in (('Toyota', 'камри', 'Camry'), ('тойота', 'крузак', 'Land Cruiser'), ('Lada', 'веста', 'Vesta'),
                         ('Kia', 'спортейдж', 'Sportage'), ('BMW', 'трёшка', '3 Series'), ('BMW', 'X5', 'X5')):
    check(f'{brand} «{ru}» → {model}', car_catalog.canonical_model(brand, ru) == model, car_catalog.canonical_model(brand, ru))
check('незнакомая модель — как вписали', car_catalog.canonical_model('Toyota', 'Самодел 1') == 'Самодел 1')
ru_model = service.create_order('К500КК77', 'R16', 'car', create_client=False, car_brand='тойота', car_model='камри')
check('вписали «тойота камри» — сохранилось Toyota Camry', ru_model.car.title == 'Toyota Camry', ru_model.car.title)
from services.car_brands_ru import RU
check('русские названия есть у всех марок справочника', not [b for b in car_catalog.catalog() if b not in RU],
      str([b for b in car_catalog.catalog() if b not in RU]))

finish()
