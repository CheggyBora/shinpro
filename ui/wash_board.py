"""
График постов мойки (макет «Таблица 3 — карточка», согласован 27.11.2026).

Посты строками, время сверху. Машина — белая карточка на всю высоту
строки: сверху «номер · мойщик · до скольки», снизу цветная полоса услуг.
Рамка — состояние: синяя — моют, красная — опаздывает (хвост
заштрихован), пунктир — готовится или запись, бледная — готово. Линия
«сейчас» пересекает карточки, но проходит под надписями.

Нажали на машину — открывается её наряд; на запись — запись. Любой день
листается: прошлый — как было, будущий — записи.
"""
import tkinter as tk
from datetime import timedelta
from tkinter import font as tkfont, ttk

import styles
from logger import log
from services.wash_timing import minutes_text
from utils import get_moscow_time, as_naive

LABEL_W = 150
HEAD_H = 26
ROW_H = 62
STRIP_H = 22

LANE_COLORS = {'tire': '#1d4ed8', 'wash': '#0f766e'}

TONES = {'late': '#991b1b', 'work': '#1e3a8a', 'wait': '#92400e', 'free': '#166534',
         'muted': '#475569'}


def _lighter(color, share=0.72):
    """Тот же цвет, бледнее: готовые машины и записи не спорят с текущими."""
    try:
        color = color.lstrip('#')
        r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
        mix = lambda c: int(c + (255 - c) * share)
        return f'#{mix(r):02x}{mix(g):02x}{mix(b):02x}'
    except (ValueError, AttributeError):
        return '#e2e8f0'


class WashBoardView(tk.Frame):
    """
    on_open_order(order_id), on_open_booking(appointment),
    on_empty(post, datetime) — что делать по нажатию; appointments(day) —
    записи мойки на день [(запись, колонка)].
    """

    def __init__(self, parent, db, on_open_order=None, on_open_booking=None,
                 on_empty=None, appointments=None, on_block=None, compact=False, show_nav=True):
        super().__init__(parent, bg=styles.COLORS['bg_card'], highlightthickness=1,
                         highlightbackground=styles.COLORS['border'])
        self.db = db
        self.on_open_order = on_open_order
        self.on_open_booking = on_open_booking
        self.on_empty = on_empty
        self.appointments = appointments
        self.on_block = on_block
        self.compact = compact
        # На «Нарядах» график ниже: под ним ещё наряд (27.11.2026)
        self.row_h, self.strip_h = (44, 16) if compact else (62, 22)
        self.collapsed = False
        self.day = as_naive(get_moscow_time()).date()
        self._job = None
        self._data = None
        self._font = tkfont.Font(family=styles.DEFAULT_FONT, size=8 if compact else 9, weight='bold')
        self._small = tkfont.Font(family=styles.DEFAULT_FONT, size=8, weight='bold')

        bar = tk.Frame(self, bg=styles.COLORS['bg_card'])
        bar.pack(fill='x', padx=8, pady=(6, 2))
        self.title = tk.Label(bar, text='ПОСТЫ', bg=styles.COLORS['bg_card'],
                              fg=styles.COLORS['text_secondary'], font=(styles.DEFAULT_FONT, 9, 'bold'))
        self.title.pack(side='left')
        # Шиномонтаж и мойка в одном окне; можно оставить одно (27.11.2026)
        self.only = None
        self.filter_box = tk.Frame(bar, bg=styles.COLORS['bg_card'])
        self.filter_box.pack(side='left', padx=(14, 0))
        self.filter_buttons = {}
        nav = tk.Frame(bar, bg=styles.COLORS['bg_card'])
        if show_nav:
            nav.pack(side='left', padx=(14, 0))
        self._nav_button(nav, '◂', lambda: self.shift(-1))
        from tkcalendar import DateEntry
        self.picker = DateEntry(nav, width=11, locale='ru_RU', date_pattern='dd.mm.yyyy',
                                font=(styles.DEFAULT_FONT, 9))
        self.picker.pack(side='left', padx=4)
        self.picker.bind('<<DateEntrySelected>>', lambda e: self.show_day(self.picker.get_date()))
        self._nav_button(nav, '▸', lambda: self.shift(1))
        self._nav_button(nav, 'Сегодня', self.go_today)
        if compact:
            self.toggle = tk.Label(bar, text='свернуть ▴', bg='#ffffff', fg=styles.COLORS['text_secondary'],
                                   cursor='hand2', font=(styles.DEFAULT_FONT, 9), padx=8, pady=1,
                                   highlightthickness=1, highlightbackground=styles.COLORS['border'])
            self.toggle.pack(side='right', padx=(10, 0))
            self.toggle.bind('<Button-1>', lambda e: self.set_collapsed(not self.collapsed))
        if on_block is not None:
            link = tk.Label(bar, text='Закрыть пост на день…', bg=styles.COLORS['bg_card'],
                            fg=styles.COLORS['primary'], cursor='hand2',
                            font=(styles.DEFAULT_FONT, 9, 'underline'))
            link.pack(side='right')
            link.bind('<Button-1>', lambda e: on_block())

        holder = tk.Frame(self, bg=styles.COLORS['bg_card'])
        holder.pack(fill='both', expand=True, padx=6, pady=(0, 6))
        self.holder = holder
        # Посты слева на месте, время листается вбок
        self.labels = tk.Canvas(holder, bg=styles.COLORS['bg_card'], highlightthickness=0,
                                width=LABEL_W, height=HEAD_H + self.row_h * 2)
        self.labels.grid(row=0, column=0, sticky='ns')
        self.canvas = tk.Canvas(holder, bg=styles.COLORS['bg_card'], highlightthickness=0, height=HEAD_H + self.row_h * 2)
        self.canvas.grid(row=0, column=1, sticky='nsew')
        self.scroll = ttk.Scrollbar(holder, orient='horizontal', command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=self.scroll.set)
        self.scroll.grid(row=1, column=1, sticky='ew')
        holder.columnconfigure(1, weight=1)
        holder.rowconfigure(0, weight=1)
        self.canvas.bind('<Configure>', lambda e: self.redraw())
        self.canvas.bind('<Double-1>', self._on_double)
        self.bind('<Destroy>', self._stop, add='+')
        self.refresh()

    def set_collapsed(self, collapsed):
        """Свернуть до строки заголовка — когда нужен весь экран под наряд."""
        self.collapsed = collapsed
        if collapsed:
            self.holder.pack_forget()
        else:
            self.holder.pack(fill='both', expand=True, padx=6, pady=(0, 6))
            self.redraw()
        if getattr(self, 'toggle', None) is not None:
            self.toggle.config(text='развернуть ▾' if collapsed else 'свернуть ▴')

    def _nav_button(self, parent, text, command):
        button = tk.Label(parent, text=text, bg='#ffffff', fg=styles.COLORS['text'], cursor='hand2',
                          font=(styles.DEFAULT_FONT, 9), padx=8, pady=1, highlightthickness=1,
                          highlightbackground=styles.COLORS['border'])
        button.pack(side='left', padx=(0, 4))
        button.bind('<Button-1>', lambda e: command())
        return button

    # ------------------------------------------------------------------
    # День
    # ------------------------------------------------------------------

    def shift(self, days):
        self.show_day(self.day + timedelta(days=days))

    def go_today(self):
        self.show_day(as_naive(get_moscow_time()).date())

    def show_day(self, day):
        self.day = day
        self.refresh()

    def refresh(self):
        """Перечитать день и перерисовать. Сегодня — раз в минуту сам."""
        from services.wash_timing import WashBoard
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        try:
            self.picker.set_date(self.day)
            appointments = self.appointments(self.day) if self.appointments else []
            self._data = WashBoard(self.db, only=self.only).day(self.day, appointments=appointments)
            self._draw_filter(WashBoard(self.db).lanes)
        except Exception as e:
            self.db.rollback()
            log.error(f'График постов не построен: {e}')
            self._data = None
        now = as_naive(get_moscow_time())
        self.title.config(text='ПОСТЫ · сейчас ' + now.strftime('%H:%M')
                          if self.day == now.date() else 'ПОСТЫ')
        self.redraw()
        if self.winfo_exists():
            self._job = self.after(60 * 1000, self.refresh)

    def _draw_filter(self, lanes):
        """«Все · Шиномонтаж · Мойка» — когда постов два вида."""
        keys = [t.DIRECTION for t in lanes]
        if len(keys) < 2:
            for child in self.filter_box.winfo_children():
                child.destroy()
            self.filter_buttons = {}
            return
        if not self.filter_buttons:
            for key, title in ((None, 'Все'), ('tire', 'Шиномонтаж'), ('wash', 'Мойка')):
                button = tk.Label(self.filter_box, text=title, cursor='hand2', padx=8, pady=1,
                                  font=(styles.DEFAULT_FONT, 9), highlightthickness=1,
                                  highlightbackground=styles.COLORS['border'])
                button.pack(side='left', padx=(0, 4))
                button.bind('<Button-1>', lambda e, k=key: self.set_only(k))
                self.filter_buttons[key] = button
        for key, button in self.filter_buttons.items():
            chosen = key == self.only
            button.config(bg=styles.COLORS['primary'] if chosen else '#ffffff',
                          fg='#ffffff' if chosen else styles.COLORS['text'])

    def set_only(self, lane):
        self.only = lane
        self.refresh()

    def _stop(self, event=None):
        if event is not None and event.widget is not self:
            return
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None

    # ------------------------------------------------------------------
    # Рисование
    # ------------------------------------------------------------------

    def _x(self, moment):
        return (moment - self._data['start']).total_seconds() / 60 * self._px

    def redraw(self):
        canvas = self.canvas
        canvas.delete('all')
        self.labels.delete('all')
        data = self._data
        if not data:
            canvas.create_text(10, 20, anchor='w', text='График не построен — см. журнал',
                               fill=styles.COLORS['text_secondary'])
            return
        minutes = max(60, (data['end'] - data['start']).total_seconds() / 60)
        width = max(canvas.winfo_width(), 300)
        # Как в макете — 2 точки на минуту; влезает весь день — шире
        self._px = max(2.0, min(3.0, (width - 8) / minutes))
        full = minutes * self._px + 4
        rows = data['posts']
        height = HEAD_H + self.row_h * len(rows) + 2
        canvas.configure(height=height, scrollregion=(0, 0, full, height))
        self.labels.configure(height=height)

        # Часы сверху и клетки
        hour = data['start']
        while hour < data['end']:
            x = self._x(hour)
            canvas.create_line(x, HEAD_H - 4, x, height, fill=styles.COLORS['border'])
            canvas.create_text(x + 4, HEAD_H / 2, anchor='w', text=hour.strftime('%H:%M'),
                               fill=styles.COLORS['text_secondary'], font=(styles.DEFAULT_FONT, 8, 'bold'))
            hour += timedelta(hours=1)

        texts = []  # надписи — поверх линии «сейчас»
        for index, post in enumerate(rows):
            top = HEAD_H + index * self.row_h
            canvas.create_line(0, top, full, top, fill=styles.COLORS['border'])
            self.labels.create_line(0, top, LABEL_W, top, fill=styles.COLORS['border'])
            self.labels.create_rectangle(0, top + 1, LABEL_W - 4, top + self.row_h - 1,
                                         fill=styles.COLORS['bg_subtle'], outline='')
            # Полоска слева — чей пост: синяя шиномонтаж, бирюзовая мойка
            self.labels.create_rectangle(0, top + 1, 4, top + self.row_h - 1, outline='',
                                         fill=LANE_COLORS.get(post.get('lane'), '#94a3b8'))
            self.labels.create_text(10, top + self.row_h * 0.3, anchor='w',
                                    text=post.get('title') or f"Пост {post['post']}",
                                    font=(styles.DEFAULT_FONT, 10, 'bold'), fill=styles.COLORS['text'])
            self.labels.create_text(10, top + self.row_h * 0.68, anchor='w',
                                    text=self._fit(post['status'], LABEL_W - 16, self._small),
                                    font=self._small, fill=TONES.get(post['tone'], TONES['muted']))
            # Часы, когда пост не работает, — серым фоном
            opens, closes = self._window(post)
            for a, b in ((data['start'], opens), (closes, data['end'])):
                if b > a:
                    canvas.create_rectangle(self._x(a), top + 1, self._x(b), top + self.row_h - 1,
                                            fill='#f1f5f9', outline='')
            if post['blocked']:
                canvas.create_rectangle(0, top + 2, full, top + self.row_h - 2, fill='#e2e8f0',
                                        outline='', stipple='gray50')
                texts.append((12, top + self.row_h / 2, f"Закрыт на весь день · {post['blocked']}",
                              styles.COLORS['text'], '#e2e8f0', 'w', None))
            for card in post['cards']:
                self._card(card, top, texts)

        # «Сейчас» — сквозь карточки, но под надписями
        if data['day'] == data['now'].date():
            x = self._x(data['now'])
            canvas.create_line(x, HEAD_H - 2, x, height, fill=styles.COLORS['danger'], width=2)
            label = canvas.create_text(x + 4, HEAD_H / 2 - 1, anchor='w',
                                       text='сейчас ' + data['now'].strftime('%H:%M'),
                                       fill='#ffffff', font=(styles.DEFAULT_FONT, 8, 'bold'))
            box = canvas.bbox(label)
            back = canvas.create_rectangle(x - 1, 2, box[2] + 4, HEAD_H - 4,
                                           fill=styles.COLORS['danger'], outline='')
            canvas.tag_lower(back, label)

        for x, y, text, color, background, anchor, tag in texts:
            item = canvas.create_text(x, y, anchor=anchor, text=text, fill=color,
                                      font=self._font if anchor == 'nw' else self._small,
                                      tags=(tag,) if tag else ())
            box = canvas.bbox(item)
            if box and background:
                back = canvas.create_rectangle(box[0] - 2, box[1], box[2] + 2, box[3], fill=background,
                                               outline='', tags=(tag,) if tag else ())
                canvas.tag_lower(back, item)

        if data['day'] == data['now'].date() and not getattr(self, '_scrolled', False):
            self._scrolled = True
            canvas.xview_moveto(max(0.0, (self._x(data['now']) - 300) / max(full, 1)))

    def _window(self, post):
        from datetime import datetime as _dt
        from services.wash_timing import _parse_hm
        day = self._data['day']
        opens = _dt.combine(day, _parse_hm(post['hours'][0], '09:00'))
        closes = _dt.combine(day, _parse_hm(post['hours'][1], '21:00'))
        return max(opens, self._data['start']), min(closes, self._data['end'])

    def _fit(self, text, width, font):
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + '…') > width:
            text = text[:-1]
        return text + '…' if text else ''

    def _card(self, card, top, texts):
        canvas = self.canvas
        x0, x1 = self._x(card['draw_begin']), self._x(card['draw_finish'])
        x1 = max(x1, x0 + 30)
        y0, y1 = top + 3, top + self.row_h - 3
        state = card['state']
        tag = f"card{card.get('lane', '')}{card.get('order_id') or id(card['appointment'])}"
        faded = state in ('done', 'paid')
        dashed = state in ('booking', 'preparing')
        outline = {'work': '#1e40af', 'late': '#dc2626'}.get(state, '#94a3b8' if faded else '#64748b')
        canvas.create_rectangle(x0, y0, x1, y1, fill='#f8fafc' if state == 'booking' else '#ffffff',
                                outline=outline, width=2 if state in ('work', 'late') else 1,
                                dash=(4, 3) if dashed else None, tags=(tag,))
        # Полоса услуг снизу: доли по минутам, хвост опоздания — штриховкой
        late_x = x1
        if card['late']:
            total = card['minutes'] + card['late']
            late_x = x0 + (x1 - x0) * (card['minutes'] / total if total else 1)
            canvas.create_rectangle(late_x, y1 - self.strip_h, x1 - 1, y1 - 1, fill='#dc2626',
                                    outline='', stipple='gray50', tags=(tag,))
        total = sum(s['minutes'] for s in card['segments']) or 1
        x = x0 + 1
        for segment in card['segments']:
            w = (late_x - x0 - 2) * segment['minutes'] / total
            color = segment['color']
            fill = _lighter(color) if (faded or dashed) else color
            ink = color if (faded or dashed) else '#ffffff'
            canvas.create_rectangle(x, y1 - self.strip_h, x + w - 1, y1 - 1, fill=fill, outline='', tags=(tag,))
            amount = str(segment['minutes']) if segment['minutes'] < 120 else \
                minutes_text(segment['minutes'])
            label = f"{segment['short']} {amount}"
            room = w - 8
            text = label if self._small.measure(label) <= room else (
                amount if self._small.measure(amount) <= room else '')
            if text:
                texts.append((x + 4, y1 - self.strip_h / 2, text, ink, fill, 'w', tag))
            x += w
        caption = self._fit(card['caption'], max(20, x1 - x0 - 12), self._font)
        ink = {'late': '#991b1b', 'booking': '#1e3a8a'}.get(state, '#64748b' if faded else '#0f172a')
        if caption:
            texts.append((x0 + 6, y0 + 4, caption, ink, '#f8fafc' if state == 'booking' else '#ffffff',
                          'nw', tag))
        canvas.tag_bind(tag, '<Button-1>', lambda e, c=card: self._open(c))
        canvas.tag_bind(tag, '<Enter>', lambda e: canvas.config(cursor='hand2'))
        canvas.tag_bind(tag, '<Leave>', lambda e: canvas.config(cursor=''))

    def _open(self, card):
        self._clicked_card = True
        if card['kind'] == 'order' and self.on_open_order:
            self.on_open_order(card['order_id'])
        elif card['kind'] == 'booking' and self.on_open_booking:
            self.on_open_booking(card['appointment'])

    def _on_double(self, event):
        """Двойной щелчок по пустому месту — новая запись на этот пост и время."""
        if self.on_empty is None or not self._data:
            return
        current = self.canvas.find_withtag('current')
        if current and any(t.startswith('card') for t in self.canvas.gettags(current[0])):
            return
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        row = int((y - HEAD_H) // self.row_h)
        if not 0 <= row < len(self._data['posts']):
            return
        moment = self._data['start'] + timedelta(minutes=x / self._px)
        moment = moment.replace(minute=moment.minute // 15 * 15, second=0, microsecond=0)
        self.on_empty(self._data['posts'][row]['post'], moment)
