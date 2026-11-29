"""
Посты мойки сегодня: закрыть пост на весь день (решение владельца
13.11.2026). Заболел, выходной, ремонт — пост закрывают до завтра: на
него не ставят машины. Машину, которая на нём уже моется, домывают.
Часы постов — в Настройках → «Приём машин».
"""
import tkinter as tk
from tkinter import ttk, messagebox

import styles
from utils import get_moscow_time, as_naive


class WashPostsDialog:
    def __init__(self, parent, db, on_changed=None):
        from services import directions
        self.db = db
        self.on_changed = on_changed
        self.parent = parent
        if not directions.wash_on(db):
            messagebox.showinfo('Посты мойки', 'Мойка выключена (Настройки → «Что работает»).',
                                parent=parent)
            self.dialog = None
            return
        self.day = as_naive(get_moscow_time()).date()
        self.dialog = tk.Toplevel(parent)
        self.dialog.title('Посты мойки — сегодня')
        self.dialog.configure(bg=styles.COLORS['bg_card'])
        self.dialog.transient(parent.winfo_toplevel())
        self.dialog.minsize(560, 300)
        self.body = ttk.Frame(self.dialog, style='White.TFrame')
        self.body.pack(fill='both', expand=True, padx=18, pady=14)
        self.draw()
        styles.center_window(self.dialog, parent.winfo_toplevel())

    def draw(self):
        from services.wash_posts import WashPosts
        from services.wash_timing import WashTiming, BLOCK_REASONS
        for child in self.body.winfo_children():
            child.destroy()
        timing = WashTiming(self.db)
        styles.create_label(self.body, f'Посты мойки — сегодня, {self.day:%d.%m}',
                            'CardHeading.TLabel').pack(anchor='w')
        ttk.Label(self.body, text='Заболел или выходной — закройте пост на весь день. '
                                  'До завтра на него не ставят машины.',
                  background=styles.COLORS['bg_card'], foreground=styles.COLORS['text_secondary'],
                  font=(styles.DEFAULT_FONT, 9)).pack(anchor='w', pady=(2, 10))
        for post in WashPosts(self.db).posts():
            row = tk.Frame(self.body, bg=styles.COLORS['bg_card'], highlightthickness=1,
                           highlightbackground=styles.COLORS['border'])
            row.pack(fill='x', pady=3)
            tk.Label(row, text=f"Пост {post['post']}", bg=styles.COLORS['bg_card'],
                     font=(styles.DEFAULT_FONT, 10, 'bold'), width=8, anchor='w').pack(side='left', padx=(10, 4), pady=8)
            if post['state'] == 'blocked':
                text, color = f"закрыт на весь день · {post['reason']}", styles.COLORS['text']
            elif post['state'] == 'busy':
                order = post['order']
                due = timing.due(order)
                plate = order.car.license_plate if order.car else ''
                text = f'{plate} · ' + (f'до {timing.when_text(due, self.day)}' if due else 'готовится')
                if post.get('reason'):
                    text += f" · закрыт до конца дня ({post['reason']})"
                color = '#1e3a8a'
            else:
                opens, closes = timing.hours(post['post'])
                text, color = f'свободен · работает {opens}–{closes}', '#166534'
            tk.Label(row, text=text, bg=styles.COLORS['bg_card'], fg=color,
                     font=(styles.DEFAULT_FONT, 10)).pack(side='left')
            if post['state'] == 'blocked' or post.get('reason') and post['state'] == 'busy':
                styles.create_button(row, 'Открыть пост', lambda n=post['post']: self.unblock(n),
                                     'Compact.Secondary.TButton').pack(side='right', padx=8)
            else:
                reason = tk.StringVar(value=BLOCK_REASONS[0])
                styles.create_button(row, 'Закрыть на день',
                                     lambda n=post['post'], r=reason: self.block(n, r.get()),
                                     'Compact.Secondary.TButton').pack(side='right', padx=8)
                ttk.Combobox(row, textvariable=reason, values=list(BLOCK_REASONS), width=10,
                             font=(styles.DEFAULT_FONT, 9)).pack(side='right')
                tk.Label(row, text='причина:', bg=styles.COLORS['bg_card'],
                         fg=styles.COLORS['text_secondary'],
                         font=(styles.DEFAULT_FONT, 9)).pack(side='right', padx=(10, 4))
        ttk.Label(self.body, text='Часы работы постов — Настройки → «Приём машин» → «Мойка — посты».',
                  background=styles.COLORS['bg_card'], foreground=styles.COLORS['text_secondary'],
                  font=(styles.DEFAULT_FONT, 9)).pack(anchor='w', pady=(10, 0))
        styles.create_button(self.body, 'Закрыть', self.dialog.destroy,
                             'Secondary.TButton').pack(anchor='e', pady=(10, 0))

    def block(self, post, reason):
        from services.wash_timing import WashTiming
        from services.wash_posts import WashPosts
        state = next(p for p in WashPosts(self.db).posts() if p['post'] == post)
        text = f'Закрыть пост {post} до конца дня ({reason})?'
        if state['state'] == 'busy':
            text += '\n\nМашина на нём домывается — новых на этот пост не ставим.'
        if not messagebox.askyesno('Закрыть пост', text, parent=self.dialog):
            return
        WashTiming(self.db).block(post, self.day, reason)
        self._changed()

    def unblock(self, post):
        from services.wash_timing import WashTiming
        WashTiming(self.db).unblock(post, self.day)
        self._changed()

    def _changed(self):
        from services.audit_service import AuditService
        try:
            AuditService(self.db).log('wash.post_block', 'Посты мойки: закрыт/открыт пост на день')
        except Exception:
            pass
        self.draw()
        if self.on_changed:
            self.on_changed()
