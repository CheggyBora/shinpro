"""
Наряд блоками по направлениям: «Шиномонтаж» и «Мойка» (макеты от 26.10.2026).

Всё, что относится к направлению, — в его блоке: в шапке пост, мастера
или «Всё на: …», число услуг и сумма; под шапкой его услуги. Блок можно
свернуть до одной строки. Наряд с одним направлением — один блок.
Редкие действия (хранение, фото, «готово», удалить) — в меню «Ещё ▾».

Таблица услуг у каждого блока своя, но правка строк общая
(OrderItemsMixin): перед обработкой события текущей становится таблица,
в которой щёлкнули.
"""
import tkinter as tk
from tkinter import ttk, messagebox

import styles
from logger import log
from services import directions
from utils import get_moscow_time, as_naive

COLUMNS = ('Услуга', 'Кол-во', 'Цена', 'Скидка', 'Итого', 'Кто', 'Мин')
BASIC = COLUMNS[:5]
COLORS = {directions.TIRE: ('#1d4ed8', '#dbeafe'), directions.WASH: ('#0f766e', '#ccfbf1'),
          directions.SHOP: ('#be185d', '#fce7f3'), 'partner': ('#5b21b6', '#ede9fe')}
# Работы у партнёров — свой блок (решение владельца 13.11.2026)
PARTNER = 'partner'
BLOCK_TITLES = {PARTNER: 'Работы у партнёров'}


def block_of(item):
    """В каком блоке строка: работа у партнёра — в своём, остальное — по направлению."""
    if getattr(item, 'partner_task_uid', None):
        return PARTNER
    return getattr(item, 'direction', None) or 'tire'



def _plural(n):
    if n % 10 == 1 and n % 100 != 11:
        return 'услуга'
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return 'услуги'
    return 'услуг'


class OrderBlocksMixin:
    """Блоки направлений в наряде и меню «Ещё»."""

    # ------------------------------------------------------------------
    # Шапка наряда: «Ещё ▾»
    # ------------------------------------------------------------------

    def build_more_menu(self, parent, side='left'):
        self.more_button = styles.create_button(parent, "Ещё ▾", self.show_more_menu,
                                                'Compact.Secondary.TButton')
        self.more_button.pack(side=side, padx=(10, 0))
        # Кнопка «готово» живёт в меню, но её состояние (идёт отправка)
        # по-прежнему держим тут: tell_ready выключает её на время
        self.ready_button = ttk.Button(parent)

    def show_more_menu(self):
        menu = tk.Menu(self.frame, tearoff=0)
        if self.order.client:
            state = 'normal' if str(self.ready_button.cget('state')) != 'disabled' else 'disabled'
            menu.add_command(label="Сообщить, что готово", command=self.tell_ready, state=state)
            menu.add_command(label="Фото от мастеров", command=self.open_photos)
        menu.add_command(label="Всё по машине", command=self.open_car)
        if directions.TIRE in directions.parse(self.order.directions):
            menu.add_separator()
            menu.add_command(label="Принять на хранение", command=self.storage_accept)
            stored = self._stored_sets()
            # Выдавать и заказывать — только то, что лежит: у машины без
            # комплектов этих пунктов нет (замечание владельца 08.11.2026)
            if stored:
                menu.add_command(label="Выдать с хранения  №" + ', №'.join(
                    str(s.id) for s in stored), command=self.storage_release)
                # Комплект на складе — заказать его к дате прямо из наряда:
                # задача в календарь и сообщение тому, кто возит
                menu.add_command(label="Заказать со склада" + (
                    f"  №{stored[0].id}" if len(stored) == 1 else "…"),
                    command=self.storage_order)
        if self.order.status == 'draft':
            menu.add_separator()
            menu.add_command(label="Удалить наряд", command=self.delete_order)
        x = self.more_button.winfo_rootx()
        y = self.more_button.winfo_rooty() + self.more_button.winfo_height()
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()
        self._more_menu = menu

    # ------------------------------------------------------------------
    # Блоки
    # ------------------------------------------------------------------

    def build_blocks(self, parent):
        self.blocks_holder = ttk.Frame(parent, style='White.TFrame')
        self.blocks_holder.pack(fill='both', expand=True)
        self.trees = {}
        self.block_parts = {}
        # Свёрнутые блоки. Пока человек не нажимал, сворачиваем «чужое»
        # направление, если в наряде оба: мойщику шиномонтаж не нужен
        self.collapsed_by_hand = {}
        self.render_blocks()

    def _mode(self):
        tab = getattr(self, 'parent_orders_tab', None)
        return getattr(tab, 'mode', directions.TIRE) if tab is not None else directions.TIRE

    def _is_collapsed(self, direction, have):
        if direction in self.collapsed_by_hand:
            return self.collapsed_by_hand[direction]
        # Товары магазина и работы партнёров видны всегда: их немного, и
        # их надо видеть в чеке
        if direction in (directions.SHOP, PARTNER):
            return False
        return len(have) > 1 and direction != self._mode()

    def render_blocks(self):
        for child in self.blocks_holder.winfo_children():
            child.destroy()
        self.trees, self.block_parts = {}, {}
        have = directions.parse(self.order.directions)
        self._rendered_directions = list(have)
        # Продажа без машины — только блок магазина
        from services.shop_service import ShopService
        sale = ShopService.is_sale(self.order)
        if sale:
            have = []
        for direction in have:
            self._block(direction, have)
        # Товары магазина — своим блоком, когда они есть в наряде
        self._has_shop = sale or self._shop_lines()
        if self._has_shop:
            self._block(directions.SHOP, have + [directions.SHOP])
        if self._partner_lines():
            self._block(PARTNER, have + [PARTNER])
        # Подпись мастеров нужна всегда (её обновляет таймер), даже когда
        # блока шиномонтажа нет
        if not hasattr(self, 'employees_label') or not self.employees_label.winfo_exists():
            self.employees_label = ttk.Label(self.blocks_holder)
        missing = [d for d in directions.enabled(self.db) if d not in have] if not sale else []
        shop = directions.shop_on(self.db) and self.order.status != 'paid'
        if (missing or shop) and self.order.status != 'paid':
            row = ttk.Frame(self.blocks_holder, style='White.TFrame')
            row.pack(anchor='w', fill='x', pady=(6, 0))
            for direction in missing:
                styles.create_button(row, f'+ {directions.TITLES[direction]}',
                                     lambda d=direction: self.add_direction(d),
                                     'Compact.Secondary.TButton').pack(side='left', padx=(0, 6))
            if shop:
                styles.create_button(row, '+ Товар из магазина', self.add_from_shop,
                                     'Compact.Secondary.TButton').pack(side='left', padx=(0, 6))
        if self.order.status != 'paid' and not sale:
            if not (missing or shop):
                row = ttk.Frame(self.blocks_holder, style='White.TFrame')
                row.pack(anchor='w', fill='x', pady=(6, 0))
            styles.create_button(row, '+ Работа у партнёра', self.add_partner_job,
                                 'Compact.Secondary.TButton').pack(side='left', padx=(0, 6))
        # Совместимость: правка строк работает с «текущей» таблицей
        if self.trees:
            self.items_tree = next(iter(self.trees.values()))

    def _block(self, direction, have):
        fg, bg = COLORS[direction]
        collapsed = self._is_collapsed(direction, have)
        block = tk.Frame(self.blocks_holder, bg=styles.COLORS['bg_card'],
                         highlightthickness=1, highlightbackground=styles.COLORS['border_strong'])
        # Список — ровно 8 строк, не тянется на всё место: остальное
        # отдано крупной шапке и низу (решение владельца 28.10.2026)
        block.pack(fill='x', pady=(0, 6))
        head = tk.Frame(block, bg=bg)
        head.pack(fill='x')

        def pill(text, command):
            button = tk.Label(head, text=text, bg='#ffffff', fg=styles.COLORS['text'], cursor='hand2',
                              font=(styles.DEFAULT_FONT, 9), padx=8, pady=1,
                              highlightthickness=1, highlightbackground=styles.COLORS['border_strong'])
            button.pack(side='left', padx=(6, 0), pady=4)
            button.bind('<Button-1>', lambda e: command())
            return button

        def note(text):
            label = tk.Label(head, text=text, bg=bg, fg=styles.COLORS['text_secondary'],
                             font=(styles.DEFAULT_FONT, 9))
            label.pack(side='left', padx=(8, 0))
            return label

        tk.Label(head, text=(BLOCK_TITLES.get(direction) or directions.TITLES[direction]).upper(), bg=bg, fg=fg,
                 font=(styles.DEFAULT_FONT, 10, 'bold')).pack(side='left', padx=(10, 2), pady=4)
        open_order = self.order.status != 'paid'

        if direction == PARTNER:
            note('только наша цена · двойной щелчок — карточка')
        elif direction == directions.SHOP:
            note('товары · кто продал — двойной щелчок по «Продал»' if directions.shop_pay_on(self.db)
                 else 'товары')
            if open_order and directions.admin_shop_on(self.db) and self._many_admins():
                pill(self._admin_text(direction), lambda: self.choose_order_admin(directions.SHOP))
        elif direction == directions.TIRE:
            vehicle = {'car': 'Легковой', 'suv': 'Джип/Кроссовер', 'truck': 'Категория С'}.get(
                self.order.vehicle_type, self.order.vehicle_type or '')
            note(' · '.join(x for x in (vehicle, self.order.wheel_diameter) if x))
            from services.live_queue_service import LiveQueueService
            if open_order and (self.order.post_number or LiveQueueService(self.db).enabled()):
                self.post_label = pill(self._post_text() + ' ▾', self.change_post)
            # Мастера: нажимаются, только когда их выбирают на наряд
            if directions.tire_assign(self.db) and open_order:
                self.employees_label = pill('Мастера ▾', self.choose_masters)
            else:
                self.employees_label = ttk.Label(head, text='', background=bg,
                                                 font=(styles.DEFAULT_FONT, 9))
                self.employees_label.pack(side='left', padx=(8, 0))
            # Двое администраторов и больше — процент получает выбранный
            # (решение владельца 13.11.2026)
            if open_order and self._many_admins():
                pill(self._admin_text(direction), lambda: self.choose_order_admin(directions.TIRE))
        else:
            note(directions.class_title(self.order.wash_class))
            if open_order:
                text = (f'Пост мойки {self.order.wash_post_number}' if self.order.wash_post_number
                        else 'Пост мойки не выбран')
                pill(text + ' ▾', self.change_wash_post)
                # Мойщики машины — делят мойку, как мастера шиномонтаж
                # (решение владельца 09.11.2026)
                self.washers_label = pill(self._washers_text(), self.choose_washers)
                if self._many_admins():
                    pill(self._admin_text(direction), lambda: self.choose_order_admin(directions.WASH))
            else:
                note(self._washers_text().replace(' ▾', ''))

        toggle = tk.Label(head, text='развернуть ▾' if collapsed else 'свернуть ▴', bg='#ffffff',
                          fg=styles.COLORS['text_secondary'], cursor='hand2',
                          font=(styles.DEFAULT_FONT, 9), padx=8, pady=1,
                          highlightthickness=1, highlightbackground=styles.COLORS['border_strong'])
        toggle.pack(side='right', padx=(0, 8), pady=4)
        toggle.bind('<Button-1>', lambda e, d=direction: self.toggle_block(d))
        summary = tk.Label(head, text='', bg=bg, fg=styles.COLORS['text'],
                           font=(styles.DEFAULT_FONT, 10, 'bold'))
        summary.pack(side='right', padx=(0, 10))
        # Услуги «чужого» направления — списком: кнопки сверху показывают
        # только выбранное в переключателе
        if open_order and direction != self._mode() and direction not in (directions.SHOP, PARTNER):
            add = tk.Label(head, text=f'+ услуга {"мойки" if direction == directions.WASH else "шиномонтажа"}',
                           bg='#ffffff', fg=styles.COLORS['primary'], cursor='hand2',
                           font=(styles.DEFAULT_FONT, 9), padx=8, pady=1,
                           highlightthickness=1, highlightbackground=styles.COLORS['primary'])
            add.pack(side='right', padx=(0, 8), pady=4)
            add.bind('<Button-1>', lambda e, d=direction: self.pick_services(d))

        body = ttk.Frame(block, style='White.TFrame')
        if not collapsed:
            body.pack(fill='x')
        # Время на посту: сколько займёт, начато → до, «Готово» — у мойки и
        # у шиномонтажа, когда он работает по постам (27.11.2026)
        if direction in (directions.WASH, directions.TIRE) and self._timed(direction):
            if not hasattr(self, 'post_timers'):
                self.post_timers = {}
            timer = tk.Frame(block, bg='#eff6ff')
            self.post_timers[direction] = timer
            if direction == directions.WASH:
                self.wash_timer = timer
            if not collapsed:
                timer.pack(fill='x', before=body)
            self.refresh_post_timer(direction)
        tree = ttk.Treeview(body, columns=COLUMNS, show='headings', height=8)
        for column, title, width, anchor in (('Услуга', 'Услуга', 250, 'w'), ('Кол-во', 'Кол-во', 60, 'center'),
                                             ('Цена', 'Цена', 90, 'center'), ('Скидка', 'Скидка %', 90, 'center'),
                                             ('Итого', 'Итого', 90, 'center'), ('Кто', 'Кто делал', 120, 'center'),
                                             ('Мин', 'Мин', 55, 'center')):
            tree.heading(column, text=title)
            tree.column(column, width=width, anchor=anchor)
        # Кто делал — только у мойки: её начисляют тому, кто мыл. У
        # магазина — кто продал. Минуты — у мойки (решение 13.11.2026)
        shown = BASIC + ('Кто',)
        if direction == PARTNER:
            tree.heading('Кто', text='Статус')
            tree.column('Услуга', width=200)
            tree.column('Кто', width=170)
        elif direction == directions.SHOP:
            tree.heading('Кто', text='Продал')
            if not directions.shop_pay_on(self.db):
                shown = BASIC
        elif not directions.assigned(self.db, direction) and not directions.tire_assign(self.db):
            shown = BASIC
        if direction == directions.WASH or (direction == directions.TIRE and self._timed(direction)):
            shown = BASIC[:3] + ('Мин',) + BASIC[3:] + tuple(c for c in shown if c == 'Кто')
            tree.column('Услуга', width=220)
        tree.configure(displaycolumns=shown)
        tree.pack(side='left', fill='x', expand=True)
        scroll = ttk.Scrollbar(body, orient='vertical', command=tree.yview)
        scroll.pack(side='right', fill='y')
        tree.config(yscrollcommand=scroll.set)
        tree.bind('<Double-1>', lambda e: self._on_tree(e, self.on_double_click))
        tree.bind('<Delete>', lambda e: self._on_tree(e, self.delete_item))
        tree.bind('<FocusIn>', lambda e: setattr(self, 'items_tree', e.widget))
        self.trees[direction] = tree
        self.block_parts[direction] = {'block': block, 'summary': summary, 'body': body}

    def _timed(self, direction):
        """Считать ли время на посту: мойка — всегда, шиномонтаж — когда по постам."""
        from services.wash_timing import timing_for
        return timing_for(self.db, direction).total() > 0

    def refresh_wash_timer(self):
        """Обновить строки времени всех блоков (имя — с тех пор, как была одна мойка)."""
        for direction in list(getattr(self, 'post_timers', {}) or {}):
            self.refresh_post_timer(direction)

    def refresh_post_timer(self, direction):
        """
        Строка под шапкой блока: «Займёт 1 ч 35 мин · готова ≈ 13:10»,
        «Пост 1 занят · начнут ≈ … · готова ≈ …», «Начато 14:31 → до 16:06 ·
        ещё 1 ч 20 мин», «опаздывает 5 мин», «Готово в 15:58». Сама
        обновляется раз в полминуты, пока наряд открыт.
        """
        from services.wash_timing import timing_for, minutes_text
        row = (getattr(self, 'post_timers', {}) or {}).get(direction)
        if row is None or not row.winfo_exists():
            return
        # Таймер отменяем тем же виджетом, которым ставили: строка могла
        # пересоздаться, и чужой отменой Tk потом падал при закрытии окна
        jobs = getattr(self, '_post_timer_jobs', None)
        if jobs is None:
            jobs = self._post_timer_jobs = {}
        owner, job = jobs.pop(direction, (None, None))
        if owner is not None and job is not None:
            try:
                if owner.winfo_exists():
                    owner.after_cancel(job)
            except Exception:
                pass
        for child in row.winfo_children():
            child.destroy()
        timing = timing_for(self.db, direction)
        order = self.order
        post = timing._post(order)
        minutes = timing.order_minutes(order)
        state = timing.state(order)
        today = as_naive(get_moscow_time()).date()
        ink, background = '#1e3a8a', '#eff6ff'
        buttons = []
        if state == 'preparing':
            # Прогноз (решение владельца 27.11.2026): «когда будет готова?»
            missing = timing.missing(order)
            ahead = timing.ahead(order)
            begin, end = timing.forecast(order)
            text = f'Займёт {minutes_text(minutes)}' if minutes else 'Минут у услуг нет — время не считается'
            if ahead and end is not None:
                first = ahead[0]
                plate = first.car.license_plate if first.car else 'машина'
                text = (f'Пост {post} занят ({plate}) · начнут ≈ '
                        f'{timing.when_text(begin, today)} · готова ≈ {timing.when_text(end, today)}')
            elif end is not None and minutes:
                text += f' · если начать сейчас — готова ≈ {timing.when_text(end, today)}'
            if missing:
                text += ' · выберите: ' + ', '.join(missing)
            elif ahead:
                text += (' · отсчёт пойдёт сам, когда пост освободится' if (order.planned_minutes or 0) > 0
                         else ' · нажмите «Сохранить»')
            else:
                text += ' · «Сохранить» — пойдёт отсчёт'
            ink, background = '#78350f', '#fef3c7'
        elif state in ('work', 'late'):
            due = timing.due(order)
            text = (f'Начато {as_naive(timing._start(order)):%H:%M} → до '
                    f'{timing.when_text(due, today)}')
            late = timing.late_minutes(order)
            if late:
                text += f' · опаздывает {minutes_text(late)}'
                ink, background = '#991b1b', '#fee2e2'
            else:
                left = (due - as_naive(get_moscow_time())).total_seconds() / 60
                text += f' · ещё {minutes_text(max(0, left))}'
            buttons.append(('Готово', lambda: self.post_done(direction), 'Compact.Success.TButton'))
        else:
            done = as_naive(timing._done(order)) if timing._done(order) else None
            text = f'Готово в {done:%H:%M}' if done else 'Готово'
            if done and timing._start(order):
                spent = (done - as_naive(timing._start(order))).total_seconds() / 60
                text += f' · ушло {minutes_text(spent)} из {minutes_text(minutes)}'
            if state == 'done':
                text += ' · ждёт оплаты'
                buttons.append(('Вернуть в работу', lambda: self.post_reopen(direction),
                                'Compact.Secondary.TButton'))
            ink, background = '#166534', '#dcfce7'
        # Перевод машины: с шиномонтажа на мойку и обратно (27.11.2026)
        other = directions.WASH if direction == directions.TIRE else directions.TIRE
        # Переводят машину, которую сейчас делают или ждут: готовую — уже нет
        if order.status != 'paid' and state in ('preparing', 'work', 'late') \
                and other in directions.enabled(self.db) and self._timed(other):
            title = 'На мойку →' if other == directions.WASH else 'На шиномонтаж →'
            buttons.append((title, lambda: self.move_to(direction, other), 'Compact.Secondary.TButton'))
        row.configure(bg=background)
        tk.Label(row, text=text, bg=background, fg=ink, wraplength=520, justify='left',
                 font=(styles.DEFAULT_FONT, 10, 'bold')).pack(side='left', padx=10, pady=5)
        if order.status != 'paid':
            for title, command, style in reversed(buttons):
                styles.create_button(row, title, command, style).pack(side='right', padx=(0, 6), pady=3)
            jobs[direction] = (row, row.after(30 * 1000, lambda: self.refresh_post_timer(direction)))

    def _wash_changed(self):
        tab = getattr(self, 'parent_orders_tab', None)
        if tab is not None and hasattr(tab, 'refresh_wash_board'):
            tab.refresh_wash_board()

    def _tell_client_ready(self):
        """Клиенту «Машина готова» — в Telegram или кабинет, если он там есть."""
        if getattr(self.order, 'client', None) is None or not self.order.client.phone:
            return
        try:
            from services.sync_service import SyncService
            ok, _how = SyncService(self.db).tell_ready(self.order)
            if ok:
                self.order.client_told_at = get_moscow_time()
                self.db.commit()
                if hasattr(self, 'refresh_told'):
                    self.refresh_told()
        except Exception as e:
            log.warning(f'«Машина готова» не отправлено: {e}')

    def post_done(self, direction, tell=True):
        """«Готово»: время окончания, пост свободен, клиенту — «Машина готова»."""
        from services.wash_timing import timing_for
        from ui.order_screen.shift_guard import shift_open, SHIFT_CLOSED
        if not shift_open(self.db):
            messagebox.showwarning('Смена закрыта', SHIFT_CLOSED)
            return False
        try:
            timing_for(self.db, direction).done(self.order)
        except ValueError as e:
            messagebox.showwarning('Готово', str(e))
            return False
        self.refresh_wash_timer()
        self._wash_changed()
        if tell:
            self._tell_client_ready()
        return True

    def post_reopen(self, direction):
        from services.wash_timing import timing_for
        try:
            timing_for(self.db, direction).reopen(self.order)
        except ValueError as e:
            messagebox.showwarning('Вернуть в работу', str(e))
            return
        self.refresh_wash_timer()
        self._wash_changed()

    def wash_done(self):
        return self.post_done(directions.WASH)

    def wash_reopen(self):
        return self.post_reopen(directions.WASH)

    def move_to(self, source, target):
        """
        Машина едет с шиномонтажа на мойку или обратно (решение владельца
        27.11.2026). Наряд тот же: часть, которую делали, — «Готово», пост
        освобождается; в наряд добавляется другое направление, и машину
        ставят на его пост — с прогнозом «готова ≈». Клиенту не пишем:
        машина ещё не готова.
        """
        from services.wash_timing import timing_for
        timing = timing_for(self.db, source)
        title = 'мойку' if target == directions.WASH else 'шиномонтаж'
        if not messagebox.askyesno('Перевести машину',
                                   f'Перевести машину на {title}?\n\n'
                                   f'{timing.TITLE}: «Готово», пост освободится.'):
            return
        if timing._start(self.order) is not None and timing._done(self.order) is None:
            if not self.post_done(source, tell=False):
                return
        # Сделанное сворачиваем, куда едет машина — разворачиваем: там
        # прогноз «готова ≈» и пост
        self.collapsed_by_hand[source] = True
        self.collapsed_by_hand[target] = False
        if target not in directions.parse(self.order.directions):
            # Направление добавится, встанет на пост, откроется список услуг
            self.add_direction(target)
        else:
            self.render_blocks()
            self.refresh_items()
            if target == directions.WASH:
                self.change_wash_post()
            else:
                self.change_post()
        self.collapsed_by_hand[source] = True
        self.collapsed_by_hand[target] = False
        self.render_blocks()
        self.refresh_items()
        self._wash_changed()

    def _on_tree(self, event, handler):
        self.items_tree = event.widget
        return handler(event)

    def _many_admins(self):
        from services.salary_service import SalaryService
        return len(SalaryService(self.db).admins_on_shift()) >= 2

    def _admin_text(self, direction):
        from services.salary_service import SalaryService
        admin = SalaryService(self.db).order_admins(self.order).get(direction)
        name = (admin.name or f'№{admin.id}') if admin is not None else 'выбрать'
        return f'Админ: {name} ▾'

    def _washers_text(self):
        from ui.order_screen.directions import short_name
        ids = self.order_service.wash_masters(self.order)
        if not ids:
            return 'Мойщики: выбрать ▾'
        return 'Мойщики: ' + ', '.join(short_name(self.db, i) for i in ids) + ' ▾'

    def _partner_lines(self):
        from models import WorkOrderItem
        return self.db.query(WorkOrderItem).filter(
            WorkOrderItem.work_order_id == self.order.id,
            WorkOrderItem.partner_task_uid.isnot(None)).first() is not None

    def add_partner_job(self):
        from ui.partner_ui import JobDialog
        JobDialog(self.frame, self.db, order=self.order, on_saved=lambda task: self._after_shop())

    def open_partner_job(self, item):
        from services.partner_service import PartnerService
        from ui.partner_ui import JobCard
        task = PartnerService(self.db).job(item.partner_task_uid)
        if task is not None:
            JobCard(self.frame, self.db, task, on_change=self._after_shop)

    def _shop_lines(self):
        from models import WorkOrderItem
        return self.db.query(WorkOrderItem).filter(
            WorkOrderItem.work_order_id == self.order.id,
            WorkOrderItem.direction == directions.SHOP).first() is not None

    def add_from_shop(self):
        from ui.shop_tab import ShopPicker
        ShopPicker(self.frame, self.db, self.order, on_added=self._after_shop)

    def _after_shop(self):
        self.render_blocks()
        self.refresh_items()

    def toggle_block(self, direction):
        have = directions.parse(self.order.directions)
        self.collapsed_by_hand[direction] = not self._is_collapsed(direction, have)
        self.render_blocks()
        self.refresh_items()

    def refresh_block_summaries(self, items):
        from services.order_service import OrderService
        for direction, parts in self.block_parts.items():
            mine = [i for i in items if block_of(i) == direction]
            total = sum(OrderService.item_total(i) for i in mine)
            n = len(mine)
            parts['summary'].config(text=f'{n} {_plural(n)} · {total:,.0f} ₽'.replace(',', ' '))
        # Блоков несколько (шиномонтаж, мойка, магазин) — таблицы по
        # строкам, а не по 8: иначе нижний блок уезжает за край экрана
        trees = getattr(self, 'trees', {})
        if len(trees) > 1:
            limit = max(3, 8 // len(trees) + 1)
            for direction, tree in trees.items():
                n = sum(1 for i in items if (getattr(i, 'direction', None) or 'tire') == direction)
                tree.configure(height=max(2, min(n + 1, limit)))

    def refresh_directions(self):
        """Направления наряда или режим сверху поменялись — перерисовать."""
        self.db.refresh(self.order)
        self.collapsed_by_hand = {}
        self.render_blocks()
        self.refresh_items()
        self.update_employees_display()
