"""
Сайт программы «Заезд» на корне домена (zaezd.app, www.zaezd.app).

Страницы — готовые файлы в app/web/site/ (собирает tools/site_build.py).
Отдаются только на адресах сайта (tenancy.site_hosts): у организаций на
тех же путях ничего нового не появляется. Цены и контакты страницы
берут сами: /signup/state и /site/info.
"""
import os
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response

from app.config import settings

router = APIRouter(include_in_schema=False)

SITE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'site')
STATIC_DIR = os.path.join(SITE_DIR, 's')
_PAGE_RE = re.compile(r'[a-z0-9][a-z0-9-]{0,60}')
_FILE_RE = re.compile(r'(?:shots/(?:steps/)?)?[a-z0-9][a-z0-9_.-]{0,80}\.(?:css|js|svg|png|jpg|webp)')
_TYPES = {'css': 'text/css; charset=utf-8', 'js': 'text/javascript; charset=utf-8', 'svg': 'image/svg+xml',
          'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp'}


def on_site():
    from app.services import tenancy
    hosts = tenancy.site_hosts()
    return bool(hosts) and tenancy.clean_host(tenancy.current_host()) in hosts


def _need_site():
    if not on_site():
        raise HTTPException(404, detail='Нет такой страницы')


def _html(name, code=200):
    path = os.path.join(SITE_DIR, name + '.html')
    if not os.path.isfile(path):
        return None
    with open(path, encoding='utf-8') as page:
        return HTMLResponse(page.read(), status_code=code, headers={'Cache-Control': 'no-cache'})


def not_found():
    return _html('404', 404) or HTMLResponse('Нет такой страницы', status_code=404)


def pages():
    """Адреса всех страниц — для карты сайта."""
    out = ['/']
    for name in sorted(os.listdir(SITE_DIR)) if os.path.isdir(SITE_DIR) else []:
        if name.endswith('.html') and name not in ('index.html', '404.html'):
            out.append('/' + name[:-5])
    folder = os.path.join(SITE_DIR, 'f')
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if name.endswith('.html'):
            out.append('/f/' + name[:-5])
    return out


@router.get('/', response_class=HTMLResponse)
def site_home():
    _need_site()
    return _html('index') or not_found()


@router.get('/s/{name:path}')
def site_static(name: str):
    _need_site()
    if not _FILE_RE.fullmatch(name):
        raise HTTPException(404, detail='Нет такого файла')
    path = os.path.join(STATIC_DIR, *name.split('/'))
    if not os.path.isfile(path):
        raise HTTPException(404, detail='Нет такого файла')
    ext = name.rsplit('.', 1)[-1]
    # Стиль и скрипт подключаются с ?v=отпечаток — можно держать долго
    cache = 'public, max-age=31536000, immutable' if ext in ('css', 'js') else 'public, max-age=86400'
    return FileResponse(path, media_type=_TYPES[ext], headers={'Cache-Control': cache})


@router.get('/robots.txt', response_class=PlainTextResponse)
def site_robots():
    _need_site()
    base = settings.PLATFORM_DOMAIN
    return PlainTextResponse('User-agent: *\nDisallow: /signup/\nDisallow: /setup/\n'
                             f'Sitemap: https://{base}/sitemap.xml\n')


@router.get('/sitemap.xml')
def site_map():
    _need_site()
    base = settings.PLATFORM_DOMAIN
    urls = ''.join(f'<url><loc>https://{base}{path}</loc></url>' for path in pages() + ['/start'])
    return Response('<?xml version="1.0" encoding="UTF-8"?>\n'
                    f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n',
                    media_type='application/xml')


@router.get('/f/{slug}', response_class=HTMLResponse)
def site_feature(slug: str):
    _need_site()
    if not _PAGE_RE.fullmatch(slug):
        return not_found()
    return _html('f/' + slug) or not_found()


@router.get('/{name}', response_class=HTMLResponse)
def site_page(name: str):
    """Подключается последним: занятые адреса сервера сюда не доходят."""
    _need_site()
    if not _PAGE_RE.fullmatch(name) or name in ('index', '404'):
        return not_found()
    return _html(name) or not_found()
