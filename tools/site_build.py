"""
Сборка сайта «Заезд» (zaezd.app) — вариант 3 «путь машины», владелец 01.12.2026.

    .venv/Scripts/python.exe tools/site_build.py

Берёт:
  tools/site_src/site.css, site.js       — стиль и поведение
  server/app/web/site/features.json      — тексты страниц функций
  server/app/services/plans.py           — какие функции на каком уровне
  server/app/web/site/s/shots/*.jpg|png  — снимки экранов программы
Пишет в server/app/web/site/ готовые страницы (*.html, f/*.html) и s/.

Сервер отдаёт их только на корне домена (app/api/site.py). Цены и
контакты страницы подтягивают с сервера сами — правятся в дашборде.
"""
import ast
import html
import json
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'tools', 'site_src')
OUT = os.path.join(ROOT, 'server', 'app', 'web', 'site')
STATIC = os.path.join(OUT, 's')
SHOTS = os.path.join(STATIC, 'shots')
PLANS_PY = os.path.join(ROOT, 'server', 'app', 'services', 'plans.py')

TIERS = [('start', 'Старт'), ('standard', 'Стандарт'), ('business', 'Бизнес'), ('pro', 'Про')]
TIER_NAME = dict(TIERS)
TIER_ORDER = {key: i for i, (key, _n) in enumerate(TIERS)}
FONTS = ('https://fonts.googleapis.com/css2?family=Onest:wght@400;500;600;700;800;900'
         '&family=Tektur:wght@800&family=JetBrains+Mono:wght@500;700&display=swap')


def e(text):
    return html.escape(str(text if text is not None else ''), quote=True)


# ----------------------------------------------------------------------
# Уровни — прямо из plans.py, чтобы сайт не разошёлся с сервером
# ----------------------------------------------------------------------

def load_plans():
    tree = ast.parse(open(PLANS_PY, encoding='utf-8').read())
    wanted = {'FEATURES', 'FEATURE_KEYS', 'COMMON', 'STANDARD', 'BUSINESS', 'DEFAULT_PLANS'}
    body = [node for node in tree.body if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id in wanted for t in node.targets)]
    space = {'LITE': 'lite'}
    exec(compile(ast.Module(body=body, type_ignores=[]), PLANS_PY, 'exec'), space)
    plans = []
    for (tier, _name), plan in zip(TIERS, space['DEFAULT_PLANS']):
        plans.append(dict(plan, tier=tier, features=set(plan['features'])))
    return plans


def tier_of(plans, key):
    for plan in plans:
        if key in plan['features']:
            return plan['tier']
    return 'pro'


# ----------------------------------------------------------------------
# Каркас страницы
# ----------------------------------------------------------------------

NAV = [('/funkcii', 'Возможности'), ('/shinomontazh', 'Шиномонтаж'), ('/moyka-deteyling', 'Мойка и детейлинг'),
       ('/ceny', 'Цены'), ('/skachat', 'Скачать'), ('/kontakty', 'Контакты')]


def page(path, title, desc, body, active=None, draw_logo=False):
    nav = ''.join(f'<a href="{href}"{" class=on" if href == active else ""}>{e(name)}</a>' for href, name in NAV)
    full_title = 'Заезд — сервис для сервиса' if path == '/' else f'{title} — Заезд'
    return f'''<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(full_title)}</title>
<meta name="description" content="{e(desc)}">
<meta property="og:title" content="{e(full_title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:type" content="website"><meta name="theme-color" content="#fbfaf7">
<link rel="icon" href="/s/icon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{FONTS}" rel="stylesheet">
<link rel="stylesheet" href="/s/site.css?v={VERSION}">
<script src="/s/site.js?v={VERSION}" defer></script>
</head><body>
<header class="nav"><div class="wrap">
  <a class="logo" href="/" aria-label="Заезд — на главную"><span class="mark" data-logo="{'draw' if draw_logo else ''}"></span><b>заезд</b></a>
  <button class="burger" type="button" aria-label="Меню" aria-expanded="false">☰</button>
  <nav>{nav}</nav>
  <div class="r"><a class="btn o" href="/vhod">Войти</a><a class="btn" href="/start">Начать бесплатно</a></div>
</div></header>
<main>
{body}
</main>
{FOOTER}
</body></html>
'''


FOOTER = '''<footer class="foot"><div class="wrap">
  <div><a class="logo" href="/"><span class="mark" data-logo style="width:30px;height:30px"></span><b style="font-size:22px">заезд</b></a>
    <p style="margin-top:12px;max-width:280px">Сервис для сервиса: программа для шиномонтажа, мойки и детейлинга.</p></div>
  <div><h6>Программа</h6><a href="/funkcii">Возможности</a><a href="/ceny">Цены</a><a href="/skachat">Скачать</a><a href="/vhod">Войти</a></div>
  <div><h6>Для кого</h6><a href="/shinomontazh">Шиномонтаж</a><a href="/moyka-deteyling">Мойка и детейлинг</a><a href="/f/server-u-sebya">Сервер у себя</a></div>
  <div><h6>Связь</h6><span data-row hidden><span data-info="phone"></span></span><span data-row hidden><span data-info="telegram"></span></span>
    <span data-row hidden><span data-info="email"></span></span><a href="/kontakty">Все контакты</a></div>
  <div class="legal"><span data-info="legal">© Заезд</span> · <a href="/oferta" style="display:inline">Оферта</a> · <a href="/konfidencialnost" style="display:inline">Политика обработки данных</a></div>
</div></footer>'''


STEP_CROPS = {}
STEP_DIR = os.path.join(SHOTS, 'steps')


def step_shot(shot_id, crop, name, alt=''):
    """
    Снимок шага. Если для шага задан кусок (tools/site_shots/step_crops.json,
    проценты x0, y0, x1, y1) — вырезаем его из снимка всего окна: на ширине
    шага целое окно не читается.
    """
    if not shot_id or not crop:
        return shot(shot_id, alt, False)
    src = next((os.path.join(SHOTS, f'{shot_id}.{x}') for x in ('webp', 'jpg', 'png')
                if os.path.exists(os.path.join(SHOTS, f'{shot_id}.{x}'))), None)
    if not src:
        return ''
    from PIL import Image
    import hashlib
    im = Image.open(src)
    x0, y0, x1, y1 = (float(v) for v in crop)
    box = (round(im.width * x0 / 100), round(im.height * y0 / 100), round(im.width * x1 / 100), round(im.height * y1 / 100))
    os.makedirs(STEP_DIR, exist_ok=True)
    out = os.path.join(STEP_DIR, f'{name}.webp')
    im.crop(box).convert('RGB').save(out, 'WEBP', quality=84, method=6)
    tag = hashlib.sha256(open(out, 'rb').read()).hexdigest()[:8]
    return f'<img src="/s/shots/steps/{e(name)}.webp?v={tag}" alt="{e(alt)}" loading="lazy">'


def shot(shot_id, alt='', fallback=None):
    """Снимок экрана программы; пока не снят — мини-экран с примером."""
    for ext in ('webp', 'jpg', 'png'):
        name = f'{shot_id}.{ext}'
        if shot_id and os.path.exists(os.path.join(SHOTS, name)):
            # Метка версии: переснятый снимок не застрянет в кэше браузера
            import hashlib
            tag = hashlib.sha256(open(os.path.join(SHOTS, name), 'rb').read()).hexdigest()[:8]
            return f'<img src="/s/shots/{e(name)}?v={tag}" alt="{e(alt)}" loading="lazy">'
    if fallback:
        return f'<div class="noshot" data-w="{e(fallback)}"></div>'
    if fallback is False:
        return ''
    return f'<div class="noshot"><span>{e(alt or "Экран программы")}</span></div>'


# ----------------------------------------------------------------------
# Главная
# ----------------------------------------------------------------------

def tiles(features):
    """Плитки возможностей на главной: каждая ведёт на свою страницу."""
    items = [
        ('naryad-po-foto', 'Наряд по фото номера', 'Мастер фотографирует машину — номер, клиент и история находятся сами.', 'car', ''),
        ('hranenie', 'Хранение шин', 'Стеллаж, полка, фото колёс. Клиенту — напоминание о выдаче.', 'storage', ''),
        ('zapis', 'Онлайн-запись на вашем сайте', 'Кнопка «Записаться» на сайте и в картах. Видно загрузку недели — жёлтым самый занятый день.', 'calendar', 'span2'),
        ('foto-klientu', 'Фото и видео клиенту', 'Мастер снимает проблему — клиент соглашается в телефоне, работа встаёт в наряд.', 'photo', 'dark span2'),
        ('sklad', 'Склад и расходники', 'Списываются сами по услугам. Мало — сообщение в Telegram.', 'stock', ''),
        ('zarplata', 'Зарплата мастеров', 'По нарядам, по услугам или общим котлом смены — считается сама.', 'salary', ''),
        ('posty', 'Посты и график', 'Кто на каком посту и когда освободится. Запись встаёт в свободные окна.', 'posts', ''),
        ('telegram', 'Сводки в Telegram', 'Закрыли смену — владельцу пришла сводка.', 'telegram', ''),
    ]
    out = []
    for slug, title, text, widget, cls in items:
        info = features.get(slug) or {}
        tier = info.get('tier') or ''
        href = f'/f/{slug}' if slug in features else '/funkcii'
        if widget == 'car':
            mini = '<div style="background:#eef2f6;border-radius:14px;padding:6px" data-art="car"></div>'
        else:
            mini = f'<div data-w="{widget}"></div>'
        if 'dark' in cls:
            mini = f'<div style="background:#fff;color:#0e1116;border-radius:18px;padding:14px">{mini}</div>'
        badge = f'<span class="tier {tier}">{e(TIER_NAME.get(tier, ""))}</span>' if tier else ''
        out.append(f'<a class="b {cls}" href="{href}"><div>{badge}</div><h4>{e(title)}</h4><p>{e(text)}</p>'
                   f'<div class="w">{mini}</div><span class="more">Как это работает</span></a>')
    return '\n'.join(out)


PRICE_CARDS = {
    'start': ('Заменить тетрадку: наряды, касса, зарплата',
              ['Наряды и прайс', 'Касса и смены', 'Шиномонтаж, мойка, детейлинг, магазин',
               'Зарплата: по нарядам или общим котлом']),
    'standard': ('Знать клиентов и их машины',
                 ['Клиенты, машины и история', 'Наряд по фото номера', 'Хранение шин',
                  'Онлайн-запись и кнопка на сайте', 'Дашборд и отчёты в телефоне']),
    'business': ('Поток клиентов и порядок на складе',
                 ['Склад и расходники', 'Посты, график и живая очередь', 'Выдача зарплаты и ведомость',
                  'Покраска дисков', 'Сводки в Telegram, кабинет клиента']),
    'pro': ('Всё — для комплексов и сетей',
            ['Календарь задач', 'Контрагенты: партнёры и заказчики', 'Фото и видео клиенту',
             'Свой домен и логотип', 'Все функции']),
}


def price_cards(plans):
    out = []
    for plan in plans:
        tier = plan['tier']
        lead, items = PRICE_CARDS[tier]
        hot = ' hot' if tier == 'business' else ''
        shops = 'одна точка' if plan['max_shops'] == 1 else 'сколько угодно точек'
        lis = ''.join(f'<li>{e(x)}</li>' for x in items)
        button = ('<a class="btn y" href="/start">Начать</a>' if tier == 'business'
                  else f'<a class="btn o" href="/start">{"Начать бесплатно" if tier == "start" else "Выбрать"}</a>')
        out.append(f'''<div class="pc{hot}" data-plan="{e(plan['name'])}"><span class="n">{e(plan['name'])}</span>
  <span class="sum" data-month="{int(plan['price_month'])}">{money(plan['price_month'])}</span><span class="per" data-per>{'навсегда' if not plan['price_month'] else 'в месяц за точку'}</span>
  <p class="d">{e(lead)}</p><ul>{lis}<li>{shops}</li></ul>{button}</div>''')
    toggle = ('<div class="toggle" data-period>' + ''.join(
        f'<button type="button" data-v="{n}"{" class=on" if n == 1 else ""}>{w} <i></i></button>'
        for n, w in ((1, 'Помесячно'), (3, 'За 3 месяца'), (6, 'За полгода'), (12, 'За год'))) + '</div>')
    return (toggle + '<div class="prices" data-prices>' + '\n'.join(out) + '</div>'
            + '<p class="small" style="text-align:center;margin-top:18px" data-disc-line>'
              'Каждая следующая точка — со скидкой.</p>')


def money(value):
    return f'{int(value):,}'.replace(',', ' ') + ' ₽' if value else '0 ₽'


HOME_FAQ = [
    ('Нужен интернет?', 'Наряды, касса и зарплата работают и без интернета: программа стоит на компьютере в цеху. '
     'Запись, дашборд в телефоне и сводки обновятся, когда связь появится.'),
    ('Что будет, если перестану платить?', 'Программа перейдёт на бесплатный «Старт». Наряды, касса и зарплата '
     'продолжат работать, все данные останутся у вас на компьютере. Вернётесь на платный уровень — всё откроется снова.'),
    ('Сколько точек можно подключить?', 'На «Старте» и «Стандарте» — одну. На «Бизнесе» и «Про» — сколько угодно, '
     'цена — за каждую точку.'),
    ('Нужно покупать оборудование?', 'Нет. Нужен компьютер с Windows в цеху. Мастерам и владельцу — их обычные '
     'телефоны: всё открывается в браузере, ничего ставить не надо.'),
    ('А если у меня и шиномонтаж, и мойка?', 'Направления не влияют на цену: шиномонтаж, мойка, детейлинг и магазин '
     'есть на любом уровне. Включаете нужные в настройках.'),
    ('Можно поставить программу на свой сервер?', 'Да. Обычно всё работает на нашем сервере, но можно купить один раз '
     'и поставить на свой — подробнее на странице «Сервер у себя».'),
]


def faq_html(items):
    return '<div class="faq">' + ''.join(
        f'<details class="q"><summary>{e(q)}</summary><p>{e(a)}</p></details>' for q, a in items) + '</div>'


def home(plans, features):
    road = 'M0 700 C 260 640, 160 360, 420 330 S 760 470, 980 300 S 1380 80, 1580 160'
    body = f'''
<section class="hero"><div class="wrap">
  <span class="pill"><b>0 ₽</b> «Старт» — бесплатно навсегда, без карты</span>
  <h1>Сервис для <span class="u">сервиса<svg viewBox="0 0 300 26" preserveAspectRatio="none" aria-hidden="true"><path d="M4 18 C 80 4, 200 4, 296 14" stroke="#ffc61a" stroke-width="9" fill="none" stroke-linecap="round"/></svg></span></h1>
  <p class="sub">Вы обслуживаете машины — мы обслуживаем ваш сервис. Наряды, касса, склад, зарплата и запись клиентов для шиномонтажа, мойки и детейлинга — в одной программе.</p>
  <div class="cta"><a class="btn y lg" href="/start">Начать бесплатно</a><a class="btn o lg" href="/funkcii">Посмотреть, как работает</a></div>
  <div class="small">Запуск за 15 минут · Работает без интернета · Windows</div>
  <div class="stage">
    <svg class="track-bg" viewBox="0 0 1580 820" preserveAspectRatio="none" aria-hidden="true"><path class="road" pathLength="2600" d="{road}" fill="none" stroke="#0e1116" stroke-width="26" stroke-linecap="round" opacity=".9"/>
      <path d="{road}" fill="none" stroke="#fff" stroke-width="2.5" stroke-dasharray="10 10"/></svg>
    <div class="laptop"><div class="bar"><i></i><i></i><i></i></div>{shot('hero-orders', 'Наряды в программе «Заезд»')}</div>
    <div class="fcard" style="left:-10px;top:230px;width:270px"><div style="background:#eef2f6;border-radius:12px;padding:6px" data-art="car"></div>
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px"><b class="plate">А 123 ВС 77</b><span class="okchip">2,4 с</span></div>
      <div class="small" style="font-size:13px">Номер распознан · клиент найден</div></div>
    <div class="fcard" style="right:-20px;top:120px;width:300px"><div class="small" style="font-size:13px">Выручка сегодня</div><div style="font:900 34px Onest;letter-spacing:-.04em">48 200 ₽ <span style="font-size:15px;color:#16a34a">+12%</span></div><div data-art="line" data-w2="268" data-h="80"></div></div>
    <div class="fcard" style="right:40px;top:400px;width:290px"><div style="display:flex;justify-content:space-between"><b>Пост 1</b><span class="mono" style="font-weight:700;font-size:14px;color:#ef3b2d">ещё 04:52</span></div>
      <div style="height:8px;background:#ecebe4;border-radius:4px;margin:10px 0"><i style="display:block;width:78%;height:100%;background:#0e1116;border-radius:4px"></i></div><div class="small" style="font-size:13px">Шиномонтаж R17 · мастер Пётр</div></div>
  </div>
  <div class="who"><a href="/shinomontazh"><span><i style="background:#0e1116"></i>Шиномонтаж</span></a><a href="/moyka-deteyling"><span><i style="background:#3b82f6"></i>Автомойка</span></a><a href="/moyka-deteyling"><span><i style="background:#ffc61a"></i>Детейлинг</span></a><a href="/f/hranenie"><span><i style="background:#16a34a"></i>Шинный центр с хранением</span></a><a href="/ceny"><span><i style="background:#8b5cf6"></i>Сеть из нескольких точек</span></a></div>
</div></section>

<section class="s"><div class="wrap">
  <span class="k">Путь машины</span>
  <h2 class="t">Пять остановок — и машина обслужена</h2>
  <p class="lead">Программа ведёт каждую машину по трассе: от въезда до отзыва. Видно, где она сейчас и сколько заняла каждая остановка.</p>
  <div class="route"><div class="path"></div>
    <div class="stop"><div class="tx"><span class="tm">0:10</span><h3>Въезд: фото номера</h3><p>Мастер наводит телефон — номер распознан, клиент и история машины нашлись сами.</p><p><a class="more" href="/f/naryad-po-foto">Наряд по фото</a></p></div><span class="dot">1</span>
      <div class="shot" style="display:flex;gap:14px;align-items:center;flex-wrap:wrap"><div style="width:240px;max-width:100%" data-art="car"></div><div class="mono" style="font-weight:700;font-size:20px">А 123 ВС 77<div style="font:500 14px Onest;color:#6b7280;margin-top:6px">Алексей · 4 визита<br>Хранение: Michelin R17</div></div></div></div>
    <div class="stop l"><div class="tx"><span class="tm">0:40</span><h3>Наряд: услуги и мастер</h3><p>Услуги из прайса по радиусу или классу машины. Мастер — на весь наряд, на отдельную услугу или всей сменой.</p><p><a class="more" href="/f/naryady">Наряды</a></p></div><span class="dot">2</span><div class="shot">{shot('stop-order', 'Открытый наряд')}</div></div>
    <div class="stop"><div class="tx"><span class="tm">38:00</span><h3>Пост: работа по таймеру</h3><p>На графике видно, кто на каком посту и когда освободится. Записи с сайта встают в свободные окна.</p><p><a class="more" href="/f/posty">Посты и график</a></p></div><span class="dot">3</span><div class="shot">{shot('stop-posts', 'График постов', 'posts')}</div></div>
    <div class="stop l"><div class="tx"><span class="tm">0:20</span><h3>Оплата: касса и зарплата</h3><p>Наличные, карта или раздельно. Расходники списываются, зарплата начисляется — сама.</p><p><a class="more" href="/f/kassa">Касса и смены</a></p></div><span class="dot">4</span><div class="shot">{shot('stop-cash', 'Касса')}</div></div>
    <div class="stop" style="margin-bottom:0"><div class="tx"><span class="tm">+1 ч</span><h3>Финиш: отзыв и напоминание</h3><p>Клиенту — ссылка на отзыв, а когда подойдёт срок — напоминание. Он возвращается к вам.</p><p><a class="more" href="/f/otzyvy">Отзывы</a></p></div><span class="dot">🏁</span><div class="shot" data-w="review"></div></div>
  </div>
</div></section>

<section class="s"><div class="wrap">
  <span class="k">Возможности</span>
  <h2 class="t">Каждая функция — с картинкой и инструкцией</h2>
  <p class="lead">Нажмите на плитку — откроется страница: как выглядит, как работает по шагам, какие настройки и что видит клиент.</p>
  <div class="bento">{tiles(features)}</div>
  <p style="text-align:center;margin-top:30px"><a class="btn o lg" href="/funkcii">Все возможности →</a></p>
</div></section>

<div class="wrap"><div class="owner"><div><span class="k" style="color:#ffc61a">Для владельца</span><h2 class="t">Выручка — у вас в кармане</h2><p class="lead">Сводка за день, касса, мастера, записи — с телефона, откуда угодно. Не нужно звонить администратору.</p>
  <div class="cta" style="justify-content:flex-start"><a class="btn y lg" href="/f/dashboard">Как устроен дашборд</a></div></div>
  <div class="phones"><div class="ph"><div class="small" style="font-size:13px">Сводка · сегодня</div><div style="font:900 32px Onest;letter-spacing:-.04em">48 200 ₽</div><div style="color:#16a34a;font-size:13px">+12% к прошлой пятнице</div><div style="margin:16px 0" data-art="bars" data-h="80"></div>
    <div class="row2" style="border-top:1px solid #ecebe4"><span>Наличные</span><b>21 400 ₽</b></div><div class="row2"><span>Карта</span><b>26 800 ₽</b></div><div class="row2"><span>Зарплата</span><b>14 900 ₽</b></div></div>
    <div class="ph tg" data-w="telegram"></div></div></div></div>

<section class="s" id="ceny"><div class="wrap">
  <span class="k">Цены</span>
  <h2 class="t">Начните бесплатно. Растите, когда нужно</h2>
  <p class="lead">Цена — за точку в месяц и зависит только от уровня. Шиномонтаж, мойка, детейлинг и магазин — на любом.</p>
  {price_cards(plans)}
  <p class="small" style="text-align:center;margin-top:20px"><a href="/ceny" class="more">Сравнить уровни подробно</a></p>
</div></section>

<section class="s"><div class="wrap">
  <span class="k">Как начать</span>
  <h2 class="t">Три шага до первого наряда</h2>
  <div class="steps three">
    <div class="st"><span class="n">1</span><b>Почта и код</b><span>Впишите почту — придёт письмо с кодом. Назовите сервис и придумайте адрес.</span></div>
    <div class="st"><span class="n">2</span><b>Скачать программу</b><span>Сразу после регистрации. Установка — как у любой программы для Windows.</span></div>
    <div class="st"><span class="n">3</span><b>Первый наряд</b><span>Помощник при первом запуске спросит направления и прайс. Можно работать.</span></div>
  </div>
</div></section>

<section class="s"><div class="wrap">
  <span class="k">Вопросы</span><h2 class="t">Частые вопросы</h2>
  {faq_html(HOME_FAQ)}
</div></section>

<section class="end"><div class="wrap"><span class="mark" data-logo="draw"></span><h2 class="t">Первый наряд — через 15 минут</h2>
  <p class="lead" style="margin:0 auto">Регистрация по почте, программа скачивается сразу. Без звонков и без карты.</p>
  <div class="cta"><a class="btn y lg" href="/start">Начать бесплатно</a><a class="btn o lg" href="/kontakty">Задать вопрос</a></div></div></section>
'''
    return page('/', 'Главная', 'Программа для шиномонтажа, мойки и детейлинга: наряды, касса, склад, зарплата, '
                'хранение шин и онлайн-запись. «Старт» — бесплатно.', body, draw_logo=True)


# ----------------------------------------------------------------------
# Страница функции
# ----------------------------------------------------------------------

def side_menu(content, current):
    out = []
    for group in content['groups']:
        links = []
        for slug in group['pages']:
            info = content['pages'].get(slug)
            if not info:
                continue
            on = ' class="on"' if slug == current else ''
            links.append(f'<a href="/f/{slug}"{on}><span>{e(info["title"])}</span>'
                         f'<small>{e(TIER_NAME.get(info.get("tier"), ""))}</small></a>')
        out.append(f'<h5>{e(group["title"])}</h5>' + ''.join(links))
    return '<aside class="side">' + ''.join(out) + '</aside>'


WIDGET_FOR = {'hranenie': 'storage', 'foto-kolyos': 'photo', 'vydacha': 'storage', 'ceny-hraneniya': 'storage',
              'sklad': 'stock', 'zarplata': 'salary', 'vydacha-zp': 'salary', 'telegram': 'telegram',
              'zapis': 'calendar', 'ochered': 'queue', 'otzyvy': 'review', 'posty': 'posts', 'foto-klientu': 'photo',
              'dashboard': 'telegram', 'kabinet': 'review', 'napominaniya': 'telegram'}


def feature(content, slug, order):
    info = content['pages'][slug]
    tier = info.get('tier', 'pro')
    group = info.get('group', '')
    badges = ''.join(f'<span class="bd">{e(b)}</span>' for b in info.get('badges') or [])
    fallback = WIDGET_FOR.get(slug)
    parts = []
    look_html = ''

    look = info.get('look') or {}
    callouts = look.get('callouts') or []
    if look.get('shot') or callouts:
        dots = ''.join(f'<span class="co" style="left:{float(c["x"])}%;top:{float(c["y"])}%">{e(c.get("n", i + 1))}</span>'
                       for i, c in enumerate(callouts) if 'x' in c and 'y' in c)
        legend = ''.join(f'<div class="lg"><span class="num">{e(c.get("n", i + 1))}</span><div><b>{e(c.get("title"))}</b>'
                         f'<span>{e(c.get("text"))}</span></div></div>' for i, c in enumerate(callouts))
        picture = shot(look.get('shot'), info['title'], fallback or False)
        frame = f'<div class="shot"><div class="sp">{picture}{dots}</div></div>' if picture else ''
        look_html = f'''<section class="flook"><h2>Как это выглядит</h2>
{frame}<div class="legend">{legend}</div></section>'''

    steps = info.get('steps') or []
    if steps:
        crops = STEP_CROPS.get(slug) or {}
        rows = []
        for i, s in enumerate(steps):
            picture = step_shot(s.get('shot'), crops.get(str(i + 1)), f'{slug}-{i + 1}', s.get('title'))
            pic = f'<div class="bp">{picture}</div>' if picture else ''
            rows.append(f'''<div class="bs{' r' if i % 2 else ''}{'' if pic else ' nopic'}"><div class="bt"><span class="n">{i + 1}</span>
  <b>{e(s.get('title'))}</b><p>{e(s.get('text'))}</p></div>{pic}</div>''')
        parts.append('<h2>Как это работает — по шагам</h2><p class="h2sub">По картинке на каждый шаг — '
                     'нажмите на картинку, откроется на весь экран.</p><div class="bsteps">' + ''.join(rows) + '</div>')

    settings = info.get('settings') or []
    if settings:
        rows = ''.join(f'''<div class="r"><span class="num">{i + 1}</span><div><b>{e(s.get('name'))}</b><span>{e(s.get('what'))}</span>
  {f'<span class="where">{e(s.get("where"))}</span>' if s.get('where') else ''}</div>
  <span class="def{' off' if str(s.get('default', '')).startswith('выкл') else ''}">{e(s.get('default') or '—')}</span></div>'''
                       for i, s in enumerate(settings))
        parts.append(f'''<h2>Настройки</h2><p class="h2sub">Что можно поменять, что стоит по умолчанию и где это найти.</p>
<div class="tbl"><div class="r h"><span>№</span><span>Настройка</span><span>По умолчанию</span></div>{rows}</div>''')
    else:
        parts.append('<h2>Настройки</h2><p class="h2sub">Отдельно настраивать ничего не нужно — работает сразу.</p>')

    client = info.get('client')
    if client:
        parts.append(f'''<h2>Что видит клиент</h2><div class="client"><div><h3>{e(client.get('title'))}</h3>
<p>{e(client.get('text'))}</p></div></div>''')

    faq = info.get('faq') or []
    if faq:
        parts.append('<h2>Частые вопросы</h2>' + faq_html([(q.get('q'), q.get('a')) for q in faq]))

    i = order.index(slug)
    prev_slug, next_slug = (order[i - 1] if i else None), (order[i + 1] if i + 1 < len(order) else None)
    pager = '<div class="pager">'
    if prev_slug:
        pager += f'<a href="/f/{prev_slug}"><small>← Предыдущая</small><b>{e(content["pages"][prev_slug]["title"])}</b></a>'
    if next_slug:
        pager += f'<a href="/f/{next_slug}" style="text-align:right"><small>Следующая →</small><b>{e(content["pages"][next_slug]["title"])}</b></a>'
    pager += '</div>'
    tier_line = ('Есть на всех уровнях, даже на бесплатном «Старте».' if tier == 'start'
                 else f'Есть на уровне «{TIER_NAME[tier]}» и выше.' if tier != 'pro' else 'Есть на уровне «Про».')

    body = f'''<div class="wrap"><div class="fhead">
  <div class="crumbs"><a href="/funkcii">Возможности</a> → {e(group)}</div>
  <h1>{e(info['title'])}</h1>
  <p class="why">{e(info.get('why'))}</p>
  <div class="badges"><span class="tier {tier}">{e(TIER_NAME.get(tier))}</span>{badges}</div>
</div>
{look_html}
<div class="fpage">
{side_menu(content, slug)}
<article>
  {''.join(parts)}
  {pager}
  <div class="fcta"><div><h3>Попробуйте у себя</h3><div>{e(tier_line)}</div></div><a class="btn lg" href="/start">Начать бесплатно</a></div>
</article></div></div>'''
    return page(f'/f/{slug}', info['title'], info.get('why') or info['title'], body, active='/funkcii')


def catalog(content):
    groups = []
    for group in content['groups']:
        cards = ''.join(f'<a href="/f/{slug}"><span class="tier {content["pages"][slug].get("tier", "")}" style="align-self:flex-start">'
                        f'{e(TIER_NAME.get(content["pages"][slug].get("tier"), ""))}</span><b>{e(content["pages"][slug]["title"])}</b>'
                        f'<span>{e(content["pages"][slug].get("why"))}</span></a>'
                        for slug in group['pages'] if slug in content['pages'])
        groups.append(f'<div class="grp"><h3>{e(group["title"])}</h3><div class="cat">{cards}</div></div>')
    body = f'''<div class="wrap doc" style="max-width:none">
  <span class="k">Возможности</span><h1 style="margin-top:10px">Что умеет «Заезд»</h1>
  <p class="lead">У каждой функции — своя страница: как выглядит, как работает по шагам, какие настройки и что видит клиент. Метка показывает, с какого уровня она есть.</p>
  {''.join(groups)}
</div>'''
    return page('/funkcii', 'Возможности', 'Все функции программы «Заезд» с картинками и инструкциями.', body, active='/funkcii')


# ----------------------------------------------------------------------
# Для кого: шиномонтаж, мойка и детейлинг
# ----------------------------------------------------------------------

SEGMENTS = {
    'shinomontazh': {
        'title': 'Программа для шиномонтажа', 'k': 'Шиномонтаж',
        'lead': 'Прайс по радиусам, наряд по фото номера, хранение шин с напоминанием о выдаче, посты и запись на сезон. '
                'Мастера видят свою зарплату, вы — выручку в телефоне.',
        'pages': ['naryady', 'naryad-po-foto', 'hranenie', 'foto-kolyos', 'vydacha', 'ceny-hraneniya', 'posty',
                  'zapis', 'ochered', 'pokraska', 'sklad', 'zarplata'],
        'widget': 'storage',
    },
    'moyka-deteyling': {
        'title': 'Программа для мойки и детейлинга', 'k': 'Мойка и детейлинг',
        'lead': 'Цены и время по классу машины, посты мойки, группы услуг. Хотите — направление называется «Детейлинг». '
                'Мойщики делят выручку смены сами — программа посчитает.',
        'pages': ['moyka', 'deteyling', 'naryady', 'posty', 'zapis', 'ochered', 'zarplata', 'kassa', 'magazin',
                  'kabinet', 'otzyvy', 'sklad'],
        'widget': 'posts',
    },
}


def segment(content, slug):
    seg = SEGMENTS[slug]
    cards = ''.join(f'<a href="/f/{p}"><span class="tier {content["pages"][p].get("tier", "")}" style="align-self:flex-start">'
                    f'{e(TIER_NAME.get(content["pages"][p].get("tier"), ""))}</span><b>{e(content["pages"][p]["title"])}</b>'
                    f'<span>{e(content["pages"][p].get("why"))}</span></a>'
                    for p in seg['pages'] if p in content['pages'])
    body = f'''<div class="wrap">
<section class="hero" style="text-align:left;padding-top:50px"><div class="boxes" style="align-items:center;margin-top:0">
  <div><span class="k">{e(seg['k'])}</span><h1 class="big-h1">{e(seg['title'])}</h1><p class="lead">{e(seg['lead'])}</p>
  <div class="cta" style="justify-content:flex-start"><a class="btn y lg" href="/start">Начать бесплатно</a><a class="btn o lg" href="/ceny">Цены</a></div></div>
  <div class="shot" style="padding:24px" data-w="{seg['widget']}"></div></div></section>
<section class="s" style="padding-top:60px"><span class="k">Что пригодится</span><h2 class="t">Функции для вас</h2><div class="cat">{cards}</div></section>
<section class="end"><span class="mark" data-logo="draw"></span><h2 class="t">Попробуйте на своём сервисе</h2>
  <p class="lead" style="margin:0 auto">«Старт» бесплатный навсегда. Платные уровни подключаются, когда понадобятся.</p>
  <div class="cta"><a class="btn y lg" href="/start">Начать бесплатно</a></div></section>
</div>'''
    return page(f'/{slug}', seg['title'], seg['lead'], body, active=f'/{slug}')


# ----------------------------------------------------------------------
# Цены
# ----------------------------------------------------------------------

COMPARE = [
    ('Работа', [
        (None, 'Наряды, прайс, история нарядов', None),
        (None, 'Касса и смены', 'kassa'),
        ('wash', 'Шиномонтаж, мойка и детейлинг, магазин', 'moyka'),
        ('salary', 'Сотрудники и подсчёт зарплаты', 'zarplata'),
        ('payouts', 'Выдача зарплаты и ведомость', 'vydacha-zp'),
    ]),
    ('Клиенты', [
        ('clients', 'Клиенты, машины и история визитов', 'klienty'),
        ('plates', 'Наряд по фото номера', 'naryad-po-foto'),
        ('booking', 'Онлайн-запись и кнопка на сайте', 'zapis'),
        ('cabinet', 'Кабинет клиента, отзывы, напоминания', 'kabinet'),
        ('master', 'Фото и видео клиенту с телефона мастера', 'foto-klientu'),
    ]),
    ('Цех и склад', [
        ('storage', 'Хранение шин', 'hranenie'),
        ('stock', 'Склад и списание расходников', 'sklad'),
        ('posts', 'Посты, график и живая очередь', 'posty'),
        ('paint', 'Покраска дисков', 'pokraska'),
        ('tasks', 'Календарь задач', 'kalendar'),
        ('partners', 'Контрагенты: работы у партнёров, заказчики и депозит', 'kontragenty'),
    ]),
    ('Владельцу', [
        ('dashboard', 'Дашборд и отчёты в телефоне', 'dashboard'),
        ('telegram', 'Сводки и уведомления в Telegram', 'telegram'),
        ('branding', 'Свой домен и логотип', None),
    ]),
]


def prices_page(plans, features):
    head = ''.join(f'<th>{e(p["name"])}</th>' for p in plans)
    rows = []
    for title, items in COMPARE:
        rows.append(f'<tr><th colspan="{len(plans) + 1}" style="text-align:left;background:#fbfaf7">{e(title)}</th></tr>')
        for key, label, slug in items:
            name = f'<a href="/f/{slug}">{e(label)}</a>' if slug and slug in features else e(label)
            cells = ''.join('<td class="y">✓</td>' if key is None or key in p['features'] else '<td class="n">—</td>'
                            for p in plans)
            rows.append(f'<tr><td>{name}</td>{cells}</tr>')
    shops = ''.join(f'<td>{"1" if p["max_shops"] == 1 else "сколько угодно"}</td>' for p in plans)
    rows.append(f'<tr><td>Точек</td>{shops}</tr>')
    faq = [
        ('Как платить?', 'Пополняете баланс — каждый день списывается доля месячной цены. '
         'Хватает денег — всё работает; кончились — программа переходит на «Старт», данные не пропадают.'),
        ('Можно сменить уровень?', 'Да, в любой момент в дашборде. Новые функции откроются сразу.'),
        ('Сколько стоит вторая точка?', 'Дешевле первой: скидка на каждую следующую точку указана под ценами. '
         'Несколько точек — с уровня «Бизнес».'),
        ('Есть скидка за оплату сразу?', 'Да: за 3 месяца, полгода или год — переключатель над ценами покажет, '
         'сколько выйдет. Платите со скидкой, а на баланс встаёт полная стоимость периода.'),
        ('Можно купить один раз?', 'Да: программа и сервер ставятся к вам и работают без нашего сервера. '
         'Напишите нам — посчитаем под ваш сервис.'),
    ]
    body = f'''<div class="wrap">
<section class="s" style="padding-top:50px"><span class="k">Цены</span><h1 class="t big-h1">Платите только за уровень</h1>
  <p class="lead">Цена — за точку в месяц. Шиномонтаж, мойка, детейлинг и магазин — на любом уровне, без доплат.</p>
  {price_cards(plans)}
  <h2 class="t" style="font-size:40px;margin-top:90px">Сравнить уровни</h2>
  <div style="overflow-x:auto"><table class="cmp"><thead><tr><th>Что есть</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>
  <div class="boxes" style="margin-top:60px">
    <div class="box"><h3>Сервер у себя</h3><p>Покупаете один раз — программа и сервер ставятся к вам. Обновления приходят сами и проверяются подписью.</p><a class="more" href="/f/server-u-sebya">Подробнее</a></div>
    <div class="box"><h3>Звонок для входа</h3><p>Вход в дашборд по звонку на телефон — 0,20 ₽ за звонок, списывается с того же баланса.</p><a class="more" href="/f/dashboard">Про дашборд</a></div>
  </div>
  <h2 class="t" style="font-size:40px;margin-top:90px">Про оплату</h2>
  {faq_html(faq)}
</section></div>'''
    return page('/ceny', 'Цены', 'Цены программы «Заезд»: Старт — бесплатно, Стандарт, Бизнес и Про. '
                'Цена за точку в месяц, направления — без доплат.', body, active='/ceny')


# ----------------------------------------------------------------------
# Скачать, войти, контакты, документы
# ----------------------------------------------------------------------

def download_page():
    body = '''<div class="wrap doc">
  <span class="k">Скачать</span><h1 style="margin-top:10px">Программа для Windows</h1>
  <p class="lead">Программа ставится на компьютер в цеху. Скачать её можно сразу после регистрации: в ней уже будет код вашей организации, вводить ничего не придётся.</p>
  <div class="steps two">
    <div class="st"><span class="n">1</span><b>Зарегистрируйтесь по почте</b><span>Придёт письмо с кодом. Назовите сервис — и всё.</span></div>
    <div class="st"><span class="n">2</span><b>Нажмите «Скачать программу»</b><span>Кнопка появится на последнем шаге регистрации.</span></div>
    <div class="st"><span class="n">3</span><b>Откройте файл</b><span>Программа предложит место для установки и создаст значок на рабочем столе.</span></div>
    <div class="st"><span class="n">4</span><b>Ответьте на вопросы помощника</b><span>Какие направления, какой прайс, кто работает. Пару минут.</span></div>
  </div>
  <div class="cta" style="justify-content:flex-start"><a class="btn y lg" href="/start">Зарегистрироваться и скачать</a></div>
  <h2>Уже есть код подключения?</h2>
  <p>Например, ставите программу на второй компьютер или в новую точку. Код — в дашборде, в разделе «Точки». Скачайте программу со страницы подключения:</p>
  <p><a class="btn o" data-setup href="/start">Страница подключения</a></p>
  <h2>Что нужно</h2>
  <ul><li>Компьютер с Windows 10 или 11.</li><li>Интернет — для записи, дашборда и обновлений. Наряды и касса работают и без него.</li>
  <li>Телефоны мастеров и владельца — обычные, со своим браузером. Ставить на них ничего не надо.</li></ul>
  <h2>Обновления</h2>
  <p>Программа обновляется сама: скачивает новую версию, проверяет, что её выпустили мы, и ставит, когда вы нажмёте «Обновить».</p>
</div>
<script>document.addEventListener('DOMContentLoaded',()=>{const a=document.querySelector('[data-setup]');if(a&&location.hostname.split('.').length>=2){a.href='https://setup.'+location.hostname.replace(/^www\\./,'');}});</script>'''
    return page('/skachat', 'Скачать', 'Скачать программу «Заезд» для Windows: регистрация по почте, установка за пару минут.',
                body, active='/skachat')


def login_page():
    body = '''<div class="wrap doc">
  <span class="k">Войти</span><h1 style="margin-top:10px">Куда входите?</h1>
  <div class="boxes">
    <form class="box" data-login="__DOMAIN__"><h3>Дашборд в телефоне</h3>
      <p>Впишите адрес вашего сервиса — его прислали в письме после регистрации.</p>
      <input class="field" name="slug" placeholder="например, shina-msk" autocomplete="organization" autocapitalize="off" spellcheck="false">
      <span class="note" data-msg></span><button class="btn" type="submit">Открыть дашборд</button></form>
    <div class="box"><h3>Программа на компьютере</h3><p>Открывается значком на рабочем столе. Вход — по ПИН сотрудника.</p>
      <p class="note">Нет программы? <a class="more" href="/skachat">Скачать</a></p></div>
    <div class="box"><h3>Телефон мастера</h3><p>Подключается по QR-коду из программы: «Наряды» → «QR для мастеров». Вход — по ПИН.</p></div>
    <div class="box"><h3>Ещё не с нами?</h3><p>Регистрация по почте — пара минут. «Старт» бесплатный навсегда.</p><a class="btn y" href="/start">Начать бесплатно</a></div>
  </div>
</div>
<script>document.addEventListener('DOMContentLoaded',()=>{const f=document.querySelector('[data-login]');if(f)f.dataset.login=location.hostname.replace(/^www\\./,'');});</script>'''
    return page('/vhod', 'Войти', 'Вход в дашборд, программу и телефон мастера «Заезд».', body)


def contacts_page():
    body = '''<div class="wrap doc">
  <span class="k">Контакты</span><h1 style="margin-top:10px">Ответим живым человеком</h1>
  <p class="lead">Поможем выбрать уровень, перенести прайс и подключить запись на вашем сайте.</p>
  <div class="boxes">
    <div class="box"><h3>Написать</h3>
      <p data-row hidden>Telegram: <b data-info="telegram"></b></p>
      <p data-row hidden>WhatsApp: <b data-info="whatsapp"></b></p>
      <p data-row hidden>Почта: <b data-info="email"></b></p>
      <a class="btn y" data-info="tg-href" data-hide-empty="1" href="/start">Написать в Telegram</a></div>
    <div class="box"><h3>Позвонить</h3>
      <p data-row hidden><b data-info="phone" style="font-size:24px"></b></p>
      <p data-row hidden>Часы работы: <span data-info="hours"></span></p></div>
  </div>
  <h2>Реквизиты</h2>
  <div class="box" style="margin-top:12px">
    <p data-row hidden><span data-info="legal_name"></span></p>
    <p data-row hidden>ИНН: <span data-info="inn"></span></p>
    <p data-row hidden>ОГРН / ОГРНИП: <span data-info="ogrn"></span></p>
    <p data-row hidden>Адрес: <span data-info="address"></span></p>
    <p class="note">Документы: <a class="more" href="/oferta">Оферта</a> · <a class="more" href="/konfidencialnost">Политика обработки данных</a></p>
  </div>
</div>'''
    return page('/kontakty', 'Контакты', 'Контакты и реквизиты «Заезд».', body, active='/kontakty')


def legal_line():
    return ('<div class="box" style="margin:20px 0"><p class="note">Исполнитель:</p>'
            '<p data-row hidden><b data-info="legal_name"></b></p><p data-row hidden>ИНН <span data-info="inn"></span></p>'
            '<p data-row hidden>ОГРН / ОГРНИП <span data-info="ogrn"></span></p><p data-row hidden>Адрес: <span data-info="address"></span></p>'
            '<p data-row hidden>Почта: <span data-info="email"></span></p></div>')


def offer_page():
    body = f'''<div class="wrap doc">
  <span class="k">Документы</span><h1 style="margin-top:10px">Публичная оферта</h1>
  <p>Договор на предоставление доступа к программе «Заезд». Принимая оферту (регистрируясь на сайте), вы заключаете договор с исполнителем на условиях ниже.</p>
  {legal_line()}
  <h2>1. Что предоставляется</h2>
  <p>Исполнитель предоставляет заказчику право пользоваться программой «Заезд» (программа для компьютера, страницы записи и кабинета клиента, дашборд) в объёме выбранного уровня: «Старт», «Стандарт», «Бизнес» или «Про». Состав уровней указан на странице <a class="more" href="/ceny">Цены</a>.</p>
  <h2>2. Цена и оплата</h2>
  <p>Уровень «Старт» бесплатный. Платные уровни оплачиваются пополнением баланса в дашборде. Каждый день с баланса списывается доля месячной цены за каждую подключённую точку. Звонки для входа в дашборд оплачиваются отдельно по цене, указанной на странице «Цены».</p>
  <p>Если денег на балансе не хватает, программа переходит на уровень «Старт». Данные заказчика при этом не удаляются.</p>
  <h2>3. Данные заказчика</h2>
  <p>Наряды, касса и другие данные цеха хранятся на компьютере заказчика. Для записи, кабинета клиента, дашборда и резервных копий часть данных хранится на сервере исполнителя. Исполнитель не передаёт эти данные третьим лицам, кроме случаев, предусмотренных законом. Порядок обработки персональных данных — в <a class="more" href="/konfidencialnost">Политике</a>.</p>
  <p>Заказчик сам отвечает за законность сбора данных своих клиентов (телефонов, номеров машин) и за согласие клиентов на их обработку.</p>
  <h2>4. Обязанности сторон</h2>
  <ul><li>Исполнитель поддерживает работу сервера, выпускает обновления и отвечает на вопросы в часы работы поддержки.</li>
  <li>Заказчик не передаёт доступ к программе третьим лицам, не пытается обойти ограничения уровня и не использует программу для незаконной деятельности.</li></ul>
  <h2>5. Ответственность</h2>
  <p>Программа предоставляется «как есть». Исполнитель не отвечает за упущенную выгоду и за перерывы в работе, вызванные отсутствием интернета у заказчика, сбоями оборудования заказчика или действиями третьих лиц. Ответственность исполнителя ограничена суммой, оплаченной заказчиком за последний месяц.</p>
  <h2>6. Срок и расторжение</h2>
  <p>Договор действует, пока заказчик пользуется программой. Заказчик может прекратить пользование в любой момент. Неизрасходованный остаток баланса возвращается по письменному запросу на почту исполнителя.</p>
  <h2>7. Изменение условий</h2>
  <p>Исполнитель может менять оферту и цены, предупредив заказчика не позже чем за 14 дней — письмом на почту или сообщением в дашборде.</p>
</div>'''
    return page('/oferta', 'Оферта', 'Публичная оферта на использование программы «Заезд».', body)


def privacy_page():
    body = f'''<div class="wrap doc">
  <span class="k">Документы</span><h1 style="margin-top:10px">Политика обработки персональных данных</h1>
  <p>Политика описывает, какие персональные данные обрабатывает сервис «Заезд», зачем и как они защищены. Составлена по Федеральному закону № 152-ФЗ «О персональных данных».</p>
  {legal_line()}
  <h2>1. Чьи данные и какие</h2>
  <ul><li><b>Владельцы и сотрудники сервисов</b>: имя, телефон, почта — для регистрации, входа в дашборд и уведомлений.</li>
  <li><b>Клиенты сервисов</b>: имя, телефон, номер и марка машины, история визитов, фото колёс и машины — когда сервис записывает их в программу или клиент записывается онлайн. Эти данные обрабатываются по поручению сервиса; ответственный за них — сервис.</li>
  <li><b>Посетители сайта</b>: адрес устройства в сети и технические данные браузера — для защиты от злоупотреблений.</li></ul>
  <h2>2. Зачем</h2>
  <p>Чтобы программа работала: запись, напоминания, кабинет клиента, отчёты, вход по звонку или коду из письма, оплата. Для рекламы третьих лиц данные не используются и не продаются.</p>
  <h2>3. Где и сколько хранятся</h2>
  <p>Данные хранятся на серверах в России и на компьютерах сервисов. Хранятся, пока сервис пользуется программой, и удаляются по запросу или после прекращения работы, если закон не требует хранить дольше. Фото колёс и машин хранятся ограниченный срок и удаляются автоматически.</p>
  <h2>4. Защита</h2>
  <p>Соединение с сайтом и сервером зашифровано. Вход — по коду из письма, звонку или паролю, доступ сотрудников ограничен правами. Делаются резервные копии.</p>
  <h2>5. Ваши права</h2>
  <p>Вы можете узнать, какие ваши данные обрабатываются, попросить исправить или удалить их и отозвать согласие. Напишите на почту, указанную выше. Если вы клиент сервиса — можно обратиться и в сам сервис.</p>
  <h2>6. Файлы на устройстве</h2>
  <p>Сайт сохраняет в браузере только то, что нужно для работы: вход в кабинет и настройки показа. Сторонних счётчиков и рекламных меток нет.</p>
</div>'''
    return page('/konfidencialnost', 'Политика обработки данных', 'Политика обработки персональных данных сервиса «Заезд».', body)


def not_found():
    body = '''<section class="end"><div class="wrap"><span class="mark" data-logo="draw"></span><h2 class="t">Здесь трасса обрывается</h2>
  <p class="lead" style="margin:0 auto">Такой страницы нет. Вернёмся на главную?</p>
  <div class="cta"><a class="btn y lg" href="/">На главную</a><a class="btn o lg" href="/funkcii">Возможности</a></div></div></section>'''
    return page('/404', 'Страница не найдена', 'Такой страницы нет.', body)


ICON = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="24" fill="#fbfaf7"/>
<path d="M24 25 C 40 12, 80 12, 77 35 C 75 47, 60 49, 47 50 C 61 51, 80 55, 78 70 C 76 89, 40 90, 23 76" fill="none" stroke="#0e1116" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M24 25 C 40 12, 80 12, 77 35 C 75 47, 60 49, 47 50 C 61 51, 80 55, 78 70 C 76 89, 40 90, 23 76" fill="none" stroke="#fff" stroke-width="1.8" stroke-dasharray="5 5"/>
<circle cx="23" cy="76" r="4.2" fill="#ffc61a"/></svg>
'''

VERSION = '1'


def main():
    global VERSION
    path = os.path.join(OUT, 'features.json')
    if not os.path.exists(path):
        sys.exit(f'Нет текстов функций: {path}')
    content = json.load(open(path, encoding='utf-8'))
    crops_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site_shots', 'step_crops.json')
    STEP_CROPS.clear()
    if os.path.exists(crops_path):
        STEP_CROPS.update(json.load(open(crops_path, encoding='utf-8')))
    if os.path.isdir(STEP_DIR):
        shutil.rmtree(STEP_DIR)
    # Кружки с цифрами на снимке: места сняты с настоящего экрана
    # (tools/site_shots/run.py) — подставляем, если в текстах их нет
    import glob
    spots = {}
    for name in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site_shots', 'callouts_*.json')):
        spots.update(json.load(open(name, encoding='utf-8')))
    for info in content['pages'].values():
        look = info.get('look') or {}
        where = spots.get(look.get('shot') or '')
        if not where or not any(os.path.exists(os.path.join(SHOTS, f'{look["shot"]}.{x}')) for x in ('webp', 'jpg', 'png')):
            continue
        for c, xy in zip(look.get('callouts') or [], where):
            if xy and 'x' not in c:
                c['x'], c['y'] = xy
    plans = load_plans()
    features = content['pages']
    order = [slug for group in content['groups'] for slug in group['pages'] if slug in features]

    import hashlib
    VERSION = hashlib.sha256((open(os.path.join(SRC, 'site.css'), 'rb').read()
                              + open(os.path.join(SRC, 'site.js'), 'rb').read())).hexdigest()[:8]
    os.makedirs(SHOTS, exist_ok=True)
    os.makedirs(os.path.join(OUT, 'f'), exist_ok=True)
    for name in ('site.css', 'site.js'):
        shutil.copyfile(os.path.join(SRC, name), os.path.join(STATIC, name))
    with open(os.path.join(STATIC, 'icon.svg'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(ICON)

    pages = {
        'index': home(plans, features), 'funkcii': catalog(content), 'ceny': prices_page(plans, features),
        'skachat': download_page(), 'vhod': login_page(), 'kontakty': contacts_page(),
        'oferta': offer_page(), 'konfidencialnost': privacy_page(), '404': not_found(),
    }
    for slug in SEGMENTS:
        pages[slug] = segment(content, slug)
    # Старые страницы функций убираем — вдруг страницу переименовали
    for old in os.listdir(os.path.join(OUT, 'f')):
        if old.endswith('.html') and old[:-5] not in features:
            os.remove(os.path.join(OUT, 'f', old))
    for slug in order:
        pages[f'f/{slug}'] = feature(content, slug, order)
    for name, text in pages.items():
        with open(os.path.join(OUT, name + '.html'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
    missing = sorted({s for p in features.values() for s in
                      [p.get('look', {}).get('shot')] + [x.get('shot') for x in p.get('steps') or []]
                      if s and not any(os.path.exists(os.path.join(SHOTS, f'{s}.{x}')) for x in ('webp', 'jpg', 'png'))})
    print(f'Страниц: {len(pages)}, функций: {len(order)}. Снимков не хватает: {len(missing)}')
    for s in missing:
        print('  ', s)


if __name__ == '__main__':
    main()
