"""
Время на мойке (решения владельца 13–27.11.2026).

  · у услуги мойки в прайсе минуты по классу машины — как цена; в наряде
    минуты строки можно поменять;
  · отсчёт — с «Сохранить», когда выбраны пост, услуги и мойщики; с этой
    минуты пост занят до расчётного окончания. До того — «готовится»;
  · время идёт только в часы работы поста: ночью с машиной ничего не
    делают — 20 ч при посте 9–21 с 10:00 кончатся завтра в 18:00;
  · «Готово» — в наряде: время окончания записано, пост свободен, наряд
    ждёт оплаты, клиенту «Машина готова». «Вернуть в работу» — пока не
    оплачен, отсчёт с того же места. Оплата без «Готово» ставит его сама;
  · у каждого поста свои часы; пост закрывают на весь день с причиной.
"""
import json
from datetime import datetime, timedelta, time as dtime

from models import WorkOrder, WorkOrderItem
from services import directions
from utils import get_moscow_time, as_naive

HOURS_KEY = 'wash_post_hours'        # {"1": ["08:00", "22:00"]}
BOOKING_KEY = 'wash_post_booking'    # {"5": false} — пост не принимает запись
BLOCKS_KEY = 'wash_post_blocks'      # {"2026-11-27": {"5": "заболел"}}
DEFAULT_OPEN, DEFAULT_CLOSE = '09:00', '21:00'
BLOCK_REASONS = ('заболел', 'выходной', 'ремонт', 'другое')
ALWAYS = 'always'                    # в *_post_blocks: закрыт, пока не откроют
DAY_HOURS = '_day'                   # *_post_hours_day: часы поста на одну смену
NOT_TODAY = 'не работает'            # при открытии смены сказали, что постов меньше

# Цвета услуг на графике (как в макете): новой услуге — по номеру
PALETTE = ('#2563eb', '#7c3aed', '#15803d', '#b45309', '#0f766e', '#334155', '#be185d')


def service_minutes(service, wash_class):
    """Минуты услуги для класса машины по прайсу; класс не выбран — седан."""
    if service is None:
        return 0
    return service.wash_minutes(wash_class or 'sedan')


def service_color(service):
    if service is None:
        return PALETTE[0]
    return getattr(service, 'color', None) or PALETTE[(service.id or 0) % len(PALETTE)]


def _parse_hm(text, fallback):
    try:
        hours, minutes = str(text).strip().split(':')
        hours, minutes = int(hours), int(minutes)
        if hours == 24 and minutes == 0:
            return dtime(23, 59)
        return dtime(hours, minutes)
    except (ValueError, AttributeError):
        return _parse_hm(fallback, '09:00') if fallback != text else dtime(9, 0)


def _strict_hm(text):
    import re
    match = re.fullmatch(r'\s*(\d{1,2})[:.](\d{2})\s*', str(text or ''))
    if not match:
        return None
    hours, minutes = int(match.group(1)), int(match.group(2))
    if hours == 24 and minutes == 0:
        return dtime(23, 59)
    if hours > 23 or minutes > 59:
        return None
    return dtime(hours, minutes)


def minutes_text(minutes):
    minutes = int(round(minutes or 0))
    if minutes < 60:
        return f'{minutes} мин'
    hours, rest = divmod(minutes, 60)
    return f'{hours} ч {rest} мин' if rest else f'{hours} ч'


class WashTiming:
    """
    Время на постах мойки. Шиномонтаж — то же самое (TireTiming, решение
    владельца 27.11.2026), только поля наряда и часы свои.
    """
    DIRECTION = directions.WASH
    TITLE = 'Мойка'
    POST, START, DONE = 'wash_post_number', 'wash_started_at', 'wash_done_at'
    WORKERS, WORKERS_TITLE = 'wash_employee_ids', 'мойщики'
    HOURS_KEY, BLOCKS_KEY = HOURS_KEY, BLOCKS_KEY

    def __init__(self, db):
        self.db = db
        from services.settings_service import SettingsService
        self.settings = SettingsService(db)

    # Поля наряда этого направления
    def _post(self, order):
        return getattr(order, self.POST)

    def _start(self, order):
        return getattr(order, self.START)

    def _done(self, order):
        return getattr(order, self.DONE)

    def _set_start(self, order, value):
        setattr(order, self.START, value)

    def _set_done(self, order, value):
        setattr(order, self.DONE, value)

    @staticmethod
    def _column(name):
        return getattr(WorkOrder, name)

    def total(self):
        """Сколько постов у направления; выключено — 0."""
        return directions.wash_posts(self.db) if directions.wash_on(self.db) else 0

    def is_line(self, item):
        return self.is_wash_line(item)

    # ------------------------------------------------------------------
    # Минуты
    # ------------------------------------------------------------------

    @staticmethod
    def is_wash_line(item):
        return (getattr(item, 'direction', None) or 'tire') == directions.WASH \
            and not getattr(item, 'is_goods', False) and not getattr(item, 'partner_task_uid', None)

    def line_minutes(self, item, wash_class=None):
        """Минуты строки на всё её количество."""
        if not self.is_line(item):
            return 0
        each = item.minutes
        if each is None:
            if wash_class is None and item.work_order is not None:
                wash_class = item.work_order.wash_class
            each = service_minutes(item.service, wash_class)
        return int(each or 0) * int(item.quantity or 1)

    def lines(self, order):
        return [i for i in self.db.query(WorkOrderItem).filter(
            WorkOrderItem.work_order_id == order.id).order_by(WorkOrderItem.id).all()
            if self.is_line(i) and not getattr(i, 'refunded', False)]

    def order_minutes(self, order):
        return sum(self.line_minutes(i, order.wash_class) for i in self.lines(order))

    def set_line_minutes(self, item, minutes):
        """Поменять минуты строки в наряде — прайс от этого не меняется."""
        try:
            minutes = int(str(minutes).strip())
        except (TypeError, ValueError):
            raise ValueError('Минуты — целым числом')
        if not 0 <= minutes <= 24 * 60 * 7:
            raise ValueError('Минуты — от 0 до недели')
        quantity = int(item.quantity or 1)
        item.minutes = max(0, round(minutes / quantity)) if quantity > 1 else minutes
        self.db.commit()
        return item

    # ------------------------------------------------------------------
    # Часы постов и блокировки
    # ------------------------------------------------------------------

    def _json(self, key):
        try:
            value = json.loads(self.settings.get(key) or '{}')
            return value if isinstance(value, dict) else {}
        except ValueError:
            return {}

    def _default_hours(self):
        # Время работы мойки (02.12.2026) — отдельно от часов записи
        return (self.settings.get('wash_work_opens_at') or DEFAULT_OPEN,
                self.settings.get('wash_work_closes_at') or DEFAULT_CLOSE)

    def hours(self, post, day=None):
        """
        Часы поста: ('08:00', '22:00'). Не задано — общие часы мойки.
        day — с часами, которые на эту смену поменяли при её открытии.
        """
        if day is not None:
            changed = self._json(self.HOURS_KEY + DAY_HOURS)
            own = (changed.get(self._block_day(day).isoformat()) or {}).get(str(post)) if changed else None
            if own:
                return str(own[0]), str(own[1])
        saved = self._json(self.HOURS_KEY).get(str(post))
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            return str(saved[0]), str(saved[1])
        return self._default_hours()

    @staticmethod
    def clean_hours(post, opens, closes):
        """Часы, как их вписали → ['08:00', '22:00'] или ValueError."""
        opens_t, closes_t = _strict_hm(opens), _strict_hm(closes)
        if opens_t is None or closes_t is None:
            raise ValueError(f'Пост {post}: часы — как «08:00» и «22:00»')
        if closes_t <= opens_t:
            raise ValueError(f'Пост {post}: закрывается раньше, чем открывается')
        return [opens_t.strftime('%H:%M'), closes_t.strftime('%H:%M')]

    def set_hours(self, post, opens, closes):
        data = self._json(self.HOURS_KEY)
        data[str(post)] = self.clean_hours(post, opens, closes)
        self.settings.set(self.HOURS_KEY, json.dumps(data))
        # Поменяли постоянные часы — действуют сразу, и сегодня тоже
        self._set_day_hours({post: None})
        return data[str(post)]

    def _set_day_hours(self, hours):
        """Часы на текущую смену: {пост: ['10:00', '20:00'] или None — как в настройках}."""
        key = self.HOURS_KEY + DAY_HOURS
        day = self._block_day(as_naive(get_moscow_time()).date())
        data = self._json(key)
        mine = dict(data.get(day.isoformat()) or {})
        for post, value in hours.items():
            if value is None or tuple(value) == tuple(self.hours(post)):
                mine.pop(str(post), None)
            else:
                mine[str(post)] = list(value)
        edge = (day - timedelta(days=30)).isoformat()
        fresh = {k: v for k, v in data.items() if k >= edge and k != day.isoformat()}
        if mine:
            fresh[day.isoformat()] = mine
        if fresh != data:
            self.settings.set(key, json.dumps(fresh))

    def takes_booking(self, post):
        return self._json(BOOKING_KEY).get(str(post), True) is not False

    def set_takes_booking(self, post, yes):
        """Принимает ли пост запись. Сервер получает число таких постов."""
        data = self._json(BOOKING_KEY)
        if yes:
            data.pop(str(post), None)
        else:
            data[str(post)] = False
        self.settings.set(BOOKING_KEY, json.dumps(data))
        return self.sync_booking_posts(data)

    def booking_posts(self, data=None, day=None):
        """Номера постов, которые принимают запись: [1, 2, 4]. day — без закрытых в этот день."""
        data = self._json(BOOKING_KEY) if data is None else data
        closed = self.blocks(day) if day is not None else ()
        return [n for n in range(1, self.total() + 1)
                if data.get(str(n), True) is not False and n not in closed]

    def sync_booking_posts(self, data=None):
        """Число постов под запись для сервера — по галочкам постов."""
        count = max(1, len(self.booking_posts(data)))
        self.settings.set('wash_booking_posts', str(count))
        return count

    def window(self, post, day):
        """Когда пост работает в этот день: (открытие, закрытие) как datetime."""
        opens, closes = self.hours(post, day)
        start = datetime.combine(day, _parse_hm(opens, DEFAULT_OPEN))
        end = datetime.combine(day, _parse_hm(closes, DEFAULT_CLOSE))
        if end <= start:
            end = start + timedelta(hours=12)
        return start, end

    def _block_day(self, day):
        """
        Под каким днём лежат закрытые посты. Рабочий день — смена: работаем
        за полночь — закрытый вечером пост закрыт до конца смены.
        """
        if day == as_naive(get_moscow_time()).date():
            from services.shift_service import ShiftService
            shift = ShiftService(self.db).get_current_shift()
            if shift is not None and shift.start_time is not None:
                return min(day, as_naive(shift.start_time).date())
        return day

    def blocks(self, day):
        """Закрытые в этот день посты: {номер: причина}."""
        data = self._json(self.BLOCKS_KEY)
        if not data:
            return {}
        # «Пока не открою» (03.12.2026) — с сегодня и дальше, прошлого не касается
        raw = dict(data.get(ALWAYS) or {}) if day >= as_naive(get_moscow_time()).date() else {}
        raw.update(data.get(self._block_day(day).isoformat()) or {})
        return {int(k): v for k, v in raw.items() if str(k).isdigit()}

    def blocked_for_good(self):
        """Посты, закрытые «пока не откроют»."""
        return {int(k) for k in (self._json(self.BLOCKS_KEY).get(ALWAYS) or {}) if str(k).isdigit()}

    def configured(self):
        """Сколько постов в настройках."""
        return directions.wash_posts(self.db)

    def working(self, day=None):
        """Посты, которые сегодня работают."""
        closed = self.blocks(day or as_naive(get_moscow_time()).date())
        return [n for n in range(1, self.total() + 1) if n not in closed]

    def set_working(self, count):
        """
        При открытии смены сказали, сколько постов работает (03.12.2026):
        лишние закрываем до конца смены, недостающие открываем.
        count — число или {пост: ['10:00', '20:00']}: какие именно и до скольки.
        """
        day = as_naive(get_moscow_time()).date()
        closed = self.blocks(day)
        if isinstance(count, dict):
            for post in range(1, max(self.configured(), *count) + 1):
                if post in count and post in closed:
                    self.unblock(post, day)
                elif post not in count and post not in closed:
                    self.block(post, day, NOT_TODAY)
            self._set_day_hours(count)
            return
        posts = [n for n in range(1, max(self.configured(), count) + 1)]
        free = [n for n in posts if n not in closed]
        for post in free[count:]:
            self.block(post, day, NOT_TODAY)
        for post in [n for n in posts if n in closed][:max(0, count - len(free))]:
            self.unblock(post, day)

    def block(self, post, day, reason, always=False):
        """Закрыть пост: на день или, always, пока не откроют. Заболел, выходной, ремонт."""
        reason = (reason or '').strip() or 'закрыт'
        day = self._block_day(day)
        data = self._json(self.BLOCKS_KEY)
        # Старше недели — не нужно никому
        edge = (day - timedelta(days=7)).isoformat()
        data = {k: v for k, v in data.items() if k >= edge}
        for key in (day.isoformat(), ALWAYS):
            (data.get(key) or {}).pop(str(post), None)
        data.setdefault(ALWAYS if always else day.isoformat(), {})[str(post)] = reason[:100]
        self.settings.set(self.BLOCKS_KEY, json.dumps(data, ensure_ascii=False))

    def unblock(self, post, day):
        data = self._json(self.BLOCKS_KEY)
        for key in (self._block_day(day).isoformat(), ALWAYS):
            rest = {k: v for k, v in (data.get(key) or {}).items() if k != str(post)}
            data[key] = rest
            if not rest:
                data.pop(key)
        self.settings.set(self.BLOCKS_KEY, json.dumps(data, ensure_ascii=False))

    def is_blocked(self, post, day=None):
        day = day or as_naive(get_moscow_time()).date()
        return int(post) in self.blocks(day)

    # ------------------------------------------------------------------
    # Окончание
    # ------------------------------------------------------------------

    def end_at(self, post, start, minutes):
        """
        Когда кончится работа, начатая в start, на minutes минут: время
        идёт только в часы поста, ночью пауза. Начали раньше открытия —
        считаем с открытия; после закрытия — с завтрашнего утра.
        """
        moment = as_naive(start)
        left = max(0, int(minutes or 0))
        for _ in range(400):
            opens, closes = self.window(post, moment.date())
            if moment < opens:
                moment = opens
            if moment >= closes:
                moment = self.window(post, moment.date() + timedelta(days=1))[0]
                continue
            room = (closes - moment).total_seconds() / 60
            if left <= room:
                return moment + timedelta(minutes=left)
            left -= room
            moment = self.window(post, moment.date() + timedelta(days=1))[0]
        return moment

    def due(self, order):
        """Расчётное окончание или None, если отсчёт не шёл."""
        if self._start(order) is None or not self._post(order):
            return None
        return self.end_at(self._post(order), self._start(order), self.order_minutes(order))

    # ------------------------------------------------------------------
    # Очередь на пост и прогноз (решение владельца 27.11.2026): на посту
    # моется машина, приехала другая — «когда будет готова?». Админ
    # выбирает пост и услуги, программа считает: начнут, когда освободится
    # пост, кончат — через минуты услуг в часы поста
    # ------------------------------------------------------------------

    def queue(self, post, now=None):
        """Машины на посту, кто за кем: сначала та, что моется, потом ждущие по порядку."""
        from sqlalchemy import or_
        now = as_naive(now or get_moscow_time())
        rows = self.db.query(WorkOrder).filter(
            self._column(self.POST) == post,
            WorkOrder.status != 'paid',
            self._column(self.DONE).is_(None),
            WorkOrder.is_deleted.isnot(True)).all()
        # Забытый вчерашний черновик очередь не держит
        rows = [o for o in rows if self._start(o) is not None or o.created_at is None
                or (now - as_naive(o.created_at)).total_seconds() <= 18 * 3600]
        return sorted(rows, key=lambda o: (self._start(o) is None,
                                           as_naive(self._start(o)) if self._start(o) else datetime.min,
                                           o.id))

    def _walk(self, post, now, until=None):
        """Пройти очередь поста: [(наряд, начало, конец)] до until включительно."""
        moment = now
        result = []
        for order in self.queue(post, now):
            if self._start(order) is not None:
                begin = as_naive(self._start(order))
                end = self.due(order) or now
                end = max(end, now)          # опаздывает — освободится не раньше «сейчас»
            else:
                begin = self.end_at(post, max(moment, now), 0)
                end = self.end_at(post, begin, self.order_minutes(order))
            moment = max(moment, end)
            result.append((order, begin, end))
            if until is not None and order.id == until.id:
                break
        return result

    def free_at(self, post, now=None, without=None):
        """Когда пост освободится от тех, кто на нём и перед нами (без without)."""
        now = as_naive(now or get_moscow_time())
        moment = now
        for order, _begin, end in self._walk(post, now):
            if without is not None and order.id == without.id:
                break
            moment = max(moment, end)
        return moment

    def forecast(self, order, post=None, now=None):
        """
        Когда начнут и когда будет готова машина: (начало, конец). Уже
        моется — по отсчёту. Ждёт — после тех, кто на посту перед ней.
        post — прикинуть для другого поста (окно выбора поста).
        """
        now = as_naive(now or get_moscow_time())
        post = post or self._post(order)
        if not post:
            return None, None
        if self._start(order) is not None and post == self._post(order):
            return as_naive(self._start(order)), self.due(order)
        if post == self._post(order):
            begin = self.end_at(post, self.free_at(post, now, without=order), 0)
        else:
            begin = self.end_at(post, self.free_at(post, now), 0)
        return begin, self.end_at(post, begin, self.order_minutes(order))

    def ahead(self, order, now=None):
        """Машины на посту перед этой — моются или ждут раньше неё."""
        if not self._post(order):
            return []
        result = []
        for other in self.queue(self._post(order), now):
            if other.id == order.id:
                break
            result.append(other)
        return result

    def late_minutes(self, order, now=None):
        """На сколько опаздывает (0 — не опаздывает, готово или не начато)."""
        due = self.due(order)
        if due is None or self._done(order) is not None or order.status == 'paid':
            return 0
        now = as_naive(now or get_moscow_time())
        return max(0, int((now - due).total_seconds() // 60))

    # ------------------------------------------------------------------
    # Начало, «Готово», «Вернуть в работу»
    # ------------------------------------------------------------------

    def missing(self, order):
        """Чего не хватает, чтобы пошёл отсчёт: ['пост', 'мойщики']."""
        from services.salary_service import ids_of
        need = []
        if not self._post(order):
            need.append('пост')
        if not self.lines(order):
            need.append('услуги')
        if not ids_of(getattr(order, self.WORKERS)):
            need.append(self.WORKERS_TITLE)
        return need

    def start_if_ready(self, order):
        """«Сохранить»: всё выбрано — отсчёт пошёл. Уже идёт — не трогаем."""
        if self.DIRECTION not in directions.parse(order.directions) or order.status == 'paid':
            return False
        if self._start(order) is not None or self.missing(order):
            return False
        # Пост занят машиной перед этой — отсчёт пойдёт, когда та «Готово»
        if self.ahead(order):
            return False
        self._begin(order)
        return True

    def _begin(self, order):
        """Отсчёт пошёл — клиенту «начали работу» (только в первый раз)."""
        from services import client_status
        first = order.started_at is None and order.wash_started_at is None
        self._set_start(order, get_moscow_time())
        self.db.commit()
        if first:
            client_status.say(self.db, order, client_status.START, self.DIRECTION)

    def start_next(self, post):
        """
        Пост освободился («Готово» или оплата) — следующая машина в очереди,
        у которой всё выбрано и нажали «Сохранить», заезжает: отсчёт пошёл.
        """
        if not post:
            return None
        for order in self.queue(post):
            if self._start(order) is not None:
                return None          # кто-то уже моется
            if (order.planned_minutes or 0) > 0 and not self.missing(order):
                self._begin(order)
                return order
            return None
        return None

    def done(self, order):
        """«Готово»: время окончания записано, пост свободен."""
        if order.status == 'paid':
            raise ValueError('Наряд уже оплачен')
        if self._done(order) is not None:
            return order
        if self._start(order) is None:
            raise ValueError(f'{self.TITLE} ещё не начиналась: выберите пост, '
                             f'{self.WORKERS_TITLE} и нажмите «Сохранить»')
        self._set_done(order, get_moscow_time())
        self.db.commit()
        self.start_next(self._post(order))
        return order

    def reopen(self, order):
        """«Вернуть в работу»: пост снова занят, отсчёт с того же места."""
        if order.status == 'paid':
            raise ValueError('Наряд уже оплачен — вернуть в работу нельзя')
        if self._done(order) is None:
            return order
        paused = as_naive(get_moscow_time()) - as_naive(self._done(order))
        if self._start(order) is not None:
            self._set_start(order, as_naive(self._start(order)) + paused)
        self._set_done(order, None)
        self.db.commit()
        return order

    def on_paid(self, order):
        """Оплатили без «Готово» — оплата ставит его сама, без вопросов."""
        if self.DIRECTION not in directions.parse(order.directions) or not self._post(order):
            return
        if self._done(order) is None:
            self._set_done(order, order.paid_at or get_moscow_time())
            self.db.commit()
        # Пост свободен — следующая машина в очереди заезжает
        self.start_next(self._post(order))

    def state(self, order, now=None):
        """Состояние мойки наряда: preparing / work / late / done / paid."""
        if order.status == 'paid':
            return 'paid'
        if self._done(order) is not None:
            return 'done'
        if self._start(order) is None:
            return 'preparing'
        return 'late' if self.late_minutes(order, now) else 'work'

    @staticmethod
    def when_text(moment, day):
        """«14:40», если в этот день, иначе «28.11, 18:00»."""
        moment = as_naive(moment)
        if moment.date() == day:
            return moment.strftime('%H:%M')
        return moment.strftime('%d.%m, %H:%M')


class TireTiming(WashTiming):
    """
    Шиномонтаж на постах (решение владельца 27.11.2026): те же правила, что
    у мойки, — отсчёт с «Сохранить», «Готово», прогноз «готова ≈». Только
    когда посты включены (Настройки → «Как принимаем машины»): без постов
    машину не ставят никуда. Минуты строки — из прайса (длительность
    услуги), время наряда — как у очереди: с приёмом и пакетом.
    """
    DIRECTION = directions.TIRE
    TITLE = 'Шиномонтаж'
    POST, START, DONE = 'post_number', 'started_at', 'finished_at'
    WORKERS, WORKERS_TITLE = 'employee_ids', 'мастера'
    HOURS_KEY, BLOCKS_KEY = 'tire_post_hours', 'tire_post_blocks'

    def total(self):
        from services.live_queue_service import LiveQueueService
        queue = LiveQueueService(self.db)
        return queue.posts_total() if queue.enabled() else 0

    def is_line(self, item):
        return (getattr(item, 'direction', None) or 'tire') == directions.TIRE \
            and not getattr(item, 'is_goods', False) and not getattr(item, 'partner_task_uid', None)

    def line_minutes(self, item, wash_class=None):
        if not self.is_line(item):
            return 0
        each = item.minutes
        if each is None:
            each = getattr(item.service, 'duration_minutes', 0) if item.service else 0
        return int(each or 0) * int(item.quantity or 1)

    def order_minutes(self, order):
        from services.order_service import OrderService
        return OrderService(self.db).calculate_planned_minutes(order.id)

    def _default_hours(self):
        # Время работы шиномонтажа (02.12.2026) — отдельно от часов записи
        return (self.settings.get('tire_work_opens_at') or DEFAULT_OPEN,
                self.settings.get('tire_work_closes_at') or DEFAULT_CLOSE)

    def takes_booking(self, post):
        return True

    def configured(self):
        return max(1, self.settings.get_int('default_posts', 2))

    def booking_posts(self, data=None, day=None):
        return self.working(day) if day is not None else list(range(1, self.total() + 1))

    def sync_booking_posts(self, data=None):
        return len(self.booking_posts())


def timing_for(db, direction):
    """Время постов направления: шиномонтаж или мойка."""
    return TireTiming(db) if direction == directions.TIRE else WashTiming(db)


def booking_limit(db, day, direction):
    """Сколько постов осталось под запись, если в этот день есть закрытые; None — все на месте."""
    timing = timing_for(db, direction)
    if not timing.total() or not timing.blocks(day):
        return None
    return len(timing.booking_posts(day=day))


def booking_limits(db):
    """
    Для сервера: {'wash': {'2026-12-03': 1, '*': 2}} — сегодня и дальше
    («*» — пост закрыт, пока не откроют). Закрытых нет — пусто.
    """
    today = as_naive(get_moscow_time()).date()
    result = {}
    for direction in (directions.TIRE, directions.WASH):
        days = {key: booking_limit(db, day, direction)
                for key, day in ((today.isoformat(), today), ('*', today + timedelta(days=1)))}
        days = {k: v for k, v in days.items() if v is not None}
        if days:
            result[direction] = days
    return result


def lanes(db):
    """Направления с постами: [TireTiming, WashTiming] — у кого постов больше нуля."""
    return [t for t in (TireTiming(db), WashTiming(db)) if t.total() > 0]


# «Мойка кузова» на полосе — «Кузов»: что моют, в именительном
_WHAT = {'кузова': 'кузов', 'салона': 'салон', 'двигателя': 'двигатель', 'дисков': 'диски',
         'колёс': 'колёса', 'колес': 'колёса', 'ковриков': 'коврики', 'стёкол': 'стёкла',
         'стекол': 'стёкла', 'днища': 'днище', 'радиатора': 'радиатор'}


def short_name(name):
    """«Мойка кузова, 2 фазы» → «Кузов»: на полосе мало места."""
    text = (name or '').split(',')[0].strip()
    words = text.split()
    if len(words) > 1 and words[0].lower() == 'мойка':
        words = words[1:]
        words[0] = _WHAT.get(words[0].lower(), words[0])
        text = ' '.join(words)
    return text[:1].upper() + text[1:]


class WashBoard:
    """
    График постов на день (макет «Таблица 3 — карточка», согласован
    27.11.2026): посты строками, время сверху, машина — карточка. Посты
    шиномонтажа и мойки — в одном окне (решение владельца 27.11.2026).

    Возвращает данные, рисует ui/wash_board.py. Прошлые дни — как было
    (начало → готово), сегодня — с отсчётом, будущие — записи.
    """

    def __init__(self, db, only=None):
        self.db = db
        self.lanes = [t for t in lanes(db) if only is None or t.DIRECTION == only]
        # Старый вызов WashBoard(db).timing — мойка
        self.timing = next((t for t in self.lanes if t.DIRECTION == directions.WASH), WashTiming(db))

    def _workers(self, timing, order):
        from services.salary_service import ids_of
        from models import Employee
        names = []
        for employee_id in ids_of(getattr(order, timing.WORKERS)):
            row = self.db.query(Employee).filter(Employee.id == employee_id).first()
            names.append((row.name or f'№{row.id}').split()[0] if row is not None else f'№{employee_id}')
        return ', '.join(names)

    def _segments(self, timing, order):
        parts = []
        for item in timing.lines(order):
            minutes = timing.line_minutes(item, order.wash_class)
            name = item.service.name if item.service else timing.TITLE
            parts.append({'name': name, 'short': short_name(name), 'minutes': minutes,
                          'color': service_color(item.service)})
        # Шиномонтаж: приём и выезд — минуты сверх услуг, серым
        rest = timing.order_minutes(order) - sum(p['minutes'] for p in parts)
        if timing.DIRECTION == directions.TIRE and rest > 0:
            parts.append({'name': 'Приём', 'short': 'Приём', 'minutes': rest, 'color': '#94a3b8'})
        return parts

    def _orders(self, timing, day, now):
        from sqlalchemy import or_, and_
        start = datetime.combine(day, dtime.min)
        end = start + timedelta(days=1)
        post, begun, done = (getattr(WorkOrder, timing.POST), getattr(WorkOrder, timing.START),
                             getattr(WorkOrder, timing.DONE))
        # Только то, что могло попасть в этот день: история за годы на
        # каждую перерисовку не грузится. Долгая работа — до двух недель
        rows = self.db.query(WorkOrder).filter(
            post.isnot(None),
            WorkOrder.is_deleted.isnot(True),
            or_(and_(begun.isnot(None), begun < end, begun >= start - timedelta(days=14),
                     or_(done.is_(None), done >= start)),
                and_(begun.is_(None), WorkOrder.status != 'paid'))).all()
        cards = []
        for order in rows:
            if timing.DIRECTION not in directions.parse(order.directions):
                continue
            minutes = timing.order_minutes(order)
            state = timing.state(order, now)
            late = 0
            if timing._start(order) is not None:
                begin = as_naive(timing._start(order))
                due = timing.due(order)
                if timing._done(order) is not None:
                    finish = as_naive(timing._done(order))
                else:
                    finish = due
                    late = timing.late_minutes(order, now)
                    if late:
                        finish = now
            elif state == 'preparing' and day == now.date():
                # Ждёт: пунктиром с прогнозного начала. Забытый вчерашний
                # черновик график не загромождает
                created = as_naive(order.created_at) if order.created_at else now
                if (now - created).total_seconds() > 18 * 3600:
                    continue
                begin, due = timing.forecast(order, now=now)
                if begin is None:
                    continue
                finish = due if minutes else timing.end_at(timing._post(order), begin, 30)
            else:
                continue
            if finish < start or begin >= end:
                continue
            plate = order.car.license_plate if order.car else '—'
            cards.append({
                'kind': 'order', 'order_id': order.id, 'lane': timing.DIRECTION,
                'post': timing._post(order),
                'plate': plate, 'washers': self._workers(timing, order), 'state': state,
                'begin': begin, 'finish': finish, 'due': due, 'late': late,
                'minutes': minutes, 'segments': self._segments(timing, order),
                'from_prev': begin.date() < day, 'to_next': finish.date() > day,
            })
        return cards

    def _bookings(self, timing, day, appointments):
        from models import Appointment
        from services import vehicle_classes
        cards = []
        # Сервер раскладывает записи по постам «под запись» по порядку:
        # колонка 0 — первый пост с галочкой «Принимает запись»
        taking = timing.booking_posts(day=day)
        for appointment, column in appointments:
            if (getattr(appointment, 'direction', None) or 'tire') != timing.DIRECTION:
                continue
            if appointment.status != Appointment.STATUS_SCHEDULED:
                continue
            begin = as_naive(appointment.scheduled_at)
            if begin.date() != day:
                continue
            minutes = int(appointment.duration_minutes or 30)
            column = int(column or 0)
            cards.append({
                'kind': 'booking', 'appointment': appointment, 'lane': timing.DIRECTION,
                'post': taking[column] if column < len(taking) else column + 1,
                'plate': appointment.license_plate or 'без номера', 'washers': '',
                'state': 'booking', 'begin': begin, 'finish': begin + timedelta(minutes=minutes),
                'due': None, 'late': 0, 'minutes': minutes,
                'segments': [{'name': appointment.services_note or 'Запись', 'short': 'Запись',
                              'minutes': minutes, 'color': '#93c5fd'}],
                'from_prev': False, 'to_next': False,
                'class_title': vehicle_classes.title(timing.db, appointment.wash_class, directions.WASH)
                if getattr(appointment, 'wash_class', None) else (appointment.wheel_diameter or ''),
            })
        return cards

    @staticmethod
    def caption(card, day):
        """Надпись сверху карточки: номер · кто делает · до скольки."""
        parts = []
        if card['kind'] == 'booking':
            parts.append(card['begin'].strftime('%H:%M') + ' ' + card['plate'])
            if card.get('class_title'):
                parts.append(card['class_title'].lower())
            return ' · '.join(parts)
        parts.append(card['plate'])
        if card['from_prev']:
            parts.append('с ' + card['begin'].strftime('%d.%m'))
        if card['state'] == 'preparing':
            return ' · '.join(parts + ['ждёт · готова ≈ ' + WashTiming.when_text(card['finish'], day)])
        if card['washers']:
            parts.append(card['washers'])
        if card['state'] in ('done', 'paid'):
            parts.append('готово ' + WashTiming.when_text(card['finish'], day))
        elif card['late']:
            parts.append(f"+{card['late']} мин")
        elif card['due'] is not None:
            parts.append('до ' + WashTiming.when_text(card['due'], day))
        return ' · '.join(parts)

    def day(self, day, now=None, appointments=()):
        """
        {'start', 'end', 'now', 'posts': [{'lane', 'title', 'post', 'hours',
        'blocked', 'status', 'tone', 'cards': [...]}]} — сначала посты
        шиномонтажа, потом мойки. Ось — от раннего открытия до позднего
        закрытия постов, расширенная под карточки дня.
        """
        now = as_naive(now or get_moscow_time())
        day_start = datetime.combine(day, dtime.min)
        day_end = day_start + timedelta(days=1)
        rows = []
        windows = []
        all_cards = []
        for timing in self.lanes:
            total = timing.total()
            cards = self._orders(timing, day, now) + self._bookings(timing, day, appointments)
            all_cards += cards
            blocks = timing.blocks(day)
            windows += [timing.window(n, day) for n in range(1, total + 1)]
            for n in range(1, total + 1):
                rows.append((timing, n, blocks, [c for c in cards if c['post'] == n]))
        if not windows:
            windows = [(day_start + timedelta(hours=9), day_start + timedelta(hours=21))]
        start = min(w[0] for w in windows)
        end = max(w[1] for w in windows)
        for card in all_cards:
            if card['kind'] == 'order':
                start = min(start, max(card['begin'], day_start))
                end = max(end, min(card['finish'], day_end))
        if day == now.date():
            start, end = min(start, now), max(end, now)
        # На ось — ровные часы
        start = start.replace(minute=0, second=0, microsecond=0)
        if end.minute or end.second or end.microsecond:
            end = end.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        end = min(end, day_end)
        posts = []
        for timing, n, blocks, mine in rows:
            mine.sort(key=lambda c: c['begin'])
            for card in mine:
                card['draw_begin'] = max(card['begin'], start)
                card['draw_finish'] = min(card['finish'], end)
                card['caption'] = self.caption(card, day)
            opens, closes = timing.hours(n, day)
            status, tone = f'{opens}–{closes}', 'muted'
            if n in blocks:
                status = f'закрыт · {blocks[n]}'
            if day == now.date():
                active = [c for c in mine if c['kind'] == 'order'
                          and c['state'] in ('work', 'late', 'preparing')]
                if active:
                    card = active[0]
                    if card['state'] == 'late':
                        status, tone = f"опаздывает {card['late']} мин", 'late'
                    elif card['state'] == 'preparing':
                        status, tone = 'готовится', 'wait'
                    else:
                        status = 'до ' + WashTiming.when_text(card['due'], day)
                        status += f" · {card['washers']}" if card['washers'] else ''
                        tone = 'work'
                elif n not in blocks:
                    upcoming = [c for c in mine if c['kind'] == 'booking' and c['begin'] > now]
                    status = 'свободен' + (f" до {upcoming[0]['begin']:%H:%M}" if upcoming else '')
                    tone = 'free'
            posts.append({'lane': timing.DIRECTION, 'title': f'{timing.TITLE} {n}', 'post': n,
                          'hours': (opens, closes), 'blocked': blocks.get(n),
                          'status': status, 'tone': tone, 'cards': mine})
        return {'start': start, 'end': end, 'now': now, 'day': day, 'posts': posts,
                'lanes': [t.DIRECTION for t in self.lanes]}
