"""
Свой бренд партнёра в программе (решение владельца 02.12.2026).

Включает владелец «Заезда» в админке, в карточке заказчика («Свой бренд»).
Сервер при каждом обмене говорит: включено ли и какая версия логотипа.
Включено и логотип есть — программа берёт его с сервера и делает:

  · значок окна (в панели задач и в углу окна) — из логотипа;
  · ярлык на рабочем столе с названием точки и этим значком.

Выключили — значок и ярлык снова «Заезд». Сам файл программы один у всех:
отдельная сборка под каждого сломала бы обновление и подпись версий.

Название на экране и так своё у каждой точки: «Настройки» → «Название на
экране». С включённым брендом, если там пусто, берётся название из
«Оформления» в дашборде.
"""
import io
import os
import subprocess
import sys

from logger import log

ON, NAME, VERSION = 'own_brand', 'own_brand_name', 'own_brand_logo'
SHORTCUT_STATE = 'own_brand_shortcut'
FOLDER = 'brand'
ICON_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
DEFAULT_NAME = 'Заезд'
# Ярлыки, которые программа ставила раньше: их меняем на новый
OLD_SHORTCUTS = ('Шиномонтаж', 'Заезд')


def _dir():
    """Папка brand рядом с базой: переезжает вместе с ней."""
    from config import get_app_dir, get_db_file_path
    db_file = get_db_file_path()
    return os.path.join(os.path.dirname(os.path.abspath(db_file)) if db_file else get_app_dir(), FOLDER)


def icon_file():
    return os.path.join(_dir(), 'app.ico')


def app_icon_file():
    """Значок «Заезда» из сборки (или из папки проекта)."""
    base = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, 'assets', 'app.ico')


def is_on(db):
    from services.settings_service import SettingsService
    return SettingsService(db).get(ON, '0') == '1'


def current_icon(db):
    """Какой значок у окна сейчас: партнёра (если включён и сделан) или «Заезда»."""
    path = icon_file()
    if is_on(db) and os.path.isfile(path):
        return path
    return app_icon_file()


def server_name(db):
    from services.settings_service import SettingsService
    return (SettingsService(db).get(NAME, '') or '').strip() if is_on(db) else ''


def make_icon(png_bytes):
    """PNG логотипа → .ico со всеми размерами. Возвращает путь."""
    from PIL import Image
    image = Image.open(io.BytesIO(png_bytes)).convert('RGBA')
    # Поля вокруг логотипа срезаем: в значке 16×16 каждый пиксель на счету
    box = image.getbbox()
    if box:
        image = image.crop(box)
    side = max(image.size)
    square = Image.new('RGBA', (side, side), (255, 255, 255, 0))
    square.paste(image, ((side - image.width) // 2, (side - image.height) // 2), image)
    square = square.resize((256, 256), Image.LANCZOS)
    os.makedirs(_dir(), exist_ok=True)
    tmp = icon_file() + '.tmp'
    square.save(tmp, format='ICO', sizes=ICON_SIZES)
    os.replace(tmp, icon_file())
    with open(os.path.join(_dir(), 'logo.png'), 'wb') as f:
        f.write(png_bytes)
    return icon_file()


def adopt(db, info, fetch_logo):
    """
    Ответ сервера при обмене: {'own': bool, 'name': str, 'logo': версия}.
    fetch_logo() — байты PNG с сервера. Возвращает True, если что-то поменялось.
    """
    from services.settings_service import SettingsService
    if not isinstance(info, dict):
        return False
    settings = SettingsService(db)
    on = bool(info.get('own'))
    version = str(info.get('logo') or '') if on else ''
    name = ' '.join(str(info.get('name') or '').split())[:60] if on else ''
    changed = (settings.get(ON, '0') == '1') != on or settings.get(NAME, '') != name
    if on and version and (version != settings.get(VERSION, '') or not os.path.isfile(icon_file())):
        try:
            make_icon(fetch_logo())
            changed = True
        except Exception as e:
            log.warning(f'Свой бренд: значок из логотипа не сделан: {e}')
            version = settings.get(VERSION, '')
    if on and not version and os.path.isfile(icon_file()):
        # Логотип убрали в дашборде — значок снова «Заезда»
        _drop_icon()
        changed = True
    if not on and os.path.isfile(icon_file()):
        _drop_icon()
        changed = True
    if changed or settings.get(VERSION, '') != version:
        settings.set(ON, '1' if on else '0')
        settings.set(NAME, name)
        settings.set(VERSION, version)
    if changed:
        log.info(f'Свой бренд: {"включён — " + (name or "без названия") if on else "выключен"}')
    return changed


def _drop_icon():
    for name in ('app.ico', 'logo.png'):
        try:
            os.remove(os.path.join(_dir(), name))
        except OSError:
            pass


def display_name(db):
    """Название для ярлыка: «Название на экране», иначе с сервера, иначе «Заезд»."""
    from services.settings_service import SettingsService
    own = (SettingsService(db).get('brand_name', '') or '').strip()
    if is_on(db):
        return own or server_name(db) or DEFAULT_NAME
    return DEFAULT_NAME


def _safe(name):
    bad = '<>:"/\\|?*'
    return ''.join('_' if ch in bad else ch for ch in name).strip(' .') or DEFAULT_NAME


def refresh_shortcut(db, force=False):
    """
    Ярлык на рабочем столе под бренд: название и значок. Меняем только наш
    ярлык — тот, что ведёт на эту программу; чужие не трогаем.
    """
    from services.settings_service import SettingsService
    if not getattr(sys, 'frozen', False) or os.name != 'nt':
        return False
    name = _safe(display_name(db))
    # Значок «Заезда» берём из самого exe: assets сборки лежат во временной
    # папке, которой после закрытия программы нет
    icon = icon_file() if is_on(db) and os.path.isfile(icon_file()) else sys.executable
    state = f'{name}|{icon}|{os.path.getmtime(icon) if os.path.isfile(icon) else 0}'
    settings = SettingsService(db)
    if not force and settings.get(SHORTCUT_STATE, '') == state:
        return False
    exe = sys.executable
    olds = ';'.join(dict.fromkeys(list(OLD_SHORTCUTS) + [settings.get(SHORTCUT_STATE, '').split('|')[0]]))
    # Ищем наши ярлыки (ведут на этот exe) среди старых названий; был — заменяем,
    # не было ни одного — новый не ставим: человек мог убрать его нарочно
    script = (
        "$w=New-Object -ComObject WScript.Shell;$d=[Environment]::GetFolderPath('Desktop');$had=$false;"
        "foreach($n in ($env:ZD_OLD -split ';')){if(-not $n){continue};$p=Join-Path $d ($n+'.lnk');"
        "if(Test-Path -LiteralPath $p){$s=$w.CreateShortcut($p);"
        "if($s.TargetPath -ieq $env:ZD_EXE){Remove-Item -LiteralPath $p -Force;$had=$true}}};"
        "if($had){$s=$w.CreateShortcut((Join-Path $d ($env:ZD_NAME+'.lnk')));$s.TargetPath=$env:ZD_EXE;"
        "$s.WorkingDirectory=$env:ZD_DIR;$s.IconLocation=$env:ZD_ICON+',0';$s.Save();'made'}")
    env = dict(os.environ, ZD_OLD=olds, ZD_EXE=exe, ZD_DIR=os.path.dirname(exe), ZD_NAME=name,
               ZD_ICON=icon)
    try:
        done = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                              env=env, timeout=30, capture_output=True, text=True,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception as e:
        log.warning(f'Свой бренд: ярлык не обновлён: {e}')
        return False
    settings.set(SHORTCUT_STATE, state)
    if 'made' in (done.stdout or ''):
        log.info(f'Ярлык на рабочем столе: «{name}»')
        return True
    return False
