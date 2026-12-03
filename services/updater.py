"""
Обновление программы одной кнопкой (решение владельца 30.11.2026).

Владелец загружает новую версию в дашборд один раз («Заказчики» →
«Программа для точек»): сначала на пробу одной точке, потом всем. Сервер
говорит каждой программе, какая версия ей положена; программа сравнивает
отпечаток (sha256) своего файла с положенным и, если другой, показывает
«Вышла новая версия — Обновить».

Нажали «Обновить»:
    копия базы → скачать → сверить отпечаток → старый файл переименовать
    в .old.exe (Windows разрешает переименовать запущенную программу) →
    новый на его место → запустить новый → закрыть старый.
При следующем запуске .old.exe удаляется. База и настройки лежат рядом
и не трогаются.

Работает только у собранной программы (TireShop.exe): из исходников
обновлять нечего.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

from logger import log

KEY = 'update_info'
# Номер последней поставленной кнопкой версии: старее не ставим (откат)
VERSION_KEY = 'program_version'
CHECK_EVERY_SECONDS = 24 * 3600
NEW_SUFFIX = '.new.exe'
OLD_SUFFIX = '.old.exe'

_own = {'sha': None, 'heard': None}


class UpdateError(Exception):
    """Текст — для человека."""


def is_frozen():
    return bool(getattr(sys, 'frozen', False))


def own_sha():
    """Отпечаток своего файла программы ('' — запущена из исходников)."""
    if not is_frozen():
        return ''
    if _own['sha'] is None:
        digest = hashlib.sha256()
        with open(sys.executable, 'rb') as file:
            for block in iter(lambda: file.read(1024 * 1024), b''):
                digest.update(block)
        _own['sha'] = digest.hexdigest()
    return _own['sha']


def _settings(db):
    from services.settings_service import SettingsService
    return SettingsService(db)


def check(db):
    """
    Спросить сервер, какая версия положена. Возвращает сведения о новой
    ({'sha256', 'size', 'uploaded_at', 'note'}) или None и запоминает их —
    шапка программы показывает «Обновить», не дёргая сервер.
    """
    from services.sync_service import SyncService
    sync = SyncService(db)
    if not sync.get_key():
        return None
    answer = sync._call('GET', f'/sync/program?have={own_sha()}') or {}
    info = None
    if is_frozen() and answer.get('sha256') and answer['sha256'] != own_sha() \
            and int(answer.get('version') or 0) > installed_version(db):
        info = {key: answer.get(key) for key in ('sha256', 'size', 'uploaded_at', 'note', 'sig', 'version')}
    _settings(db).set(KEY, json.dumps(info, ensure_ascii=False) if info else '')
    return info


def heard(sha):
    """
    Сервер при обмене назвал положенную версию (владелец 03.12.2026: «выложил,
    а кнопки нет»). Не наша и ещё не спрашивали — спрашиваем сразу, в стороне:
    обмен ждать не должен.
    """
    if not sha or not is_frozen() or sha == _own['heard']:
        return
    _own['heard'] = sha
    if sha == own_sha():
        return

    def ask():
        from config import get_db
        db = get_db()
        try:
            check(db)
        except Exception as e:
            _own['heard'] = None      # спросим при следующем обмене
            log.debug(f'Обновление: не проверили ({e})')
        finally:
            db.close()

    threading.Thread(target=ask, name='updater-heard', daemon=True).start()


SIGN_PREFIX = b'tireshop-release:'


def signature_version(sha256_hex, signature_text):
    """
    Номер версии, если подпись «версия:подпись» сделана ключом сборки
    (открытая половина — services/release_key.py), иначе None.
    """
    import base64
    version, _, signature_b64 = (signature_text or '').strip().partition(':')
    if not version.isdigit() or not signature_b64:
        return None
    try:
        from services.release_key import PUBLIC_KEY
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(
            base64.b64decode(signature_b64, validate=True),
            SIGN_PREFIX + f'{int(version)}:{sha256_hex}'.encode('ascii'))
        return int(version)
    except (ImportError, InvalidSignature, ValueError, TypeError):
        return None


def installed_version(db):
    try:
        return int(_settings(db).get(VERSION_KEY, '0') or 0)
    except ValueError:
        return 0


def available(db):
    """Новая версия, о которой сервер сказал в последний раз, или None."""
    if not is_frozen():
        return None
    try:
        info = json.loads(_settings(db).get(KEY, '') or 'null')
    except ValueError:
        return None
    if not isinstance(info, dict) or not info.get('sha256') or info['sha256'] == own_sha():
        return None
    return info


def banner(db):
    """Для шапки нового вида: {'title', 'note'} или None."""
    info = available(db)
    if info is None:
        return None
    day = (info.get('uploaded_at') or '')[:10]
    when = f' от {day[8:10]}.{day[5:7]}' if len(day) == 10 else ''
    return {'id': info['sha256'][:16], 'title': f'Вышла новая версия программы{when}', 'note': info.get('note') or ''}


def download(db):
    """Скачать положенную версию рядом с программой и сверить. Возвращает путь."""
    from services.sync_service import SyncService, SyncError
    if not is_frozen():
        raise UpdateError('Обновляется только собранная программа (TireShop.exe)')
    info = check(db)
    if info is None:
        raise UpdateError('Новой версии нет — у вас последняя')
    try:
        body = SyncService(db)._call('GET', '/sync/program/file', raw=True)
    except SyncError as e:
        raise UpdateError(f'Не скачалось: {e}')
    digest = hashlib.sha256(body).hexdigest()
    if digest != info['sha256'] or body[:2] != b'MZ':
        raise UpdateError('Файл скачался с ошибкой. Попробуйте ещё раз')
    # Подпись ключом сборки: сервер мог быть взломан или подменён — без
    # верной подписи программу не ставим (30.11.2026)
    version = signature_version(digest, info.get('sig'))
    if version is None:
        log.error('Обновление: подпись не подошла — не ставим')
        raise UpdateError('У новой версии неверная подпись — ставить её нельзя. Сообщите разработчику')
    if version <= installed_version(db):
        raise UpdateError('Сервер предлагает версию не новее вашей — ставить её не нужно')
    path = sys.executable[:-4] + NEW_SUFFIX
    with open(path, 'wb') as file:
        file.write(body)
    # Номер запомним, когда файл встанет на место (install)
    _own['pending'] = version
    return path


def _backup():
    try:
        from config import get_db_file_path
        from services.backup_service import create_backup
        path = get_db_file_path()
        if path:
            create_backup(path)
    except Exception as e:
        log.error(f'Копия базы перед обновлением не сделана: {e}')


def swap(new_path):
    """Новый файл на место старого. Старый — рядом, .old.exe."""
    exe = sys.executable
    old = exe[:-4] + OLD_SUFFIX
    if os.path.exists(old):
        try:
            os.remove(old)
        except OSError:
            old = exe[:-4] + f'.old{int(time.time())}.exe'
    os.replace(exe, old)
    try:
        os.replace(new_path, exe)
    except OSError:
        # Не встал новый — возвращаем старый, программа должна запускаться
        os.replace(old, exe)
        raise UpdateError('Не получилось заменить файл программы')
    return exe


def fresh_env():
    """
    Окружение для запуска НОВОЙ копии программы из работающей.

    Программа — один файл (PyInstaller): при запуске она распаковывается во
    временную папку и пишет её в окружение (_PYI_*). Запущенная от неё без
    сброса копия решает, что она «дочерняя», и берёт ЭТУ папку, а эта
    копия, закрываясь, её удаляет — у новой пропадают свои файлы:
    «No module named '_overlapped'» после «Обновить» (02.12.2026).
    PYINSTALLER_RESET_ENVIRONMENT=1 — начать с чистого листа.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith('_PYI_') and k != '_MEIPASS2'}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    return env


def install(db, before_exit=None):
    """
    Всё целиком: копия базы, скачать, заменить, запустить новую версию и
    закрыть эту (через секунду — чтобы ответ успел уйти в окно).
    """
    _backup()
    new_path = download(db)
    exe = swap(new_path)
    _settings(db).set(VERSION_KEY, str(_own.get('pending') or 0))
    log.info('Обновление: новая версия на месте, перезапускаемся')

    def restart():
        time.sleep(1.0)
        try:
            if before_exit:
                before_exit()
        except Exception:
            pass
        try:
            from config import engine
            engine.dispose()
        except Exception:
            pass
        flags = 0
        if os.name == 'nt':
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen([exe], cwd=os.path.dirname(exe), close_fds=True, creationflags=flags,
                         env=fresh_env())
        os._exit(0)

    threading.Thread(target=restart, daemon=True).start()
    return {'ok': True, 'message': 'Обновляем — программа перезапустится через несколько секунд'}


def cleanup():
    """При запуске: убрать файлы прошлого обновления."""
    if not is_frozen():
        return
    folder = os.path.dirname(sys.executable)
    base = os.path.basename(sys.executable)[:-4].lower()
    for name in os.listdir(folder):
        low = name.lower()
        if low.startswith(base + '.old') and low.endswith('.exe') or low == base + NEW_SUFFIX:
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass


def start_background():
    """Проверять раз в день (и сразу после запуска) — в своём потоке."""
    if not is_frozen():
        return

    def loop():
        while True:
            from config import get_db
            db = get_db()
            try:
                check(db)
            except Exception as e:
                log.debug(f'Обновление: не проверили ({e})')
            finally:
                db.close()
            time.sleep(CHECK_EVERY_SECONDS)

    threading.Thread(target=loop, name='updater', daemon=True).start()
