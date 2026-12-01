"""
Пробная раскладка тарифов для проверок механизма (Лайт / Стандарт / Про).

Механизм — что закрыто, что открыто, списания — проверяется на ней, чтобы
проверки не зависели от того, как владелец разложит уровни. Сами уровни
по умолчанию (Базовая / Посты / Календарь / Максимальная) проверяет
test_tiers.py.
"""
from app.services import plans

STD = ['storage', 'stock', 'booking', 'dashboard', 'cabinet', 'telegram', 'branding']


def old_layout(db):
    by_code = {plan.code: plan for plan in plans.ensure_plans(db)}
    plans.save_plan(db, by_code['lite'].id, name='Лайт', price_month=0, max_shops=1, features=['storage'])
    plans.save_plan(db, by_code['std'].id, name='Стандарт', price_month=2900, max_shops=1, features=STD)
    plans.save_plan(db, by_code['pro'].id, name='Про', price_month=4900, unlimited=True,
                    features=plans.FEATURE_KEYS)
    if 'cal' in by_code:
        plans.save_plan(db, by_code['cal'].id, is_hidden=True)
