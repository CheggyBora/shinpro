"""
Подпись версий программы (решение владельца 30.11.2026: «чтобы было безопасно»).

Программа в цеху ставит обновление только с подписью, которую можно
сделать лишь ключом с компьютера, где собирают программу. Сервер и
дашборд ключа не знают: войди кто-то в «Заказчики» под владельцем или
на сам сервер — подменённую программу точки всё равно не поставят.

    python tools/release_key.py init                 создать ключ (один раз)
    python tools/release_key.py sign dist/TireShop.exe   подписать сборку

Ключ — %USERPROFILE%\\.tireshop\\release_signing_key.pem. В проект и в
git он не попадает никогда. Сохраните копию файла на флешку: без него
новые версии кнопкой «Обновить» не поставить (только скачать заново).
Открытая половина ключа лежит в services/release_key.py (программа) и
server/app/release_key.pub (сервер) — её показывать можно.
"""
import base64
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY_DIR = os.path.join(os.path.expanduser('~'), '.tireshop')
KEY_FILE = os.path.join(KEY_DIR, 'release_signing_key.pem')
PROGRAM_PUB = os.path.join(ROOT, 'services', 'release_key.py')
SERVER_PUB = os.path.join(ROOT, 'server', 'app', 'release_key.pub')
PREFIX = b'tireshop-release:'


def message(version, sha256_hex):
    """
    Что подписываем: номер версии и отпечаток файла. Номер — чтобы старую
    подписанную версию нельзя было разослать снова (откат точек назад).
    """
    return PREFIX + f'{int(version)}:{sha256_hex.strip().lower()}'.encode('ascii')


def _load_private():
    from cryptography.hazmat.primitives import serialization
    with open(KEY_FILE, 'rb') as file:
        return serialization.load_pem_private_key(file.read(), password=None)


def _public_b64(private):
    from cryptography.hazmat.primitives import serialization
    raw = private.public_key().public_bytes(serialization.Encoding.Raw,
                                            serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode('ascii')


def _write_public(public):
    with open(PROGRAM_PUB, 'w', encoding='utf-8', newline='\n') as file:
        file.write('"""\nОткрытая половина ключа подписи версий (tools/release_key.py).\n'
                   'Обновление без подписи этим ключом программа не ставит.\n"""\n'
                   f"PUBLIC_KEY = '{public}'\n")
    with open(SERVER_PUB, 'w', encoding='utf-8', newline='\n') as file:
        file.write(public + '\n')


def init():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if os.path.exists(KEY_FILE):
        private = _load_private()
        print('Ключ уже есть, новый не создаю.')
    else:
        os.makedirs(KEY_DIR, exist_ok=True)
        private = Ed25519PrivateKey.generate()
        data = private.private_bytes(serialization.Encoding.PEM,
                                     serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption())
        with open(KEY_FILE, 'wb') as file:
            file.write(data)
        print(f'Ключ создан: {KEY_FILE}')
        print('Сохраните копию этого файла на флешку. Никому его не отправляйте.')
    public = _public_b64(private)
    _write_public(public)
    print('Открытая половина записана в services/release_key.py и server/app/release_key.pub')


def sign(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for block in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(block)
    from datetime import datetime
    version = int(datetime.now().strftime('%Y%m%d%H%M'))
    signature = _load_private().sign(message(version, digest.hexdigest()))
    out = path + '.sig'
    with open(out, 'w', encoding='ascii') as file:
        file.write(f'{version}:' + base64.b64encode(signature).decode('ascii'))
    print(f'Подпись: {out} (версия {version})')
    print('В дашборде → «Заказчики» → «Загрузить новую версию» выберите оба файла: .exe и .sig')


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == 'init':
        init()
    elif len(sys.argv) >= 3 and sys.argv[1] == 'sign':
        sign(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
