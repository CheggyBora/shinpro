"""
Посмотреть сайт «Заезд» у себя: http://zaezd.localhost:8765

    .venv/Scripts/python.exe tools/site_preview.py

Сервер — настоящий (server/app), база — пробная во временной папке.
Сайт отдаётся только на адресе сайта, поэтому домен — zaezd.localhost.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(tempfile.gettempdir(), 'zaezd_site_preview.db')
os.environ.setdefault('SERVER_DATABASE_URL', 'sqlite:///' + DB.replace(os.sep, '/'))
os.environ.setdefault('SERVER_SECRET_KEY', 'site-preview-only-0123456789abcdef')
os.environ['SERVER_PLATFORM_DOMAIN'] = 'zaezd.localhost'
os.environ['SERVER_PLATFORM_SITE'] = '1'
os.environ.setdefault('SERVER_MAIL_PROVIDER', 'log')
sys.path.insert(0, os.path.join(ROOT, 'server'))
os.chdir(os.path.join(ROOT, 'server'))

import uvicorn  # noqa: E402

from app.database import init_db  # noqa: E402

init_db()
uvicorn.run('app.main:app', host='127.0.0.1', port=int(os.environ.get('PORT', 8765)), log_level='warning')
