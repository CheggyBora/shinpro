"""
Сервер для клиента — сборка без исходного кода и её обновления (30.11.2026).

Наш сервер после каждой раскатки собирает «сервер для клиента»
(update.sh → manage.py client-package):
  · код — в собранном виде (.pyc), исходников .py в сборке нет;
  · подпись нашим ключом (тем же, которым подписаны лицензии);
  · версия — время сборки.

Сервер клиента раз в сутки (tire-selfupdate.timer → deploy/self_update.sh)
спрашивает наш: есть ли новее? Отдаём только по действующей лицензии и
только сборки, выпущенные до «обновления до» из лицензии. Перед установкой
сервер клиента сверяет подпись с нашим ключом, снимает копию базы — и
дальше как обычная раскатка (deploy/update.sh).

Программа цеха для его точек приходит тем же путём: последняя
выпущенная всем, тоже не новее срока обновлений.

.pyc собирается тем Python, что стоит на нашем сервере. Клиенту нужна
та же версия Ubuntu (24.04) — установщик это проверяет.
"""
import base64
import compileall
import hashlib
import json
import os
import shutil
import sys
import tarfile
import tempfile
from datetime import date, datetime

from app.config import settings
from app.utils import now as shop_now

PREFIX = b'tireshop-server-package:'
NAME = 'tire-server-client.tar.gz'
# Что из папки сервера входит в сборку
INCLUDE = ['app', 'migrations', 'deploy', 'manage.py', 'alembic.ini', 'requirements.txt']
# Чего в сборке быть не должно никогда
SKIP_DIRS = {'__pycache__', 'tests', 'photos', 'plate-models', 'downloads', 'venv', '.git'}
SKIP_FILES = {'.env'}


class PackageError(ValueError):
    """Текст — для человека."""


def _dir():
    return os.path.join(settings.DOWNLOAD_DIR, 'client-server')


def package_path():
    return os.path.join(_dir(), NAME)


def info():
    try:
        with open(package_path() + '.json', encoding='utf-8') as file:
            meta = json.load(file)
        return meta if os.path.isfile(package_path()) else None
    except (OSError, ValueError):
        return None


def _copy_tree(source, target):
    for root, dirs, files in os.walk(source):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        rel = os.path.relpath(root, source)
        os.makedirs(os.path.join(target, rel), exist_ok=True)
        for name in files:
            if name in SKIP_FILES or name.endswith(('.pyc', '.db')):
                continue
            shutil.copy2(os.path.join(root, name), os.path.join(target, rel, name))


def build(app_dir):
    """Собрать и подписать. Возвращает сведения о сборке."""
    from app.services import plan_sign
    with tempfile.TemporaryDirectory(prefix='tire-client-') as work:
        root = os.path.join(work, 'server')
        os.makedirs(root)
        for item in INCLUDE:
            source = os.path.join(app_dir, item)
            if os.path.isdir(source):
                _copy_tree(source, os.path.join(root, item))
            elif os.path.isfile(source):
                shutil.copy2(source, os.path.join(root, item))
        # Код — собранным: .pyc рядом с файлом, сам .py убираем. Миграции
        # alembic читает только из .py — их оставляем (в них лишь схема базы)
        app_root = os.path.join(root, 'app')
        if not compileall.compile_dir(app_root, quiet=1, legacy=True, optimize=1):
            raise PackageError('Код не собрался')
        for base, _dirs, files in os.walk(app_root):
            for name in files:
                if name.endswith('.py'):
                    os.remove(os.path.join(base, name))
        manage = os.path.join(root, 'manage.py')
        with open(manage, encoding='utf-8') as file:
            source = file.read()
        # manage.py — короткая обёртка: настоящий код — в собранном виде
        compileall.compile_file(manage, quiet=1, legacy=True, optimize=1)
        os.replace(manage + 'c' if os.path.isfile(manage + 'c') else manage[:-3] + '.pyc',
                   os.path.join(root, 'manage_impl.pyc'))
        with open(manage, 'w', encoding='utf-8') as file:
            file.write('import runpy, os\nrunpy.run_path(os.path.join(os.path.dirname(os.path.abspath('
                       '__file__)), "manage_impl.pyc"), run_name="__main__")\n')
        del source
        version = int(shop_now().strftime('%Y%m%d%H%M'))
        admin = next((h for h in settings.HOME_HOSTS if h.startswith('admin.')), None)
        marker = {'version': version, 'python': f'{sys.version_info.major}.{sys.version_info.minor}',
                  'built_at': shop_now().replace(microsecond=0).isoformat(),
                  # Откуда сервер клиента берёт обновления
                  'central_url': f'https://{admin}' if admin else ''}
        with open(os.path.join(root, 'CLIENT_PACKAGE.json'), 'w', encoding='utf-8') as file:
            json.dump(marker, file)

        os.makedirs(_dir(), exist_ok=True)
        tmp = package_path() + '.new'
        with tarfile.open(tmp, 'w:gz') as tar:
            tar.add(root, arcname='server')
        digest = hashlib.sha256()
        with open(tmp, 'rb') as file:
            for block in iter(lambda: file.read(1024 * 1024), b''):
                digest.update(block)
        sha = digest.hexdigest()
        sig = plan_sign._private().sign(PREFIX + f'{version}:{sha}'.encode('ascii'))
        os.replace(tmp, package_path())
        meta = dict(marker, sha256=sha, size=os.path.getsize(package_path()),
                    sig=base64.b64encode(sig).decode('ascii'))
        with open(package_path() + '.json', 'w', encoding='utf-8') as file:
            json.dump(meta, file)
        return meta


def signature_ok(meta, public_b64):
    """Сервер клиента: подписана ли сборка нашим ключом."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64)).verify(
            base64.b64decode(meta['sig'], validate=True),
            PREFIX + f"{int(meta['version'])}:{meta['sha256']}".encode('ascii'))
        return True
    except (ImportError, InvalidSignature, ValueError, TypeError, KeyError):
        return False


def _released_on(version):
    text = str(version)
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def allowed(license_blob, version):
    """
    Наш сервер: можно ли этой лицензии взять сборку этой версии. Возвращает
    данные лицензии; нельзя — PackageError с понятным текстом.
    """
    from app.services import license, plan_sign
    payload = license.verify(license_blob, plan_sign.public_key())
    if payload is None:
        raise PackageError('Лицензия не наша')
    try:
        until = date.fromisoformat(payload['updates_until'])
    except (KeyError, ValueError):
        raise PackageError('В лицензии нет срока обновлений')
    if version and _released_on(version) > until:
        raise PackageError(f'Обновления по лицензии — до {until:%d.%m.%Y}. Продлите, чтобы получить новую версию')
    return payload


def program_for_license(license_blob):
    """Программа цеха для точек клиента: выпущенная всем, если не новее срока."""
    from app.services import onboarding
    main = onboarding.program_info()
    if not main.get('exists'):
        return None, None
    try:
        allowed(license_blob, int(main.get('version') or 0) or None)
    except PackageError:
        return None, None
    return onboarding.program_path(), main
