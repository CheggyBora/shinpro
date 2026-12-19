"""«Что нового» (владелец 19.12.2026): список новых функций и строка после обновления. Без ПИН — читают все."""
from services import whats_new
from webui.api import _db


def _with_db(work):
    db = _db()
    try:
        return work(db)
    finally:
        db.close()


def seen():
    _with_db(whats_new.mark_seen)
    return {'ok': True}


PAGES = {'/news': 'news.html'}
NAV = {}
ROUTES = [
    ('GET', ('api', 'news'), lambda p, b, q: _with_db(whats_new.page)),
    ('POST', ('api', 'news', 'seen'), lambda p, b, q: seen()),
]
