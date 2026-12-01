"""
Куда поставить программу при первом запуске (решение владельца 27.10.2026,
сделано 30.11.2026).

Программу скачивают и запускают прямо из «Загрузок». База ложится рядом
с программой, а «Загрузки» чистят, и вместе с ними пропали бы наряды.
Поэтому при первом запуске из «Загрузок», с рабочего стола или из
временной папки программа предлагает поставить себя в C:\\RIF и делает
ярлык на рабочем столе. Отказались — работает там, где запущена.

Если рядом уже лежит база, программа давно стоит — ничего не спрашиваем.
"""
import os
import shutil
import subprocess
import sys

from logger import log

TARGET = r'C:\RIF'
FALLBACK = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'RIF')
DB_NAME = 'tire_shop.db'
SHORTCUT = 'Шиномонтаж.lnk'


def _looks_temporary(folder):
    low = folder.lower()
    marks = ('\\downloads', '\\загрузки', '\\desktop', '\\рабочий стол', '\\temp', '\\tmp',
             '\\appdata\\local\\microsoft\\windows\\inetcache')
    return any(mark in low for mark in marks)


def should_offer():
    if not getattr(sys, 'frozen', False) or os.name != 'nt':
        return False
    folder = os.path.dirname(sys.executable)
    if os.path.normcase(folder) in (os.path.normcase(TARGET), os.path.normcase(FALLBACK)):
        return False
    if os.path.exists(os.path.join(folder, DB_NAME)):
        return False
    return _looks_temporary(folder)


def _make_shortcut(exe):
    """Ярлык на рабочем столе — через WScript.Shell (есть в любой Windows)."""
    desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
    link = os.path.join(desktop, SHORTCUT)
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:RIF_LINK);"
              "$s.TargetPath=$env:RIF_EXE;$s.WorkingDirectory=$env:RIF_DIR;$s.Save()")
    env = dict(os.environ, RIF_LINK=link, RIF_EXE=exe, RIF_DIR=os.path.dirname(exe))
    try:
        subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', script],
                       env=env, timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception as e:
        log.warning(f'Ярлык не создан: {e}')


def _lock_folder(folder):
    """
    Папка в корне C:\ наследует права «менять может любой пользователь
    компьютера» — тогда программу мог бы подменить кто угодно. Оставляем
    права только этому пользователю, системе и администраторам.
    """
    user = f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}".strip('\\')
    try:
        subprocess.run(['icacls', folder, '/inheritance:r',
                        '/grant:r', f'{user}:(OI)(CI)F', '*S-1-5-18:(OI)(CI)F', '*S-1-5-32-544:(OI)(CI)F'],
                       timeout=30, capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except Exception as e:
        log.warning(f'Права на папку {folder} не поставлены: {e}')


def _copy_to(folder):
    fresh = not os.path.isdir(folder)
    os.makedirs(folder, exist_ok=True)
    if fresh:
        _lock_folder(folder)
    target = os.path.join(folder, os.path.basename(sys.executable))
    shutil.copy2(sys.executable, target)
    return target


def offer():
    """Спросить и перенести. Перенесли — запускаем оттуда и выходим."""
    if not should_offer():
        return
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.withdraw()
    try:
        place = TARGET
        if os.path.exists(os.path.join(TARGET, DB_NAME)):
            messagebox.showinfo(
                'Программа уже стоит',
                f'В {TARGET} программа уже стоит, с базой. Откройте её ярлыком на рабочем столе. '
                'Эту копию можно удалить.', parent=root)
            return
        yes = messagebox.askyesno(
            'Куда поставить программу',
            f'Программа запущена из папки «{os.path.basename(os.path.dirname(sys.executable))}». '
            'Такие папки чистят, и вместе с ними пропали бы наряды.\n\n'
            f'Поставить программу в {TARGET} и сделать ярлык на рабочем столе?\n'
            '(Рекомендуем. «Нет» — работать прямо отсюда.)', parent=root)
        if not yes:
            return
        try:
            exe = _copy_to(place)
        except OSError:
            place = FALLBACK
            exe = _copy_to(place)
        _make_shortcut(exe)
        log.info(f'Программа поставлена в {place}')
        # Новая копия — со своей распаковкой, иначе останется без файлов,
        # когда эта закроется (services/updater.fresh_env)
        from services.updater import fresh_env
        subprocess.Popen([exe], cwd=place, close_fds=True, env=fresh_env())
    finally:
        root.destroy()
    sys.exit(0)
