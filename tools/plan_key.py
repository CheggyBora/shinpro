"""
Взять с сервера открытую половину ключа подписи тарифа и зашить её в
программу (services/plan_key.py). Делается перед сборкой, после того как
сервер выложен:

    python tools/plan_key.py https://admin.rif-service.ru

Секрета в этом ключе нет: им можно только проверить подпись, а не
поставить её. Сменили SERVER_SECRET_KEY на сервере — ключ сменился,
программу надо пересобрать с новым.
"""
import base64
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, 'services', 'plan_key.py')
CENTRAL = os.path.join(ROOT, 'server', 'app', 'central_key.pub')


def main(url):
    url = url.rstrip('/')
    if not url.startswith('https://') and '127.0.0.1' not in url and 'localhost' not in url:
        sys.exit('Адрес сервера — только https://')
    with urllib.request.urlopen(f'{url}/sync/plan-key', timeout=20) as answer:
        key = json.loads(answer.read().decode('utf-8'))['key']
    if len(base64.b64decode(key)) != 32:
        sys.exit('Сервер прислал что-то не то')
    text = open(TARGET, encoding='utf-8').read()
    start = text.index("PUBLIC_KEY = '")
    end = text.index("'", start + len("PUBLIC_KEY = '"))
    text = text[:start] + f"PUBLIC_KEY = '{key}" + text[end:]
    with open(TARGET, 'w', encoding='utf-8', newline='\n') as file:
        file.write(text)
    # Тот же ключ — серверу клиента: им он проверяет нашу лицензию
    with open(CENTRAL, 'w', encoding='ascii', newline='\n') as file:
        file.write(key + '\n')
    print(f'Ключ записан в services/plan_key.py и server/app/central_key.pub: {key}')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1])
