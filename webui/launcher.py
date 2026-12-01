"""
Окно нового вида: Edge без адресной строки — выглядит как окно программы.
Edge есть в любой Windows 10/11. Своя папка профиля: окно не смешивается
с браузером человека (вкладки, расширения, входы).
"""
import os
import subprocess

from logger import log

EDGE_PATHS = (
    os.path.expandvars(r'%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe'),
    os.path.expandvars(r'%ProgramFiles%\Microsoft\Edge\Application\msedge.exe'),
    os.path.expandvars(r'%LocalAppData%\Microsoft\Edge\Application\msedge.exe'),
)


def edge_path():
    return next((p for p in EDGE_PATHS if os.path.isfile(p)), None)


def profile_dir():
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    path = os.path.join(base, 'TireShop', 'webui')
    os.makedirs(path, exist_ok=True)
    return path


_windows = []


def close_windows():
    """Закрыть окна нового вида (перед перезапуском после обновления)."""
    for window in _windows:
        try:
            window.terminate()
        except Exception:
            pass


def open_window(url, width=1440, height=900):
    """Открыть окно; нет Edge — обычным браузером (вид тот же, с адресной строкой)."""
    edge = edge_path()
    if edge is None:
        import webbrowser
        log.warning('Новый вид: Edge не найден — открываю в браузере по умолчанию')
        webbrowser.open(url)
        return False
    window = subprocess.Popen([edge, f'--app={url}', f'--window-size={width},{height}',
                               f'--user-data-dir={profile_dir()}', '--no-first-run',
                               '--disable-features=Translate', '--start-maximized'])
    _windows.append(window)
    return window
