"""
Сводка админки «Заезда» (решение владельца 02.12.2026): клиенты программы,
деньги и подключения — без нарядов и касс шиномонтажа.

Клиенты — все организации, кроме главной (той, что держит сервер).
Деньги — что пришло на баланс за период (начисления, без подарков и
поправок). «Будет в месяц» — цена уровней у тех, кто платит сейчас.
"""
from datetime import timedelta

from app.models import Account, Shop
from app.models.plan import BalanceMove
from app.services import onboarding, plans, tenancy
from app.utils import now as shop_now

SILENT_DAYS = 3


def _clients(db):
    home = tenancy.home_account(db)
    rows = db.query(Account).order_by(Account.id).all()
    return [row for row in rows if home is None or row.id != home.id]


def summary(db, days=30):
    days = max(1, min(int(days or 30), 3660))
    now = shop_now()
    since = now - timedelta(days=days)
    before = since - timedelta(days=days)
    clients = _clients(db)
    ids = [row.id for row in clients]

    paying, month_total, attention = 0, 0.0, []
    tiers = {}
    for account in clients:
        info = plans.money(db, account)
        plan = plans.plan_of(db, account)
        key = 'own' if account.is_own else plan.name
        tier = tiers.setdefault(key, {'name': 'Свои' if account.is_own else plan.name,
                                      'sort': 99 if account.is_own else plan.sort, 'count': 0, 'month': 0.0})
        tier['count'] += 1
        if not account.is_active:
            continue
        if not account.is_own and info['month_price'] > 0 and info['state'] in (plans.ACTIVE, plans.GRACE):
            paying += 1
            month_total += info['month_price']
            tier['month'] += info['month_price']
        if info['state'] == plans.GRACE:
            attention.append({'id': account.id, 'name': account.name, 'kind': 'bad',
                              'what': 'Деньги кончились',
                              'note': f"отсрочка до {_d(info['grace_until'])}" if info['grace_until'] else 'отсрочка'})
        elif info['state'] == plans.FALLEN:
            attention.append({'id': account.id, 'name': account.name, 'kind': 'bad',
                              'what': 'Не оплачено', 'note': 'работает как «Старт»'})
        elif info['state'] == plans.ACTIVE and info['days_left'] is not None and info['days_left'] <= plans.WARN_DAYS:
            left = info['days_left']
            attention.append({'id': account.id, 'name': account.name, 'kind': 'warn',
                              'what': 'Деньги на исходе' if left < 1 else f'Хватит на {left} дн.',
                              'note': f"{info['day_price']:.0f} ₽ в день"})

    shops = db.query(Shop).filter(Shop.account_id.in_(ids)).all() if ids else []
    by_id = {row.id: row for row in clients}
    connected = [row for row in shops if row.last_sync_at is not None]
    on_air = [row for row in connected if now - row.last_sync_at <= timedelta(days=1)]
    silent = [row for row in connected if now - row.last_sync_at > timedelta(days=SILENT_DAYS)]
    for row in silent:
        account = by_id.get(row.account_id)
        if account is not None and account.is_active:
            attention.append({'id': account.id, 'name': _where(account, row), 'kind': 'warn',
                              'what': 'Точка молчит', 'note': f'{(now - row.last_sync_at).days} дн.'})
    for row in connected:
        if onboarding.version_of(db, row) == 'старая':
            account = by_id.get(row.account_id)
            if account is not None and account.is_active:
                attention.append({'id': account.id, 'name': _where(account, row), 'kind': 'mut',
                                  'what': 'Старая версия программы', 'note': ''})

    def came(start, end):  # noqa: E306
        if not ids:
            return 0.0
        rows = db.query(BalanceMove).filter(BalanceMove.account_id.in_(ids), BalanceMove.kind == 'credit',
                                            BalanceMove.at >= start, BalanceMove.at < end).all()
        return sum(row.amount_kop for row in rows) / 100

    money_now, money_before = came(since, now + timedelta(minutes=1)), came(before, since)
    fresh = sorted([row for row in clients if row.created_at and row.created_at >= since],
                   key=lambda row: row.created_at, reverse=True)
    return {
        'days': days,
        'clients': len(clients),
        'clients_new': len(fresh),
        'paying': paying,
        'money': round(money_now, 2),
        'money_before': round(money_before, 2),
        'month': round(month_total, 2),
        'tiers': sorted(tiers.values(), key=lambda t: (t['sort'], t['name'])),
        'shops': len(shops),
        'shops_connected': len(connected),
        'shops_on_air': len(on_air),
        'shops_silent': len(silent),
        'attention': attention,
        'new': [{'id': row.id, 'name': row.name, 'plan': 'Свой' if row.is_own else plans.plan_of(db, row).name,
                 'at': row.created_at.isoformat(),
                 'source': 'сайт' if onboarding._signup_address(db, row) is not None else 'вы'}
                for row in fresh[:10]],
    }


def _d(iso):
    return f'{iso[8:10]}.{iso[5:7]}' if iso else '—'


def _where(account, shop):
    """«Колесо · Южная»; у точки с тем же названием — просто «Колесо»."""
    return account.name if (shop.name or '').strip() == account.name.strip() else f'{account.name} · {shop.name}'
