"""
Главная организация сервера — «Заезд», а не РИФ (решение владельца 02.12.2026).

Сервер ставили для РИФа, и его организация была «той, что держит сервер»:
в её дашборде жили «Заказчики», тарифы, скидки, сайт. Программа продаётся
другим под именем «Заезд» — управление продажей переезжает в отдельную
организацию «Заезд» (дашборд admin.zaezd.app), РИФ становится обычным
клиентом «свой» и ничего не теряет:

* его адреса со времён установки (lk.rif-service.ru, admin.rif-service.ru)
  остаются за ним — строки адресов вида «прежний» (KIND_LEGACY);
* логотип, который лежал файлом на сервере, записывается в его организацию;
* права владельца сервера с его сотрудников снимаются — они у «Заезда».

Перенос делает `manage.py platform-home` ДО смены настроек сервера; потом
в .env: SERVER_HOME_ACCOUNT=<короткое имя>, SERVER_HOME_HOSTS=admin.<домен>,
SERVER_PARKING_ACCOUNT=<короткое имя РИФа> — и перезапуск.
"""
from app.config import settings
from app.models import Account, StaffUser
from app.models.account import (AccountDomain, KIND_LEGACY, DOMAIN_ACTIVE,
                                ROLE_ADMIN, ROLE_LK)
from app.services import shop_settings, tenancy
from app.utils import now as shop_now

# Настройки продажи, которые лежат у главной организации
PLATFORM_KEYS = ('platform_discounts', 'platform_signup_open', 'platform_site_info',
                 'platform_topup_note')


class MoveError(ValueError):
    """Перенести нельзя. Текст — для человека."""


def _first_shop(account):
    shops = sorted(account.shops, key=lambda row: row.id)
    return shops[0] if shops else None


def move(db, name, slug):
    """
    Завести главную организацию и перенести в неё управление продажей.
    Можно запускать повторно: сделанное второй раз не делается.
    Возвращает строки отчёта.
    """
    slug = (slug or '').strip().lower()
    old = tenancy.home_account(db)
    if old is None:
        raise MoveError('На сервере нет ни одной организации')
    if old.slug == slug:
        return [f'«{old.name}» уже главная — переносить нечего']

    report = []
    new = db.query(Account).filter(Account.slug == slug).first()
    if new is None:
        new, shop, _key = tenancy.create_account(db, name, name, slug=slug, own=True)
        # Точек и программы у «Заезда» нет: точка — только чтобы хранить
        # настройки продажи. Ключа обмена нет, записи нет
        shop.sync_key_hash = None
        shop.sync_key_set_at = None
        shop.booking_enabled = False
        db.commit()
        report.append(f'Заведена организация «{new.name}» ({new.slug})')
    new_shop, old_shop = _first_shop(new), _first_shop(old)

    if old_shop is not None and new_shop is not None:
        for key in PLATFORM_KEYS:
            value = shop_settings.get(db, key, shop=old_shop)
            if value is not None and shop_settings.get(db, key, shop=new_shop) is None:
                shop_settings.set_value(db, key, value, shop=new_shop)
                report.append(f'Перенесена настройка {key}')

    # Адреса со времён установки остаются за прежней главной
    base = settings.PLATFORM_DOMAIN
    for host in settings.HOME_HOSTS:
        if base and host.endswith('.' + base):
            continue
        if db.query(AccountDomain).filter(AccountDomain.name == host).first() is None:
            db.add(AccountDomain(account_id=old.id, name=host,
                                 role=ROLE_ADMIN if host.startswith('admin.') else ROLE_LK,
                                 kind=KIND_LEGACY, status=DOMAIN_ACTIVE,
                                 note='Адрес со времён установки сервера', checked_at=shop_now()))
            report.append(f'Адрес {host} закреплён за «{old.name}»')

    # Логотип файлом на сервере — теперь в самой организации
    if not old.logo:
        from app.services import branding
        path = branding._home_logo_path()
        if path is not None:
            with open(path, 'rb') as handle:
                old.logo = handle.read()
            old.logo_type = 'image/jpeg'
            old.logo_at = shop_now()
            report.append(f'Логотип записан в «{old.name}»')

    if not old.is_own:
        old.is_own = True
        report.append(f'«{old.name}» — «свой»: без оплаты, все функции')
    flagged = db.query(StaffUser).filter(StaffUser.account_id == old.id,
                                         StaffUser.is_platform_owner.is_(True)).all()
    for row in flagged:
        row.is_platform_owner = False
    if flagged:
        report.append('Права владельца сервера сняты с сотрудников прежней главной')
    db.commit()
    tenancy.forget_hosts()

    admin = f'admin.{base}' if base else 'admin.<домен>'
    report += ['', 'Дальше — в .env сервера и перезапуск:',
               f'    SERVER_HOME_ACCOUNT={new.slug}',
               f'    SERVER_HOME_HOSTS={admin}',
               f'    SERVER_PARKING_ACCOUNT={old.slug}']
    return report
