"""
Посты мойки.

Свои, отдельно от постов шиномонтажа: сколько — в Настройках →
«Направления». Пост занят, пока на нём неоплаченный наряд с мойкой,
у которого не нажали «Готово». Забытый вчерашний черновик пост не
держит — как и в шиномонтаже; начатая долгая работа (полировка на
два дня) держит. Закрытый на день пост — «blocked»: на него не ставят.
"""
from datetime import timedelta

from models import WorkOrder
from services import directions
from utils import get_moscow_time, as_naive

STALE_HOURS = 18


class WashPosts:
    def __init__(self, db):
        self.db = db

    def total(self):
        return directions.wash_posts(self.db)

    def _busy(self):
        """{пост: наряд на нём}: та, что моется, а если никто — первая ждущая."""
        since = as_naive(get_moscow_time()) - timedelta(hours=STALE_HOURS)
        rows = self.db.query(WorkOrder).filter(
            WorkOrder.wash_post_number.isnot(None),
            WorkOrder.status != 'paid',
            WorkOrder.wash_done_at.is_(None),
            WorkOrder.is_deleted.isnot(True)).order_by(WorkOrder.id).all()
        busy = {}
        for o in rows:
            if o.wash_started_at is None and o.created_at is not None and as_naive(o.created_at) < since:
                continue
            current = busy.get(o.wash_post_number)
            if current is None or (current.wash_started_at is None and o.wash_started_at is not None):
                busy[o.wash_post_number] = o
        return busy

    def posts(self):
        from services.wash_timing import WashTiming
        busy = self._busy()
        blocked = WashTiming(self.db).blocks(as_naive(get_moscow_time()).date())
        result = []
        for n in range(1, self.total() + 1):
            state = 'busy' if n in busy else ('blocked' if n in blocked else 'free')
            result.append({'post': n, 'state': state, 'order': busy.get(n),
                           'reason': blocked.get(n)})
        return result

    def first_free(self):
        """Свободный пост, а если все заняты — тот, что освободится раньше."""
        posts = self.posts()
        free = next((p['post'] for p in posts if p['state'] == 'free'), None)
        if free is not None:
            return free
        from services.wash_timing import WashTiming
        timing = WashTiming(self.db)
        open_posts = [p['post'] for p in posts if not p.get('reason')]
        return min(open_posts, key=timing.free_at) if open_posts else None

    def set_post(self, order, post):
        """
        Поставить мойку наряда на пост. Занят — машина встаёт за ним в
        очередь (решение владельца 27.11.2026): отсчёт пойдёт, когда та
        «Готово». Закрытый на день — нельзя. Уже моется — не переставить.
        """
        if post is not None:
            state = next((p for p in self.posts() if p['post'] == post), None)
            if state is None:
                raise ValueError(f'Поста мойки {post} нет — работает {self.total()}')
            if state.get('reason') and post != order.wash_post_number:
                raise ValueError(f'Пост мойки {post} сегодня закрыт: {state["reason"]}')
            if order.wash_started_at is not None and order.wash_done_at is None \
                    and post != order.wash_post_number:
                raise ValueError('Машина уже моется — пост не поменять. Сначала «Готово»')
        order.wash_post_number = post
        self.db.commit()
        return order
