"""
Товар мойки со склада — в прайсе мойки одной ценой, а не по классам машин.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('wash_goods_price')

from config import init_db, SessionLocal
from models.stock import GOODS
from services import directions
from services.stock_service import StockService
from webui import price_api

init_db()
db = SessionLocal()
stock = StockService(db)
stock.set_enabled(True)
directions.set_enabled(db, True, True)
stock.save_item(None, direction='wash', kind=GOODS, name='Ароматизатор', price=300)
db.close()

key = price_api.login('0000')['key']
rows = price_api.wash(key)['rows']
goods = [r for r in rows if r['name'] == 'Ароматизатор']
check('товар мойки в прайсе с одной ценой', goods and goods[0]['goods'] and goods[0]['price'] == 300
      and 'classes' not in goods[0], str(goods))
finish()
