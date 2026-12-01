"""
Направления в наряде: шиномонтаж и мойка (services/directions.py).

Наряд один на машину. Приехал на шиномонтаж и решил помыться — «+ Мойка»
добавляет второе направление в тот же наряд: спрашивает класс машины,
если его ещё не знаем, и занимает пост мойки. Услуги мойки начисляются
мойщикам машины: их выбирают в блоке мойки («Мойщики ▾»), делят поровну.
"""
import tkinter as tk
from tkinter import ttk, messagebox

import styles
from logger import log
from services import directions
from ui.order_screen.shift_guard import needs_shift


def employee_name(db, employee_id):
    from models import Employee
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    return employee.title if employee is not None else f'№{employee_id}'


def short_name(db, employee_id):
    """Коротко — для шапки блока и колонки «Кто делал»: имя или №."""
    from models import Employee
    employee = db.query(Employee).filter(Employee.id == employee_id).first()
    return (employee.name if employee is not None and employee.name else f'№{employee_id}')


def wash_people(db):
    """Кого можно выбрать: сначала те, кто на смене, потом остальные."""
    from models import Employee, WorkShift
    on_shift = [s.employee_id for s in db.query(WorkShift).filter(WorkShift.end_time.is_(None)).all()]
    people = db.query(Employee).filter(Employee.is_active.isnot(False)).order_by(Employee.id).all()
    return sorted(people, key=lambda e: (e.id not in on_shift, e.id))


def ask_choice(parent, title, prompt, options):
    """Небольшое окно выбора из списка. Возвращает выбранное или None."""
    dialog = tk.Toplevel(parent)
    dialog.title(title)
    dialog.configure(bg=styles.COLORS['bg_card'])
    dialog.transient(parent.winfo_toplevel())
    body = ttk.Frame(dialog, style='White.TFrame')
    body.pack(fill='both', expand=True, padx=18, pady=14)
    styles.create_label(body, prompt, 'Card.TLabel').pack(anchor='w', pady=(0, 8))
    chosen = {'value': None}
    for value, text in options:
        styles.create_button(body, text, lambda v=value: (chosen.update(value=v), dialog.destroy()),
                             'Secondary.TButton').pack(fill='x', pady=2)
    styles.create_button(body, 'Отмена', dialog.destroy, 'Secondary.TButton').pack(fill='x', pady=(10, 0))
    styles.center_window(dialog, parent.winfo_toplevel())
    dialog.grab_set()
    dialog.wait_window()
    return chosen['value']


class OrderDirectionsMixin:
    """Направления наряда, пост мойки и кто делал мойку."""

    # ------------------------------------------------------------------

    @needs_shift
    def add_direction(self, direction):
        wash_class = None
        diameter = None
        if direction == directions.WASH and not (self.order.wash_class or
                                                 (self.order.car and self.order.car.wash_class)):
            wash_class = ask_choice(self.frame, 'Мойка', 'Класс машины для мойки:',
                                    [(k, directions.WASH_CLASS_TITLES[k]) for k in directions.WASH_CLASSES])
            if not wash_class:
                return
        if direction == directions.TIRE and not (self.order.wheel_diameter or
                                                 (self.order.car and self.order.car.wheel_diameter)):
            diameter = ask_choice(self.frame, 'Шиномонтаж', 'Диаметр колёс:',
                                  [(f'R{n}', f'R{n}') for n in range(13, 25)])
            if not diameter:
                return
        try:
            self.order_service.add_direction(self.order.id, direction, wash_class, diameter)
        except ValueError as e:
            messagebox.showerror('Наряд', str(e), parent=self.frame)
            return
        except Exception as e:
            self.db.rollback()
            log.error(f'Направление не добавилось: {e}')
            messagebox.showerror('Наряд', f'Не получилось: {e}', parent=self.frame)
            return
        self.db.refresh(self.order)
        self.refresh_directions()
        self.pick_services(direction)

    @needs_shift
    def pick_services(self, direction):
        """Список услуг направления — отметить нужные и добавить в наряд."""
        from models import Service
        rows = self.db.query(Service).filter(
            Service.is_active.isnot(False), Service.direction == direction,
            Service.vehicle_type.in_([self.order.vehicle_type or 'car', 'all'])).order_by(Service.name).all()
        unique = {}
        for row in rows:
            if row.name not in unique or row.vehicle_type == self.order.vehicle_type:
                unique[row.name] = row
        if not unique:
            messagebox.showinfo('Услуги', 'В прайс-листе нет услуг этого направления', parent=self.frame)
            return
        dialog = tk.Toplevel(self.frame)
        dialog.title(f'Услуги: {directions.TITLES[direction].lower()}')
        dialog.configure(bg=styles.COLORS['bg_card'])
        dialog.transient(self.frame.winfo_toplevel())
        body = ttk.Frame(dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=16, pady=14)
        # Умный поиск по названию (services/search_service.py): «комп мой»,
        # опечатка, не та раскладка. Отмеченное не теряется при поиске
        from services import search_service
        search_var = tk.StringVar()
        search = ttk.Entry(body, textvariable=search_var, font=styles.FONTS['normal'])
        search.pack(fill='x', pady=(0, 6))
        box = tk.Listbox(body, selectmode='multiple', height=12, width=44,
                         exportselection=False, font=styles.FONTS['normal'])
        box.pack(fill='both', expand=True)
        services = list(unique.values())
        titles = {}
        for service in services:
            price = self.order_service.price_for(service, self.order.wheel_diameter, self.order.wash_class)
            text = f'{service.name} — {price:,.0f} ₽'.replace(',', ' ')
            if service.editable_price:
                # Плавающая: цену вписывают в наряде двойным щелчком
                text = (f'{service.name} — цена в наряде' if not price
                        else f'{text} (можно изменить)')
            titles[service.id] = text
        shown = []
        chosen = set()

        def remember(_event=None):
            visible = {s.id for s in shown}
            picked = {shown[i].id for i in box.curselection()}
            chosen.difference_update(visible - picked)
            chosen.update(picked)

        def fill(*_):
            remember()
            shown[:] = search_service.filter_rows(services, search_var.get(),
                                                  lambda s: dict(texts=[s.name]))
            box.delete(0, tk.END)
            for index, service in enumerate(shown):
                box.insert(tk.END, titles[service.id])
                if service.id in chosen:
                    box.selection_set(index)

        box.bind('<<ListboxSelect>>', remember)
        search_var.trace_add('write', fill)
        fill()
        search.focus_set()

        def add():
            remember()
            for service in services:
                if service.id not in chosen:
                    continue
                try:
                    self.add_service(service)
                except Exception as e:
                    self.db.rollback()
                    log.error(f'Услуга не добавилась: {e}')
            dialog.destroy()

        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(fill='x', pady=(10, 0))
        styles.create_button(buttons, 'Добавить', add, 'Primary.TButton').pack(side='right')
        styles.create_button(buttons, 'Отмена', dialog.destroy,
                             'Secondary.TButton').pack(side='right', padx=(0, 6))
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.grab_set()
        dialog.add = add
        dialog.box = box
        self._services_dialog = dialog

    @needs_shift
    def change_wash_post(self):
        """
        Пост мойки: у каждого — когда освободится и когда будет готова эта
        машина по выбранным услугам (решение владельца 27.11.2026). Занятый
        тоже можно: машина встанет за той, что моется.
        """
        from services.wash_posts import WashPosts
        from services.wash_timing import WashTiming
        from utils import get_moscow_time, as_naive
        posts = WashPosts(self.db)
        timing = WashTiming(self.db)
        today = as_naive(get_moscow_time()).date()
        choices = []
        for state in posts.posts():
            n = state['post']
            if state.get('reason') and n != self.order.wash_post_number:
                continue
            _begin, end = timing.forecast(self.order, post=n)
            free = timing.free_at(n, without=self.order if n == self.order.wash_post_number else None)
            now = as_naive(get_moscow_time())
            queue = [o for o in timing.queue(n) if o.id != self.order.id]
            late = timing.late_minutes(queue[0]) if queue else 0
            busy = bool(queue)
            if late:
                label = f'Пост {n} — опаздывает {late} мин'
            else:
                label = f'Пост {n} — ' + (f'занят до {timing.when_text(free, today)}' if busy else 'свободен')
            if end is not None and timing.order_minutes(self.order):
                label += f' · ваша готова ≈ {timing.when_text(end, today)}'
            choices.append((n, label))
        if not choices:
            messagebox.showinfo('Пост мойки', 'Все посты мойки сегодня закрыты', parent=self.frame)
            return
        post = ask_choice(self.frame, 'Пост мойки', 'Куда ставим машину:', choices)
        if not post:
            return
        try:
            posts.set_post(self.order, post)
        except ValueError as e:
            messagebox.showerror('Пост мойки', str(e), parent=self.frame)
            return
        self.refresh_directions()
        if hasattr(self, '_wash_changed'):
            self._wash_changed()

    def _choose_person(self, prompt):
        people = wash_people(self.db)
        if not people:
            messagebox.showinfo('Мойка', 'Нет сотрудников', parent=self.frame)
            return None
        return ask_choice(self.frame, 'Мойка', prompt, [(p.id, p.title) for p in people])

    @needs_shift
    def assign_all_wash(self, direction=directions.WASH):
        what = 'мойки' if direction == directions.WASH else 'шиномонтажа'
        who = self._choose_person(f'Все услуги {what} в наряде — на кого?')
        if not who:
            return
        self.order_service.assign_wash(self.order.id, who, direction)
        self.refresh_items()

    def _staff_locked(self):
        """Назначать сотрудников — с «Стандарта» (01.12.2026)."""
        from services import tariff
        if tariff.allowed(self.db, 'staff'):
            return False
        from tkinter import messagebox
        messagebox.showinfo('Сотрудники', f"Назначение сотрудников — {tariff.lock_text(self.db, 'staff')}.",
                            parent=self.frame)
        return True

    @needs_shift
    def choose_masters(self):
        """Кто работает на посту — им и делится шиномонтаж наряда."""
        if self._staff_locked():
            return
        chosen = {int(i) for i in (self.order.employee_ids or '').split(',') if i.strip()}
        self._pick_people('Мастера наряда', 'Кто работает на этом наряде:', chosen,
                          lambda ids: self.order_service.set_order_masters(self.order.id, ids))

    @needs_shift
    def choose_washers(self):
        """Мойщики машины — им и делится мойка наряда (решение владельца 09.11.2026)."""
        if self._staff_locked():
            return
        chosen = set(self.order_service.wash_masters(self.order))

        def save(ids):
            self.order_service.set_wash_masters(self.order.id, ids)
            self.render_blocks()
            self.refresh_items()
            if hasattr(self, '_wash_changed'):
                self._wash_changed()
        self._pick_people('Мойщики', 'Кто моет эту машину (мойку делят поровну):', chosen, save)

    def _pick_people(self, title, prompt, chosen, on_save):
        people = wash_people(self.db)
        dialog = tk.Toplevel(self.frame)
        dialog.title(title)
        dialog.configure(bg=styles.COLORS['bg_card'])
        dialog.transient(self.frame.winfo_toplevel())
        body = ttk.Frame(dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=18, pady=14)
        styles.create_label(body, prompt, 'Card.TLabel').pack(anchor='w', pady=(0, 8))
        marks = {}
        for person in people:
            marks[person.id] = tk.BooleanVar(value=person.id in chosen)
            ttk.Checkbutton(body, text=person.title, variable=marks[person.id]).pack(anchor='w', pady=1)

        def save():
            ids = [pid for pid, var in marks.items() if var.get()]
            on_save(ids)
            self.db.refresh(self.order)
            dialog.destroy()
            self.update_employees_display()

        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(fill='x', pady=(12, 0))
        styles.create_button(buttons, 'Сохранить', save, 'Primary.TButton').pack(side='right')
        styles.create_button(buttons, 'Отмена', dialog.destroy,
                             'Secondary.TButton').pack(side='right', padx=(0, 6))
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.grab_set()
        dialog.marks, dialog.save = marks, save
        self._masters_dialog = dialog

    @needs_shift
    def choose_order_admin(self, direction):
        """Двое администраторов и больше — чей наряд (решение владельца 13.11.2026)."""
        from services.salary_service import SalaryService
        admins = SalaryService(self.db).admins_on_shift()
        if not admins:
            messagebox.showinfo('Администратор', 'Администраторов на смене нет', parent=self.frame)
            return
        who = ask_choice(self.frame, 'Администратор',
                         f'Администратор — {directions.TITLES[direction].lower()}:',
                         [(a.id, a.title) for a in admins])
        if not who:
            return
        self.order_service.set_order_admin(self.order.id, direction, who)
        self.db.refresh(self.order)
        self.render_blocks()
        self.refresh_items()

    @needs_shift
    def choose_item_executors(self, item):
        """Эту строку делал не тот, кто в наряде, — её делят выбранные."""
        from services.salary_service import ids_of
        chosen = set(ids_of(getattr(item, 'employee_ids', None)))

        def save(ids):
            self.order_service.set_item_executors(item.id, ids)
            self.refresh_items()
        self._pick_people('Кто делал', f'Кто делал «{item.service.name}»\n'
                          '(ничего не отметить — как в наряде):', chosen, save)

    @needs_shift
    def choose_item_employee(self, item):
        shop = (item.direction or 'tire') == directions.SHOP
        if shop and not directions.shop_pay_on(self.db):
            return
        if not shop:
            if (item.direction or 'tire') == directions.WASH or directions.tire_assign(self.db):
                self.choose_item_executors(item)
            return
        who = self._choose_person(f'Кто продал «{item.service.name}»?' if shop
                                  else f'Кто делал «{item.service.name}»?')
        if not who:
            return
        self.order_service.set_item_employee(item.id, who)
        self.refresh_items()
