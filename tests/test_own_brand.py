"""
Свой бренд партнёра в программе (02.12.2026): сервер сказал «включено» и
дал логотип — значок окна из логотипа, название из «Оформления» (если своё
на экране не вписано); выключили — снова значок и название «Заезда».
"""
import _setup
from _setup import use_temp_db, check, finish

import io
import os
import urllib.request

use_temp_db('own_brand')

from config import init_db, SessionLocal
from services import brand_service
from services.settings_service import SettingsService

init_db()
db = SessionLocal()

from PIL import Image
raw = io.BytesIO()
Image.new('RGBA', (512, 512), (0, 0, 0, 0)).save(raw, 'PNG')
img = Image.open(io.BytesIO(raw.getvalue())).convert('RGBA')
img.paste((220, 40, 40, 255), (156, 206, 356, 306))
logo = io.BytesIO()
img.save(logo, 'PNG')
LOGO = logo.getvalue()
fetched = []


def fetch():
    fetched.append(1)
    return LOGO


check('по умолчанию — значок «Заезда»', brand_service.current_icon(db) == brand_service.app_icon_file())
changed = brand_service.adopt(db, {'own': True, 'name': 'Колёса+', 'logo': '20261202170000'}, fetch)
check('включили: логотип скачан, значок сделан', changed and fetched and os.path.isfile(brand_service.icon_file()))
with open(brand_service.icon_file(), 'rb') as f:
    ico = Image.open(io.BytesIO(f.read()))
check('значок — все размеры от 16 до 256', {(16, 16), (32, 32), (256, 256)} <= set(ico.info.get('sizes', [])),
      str(ico.info.get('sizes')))
check('окно берёт значок партнёра', brand_service.current_icon(db) == brand_service.icon_file())
check('название для ярлыка — с сервера', brand_service.display_name(db) == 'Колёса+')
SettingsService(db).set('brand_name', 'Колёса на Ленина')
check('своё «Название на экране» главнее', brand_service.display_name(db) == 'Колёса на Ленина')
SettingsService(db).set('brand_name', '')

fetched.clear()
brand_service.adopt(db, {'own': True, 'name': 'Колёса+', 'logo': '20261202170000'}, fetch)
check('та же версия — второй раз не качаем', not fetched)
brand_service.adopt(db, {'own': True, 'name': 'Колёса+', 'logo': '20261203090000'}, fetch)
check('новый логотип — качаем заново', fetched)

# Окно программы: значок и название в шапке
from webui import server
url = server.start()
base, token = url.split('/orders')[0].split('/welcome')[0], url.split('#token=')[1]
icon = urllib.request.urlopen(base + '/favicon.ico').read()
check('страницы отдают значок партнёра', icon == open(brand_service.icon_file(), 'rb').read())
req = urllib.request.Request(base + '/api/pages', headers={'X-Token': token})
import json
nav = json.loads(urllib.request.urlopen(req).read())
check('в шапке — название партнёра', nav['brand'] == 'Колёса+', nav['brand'])

changed = brand_service.adopt(db, {'own': False}, fetch)
check('выключили — значок убран', changed and not os.path.isfile(brand_service.icon_file()))
check('окно снова со значком «Заезда»', urllib.request.urlopen(base + '/favicon.ico').read()
      == open(brand_service.app_icon_file(), 'rb').read())
nav = json.loads(urllib.request.urlopen(req).read())
check('название с сервера больше не подставляется', nav['brand'] != 'Колёса+', nav['brand'])
check('ярлык не трогаем вне собранной программы', brand_service.refresh_shortcut(db) is False)
server.stop()
db.close()
finish()
