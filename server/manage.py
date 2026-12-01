#!/usr/bin/env python3
"""
Управление сервером из командной строки: аккаунты, точки, оплата.

Пока экранов для этого нет — и не нужно: заказчиков считаные единицы,
а лезть в базу руками нельзя. Эти команды делают ровно то же, что
сделали бы экраны, и оставляют те же следы.

    python manage.py accounts                          кто заведён
    python manage.py add-account "Шиномонтаж «РИФ»"     новый заказчик
    python manage.py add-shop rif "РИФ на Южной"        ещё одна точка
    python manage.py pay rif 3000 --months 1            записать платёж
    python manage.py payments rif                       за что платили
    python manage.py block rif --reason "по просьбе"    закрыть доступ
    python manage.py unblock rif                        открыть обратно
    python manage.py new-key rif-na-yuzhnoy             сменить ключ обмена
    python manage.py check                             всё ли готово
    python manage.py bot rif ТОКЕН --url https://домен   подключить бота
    python manage.py notify                            разослать созревшее
    python manage.py booking риф off                   закрыть запись на точку
    python manage.py drop-shop тест --yes              убрать точку насовсем
    python manage.py drop-account тест --yes           убрать заказчика
    python manage.py domains-plan                      какие адреса завести (для tire-domains)
    python manage.py platform-home Заезд zaezd         главная организация — отдельная
    python manage.py domain-status имя active «Работает»  что вышло с адресом

Ключ обмена показывается один раз — при создании точки или смене
ключа. В базе от него остаётся только отпечаток, и подсмотреть его
потом нельзя: можно лишь выдать новый.
"""
import argparse
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def _load_env():
    """
    Прочитать .env рядом с программой — до того, как настройки
    разберут переменные окружения.

    Без этого команда, запущенная руками, работает не с той базой.
    Служба получает настройки от systemd и живёт в PostgreSQL, а
    человек из командной строки — с пустым окружением, и адрес базы
    берётся по умолчанию: SQLite-файл рядом с программой. Он молча
    создаётся, команда бодро рапортует об успехе, и заведённый
    заказчик оказывается в файле-пустышке, которого никто не читает.

    Ошибки при этом нет нигде, и разобраться трудно: всё «работает».

    Переменные, уже заданные снаружи, не трогаем — так можно
    запустить команду на другой базе, если однажды понадобится.
    """
    path = os.path.join(HERE, '.env')
    if not os.path.exists(path):
        return

    with io.open(path, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue

            name, value = line.split('=', 1)
            name = name.strip()
            value = value.strip().strip('"').strip("'")

            if name and name not in os.environ:
                os.environ[name] = value


_load_env()

from app.database import SessionLocal, init_db          # noqa: E402
from app.models import Account, Shop                    # noqa: E402
from app.services import billing, tenancy               # noqa: E402
from app.utils import now as shop_now                   # noqa: E402


def money(value):
    return f"{value:,.0f}".replace(',', ' ') + ' ₽'


def day(value):
    return value.strftime('%d.%m.%Y') if value else '—'


def find_account(db, name):
    """Аккаунт по короткому имени или номеру."""
    account = db.query(Account).filter(Account.slug == name).first()
    if account is None and str(name).isdigit():
        account = db.query(Account).filter(Account.id == int(name)).first()

    if account is None:
        sys.exit(f'Нет такого заказчика: {name}')

    return account


def cmd_accounts(db, args):
    rows = db.query(Account).order_by(Account.id).all()
    if not rows:
        print('Заказчиков пока нет')
        return

    for account in rows:
        status = billing.state(account)
        shops = ', '.join(shop.name for shop in account.shops) or 'нет точек'
        print(f"[{account.id}] {account.name}  ({account.slug})")
        until = (f" · до {day(status['paid_until'])}"
                 if status['paid_until'] else '')
        print(f"     {status['title']}{until}")
        print(f"     точки: {shops}")


def cmd_add_account(db, args):
    account, shop, key = tenancy.create_account(db, args.name, args.shop)

    print(f'Заведён заказчик: {account.name} ({account.slug})')
    print(f'Первая точка: {shop.name} ({shop.slug})')
    print(f'Страница записи: /z/{shop.slug}')
    print()
    print('Ключ обмена для программы в цеху — сохраните, второй раз')
    print('его показать нельзя:')
    print(f'    {key}')


def cmd_add_shop(db, args):
    account = find_account(db, args.account)
    shop, key = tenancy.add_shop(db, account, args.name)

    print(f'Добавлена точка: {shop.name} ({shop.slug})')
    print(f'Страница записи: /z/{shop.slug}')
    print()
    print('Ключ обмена — сохраните, второй раз его показать нельзя:')
    print(f'    {key}')


def cmd_new_key(db, args):
    shop = db.query(Shop).filter(Shop.slug == args.shop).first()
    if shop is None:
        sys.exit(f'Нет такой точки: {args.shop}')

    key = tenancy.generate_key()
    shop.sync_key_hash = tenancy.hash_key(key)
    shop.sync_key_set_at = shop_now()
    db.commit()

    print(f'Новый ключ обмена для точки {shop.name}:')
    print(f'    {key}')
    print()
    print('Старый ключ перестал работать. Впишите новый в настройках')
    print('программы в цеху, иначе обмен встанет.')


def cmd_connect_code(db, args):
    """
    Код подключения точки — то же, что кнопка «Код» в «Заказчиках».
    Программа цеха вводит его и получает ключ обмена сама.
    """
    from app.services import onboarding

    shop = db.query(Shop).filter(Shop.slug == args.shop).first()
    if shop is None:
        sys.exit(f'Нет такой точки: {args.shop}')
    row = onboarding.issue_code(db, shop)
    print(onboarding.invite_text(db, shop, row))


def cmd_pay(db, args):
    account = find_account(db, args.account)
    payment = billing.record_payment(
        db, account, args.amount, months=args.months,
        method=args.method, external_id=args.external_id,
        comment=args.comment)

    print(f'Записан платёж: {money(payment.amount)} от {day(payment.paid_at)}')
    print(f'Период: {day(payment.period_from)} — {day(payment.period_to)}')
    print(f'Оплачено до: {day(account.paid_until)}')


def cmd_payments(db, args):
    account = find_account(db, args.account)
    if not account.payments:
        print('Платежей не было')
        return

    total = 0.0
    for payment in account.payments:
        total += payment.amount
        print(f"{day(payment.paid_at)}  {money(payment.amount):>12}  "
              f"{day(payment.period_from)} — {day(payment.period_to)}  "
              f"{payment.method}"
              + (f"  {payment.comment}" if payment.comment else ''))

    print('-' * 60)
    print(f'Всего: {money(total)}, оплачено до {day(account.paid_until)}')


def cmd_staff(db, args):
    """
    Кто входит в дашборд: роль, задан ли ПИН и когда, подтверждён ли номер.

    Телефон — только последние четыре цифры: вывод могут прочитать через
    плечо или переслать, а для того, чтобы узнать себя, хватает хвоста.
    """
    from app.models import StaffUser
    rows = db.query(StaffUser).order_by(StaffUser.account_id, StaffUser.id).all()
    if not rows:
        print('Сотрудников нет')
        return
    names = {row.id: row.slug or row.name for row in db.query(Account).all()}

    def when(moment):
        return moment.strftime('%d.%m %H:%M') if moment else '—'

    for row in rows:
        digits = ''.join(ch for ch in row.phone or '' if ch.isdigit())
        pin = f'ПИН задан {when(row.pin_updated_at)}' if row.pin_hash else 'ПИН не задан'
        if row.pin_hash and row.pin_failures:
            pin += f', ошибок подряд: {row.pin_failures}'
        print(f'№{row.id:<4} {names.get(row.account_id, "?"):<14} …{digits[-4:]:<5} '
              f'{row.role_title:<9} {"" if row.is_active else "ЗАКРЫТ  "}{pin}; '
              f'номер подтверждён: {when(row.phone_verified_at)}; '
              f'последний вход: {when(row.last_seen_at)}'
              + (f'; {row.name}' if row.name else ''))


def cmd_reset_pin(db, args):
    """
    Сбросить ПИН сотрудника: при входе он подтвердит номер (звонком или
    кодом) и придумает новый. Нужен, если ПИН забыт, а «Забыли ПИН?» не
    помогает — например, ни звонок, ни SMS ещё не подключены.
    """
    from app.models import StaffUser
    from app.utils import normalize_phone
    phone = normalize_phone(args.phone)
    rows = db.query(StaffUser).filter(StaffUser.phone == phone).all()
    if not rows:
        print('Такого номера среди сотрудников нет. Список: manage.py staff')
        return
    for row in rows:
        row.pin_hash = None
        row.pin_updated_at = None
        row.pin_failures = 0
        row.pin_blocked_at = None
    db.commit()
    print(f'ПИН сброшен у {len(rows)} учётк(и). При входе — подтвердить номер и придумать новый ПИН.')


def cmd_block(db, args):
    account = find_account(db, args.account)
    billing.block(db, account, args.reason)
    print(f'Доступ закрыт: {account.name}')
    print('Цех продолжает работать, обмен идёт. Закрыт только онлайн.')


def cmd_unblock(db, args):
    account = find_account(db, args.account)
    billing.unblock(db, account)
    print(f'Доступ открыт: {account.name}')


def cmd_overdue(db, args):
    rows = billing.overdue(db)
    if not rows:
        print('Должников нет')
        return

    for account in rows:
        print(f"{account.name} ({account.slug}): оплачено до "
              f"{day(account.paid_until)}")


def cmd_check(db, args):
    """
    Что готово к работе, а что ещё нет.

    Смысл команды — отвечать на вопрос «почему не работает» до того,
    как он задан. Каждая строка либо в порядке, либо говорит, что
    именно сделать.
    """
    from app.config import settings
    from app.models import Account, Notice, Shop, StaffUser
    from app.services import billing

    good, bad, warn = [], [], []

    # --- База ---------------------------------------------------------
    try:
        db.query(Account).count()
        if settings.DATABASE_URL.startswith('sqlite'):
            warn.append('База SQLite. Для боевого сервера нужен PostgreSQL: '
                        'пропишите SERVER_DATABASE_URL')
        else:
            good.append('База PostgreSQL отвечает')
    except Exception as e:
        bad.append(f'База недоступна: {e}')
        print_report(good, warn, bad)
        return

    # --- Ключи --------------------------------------------------------
    if settings.SECRET_KEY_FROM_ENV:
        good.append('Ключ подписи задан')
    else:
        bad.append('SERVER_SECRET_KEY не задан: после перезапуска сервера '
                   'всех разлогинит')

    # --- Заказчики и точки --------------------------------------------
    accounts = db.query(Account).all()
    shops = db.query(Shop).all()

    if not accounts:
        bad.append('Ни одного заказчика. Заведите: '
                   'manage.py add-account "Название"')
    else:
        good.append(f'Заказчиков: {len(accounts)}, точек: {len(shops)}')

    without_key = [shop for shop in shops if not shop.sync_key_hash]
    if without_key:
        names = ', '.join(shop.name for shop in without_key)
        bad.append(f'Без ключа обмена: {names}. Выдайте: manage.py new-key имя')

    never = [shop for shop in shops if shop.sync_key_hash and not shop.last_sync_at]
    if never:
        names = ', '.join(shop.name for shop in never)
        warn.append(f'Ещё ни разу не выходили на связь: {names}. '
                    f'Впишите ключ в программе цеха: Настройки → Обмен')

    silent = [shop for shop in shops if shop.last_sync_at
              and (shop_now() - shop.last_sync_at).total_seconds() > 3600]
    if silent:
        names = ', '.join(f'{shop.name} ({day(shop.last_sync_at)})'
                          for shop in silent)
        warn.append(f'Давно не выходили на связь: {names}')

    # --- Дашборд ------------------------------------------------------
    owners = db.query(StaffUser).filter(
        StaffUser.role == 'owner', StaffUser.is_active.is_(True)).count()
    if owners:
        good.append(f'Владельцев дашборда: {owners}')
    elif settings.OWNER_PHONE:
        warn.append('Владелец заведётся при следующем запуске сервера')
    else:
        bad.append('В дашборд войти некому. Впишите SERVER_OWNER_PHONE '
                   'в .env и перезапустите службу')

    # --- Как человек подтверждает номер -------------------------------
    #
    # Ключи задаются в программе цеха и приезжают обменом, поэтому
    # смотрим не только в окружение сервера, но и в настройки точек.
    # Советовать «впишите в .env» теперь неправильно: менять их должен
    # владелец, а не тот, у кого есть доступ по SSH
    from app.services import callcheck, sms as sms_service

    ways = []
    for row in db.query(Shop).all():
        if callcheck.available(db, row):
            ways.append('звонком')
            break

    for row in db.query(Shop).all():
        if sms_service.available(db, row):
            ways.append('кодом в SMS')
            break

    if settings.MAIL_PROVIDER != 'log':
        ways.append('кодом на почту')

    if ways:
        good.append(f"Вход подтверждается: {', '.join(ways)}")
        if 'кодом в SMS' not in ways and 'кодом на почту' not in ways:
            warn.append('Запасного пути нет: кто не может позвонить — '
                        'скрытый номер, роуминг, запрет исходящих — не '
                        'войдёт. Ключ sms.ru вписывается в программе цеха: '
                        'Настройки → SMS и звонки')
    else:
        bad.append('Коды входа пишутся в журнал, а не уходят человеку. '
                   'Впишите ключ в программе цеха: '
                   'Настройки → SMS и звонки')

    # --- Напоминания клиентам -----------------------------------------
    if accounts:
        with_bot = [row for row in accounts if row.telegram_bot_token]
        if not with_bot:
            warn.append('Бот для напоминаний не подключён ни у кого: клиенты '
                        'не узнают о записи. Токен у @BotFather, потом '
                        'manage.py bot имя-заказчика ТОКЕН --url https://домен')
        else:
            stale = [row.name for row in with_bot if not row.telegram_secret]
            if stale:
                bad.append('Бот есть, а адрес для приёма сообщений не задан: '
                           + ', '.join(stale) + '. Повторите manage.py bot '
                           'с --url')
            else:
                names = ', '.join(f'@{row.telegram_bot_username}'
                                  for row in with_bot)
                good.append(f'Напоминания в Telegram: {names}')

        waiting = db.query(Notice).filter(Notice.state == 'failed').count()
        if waiting:
            warn.append(f'Не доставлено сообщений: {waiting}. Обычно это те, '
                        f'кто заблокировал бота')

    # --- Уведомления в браузере ---------------------------------------
    from app.services import webpush

    if webpush.available():
        good.append('Уведомления в браузере настроены')
    else:
        warn.append('Уведомления в браузере выключены: в кабинете нет '
                    'кнопки «Включить». Выдать ключи: manage.py push-keys')

    # --- Оплата -------------------------------------------------------
    if settings.BILLING_ENFORCE:
        overdue = billing.overdue(db)
        if overdue:
            names = ', '.join(row.name for row in overdue)
            warn.append(f'Не оплачено: {names}')
        else:
            good.append('Проверка оплаты включена, должников нет')

    print_report(good, warn, bad)


def print_report(good, warn, bad):
    for line in good:
        print(f'  [ок]   {line}')
    for line in warn:
        print(f'  [!]    {line}')
    for line in bad:
        print(f'  [нет]  {line}')

    print()
    if bad:
        print(f'Не готово: {len(bad)}. Сервер работает, но не так, '
              f'как должен.')
        sys.exit(1)

    print('Всё, что нужно для работы, настроено'
          + (', но есть замечания выше' if warn else ''))


def cmd_bot(db, args):
    """
    Подключить бота заказчику и сказать телеграму, куда слать сообщения.

    Токен берётся у @BotFather: /newbot, имя, готово. Свой бот у
    каждого заказчика — клиент «Колеса» не должен получать сообщения
    от бота «РИФа».
    """
    from app.services import telegram

    account = find_account(db, args.account)

    try:
        telegram.connect_bot(db, account, args.token)
    except telegram.TelegramError as e:
        sys.exit(f'Телеграм не принял токен: {e}')

    print(f'Бот подключён: @{account.telegram_bot_username}')

    if args.url:
        try:
            telegram.set_webhook(account, args.url)
            print(f'Сообщения от людей пойдут на {args.url}/telegram/…')
        except telegram.TelegramError as e:
            sys.exit(f'Не удалось настроить приём сообщений: {e}\n'
                     f'Адрес должен быть с https и смотреть на этот сервер')
    else:
        print()
        print('Приём сообщений не настроен. Когда домен будет готов:')
        print(f'    manage.py bot {account.slug} ТОКЕН --url https://домен.ру')


def cmd_notify(db, args):
    """
    Разослать созревшие напоминания.

    Запускается таймером раз в несколько минут. Сначала раскладываем по
    очереди то, о чём никто не просил, но сказать надо: заканчивается
    хранение, пора переобуваться. Потом отправляем всё созревшее —
    и это, и напоминания о записи, которые лежат с момента записи.
    """
    from app.models import BY_PUSH, BY_TELEGRAM
    from app.services import campaigns, notices, photos

    # Видео из кабинета мастера живёт две недели, фото — год. Таймер
    # ходит каждые 5 минут, а запрос пустой почти всегда — это дёшево
    from app.services import storage_photos
    gone = photos.drop_old_videos(db) + photos.drop_old(db) + storage_photos.drop_old(db)
    # Тарифы (30.11.2026): списать за сегодня у тех, кто платит
    from app.services import plans
    plans.charge_all(db)
    # «Хватит на 3 дня», «кончились» — в Telegram организации, по разу
    plans.warn_all(db)
    if gone:
        print(f'Убрано старых фото и видео: {gone}')

    planned = campaigns.plan_all(db)
    if planned['storage'] or planned['season']:
        print(f"Поставлено в очередь: хранение {planned['storage']}, "
              f"сезон {planned['season']}")

    result = notices.send_due(db, limit=args.limit)

    print(f"Отправлено: {result['sent']} "
          f"(телеграм: {result[BY_TELEGRAM]}, браузер: {result[BY_PUSH]}), "
          f"не дошло: {result['failed']}, "
          f"пропущено: {result['skipped']}")

    # Сводка задач владельцу: утром — на сегодня, вечером — что не
    # отмечено. Каждая — раз в день, отметку держит сама точка
    from app.services import tasks

    digests = tasks.send_digests(db)
    if digests[tasks.MORNING] or digests[tasks.EVENING]:
        print(f"Сводка задач: утренняя {digests[tasks.MORNING]}, "
              f"вечерняя {digests[tasks.EVENING]}")


def cmd_booking(db, args):
    """
    Включить или выключить запись через интернет для точки.

    Нужно, когда точка закрыта на ремонт, работает только по звонку
    или ещё не готова показываться клиентам. Выключенная точка
    продолжает обмениваться с цехом, её видно в дашборде, выручка по
    ней считается — нельзя только записаться.
    """
    shop = tenancy.shop_by_slug(db, args.slug)
    if shop is None:
        print(f'Точки «{args.slug}» нет')
        return

    shop.booking_enabled = (args.state == 'on')
    db.commit()

    print(f'{shop.name} ({shop.slug}): запись '
          f'{"включена" if shop.booking_enabled else "выключена"}')

    if shop.booking_enabled and not shop.last_sync_at:
        print()
        print('Но записаться всё равно нельзя: точка ни разу не выходила')
        print('на связь, и расписания у неё на сервере нет. Впишите ключ')
        print('обмена в программе цеха.')


def cmd_drop_shop(db, args):
    """
    Убрать точку со всем, что к ней относится.

    Нужно после проверки: тестовую точку заводят, гоняют на ней обмен и
    убирают. Оставлять нельзя — она висит в выборе точек дашборда и
    путает того, кто туда смотрит.

    Клиентов не трогаем: они принадлежат заказчику, а не точке, и могли
    приезжать на обе.
    """
    shop = tenancy.shop_by_slug(db, args.slug)
    if shop is None:
        print(f'Точки «{args.slug}» нет')
        return

    counts = tenancy.shop_contents(db, shop)

    print(f'Точка: {shop.name} ({shop.slug})')
    for title, count in counts.items():
        if count:
            print(f'  {title}: {count}')

    if not any(counts.values()):
        print('  пусто')

    if not args.yes:
        print()
        print('Это навсегда. Если точно: добавьте --yes')
        return

    tenancy.drop_shop(db, shop)
    print()
    print('Убрана')


def cmd_drop_account(db, args):
    """
    Убрать заказчика целиком: точки, клиентов, персонал, уведомления.

    Отдельно от точки, потому что у заказчика есть своё — клиенты и
    учётки, — и без них остался бы мусор, привязанный к тому, чего нет.
    """
    from app.models import Account, Client, StaffUser

    account = db.query(Account).filter(Account.slug == args.slug).first()
    if account is None:
        print(f'Заказчика «{args.slug}» нет')
        return

    shops = tenancy.shops_of(db, account.id)

    print(f'Заказчик: {account.name} ({account.slug})')
    print(f'  точек: {len(shops)}')
    for shop in shops:
        counts = tenancy.shop_contents(db, shop)
        inside = ', '.join(f'{title} {count}'
                           for title, count in counts.items() if count)
        print(f'    {shop.name} ({shop.slug}): {inside or "пусто"}')

    print(f'  клиентов: {db.query(Client).filter(Client.account_id == account.id).count()}')
    print(f'  персонала: {db.query(StaffUser).filter(StaffUser.account_id == account.id).count()}')

    if not args.yes:
        print()
        print('Это навсегда, вместе с клиентами и историей.')
        print('Если точно: добавьте --yes')
        return

    tenancy.drop_account(db, account)
    print()
    print('Убран')


def cmd_push_keys(db, args):
    """
    Пара ключей для уведомлений в браузере.

    Печатаем строки для .env, а не вписываем их сами: файл принадлежит
    серверу, и молча менять его из команды — плохая привычка. К тому же
    смена ключей отписывает всех, кто подписался на старые, поэтому шаг
    должен быть осознанным.
    """
    from app.services import webpush

    if webpush.available() and not args.force:
        print('Ключи уже заданы. Новые отпишут всех, кто подписался на '
              'старые.')
        print('Если это правда нужно: manage.py push-keys --force')
        return

    public, private = webpush.generate_keys()

    print('Впишите в .env и перезапустите службу:')
    print()
    print(f'SERVER_PUSH_PUBLIC_KEY={public}')
    print(f'SERVER_PUSH_PRIVATE_KEY={private}')
    print('SERVER_PUSH_CONTACT=mailto:вашапочта@пример.ру')


def cmd_plate_models(db, args):
    """
    Скачать и проверить модели распознавания номеров (docs/order_photo.md).

    Без этого веса скачаются при первом снимке с телефона, и первый
    мастер прождёт лишние секунды. Не скачалось — не беда: номер
    впишут руками, наряд по фото всё равно работает.
    """
    import time

    from app.services import plates

    started = time.monotonic()
    if plates.warm_up():
        print(f'Распознавание номеров готово ({time.monotonic() - started:.1f} с). '
              f'Модели: {plates.model_dir()}')
    else:
        print('Распознавание номеров недоступно — номер будут вписывать руками. '
              'Причина — в журнале выше')


def cmd_domains_plan(db, args):
    """
    Какие адреса организаций должны работать — строками «роль имя чей».

    Читает deploy/domains.sh (от root, по таймеру): заводит адреса в
    nginx и выпускает сертификаты. Сам ничего, кроме строк в базе для
    статуса, не меняет.
    """
    from app.services import tenancy

    for name, role, own in tenancy.domains_plan(db):
        tenancy.ensure_domain_row(db, name, role)
        print(f"{role}\t{name}\t{'own' if own else 'ours'}")


def cmd_plan_key(db, args):
    """Ключ этого сервера — его вписывают в лицензию («Заказчики» → «Лицензии»)."""
    from app.services import plan_sign
    print(plan_sign.public_key())


def cmd_license_install(db, args):
    """Положить файл лицензии на место и проверить его."""
    from app.services import license
    try:
        lic = license.install(args.file)
    except (license.LicenseError, OSError) as e:
        sys.exit(f'Лицензия не установлена: {e}')
    print(f"Лицензия: {lic['org']}, уровень «{lic['plan']}», домен {lic['domain']}, "
          f"точек: {lic.get('max_shops') or 'без ограничений'}, обновления до {lic['updates_until']}")


def cmd_license_show(db, args):
    from app.services import license
    if not license.mode():
        print('Это общий сервер, не по лицензии')
        return
    lic = license.current()
    if lic is None:
        sys.exit(f'Лицензия не действует: {license.problem()}')
    print(f"Лицензия: {lic['org']}, уровень «{lic['plan']}», домен {lic['domain']}, "
          f"точек: {lic.get('max_shops') or 'без ограничений'}, обновления до {lic['updates_until']}")


def cmd_client_package(db, args):
    """Наш сервер: собрать «сервер для клиента» (без исходников, с подписью)."""
    from app.services import client_package, license
    if license.mode():
        print('Сервер по лицензии сборки для клиентов не делает')
        return
    meta = client_package.build(os.path.dirname(os.path.abspath(__file__)))
    print(f"Сборка для клиентов: версия {meta['version']}, Python {meta['python']}, "
          f"{meta['size'] // 1024} КБ")


def _central_post(path, payload, raw=False):
    import json as _json
    import urllib.request
    import urllib.error
    from app.config import settings
    if not settings.CENTRAL_URL.startswith('https://'):
        raise RuntimeError('SERVER_CENTRAL_URL не задан (https://…)')
    request = urllib.request.Request(settings.CENTRAL_URL + path,
                                     data=_json.dumps(payload).encode('utf-8'),
                                     headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(request, timeout=300) as answer:
            body = answer.read()
    except urllib.error.HTTPError as e:
        try:
            detail = _json.loads(e.read().decode('utf-8')).get('detail')
        except Exception:
            detail = str(e)
        raise RuntimeError(detail)
    return body if raw else _json.loads(body.decode('utf-8'))


def cmd_self_update(db, args):
    """
    Сервер клиента: взять с нашего сервера новую сборку и программу цеха.
    Печатает «NEW путь», если сборку надо ставить (ставит deploy/self_update.sh),
    или «NONE». Программу цеха кладёт на место сам.
    """
    import hashlib as _hashlib
    import json as _json
    from app.services import client_package, license, onboarding
    if not license.mode():
        sys.exit('Это не сервер по лицензии')
    lic = license.current()
    if lic is None:
        sys.exit(f'Лицензия не действует: {license.problem()}')
    central = license.central_key()
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(here, 'CLIENT_PACKAGE.json'), encoding='utf-8') as file:
            have = int(_json.load(file).get('version') or 0)
    except (OSError, ValueError):
        have = 0

    # Программа цеха для точек — последняя выпущенная, подписанная нашим ключом сборки
    try:
        program = _central_post('/license/program/info', {'license': lic['blob']})
        current = onboarding.program_info()
        if program.get('sha256') and program['sha256'] != current.get('sha256') \
                and int(program.get('version') or 0) > int(current.get('version') or 0):
            body = _central_post('/license/program/file', {'license': lic['blob']}, raw=True)
            if _hashlib.sha256(body).hexdigest() == program['sha256'] and body[:2] == b'MZ':
                version = onboarding.check_signature(program['sha256'], program.get('sig'))
                os.makedirs(onboarding._dir(), exist_ok=True)
                with open(onboarding.program_path() + '.new', 'wb') as file:
                    file.write(body)
                os.replace(onboarding.program_path() + '.new', onboarding.program_path())
                with open(onboarding.program_path() + '.json', 'w', encoding='utf-8') as file:
                    _json.dump({'uploaded_at': program.get('uploaded_at'), 'sha256': program['sha256'],
                                'note': program.get('note') or '', 'sig': program.get('sig'),
                                'version': version}, file)
                print(f'Программа цеха обновлена: версия {version}')
    except Exception as e:
        print(f'Программа цеха не обновлена: {e}')

    meta = _central_post('/license/package/info', {'license': lic['blob'], 'have': have})
    if not meta or not meta.get('newer'):
        print('NONE')
        return
    if not central or not client_package.signature_ok(meta, central):
        sys.exit('Подпись сборки не наша — не ставим')
    import platform as _platform
    mine = '.'.join(_platform.python_version_tuple()[:2])
    if meta.get('python') != mine:
        sys.exit(f"Сборка для Python {meta.get('python')}, а здесь {mine}. Нужна та же Ubuntu, что у нас")
    body = _central_post('/license/package/file', {'license': lic['blob']}, raw=True)
    if _hashlib.sha256(body).hexdigest() != meta['sha256']:
        sys.exit('Сборка скачалась с ошибкой')
    os.makedirs(args.to, exist_ok=True)
    target = os.path.join(args.to, 'package.tar.gz')
    with open(target, 'wb') as file:
        file.write(body)
    print(f'NEW {target}')


def cmd_platform_home(db, args):
    """Главная организация сервера — «Заезд» (app/services/platform_home.py)."""
    from app.services import platform_home
    try:
        for line in platform_home.move(db, args.name, args.slug):
            print(line)
    except platform_home.MoveError as e:
        sys.exit(str(e))


def cmd_platform_domain(db, args):
    """Домен, под которым организации получают адреса. Для update.sh."""
    from app.config import settings
    print(settings.PLATFORM_DOMAIN)


def cmd_domain_status(db, args):
    from app.services import tenancy

    if args.status not in ('waiting', 'active', 'error'):
        sys.exit('Статус: waiting, active или error')
    if tenancy.set_domain_status(db, args.name, args.status, args.note) is None:
        sys.exit(f'Нет такого адреса: {args.name}')


def main():
    parser = argparse.ArgumentParser(
        description='Аккаунты, точки и оплата',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)

    commands.add_parser('accounts', help='кто заведён')

    add = commands.add_parser('add-account', help='новый заказчик')
    add.add_argument('name', help='название, как на вывеске')
    add.add_argument('--shop', help='название первой точки, если отличается')

    shop = commands.add_parser('add-shop', help='ещё одна точка')
    shop.add_argument('account', help='короткое имя заказчика')
    shop.add_argument('name', help='название точки')

    key = commands.add_parser('new-key', help='сменить ключ обмена')
    key.add_argument('shop', help='короткое имя точки')

    code = commands.add_parser('connect-code', help='код подключения точки (8 цифр)')
    code.add_argument('shop', help='короткое имя точки')

    pay = commands.add_parser('pay', help='записать платёж')
    pay.add_argument('account')
    pay.add_argument('amount', type=float)
    pay.add_argument('--months', type=int, default=1)
    pay.add_argument('--method', default='manual')
    pay.add_argument('--external-id', dest='external_id')
    pay.add_argument('--comment')

    payments = commands.add_parser('payments', help='за что платили')
    payments.add_argument('account')

    block = commands.add_parser('block', help='закрыть доступ')
    block.add_argument('account')
    block.add_argument('--reason')

    unblock = commands.add_parser('unblock', help='открыть доступ')
    unblock.add_argument('account')

    commands.add_parser('staff', help='кто входит в дашборд: ПИН, подтверждение номера')
    reset_pin = commands.add_parser('reset-pin', help='сбросить ПИН сотрудника')
    reset_pin.add_argument('phone', help='номер, например +79099018931')

    commands.add_parser('overdue', help='кто не заплатил')
    commands.add_parser('check', help='всё ли готово к работе')

    bot = commands.add_parser('bot', help='подключить бота для напоминаний')
    bot.add_argument('account', help='короткое имя заказчика')
    bot.add_argument('token', help='токен от @BotFather')
    bot.add_argument('--url', help='адрес сервера, например https://домен.ру')

    notify = commands.add_parser('notify', help='разослать созревшие напоминания')
    notify.add_argument('--limit', type=int, default=100)

    booking = commands.add_parser(
        'booking', help='включить или выключить запись для точки')
    booking.add_argument('slug', help='короткое имя точки')
    booking.add_argument('state', choices=['on', 'off'],
                         help='on — принимать запись, off — не принимать')

    drop_shop = commands.add_parser('drop-shop',
                                    help='убрать точку со всем содержимым')
    drop_shop.add_argument('slug', help='короткое имя точки')
    drop_shop.add_argument('--yes', action='store_true',
                           help='да, убрать насовсем')

    drop_account = commands.add_parser('drop-account',
                                       help='убрать заказчика целиком')
    drop_account.add_argument('slug', help='короткое имя заказчика')
    drop_account.add_argument('--yes', action='store_true',
                              help='да, убрать насовсем')

    keys = commands.add_parser('push-keys',
                               help='ключи для уведомлений в браузере')
    keys.add_argument('--force', action='store_true',
                      help='выдать новые, даже если ключи уже есть')

    commands.add_parser('plate-models',
                        help='скачать модели распознавания номеров')

    commands.add_parser('plan-key',
                        help='ключ этого сервера — для лицензии')
    commands.add_parser('client-package', help='собрать сервер для клиентов (наш сервер)')
    upd = commands.add_parser('self-update', help='сервер клиента: взять обновление')
    upd.add_argument('--to', required=True)
    lic = commands.add_parser('license-install', help='поставить файл лицензии')
    lic.add_argument('file')
    commands.add_parser('license-show', help='какая лицензия действует')
    home = commands.add_parser('platform-home',
                               help='главная организация сервера — отдельная («Заезд»)')
    home.add_argument('name', help='название, например «Заезд»')
    home.add_argument('slug', help='короткое имя, например zaezd')
    commands.add_parser('platform-domain',
                        help='домен сервера для адресов организаций')
    commands.add_parser('domains-plan',
                        help='какие адреса организаций завести в nginx')
    domain = commands.add_parser('domain-status', help='что вышло с адресом')
    domain.add_argument('name')
    domain.add_argument('status')
    domain.add_argument('note', nargs='?', default='')

    args = parser.parse_args()

    init_db()
    db = SessionLocal()
    try:
        handler = {
            'accounts': cmd_accounts,
            'add-account': cmd_add_account,
            'add-shop': cmd_add_shop,
            'new-key': cmd_new_key,
            'connect-code': cmd_connect_code,
            'pay': cmd_pay,
            'payments': cmd_payments,
            'block': cmd_block,
            'unblock': cmd_unblock,
            'overdue': cmd_overdue,
            'staff': cmd_staff,
            'reset-pin': cmd_reset_pin,
            'check': cmd_check,
            'bot': cmd_bot,
            'notify': cmd_notify,
            'push-keys': cmd_push_keys,
            'booking': cmd_booking,
            'drop-shop': cmd_drop_shop,
            'drop-account': cmd_drop_account,
            'plate-models': cmd_plate_models,
            'plan-key': cmd_plan_key,
            'client-package': cmd_client_package,
            'self-update': cmd_self_update,
            'license-install': cmd_license_install,
            'license-show': cmd_license_show,
            'platform-home': cmd_platform_home,
            'platform-domain': cmd_platform_domain,
            'domains-plan': cmd_domains_plan,
            'domain-status': cmd_domain_status,
        }[args.command]
        handler(db, args)
    finally:
        db.close()


if __name__ == '__main__':
    main()
