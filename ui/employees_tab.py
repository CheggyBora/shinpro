import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from models import Employee
from services import EmployeeService
from services.shift_service import ShiftService
from datetime import datetime, timedelta
import styles
from utils import get_moscow_time, as_naive
from logger import log

class EmployeesTab:
    def __init__(self, parent, db):
        self.db = db
        self.service = EmployeeService(db)
        self.shift_service = ShiftService(db)
        self.frame = ttk.Frame(parent, style='BG.TFrame')
        
        left_frame = ttk.Frame(self.frame, style='BG.TFrame')
        left_frame.pack(side='left', fill='both', expand=True, padx=15, pady=15)
        
        # ========== ПАНЕЛЬ УПРАВЛЕНИЯ СМЕНАМИ (САМАЯ ВЕРХНЯЯ) ==========
        shift_control_card = styles.create_card_frame(left_frame)
        shift_control_card.pack(fill='x', pady=(0, 15))
        
        shift_control_inner = ttk.Frame(shift_control_card, style='White.TFrame')
        shift_control_inner.pack(fill='both', expand=True, padx=20, pady=15)
        
        # Контейнер для индикатора и кнопок
        control_container = ttk.Frame(shift_control_inner, style='White.TFrame')
        control_container.pack(fill='x')
        
        # Индикатор статуса смены (обновляется динамически)
        self.shift_status_frame = tk.Frame(control_container, bg='#10b981', relief='solid', borderwidth=1)
        self.shift_status_label = tk.Label(self.shift_status_frame, text="", bg='#10b981', fg='white', 
                                          font=(styles.DEFAULT_FONT, 11, 'bold'), padx=15, pady=8)
        self.shift_status_label.pack()
        
        # Кнопки управления
        buttons_frame = ttk.Frame(control_container, style='White.TFrame')
        buttons_frame.pack(side='right')
        
        self.open_shift_btn = styles.create_button(buttons_frame, "Открыть смену", self.open_shift, 'Success.TButton')
        self.close_shift_btn = styles.create_button(buttons_frame, "Закрыть смену", self.close_shift, 'Danger.TButton')
        
        shift_card = styles.create_card_frame(left_frame)
        shift_card.pack(fill='x', pady=(0, 15))
        
        shift_inner = ttk.Frame(shift_card, style='White.TFrame')
        shift_inner.pack(fill='both', expand=True, padx=20, pady=20)
        
        styles.create_label(shift_inner, "Регистрация сотрудников", 'CardHeading.TLabel').pack(anchor='w', pady=(0, 15))
        
        shift_frame = ttk.Frame(shift_inner, style='White.TFrame')
        shift_frame.pack(fill='x', pady=5)
        styles.create_label(shift_frame, "Номер сотрудника:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.shift_employee_entry = styles.create_entry(shift_frame, width=15)
        self.shift_employee_entry.pack(side='left', padx=(0, 10))
        self.start_shift_btn = styles.create_button(shift_frame, "Начать смену", self.start_shift, 'Success.TButton')
        self.start_shift_btn.pack(side='left', padx=(0, 5))
        self.end_shift_btn = styles.create_button(shift_frame, "Закончить смену", self.end_shift, 'Danger.TButton')
        self.end_shift_btn.pack(side='left')
        # Мойка: кто на каком посту в эту смену (решение владельца 13.11.2026)
        from services import directions as _directions
        if _directions.wash_on(self.db):
            styles.create_button(shift_frame, "Посты мойки…", self.open_wash_posts,
                                 'Secondary.TButton').pack(side='left', padx=(10, 0))
        
        styles.create_label(shift_inner, "Текущие смены:", 'Card.TLabel').pack(anchor='w', pady=(15, 5))
        
        shifts_frame = ttk.Frame(shift_inner, style='White.TFrame')
        shifts_frame.pack(fill='x')
        self.active_shifts_list = tk.Listbox(shifts_frame, height=5, font=styles.FONTS['normal'], 
                                            bg=styles.COLORS['bg'], fg=styles.COLORS['text'],
                                            selectbackground=styles.COLORS['primary'],
                                            relief='flat', borderwidth=1)
        self.active_shifts_list.pack(side='left', fill='both', expand=True)
        scrollbar = ttk.Scrollbar(shifts_frame, orient='vertical', command=self.active_shifts_list.yview)
        scrollbar.pack(side='right', fill='y')
        self.active_shifts_list.config(yscrollcommand=scrollbar.set)
        
        # Кнопка просмотра зарплаты за смену
        styles.create_button(shift_inner, "Посмотреть зарплату за смену", self.view_shift_salaries, 'Primary.TButton').pack(anchor='w', pady=(10, 0))
        
        # СОЗДАТЬ НОВОГО СОТРУДНИКА.
        # Раньше этот блок стоял ПОСЛЕ списка сотрудников, а список
        # растягивался на всё оставшееся место и выдавливал его за нижний
        # край — карточка была видна пустой полоской, и добавить сотрудника
        # было негде.
        reg_card = styles.create_card_frame(left_frame)
        reg_card.pack(fill='x', pady=(0, 15))

        card_inner = ttk.Frame(reg_card, style='White.TFrame')
        card_inner.pack(fill='both', expand=True, padx=20, pady=18)

        styles.create_label(card_inner, "Создать нового сотрудника",
                            'CardHeading.TLabel').pack(anchor='w', pady=(0, 12))

        reg_frame = ttk.Frame(card_inner, style='White.TFrame')
        reg_frame.pack(fill='x')
        styles.create_label(reg_frame, "Номер:", 'Card.TLabel').pack(side='left', padx=(0, 8))
        self.employee_id_entry = styles.create_entry(reg_frame, width=8)
        self.employee_id_entry.pack(side='left', padx=(0, 10))
        # Имя видно только там, где речь о зарплате. В наряде и чеке
        # сотрудник остаётся номером
        styles.create_label(reg_frame, "Имя:", 'Card.TLabel').pack(side='left', padx=(0, 8))
        self.employee_name_entry = styles.create_entry(reg_frame, width=16)
        self.employee_name_entry.pack(side='left', padx=(0, 10))

        # Категорию — сразу: съёмщик, заведённый мастером, до первой
        # смены успел бы получить процент с ремонта
        styles.create_label(reg_frame, "Категория:", 'Card.TLabel').pack(side='left', padx=(0, 8))
        self.employee_role_box = ttk.Combobox(reg_frame, state='readonly', width=18)
        self.employee_role_box.pack(side='left', padx=(0, 10))
        self.employee_role_box.bind('<<ComboboxSelected>>', lambda e: self._role_picked())
        self.fill_role_box()

        # Администратор — сразу с процентом с выручки (решение владельца
        # 09.11.2026): от мастеров и мойщиков не зависит
        admin_row = ttk.Frame(card_inner, style='White.TFrame')
        admin_row.pack(fill='x', pady=(10, 0))
        self.new_admin_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(admin_row, text="Администратор", variable=self.new_admin_var,
                        command=self._admin_toggled).pack(side='left')
        self.new_admin_label = styles.create_label(admin_row, "% от выручки:", 'Card.TLabel')
        self.new_admin_percent = styles.create_entry(admin_row, width=6)
        from services import directions
        where = ' и '.join({'tire': 'шиномонтажа', 'wash': 'мойки'}[d]
                           for d in directions.enabled(self.db))
        self.new_admin_hint = styles.create_label(
            admin_row, f"с {where}, сверху — мастерам не меньше", 'Muted.TLabel')
        styles.create_button(admin_row, "Зарегистрировать", self.register_employee,
                             'Primary.TButton').pack(side='right')

        emp_card = styles.create_card_frame(left_frame)
        emp_card.pack(fill='both', expand=True)

        emp_inner = ttk.Frame(emp_card, style='White.TFrame')
        emp_inner.pack(fill='both', expand=True, padx=20, pady=20)
        
        header_frame = ttk.Frame(emp_inner, style='White.TFrame')
        header_frame.pack(fill='x', pady=(0, 10))
        styles.create_label(header_frame, "Список сотрудников", 'CardHeading.TLabel').pack(side='left')
        styles.create_button(header_frame, "Изменить ставку", self.change_salary_percent, 'Secondary.TButton').pack(side='right')
        # Кто согласует работы с партнёрами — в кабинете на телефоне
        # (решение владельца 13.11.2026)
        styles.create_button(header_frame, "Партнёры", self.toggle_partners,
                             'Secondary.TButton').pack(side='right', padx=(0, 8))
        # Категория решает, с каких услуг человеку начисляется: съёмщику
        # не идёт процент с ремонта и правки. Сами списки услуг — в
        # Настройках → Категории мастеров
        styles.create_button(header_frame, "Категория", self.change_role,
                             'Secondary.TButton').pack(side='right', padx=(0, 8))
        styles.create_button(header_frame, "Имя", self.change_name, 'Secondary.TButton').pack(side='right', padx=(0, 8))
        # Кабинет мастера на телефоне: вход своим именем и этим ПИН
        styles.create_button(header_frame, "ПИН для телефона", self.change_phone_pin,
                             'Secondary.TButton').pack(side='right', padx=(0, 8))

        # Видят ли мастера на телефоне свой заработок. Решает владелец —
        # поэтому по админскому PIN
        from services.settings_service import SettingsService
        self.salary_visible_var = tk.BooleanVar(
            value=SettingsService(self.db).get('master_salary_visible', '0') == '1')
        ttk.Checkbutton(emp_inner, text="Мастера видят свой заработок в телефоне "
                                        "(сегодня, неделя, к выплате)",
                        variable=self.salary_visible_var,
                        command=self.toggle_salary_visible).pack(anchor='w', pady=(0, 8))
        
        tree_frame = ttk.Frame(emp_inner, style='White.TFrame')
        tree_frame.pack(fill='both', expand=True)
        
        self.employees_tree = ttk.Treeview(tree_frame, columns=('ID', 'Имя', 'Категория', 'Ставка %', 'Телефон', 'Дата регистрации'), show='headings', height=6)
        self.employees_tree.heading('Телефон', text='Телефон')
        self.employees_tree.column('Телефон', width=110)
        self.employees_tree.heading('ID', text='Номер')
        self.employees_tree.heading('Имя', text='Имя')
        self.employees_tree.heading('Категория', text='Категория')
        self.employees_tree.column('Категория', width=150)
        self.employees_tree.heading('Ставка %', text='Ставка %')
        self.employees_tree.heading('Дата регистрации', text='Дата регистрации')
        self.employees_tree.column('ID', width=80)
        self.employees_tree.column('Имя', width=150)
        self.employees_tree.column('Ставка %', width=100)
        self.employees_tree.column('Дата регистрации', width=160)
        self.employees_tree.pack(side='left', fill='both', expand=True)
        
        tree_scroll = ttk.Scrollbar(tree_frame, orient='vertical', command=self.employees_tree.yview)
        tree_scroll.pack(side='right', fill='y')
        self.employees_tree.config(yscrollcommand=tree_scroll.set)
        
        right_frame = ttk.Frame(self.frame, style='BG.TFrame')
        right_frame.pack(side='right', fill='both', expand=True, padx=15, pady=15)
        
        salary_card = styles.create_card_frame(right_frame)
        salary_card.pack(fill='both', expand=True)
        
        salary_inner = ttk.Frame(salary_card, style='White.TFrame')
        salary_inner.pack(fill='both', expand=True, padx=20, pady=20)
        
        styles.create_label(salary_inner, "Просмотр зарплаты", 'CardHeading.TLabel').pack(anchor='w', pady=(0, 15))
        
        salary_frame = ttk.Frame(salary_inner, style='White.TFrame')
        salary_frame.pack(fill='x', pady=(0, 10))
        styles.create_label(salary_frame, "Номер сотрудника:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.salary_employee_entry = styles.create_entry(salary_frame, width=15)
        self.salary_employee_entry.pack(side='left')
        
        date_frame = ttk.Frame(salary_inner, style='White.TFrame')
        date_frame.pack(fill='x', pady=(0, 10))
        styles.create_label(date_frame, "Дата от:", 'Card.TLabel').pack(side='left', padx=(0, 5))
        self.date_from_entry = styles.create_entry(date_frame, width=12)
        self.date_from_entry.insert(0, (get_moscow_time() - timedelta(days=30)).strftime('%d.%m.%Y'))
        self.date_from_entry.pack(side='left', padx=(0, 15))
        styles.create_label(date_frame, "до:", 'Card.TLabel').pack(side='left', padx=(0, 5))
        self.date_to_entry = styles.create_entry(date_frame, width=12)
        self.date_to_entry.insert(0, get_moscow_time().strftime('%d.%m.%Y'))
        self.date_to_entry.pack(side='left')
        
        salary_buttons = ttk.Frame(salary_inner, style='White.TFrame')
        salary_buttons.pack(fill='x', pady=(0, 15))
        styles.create_button(salary_buttons, "Показать зарплату", self.show_salary,
                             'Primary.TButton').pack(side='left', padx=(0, 8))
        styles.create_button(salary_buttons, "Выдать зарплату", self.open_payout,
                             'Success.TButton').pack(side='left', padx=(0, 8))
        styles.create_button(salary_buttons, "Ведомость за период",
                             self.export_statement,
                             'Secondary.TButton').pack(side='left')
        
        salary_tree_frame = ttk.Frame(salary_inner, style='White.TFrame')
        salary_tree_frame.pack(fill='both', expand=True, pady=(0, 10))
        
        self.salary_tree = ttk.Treeview(salary_tree_frame, columns=('Дата', 'Сумма'), show='headings')
        self.salary_tree.heading('Дата', text='Дата')
        self.salary_tree.heading('Сумма', text='Заработано')
        self.salary_tree.column('Дата', width=200)
        self.salary_tree.column('Сумма', width=200)
        self.salary_tree.pack(side='left', fill='both', expand=True)
        
        salary_scroll = ttk.Scrollbar(salary_tree_frame, orient='vertical', command=self.salary_tree.yview)
        salary_scroll.pack(side='right', fill='y')
        self.salary_tree.config(yscrollcommand=salary_scroll.set)
        
        self.total_label = styles.create_label(salary_inner, "Итого: 0.00 руб.", 'CardHeading.TLabel')
        self.total_label.pack(anchor='e', pady=(10, 0))
        
        self.refresh_employees()
        self.refresh_active_shifts()
        
        # Обновляем отображение статуса смены (в конце после создания всех элементов)
        self.update_shift_status()
    
    def open_wash_posts(self):
        from ui.wash_post_staff import WashPostStaffDialog
        WashPostStaffDialog(self.frame, self.db)

    def _admin_toggled(self):
        """Галочка «Администратор» — поле процента; категория — его."""
        if self.new_admin_var.get():
            self.new_admin_label.pack(side='left', padx=(14, 6))
            self.new_admin_percent.pack(side='left')
            self.new_admin_hint.pack(side='left', padx=(8, 0))
            admin = next((t for t, i in self._role_ids.items() if i in self._admin_role_ids), None)
            if admin:
                self.employee_role_box.set(admin)
            self.employee_role_box.state(['disabled'])
            self.new_admin_percent.focus_set()
        else:
            for widget in (self.new_admin_label, self.new_admin_percent, self.new_admin_hint):
                widget.pack_forget()
            self.employee_role_box.state(['!disabled'])
            if self._role_ids.get(self.employee_role_box.get()) in self._admin_role_ids:
                self.employee_role_box.set(next(iter(self._role_ids), 'Мастер'))

    def _role_picked(self):
        """Выбрали категорию «Администратор» — это та же галочка."""
        if self._role_ids.get(self.employee_role_box.get()) in self._admin_role_ids \
                and not self.new_admin_var.get():
            self.new_admin_var.set(True)
            self._admin_toggled()

    def register_employee(self):
        try:
            emp_id = int(self.employee_id_entry.get())
        except ValueError:
            messagebox.showerror("Ошибка", "Номер сотрудника — числом")
            return
        try:
            name = self.employee_name_entry.get()
            admin_percent = None
            if self.new_admin_var.get():
                text = self.new_admin_percent.get().strip().replace(',', '.')
                if not text:
                    messagebox.showerror("Администратор", "Укажите процент от выручки")
                    self.new_admin_percent.focus_set()
                    return
                try:
                    admin_percent = float(text)
                except ValueError:
                    raise ValueError("Процент от выручки — числом, например 5")
            role_id = None if admin_percent is not None else \
                self._role_ids.get(self.employee_role_box.get())
            self.service.register_employee(emp_id, name, role_id=role_id,
                                           admin_percent=admin_percent)
            messagebox.showinfo("Успех", f"Сотрудник {emp_id} зарегистрирован" +
                                (f" — администратор, {admin_percent:g}% от выручки"
                                 if admin_percent is not None else ""))
            self.employee_id_entry.delete(0, tk.END)
            self.employee_name_entry.delete(0, tk.END)
            self.new_admin_percent.delete(0, tk.END)
            if self.new_admin_var.get():
                self.new_admin_var.set(False)
                self._admin_toggled()
            self.fill_role_box()
            self.refresh_employees()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))

    # ------------------------------------------------------------------
    # Выдача зарплаты
    # ------------------------------------------------------------------

    def open_payout(self):
        """
        Экран выдачи: у кого сколько осталось и кому сколько отдаём.

        Остаток показываем по всем сразу: выдавать начинают с вопроса
        «кому сколько», а не «сколько у Игоря».
        """
        from services import PayoutService

        rows = PayoutService(self.db).everyone()
        if not rows:
            messagebox.showinfo("Выдача зарплаты", "Нет ни одного сотрудника")
            return

        dialog = tk.Toplevel(self.frame)
        dialog.title("Выдача зарплаты")
        dialog.geometry("560x560")
        dialog.configure(bg=styles.COLORS['bg'])
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.transient(self.frame.winfo_toplevel())
        dialog.grab_set()

        body = tk.Frame(dialog, bg='white', padx=26, pady=22)
        body.pack(fill='both', expand=True, padx=2, pady=2)

        tk.Label(body, text="Кому и сколько", bg='white', fg='#1e293b',
                 font=(styles.DEFAULT_FONT, 14, 'bold')).pack(anchor='w',
                                                              pady=(0, 14))

        tree = ttk.Treeview(body, columns=('Сотрудник', 'Начислено', 'Выдано',
                                           'К выдаче'),
                            show='headings', height=7)
        for column, width in (('Сотрудник', 180), ('Начислено', 110),
                              ('Выдано', 110), ('К выдаче', 110)):
            tree.heading(column, text=column)
            tree.column(column, width=width,
                        anchor='w' if column == 'Сотрудник' else 'e')
        tree.pack(fill='both', expand=True)

        by_row = {}
        for row in rows:
            item = tree.insert('', 'end', values=(
                row['title'],
                f"{row['accrued']:,.0f}".replace(',', ' '),
                f"{row['paid']:,.0f}".replace(',', ' '),
                f"{row['balance']:,.0f}".replace(',', ' ')))
            by_row[item] = row

        ttk.Separator(body, orient='horizontal').pack(fill='x', pady=14)

        form = tk.Frame(body, bg='white')
        form.pack(fill='x')

        tk.Label(form, text="Сумма:", bg='white', fg='#1e293b',
                 font=(styles.DEFAULT_FONT, 11)).grid(row=0, column=0,
                                                      sticky='w', pady=4)
        amount_entry = styles.create_entry(form, width=14)
        amount_entry.grid(row=0, column=1, sticky='w', padx=(10, 20), pady=4)

        tk.Label(form, text="Чем:", bg='white', fg='#1e293b',
                 font=(styles.DEFAULT_FONT, 11)).grid(row=0, column=2,
                                                      sticky='w', pady=4)
        method = tk.StringVar(value='cash')
        tk.Radiobutton(form, text="Наличные", variable=method, value='cash',
                       bg='white', activebackground='white',
                       font=(styles.DEFAULT_FONT, 11)).grid(row=0, column=3,
                                                            sticky='w')
        tk.Radiobutton(form, text="На карту", variable=method, value='card',
                       bg='white', activebackground='white',
                       font=(styles.DEFAULT_FONT, 11)).grid(row=0, column=4,
                                                            sticky='w')

        tk.Label(form, text="PIN:", bg='white', fg='#1e293b',
                 font=(styles.DEFAULT_FONT, 11)).grid(row=1, column=0,
                                                      sticky='w', pady=4)
        pin_entry = styles.create_entry(form, width=14)
        pin_entry.configure(show='*')
        pin_entry.grid(row=1, column=1, sticky='w', padx=(10, 20), pady=4)

        tk.Label(form, text="Комментарий:", bg='white', fg='#1e293b',
                 font=(styles.DEFAULT_FONT, 11)).grid(row=2, column=0,
                                                      sticky='w', pady=4)
        comment_entry = styles.create_entry(form, width=36)
        comment_entry.grid(row=2, column=1, columnspan=4, sticky='we',
                           padx=(10, 0), pady=4)

        hint = tk.Label(body, text="Выберите сотрудника в списке",
                        bg='white', fg='#64748b',
                        font=(styles.DEFAULT_FONT, 10))
        hint.pack(anchor='w', pady=(12, 0))

        def on_pick(_event=None):
            selected = tree.selection()
            if not selected:
                return
            row = by_row[selected[0]]
            amount_entry.delete(0, tk.END)
            # Подставляем остаток: чаще всего выдают его целиком
            if row['balance'] > 0:
                amount_entry.insert(0, f"{row['balance']:.0f}")
            hint.configure(text=f"{row['title']}: к выдаче "
                                f"{row['balance']:,.0f} руб.".replace(',', ' '))

        tree.bind('<<TreeviewSelect>>', on_pick)

        def give():
            from services import PayoutError

            selected = tree.selection()
            if not selected:
                messagebox.showwarning("Выдача", "Выберите сотрудника",
                                       parent=dialog)
                return

            row = by_row[selected[0]]
            service = PayoutService(self.db)

            try:
                service.pay(row['employee_id'], amount_entry.get(),
                            method.get(), pin=pin_entry.get(),
                            comment=comment_entry.get())
            except PayoutError as e:
                # Аванс — не ошибка, а решение: спрашиваем и повторяем
                if 'аванс' in str(e).lower():
                    if not messagebox.askyesno("Это аванс", f"{e}\n\nВыдать?",
                                               parent=dialog):
                        return
                    try:
                        service.pay(row['employee_id'], amount_entry.get(),
                                    method.get(), pin=pin_entry.get(),
                                    comment=comment_entry.get(),
                                    allow_advance=True)
                    except PayoutError as second:
                        messagebox.showerror("Выдача", str(second), parent=dialog)
                        return
                else:
                    messagebox.showerror("Выдача", str(e), parent=dialog)
                    return

            messagebox.showinfo("Выдача", "Зарплата выдана", parent=dialog)
            dialog.destroy()
            self.open_payout()

        buttons = tk.Frame(body, bg='white')
        buttons.pack(fill='x', pady=(18, 0))
        styles.create_button(buttons, "Выдать", give,
                             'Success.TButton').pack(side='left')
        styles.create_button(buttons, "История выплат", self.show_payout_history,
                             'Secondary.TButton').pack(side='left', padx=8)
        styles.create_button(buttons, "Закрыть", dialog.destroy,
                             'Secondary.TButton').pack(side='right')

    def show_payout_history(self):
        """Последние выдачи — чтобы найти и отменить ошибочную."""
        from services import PayoutService, PayoutError
        from models import METHOD_TITLES

        service = PayoutService(self.db)
        rows = service.history(limit=100)

        dialog = tk.Toplevel(self.frame)
        dialog.title("История выплат")
        dialog.geometry("620x460")
        dialog.configure(bg=styles.COLORS['bg'])
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.transient(self.frame.winfo_toplevel())
        dialog.grab_set()

        body = tk.Frame(dialog, bg='white', padx=24, pady=20)
        body.pack(fill='both', expand=True, padx=2, pady=2)

        tree = ttk.Treeview(body, columns=('Когда', 'Кому', 'Сумма', 'Чем',
                                           'Откуда'),
                            show='headings', height=14)
        for column, width in (('Когда', 130), ('Кому', 150), ('Сумма', 90),
                              ('Чем', 90), ('Откуда', 110)):
            tree.heading(column, text=column)
            tree.column(column, width=width)
        tree.pack(fill='both', expand=True)

        from models import Employee

        by_row = {}
        for row in rows:
            employee = self.db.query(Employee).filter(
                Employee.id == row.employee_id).first()
            item = tree.insert('', 'end', values=(
                as_naive(row.paid_at).strftime('%d.%m.%Y %H:%M'),
                employee.title if employee else f'№{row.employee_id}',
                f"{row.amount:,.0f}".replace(',', ' '),
                METHOD_TITLES.get(row.method, row.method),
                'дашборд' if row.source == 'dashboard' else 'цех'))
            by_row[item] = row

        def cancel():
            selected = tree.selection()
            if not selected:
                messagebox.showwarning("Отмена", "Выберите выплату",
                                       parent=dialog)
                return

            row = by_row[selected[0]]
            if not messagebox.askyesno(
                    "Отмена выплаты",
                    f"Отменить выдачу {row.amount:.0f} руб.?\n\n"
                    f"Запись будет удалена, остаток вернётся.",
                    parent=dialog):
                return

            pin = simpledialog.askstring("PIN-код", "Введите админский PIN:",
                                         show='*', parent=dialog)
            if not pin:
                return

            try:
                PayoutService(self.db).cancel(row.id, pin)
            except PayoutError as e:
                messagebox.showerror("Отмена", str(e), parent=dialog)
                return

            dialog.destroy()
            self.show_payout_history()

        buttons = tk.Frame(body, bg='white')
        buttons.pack(fill='x', pady=(14, 0))
        styles.create_button(buttons, "Отменить выплату", cancel,
                             'Danger.TButton').pack(side='left')
        styles.create_button(buttons, "Закрыть", dialog.destroy,
                             'Secondary.TButton').pack(side='right')

    def export_statement(self):
        """Ведомость за период: начислено, выдано, остаток — в таблицу."""
        from services import PayoutService, export_rows, open_file
        from models import METHOD_TITLES

        try:
            since = datetime.strptime(self.date_from_entry.get(), '%d.%m.%Y')
            until = datetime.strptime(self.date_to_entry.get(), '%d.%m.%Y')
        except ValueError:
            messagebox.showerror("Ведомость",
                                 "Даты задаются как 01.03.2026")
            return

        until = until.replace(hour=23, minute=59, second=59)

        rows = PayoutService(self.db).statement(since, until)
        if not rows:
            messagebox.showinfo("Ведомость",
                                "За этот период ни начислений, ни выплат")
            return

        table = []
        for row in rows:
            table.append([row['title'], row['accrued'], row['cash'],
                          row['card'], row['paid'], row['balance']])

        table.append(['ИТОГО',
                      sum(row['accrued'] for row in rows),
                      sum(row['cash'] for row in rows),
                      sum(row['card'] for row in rows),
                      sum(row['paid'] for row in rows),
                      sum(row['balance'] for row in rows)])

        title = (f"Ведомость по зарплате "
                 f"с {since.strftime('%d.%m.%Y')} по {until.strftime('%d.%m.%Y')}")

        try:
            path = export_rows(
                'vedomost',
                ['Сотрудник', 'Начислено', 'Выдано наличными', 'Выдано на карту',
                 'Выдано всего', 'Остаток к выдаче'],
                table, title=title, db=self.db)
        except Exception as e:
            messagebox.showerror("Ведомость", f"Не удалось сохранить: {e}")
            return

        if messagebox.askyesno("Ведомость",
                               f"Сохранено:\n{path}\n\nОткрыть?"):
            open_file(path)

    def change_name(self):
        """Задать или поправить имя выбранного сотрудника."""
        selected = self.employees_tree.selection()
        if not selected:
            messagebox.showwarning("Предупреждение", "Выберите сотрудника")
            return

        emp_id = int(self.employees_tree.item(selected[0])['values'][0])
        employee = next((e for e in self.service.get_all_employees()
                         if e.id == emp_id), None)

        name = simpledialog.askstring(
            "Имя сотрудника", f"Имя сотрудника №{emp_id}:",
            initialvalue=(employee.name if employee else '') or '')
        if name is None:
            return

        try:
            self.service.set_name(emp_id, name)
            self.refresh_employees()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
    
    def change_phone_pin(self):
        """
        ПИН для кабинета мастера на телефоне: мастер выбирает себя в списке
        и входит этим ПИН. Пусто — снять, телефон сам выйдет из кабинета.
        """
        selected = self.employees_tree.selection()
        if not selected:
            messagebox.showwarning("Предупреждение", "Выберите сотрудника")
            return
        emp_id = int(self.employees_tree.item(selected[0])['values'][0])
        employee = next((e for e in self.service.get_all_employees() if e.id == emp_id), None)
        title = employee.title if employee else f"№{emp_id}"

        phone_pin = simpledialog.askstring(
            "ПИН для телефона",
            f"ПИН для телефона — {title}.\n\n4 цифры. Скажите их мастеру: он выберет себя\n"
            f"на телефоне и введёт этот ПИН. Пусто — снять ПИН.",
            show='*', parent=self.frame.winfo_toplevel())
        if phone_pin is None:
            return
        admin_pin = simpledialog.askstring("PIN-код", "Введите админский PIN-код:",
                                           show='*', parent=self.frame.winfo_toplevel())
        if not admin_pin:
            return
        try:
            self.service.set_phone_pin(emp_id, phone_pin, admin_pin)
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
            return
        self.refresh_employees()
        messagebox.showinfo("ПИН для телефона",
                            f"{'ПИН задан' if phone_pin.strip() else 'ПИН снят'}: {title}.\n"
                            "На телефоне он заработает после ближайшего обмена — через минуту-две.")

    def toggle_salary_visible(self):
        from services.settings_service import SettingsService

        wanted = self.salary_visible_var.get()
        settings = SettingsService(self.db)
        admin_pin = simpledialog.askstring("PIN-код", "Введите админский PIN-код:",
                                           show='*', parent=self.frame.winfo_toplevel())
        from services.auth_service import AuthService
        if not admin_pin or not AuthService(self.db).verify_pin(admin_pin):
            if admin_pin:
                messagebox.showerror("Ошибка", "Неверный PIN-код")
            self.salary_visible_var.set(not wanted)
            return
        settings.set('master_salary_visible', '1' if wanted else '0')
        try:
            from services import sync_nudge
            sync_nudge.request('заработок мастеров в телефоне')
        except Exception:
            pass

    def fill_role_box(self):
        """Категории в выпадающем списке при создании сотрудника."""
        from services.employee_role_service import EmployeeRoleService
        try:
            roles = EmployeeRoleService(self.db).roles()
        except Exception as e:
            self.db.rollback()
            log.error(f"Не удалось прочитать категории: {e}")
            roles = []
        self._role_ids = {role.title: role.id for role in roles}
        self._admin_role_ids = {role.id for role in roles if role.is_admin}
        titles = list(self._role_ids) or ['Мастер']
        self.employee_role_box.configure(values=titles)
        if self.employee_role_box.get() not in titles:
            self.employee_role_box.set(titles[0])

    def change_role(self):
        """Сменить категорию выбранного сотрудника."""
        from services.employee_role_service import EmployeeRoleService

        selected = self.employees_tree.selection()
        if not selected:
            messagebox.showwarning("Предупреждение", "Выберите сотрудника")
            return
        emp_id = int(self.employees_tree.item(selected[0])['values'][0])

        roles_service = EmployeeRoleService(self.db)
        employee = next((e for e in self.service.get_all_employees()
                         if e.id == emp_id), None)
        roles = roles_service.roles()

        dialog = tk.Toplevel(self.frame)
        dialog.title("Категория сотрудника")
        dialog.configure(bg=styles.COLORS['bg_card'])
        dialog.resizable(False, False)
        dialog.transient(self.frame.winfo_toplevel())

        body = ttk.Frame(dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=20, pady=16)
        title = employee.title if employee else f"№{emp_id}"
        styles.create_label(body, f"Категория: {title}",
                            'CardHeading.TLabel').pack(anchor='w', pady=(0, 10))

        current = employee.role_id if employee else None
        chosen = tk.StringVar(value='' if current is None else str(current))
        for role in roles:
            excluded = sorted(role.excluded)
            note = (f" — не начисляется: {', '.join(excluded)}"
                    if excluded else " — начисляется со всех услуг")
            if role.can_work_alone is False:
                note += "; один на смене не стоит"
            ttk.Radiobutton(body, text=role.title + note, value=str(role.id),
                            variable=chosen).pack(anchor='w', pady=2)
        if not roles:
            ttk.Label(body, text="Категорий нет. Заведите их в Настройках → "
                                 "Категории мастеров",
                      background=styles.COLORS['bg_card']).pack(anchor='w')

        ttk.Label(body, text="Без категории — начисляется со всех услуг, "
                             "как обычному мастеру.",
                  font=(styles.DEFAULT_FONT, 9),
                  background=styles.COLORS['bg_card'],
                  foreground=styles.COLORS['text_secondary']).pack(
                      anchor='w', pady=(8, 0))

        def save():
            value = chosen.get()
            role_id = int(value) if value else None
            pin = simpledialog.askstring("PIN-код", "Введите админский PIN-код:",
                                         show='*', parent=dialog)
            if not pin:
                return
            try:
                self.service.update_role(emp_id, role_id, pin)
            except ValueError as e:
                messagebox.showerror("Ошибка", str(e), parent=dialog)
                return
            dialog.destroy()
            self.refresh_employees()

        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(fill='x', pady=(14, 0))
        styles.create_button(buttons, "Сохранить", save,
                             'Primary.TButton').pack(side='left')
        styles.create_button(buttons, "Отмена", dialog.destroy,
                             'Secondary.TButton').pack(side='left', padx=(6, 0))
        dialog.bind('<Escape>', lambda e: dialog.destroy())
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.grab_set()
        return dialog

    def change_salary_percent(self):
        selected = self.employees_tree.selection()
        if not selected:
            messagebox.showwarning("Предупреждение", "Выберите сотрудника")
            return
        
        emp_id = int(self.employees_tree.item(selected[0])['values'][0])
        
        # Мойка включена — у сотрудника две ставки: шиномонтажа и мойки.
        # Администратору — ещё своя, со всего наряда
        from services import directions
        from services.employee_role_service import EmployeeRoleService
        employee = self.db.query(Employee).get(emp_id)
        choices = [(d, directions.TITLES[d]) for d in directions.enabled(self.db)]
        if employee is not None and EmployeeRoleService(self.db).is_admin(employee):
            choices.append(('admin', 'Администратор: % от выручки'))
        if directions.shop_on(self.db) and directions.shop_pay_on(self.db):
            choices.append(('shop', 'Магазин: с продаж'))
        # Один вариант — его и меняем: на «только мойке» раньше молча
        # менялась ставка шиномонтажа (проверка 15.11.2026)
        direction = choices[0][0]
        if len(choices) > 1:
            from ui.order_screen.directions import ask_choice
            direction = ask_choice(self.frame, "Ставка", "Какую ставку меняем?", choices)
            if not direction:
                return

        pin = simpledialog.askstring("PIN-код", "Введите админский PIN-код:", show='*')
        if not pin:
            return

        new_percent = simpledialog.askfloat("Новая ставка", "Введите новый процент зарплаты:")
        if new_percent is None:
            return

        try:
            self.service.update_salary_percent(emp_id, new_percent, pin, direction)
            messagebox.showinfo("Успех", f"Ставка обновлена на {new_percent}%")
            self.refresh_employees()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
    
    def start_shift(self):
        try:
            emp_id = int(self.shift_employee_entry.get())
            self.service.start_shift(emp_id)
            messagebox.showinfo("Успех", f"Смена начата для сотрудника {emp_id}")
            self.shift_employee_entry.delete(0, tk.END)
            self.refresh_active_shifts()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
    
    def end_shift(self):
        try:
            emp_id = int(self.shift_employee_entry.get())
            self.service.end_shift(emp_id)
            messagebox.showinfo("Успех", f"Смена закончена для сотрудника {emp_id}")
            self.shift_employee_entry.delete(0, tk.END)
            self.refresh_active_shifts()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
    
    def show_salary(self):
        try:
            emp_id = int(self.salary_employee_entry.get())
            date_from = datetime.strptime(self.date_from_entry.get(), '%d.%m.%Y')
            date_to = datetime.strptime(self.date_to_entry.get(), '%d.%m.%Y') + timedelta(days=1) - timedelta(seconds=1)
            
            transactions = self.service.get_salary_report(emp_id, date_from, date_to)
            
            for item in self.salary_tree.get_children():
                self.salary_tree.delete(item)
            
            # Группируем по рабочим дням: день — это смена, где оплатили
            # наряд (решение владельца 27.10.2026)
            from services import workday
            opened = {}
            daily_data = {}
            for trans in transactions:
                order = trans.work_order
                shift_id = getattr(order, 'shift_id', None)
                if shift_id is not None and shift_id not in opened:
                    from models import Shift
                    shift = self.db.query(Shift).get(shift_id)
                    opened[shift_id] = (as_naive(shift.start_time).date()
                                        if shift is not None and shift.start_time else None)
                date_key = (opened.get(shift_id) if shift_id is not None else None)                     or as_naive(getattr(order, 'paid_at', None) or trans.transaction_date).date()
                if date_key not in daily_data:
                    daily_data[date_key] = {'count': 0, 'total': 0}
                daily_data[date_key]['count'] += 1
                daily_data[date_key]['total'] += trans.amount
            
            # Сортируем по дате и добавляем в таблицу
            total = 0
            for date_key in sorted(daily_data.keys()):
                data = daily_data[date_key]
                self.salary_tree.insert('', 'end', values=(
                    date_key.strftime('%d.%m.%Y'),
                    f"{data['total']:.2f}"
                ))
                total += data['total']
            
            self.total_label.config(text=f"Итого: {total:.2f} руб.")
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
    
    def _percent_text(self, emp):
        from services import directions
        from services.employee_role_service import EmployeeRoleService
        parts = []
        if directions.tire_on(self.db):
            parts.append(f"{emp.salary_percent:.1f}")
        if directions.wash_on(self.db):
            parts.append(f"мойка {emp.wash_percent or 0:.1f}")
        text = ' / '.join(parts)
        if directions.shop_on(self.db) and directions.shop_pay_on(self.db) and emp.shop_percent:
            text += f" / магазин {emp.shop_percent:.1f}"
        if EmployeeRoleService(self.db).is_admin(emp):
            admin = emp.admin_percent or 0
            text += f" / админ {admin:.1f} со всего" if admin else " / админ: ставка не задана"
        return text

    def refresh_employees(self):
        for item in self.employees_tree.get_children():
            self.employees_tree.delete(item)
        if hasattr(self, 'employee_role_box'):
            self.fill_role_box()
        
        from services.employee_role_service import EmployeeRoleService
        roles = EmployeeRoleService(self.db)

        employees = self.service.get_all_employees()
        for emp in employees:
            self.employees_tree.insert('', 'end', values=(
                emp.id,
                emp.name or '',
                roles.role_title(emp),
                self._percent_text(emp),
                ('ПИН есть' if getattr(emp, 'phone_pin_hash', None) else '—')
                + (' · партнёры' if getattr(emp, 'can_partners', False) else ''),
                emp.created_at.strftime('%d.%m.%Y')
            ))
    
    def toggle_partners(self):
        """Согласует с партнёрами: переписка, цена, отказ — в кабинете на телефоне."""
        selected = self.employees_tree.selection()
        if not selected:
            messagebox.showwarning("Партнёры", "Выберите сотрудника в списке")
            return
        from models import Employee
        emp_id = int(self.employees_tree.item(selected[0])['values'][0])
        employee = self.db.query(Employee).get(emp_id)
        if employee is None:
            return
        on = not bool(employee.can_partners)
        question = (f"{employee.title}: согласовывать работы с партнёрами?\n\n"
                    "В кабинете на телефоне появится вкладка «Партнёры»: переписка с партнёром, "
                    "его цена, «готово», цена клиенту." if on
                    else f"{employee.title}: больше не согласовывает с партнёрами?")
        if not messagebox.askyesno("Партнёры", question):
            return
        employee.can_partners = on
        self.db.commit()
        try:
            from services import sync_nudge
            sync_nudge.request('кто согласует с партнёрами')
        except Exception:
            pass
        self.refresh_employees()

    def refresh_active_shifts(self):
        self.active_shifts_list.delete(0, tk.END)
        shifts = self.service.get_active_shifts()
        for shift in shifts:
            self.active_shifts_list.insert(tk.END, f"Сотрудник {shift.employee_id} с {shift.start_time.strftime('%H:%M')}")
    
    def update_shift_status(self):
        """Обновляет отображение статуса смены"""
        current_shift = self.shift_service.get_current_shift()
        
        if current_shift:
            # Смена открыта
            start_time = as_naive(current_shift.start_time)
            # Используем московское время
            current_time = as_naive(get_moscow_time())
            duration = current_time - start_time
            hours = int(duration.total_seconds() // 3600)
            minutes = int((duration.total_seconds() % 3600) // 60)
            
            from services.live_queue_service import LiveQueueService
            posts_text = ('' if LiveQueueService(self.db).no_posts()
                          else f" · постов: {current_shift.open_posts}")
            status_text = (f"Смена открыта: {start_time.strftime('%d.%m.%Y %H:%M')} "
                           f"(работает {hours}ч {minutes}м){posts_text}")
            
            self.shift_status_label.config(text=status_text)
            self.shift_status_frame.config(bg='#10b981')
            self.shift_status_label.config(bg='#10b981')
            self.shift_status_frame.pack(side='left', padx=(0, 10))
            
            # Показываем кнопку закрытия, скрываем кнопку открытия
            self.open_shift_btn.pack_forget()
            self.close_shift_btn.pack(side='left')
            
            # Разблокируем регистрацию сотрудников
            self.shift_employee_entry.config(state='normal')
            self.start_shift_btn.config(state='normal')
            self.end_shift_btn.config(state='normal')
        else:
            # Смена закрыта
            status_text = "Смена не открыта"
            
            self.shift_status_label.config(text=status_text)
            self.shift_status_frame.config(bg='#dc2626')
            self.shift_status_label.config(bg='#dc2626')
            self.shift_status_frame.pack(side='left', padx=(0, 10))
            
            # Показываем кнопку открытия, скрываем кнопку закрытия
            self.close_shift_btn.pack_forget()
            self.open_shift_btn.pack(side='left')
            
            # Блокируем регистрацию сотрудников
            self.shift_employee_entry.config(state='disabled')
            self.start_shift_btn.config(state='disabled')
            self.end_shift_btn.config(state='disabled')
    
    def open_shift(self):
        """Открывает новую смену, спросив число работающих постов"""
        from services.settings_service import SettingsService

        try:
            default_posts = SettingsService(self.db).get_int('default_posts')
        except Exception:
            default_posts = 2

        # Сколько постов работает сегодня — от этого зависит расчёт
        # очереди. Без постов (базовый режим) не спрашиваем: машину
        # принимают мастера, постов нет (решение владельца 28.10.2026)
        from services.live_queue_service import LiveQueueService
        no_posts = LiveQueueService(self.db).no_posts()
        if no_posts:
            posts = default_posts
        else:
            posts = simpledialog.askinteger(
                "Открытие смены",
                "Сколько постов работает в эту смену?",
                initialvalue=default_posts, minvalue=1, maxvalue=20,
                parent=self.frame
            )
            if posts is None:
                return  # передумали открывать смену

        # Касса: сколько наличных фактически (docs/cash.md)
        from ui.cash_tab import ask_start
        from services.cash_service import money
        cash_start = ask_start(self.frame, self.db)
        if cash_start is None:
            return

        try:
            shift = self.shift_service.open_shift(open_posts=posts, cash_start=cash_start)
            messagebox.showinfo(
                "Успех",
                f"Смена #{shift.id} открыта\n"
                f"Время: {shift.start_time.strftime('%d.%m.%Y %H:%M')}\n"
                + ("" if no_posts else f"Открыто постов: {shift.open_posts}\n")
                + f"В кассе: {money(cash_start)}")
            self.update_shift_status()
            self.refresh_employees()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось открыть смену: {str(e)}")
    
    def view_shift_salaries(self):
        """Показывает зарплату всех сотрудников за текущую смену"""
        current_shift = self.shift_service.get_current_shift()
        
        if not current_shift:
            messagebox.showinfo("Информация", "Нет открытой смены")
            return
        
        # Получаем данные о зарплате сотрудников
        employees_salary = self.shift_service.get_shift_salary_details(current_shift.id)
        total_salary = sum(data['salary'] for data in employees_salary.values())
        
        # Создаём диалог
        dialog = tk.Toplevel(self.frame)
        dialog.title("Зарплата за текущую смену")
        # Шире, чем раньше: в разборе теперь бывает «не начисляется: …»
        dialog.geometry("640x540")
        dialog.configure(bg=styles.COLORS['bg'])
        styles.center_window(dialog, self.frame.winfo_toplevel())
        dialog.transient(self.frame.winfo_toplevel())
        dialog.grab_set()
        
        # Основной контейнер
        main_frame = tk.Frame(dialog, bg='white', padx=30, pady=25)
        main_frame.pack(fill='both', expand=True, padx=2, pady=2)
        
        # Заголовок
        title = tk.Label(main_frame, text="Зарплата за смену",                         font=(styles.DEFAULT_FONT, 14, 'bold'), 
                        fg='#1e293b', bg='white')
        title.pack(pady=(0, 20))
        
        # Разделитель
        separator1 = ttk.Separator(main_frame, orient='horizontal')
        separator1.pack(fill='x', pady=(0, 15))
        
        # Информация о смене
        start_time = as_naive(current_shift.start_time)
        current_time = as_naive(get_moscow_time())
        duration = current_time - start_time
        hours = int(duration.total_seconds() // 3600)
        minutes = int((duration.total_seconds() % 3600) // 60)
        
        shift_text = (f"Смена: {start_time.strftime('%d.%m.%Y %H:%M')}\n"
                     f"Работает: {hours}ч {minutes}м")
        
        shift_label = tk.Label(main_frame, text=shift_text, 
                              font=(styles.DEFAULT_FONT, 11), 
                              fg='#1e293b', bg='white', justify='left')
        shift_label.pack(anchor='w', pady=(0, 15))
        
        # Разделитель
        separator2 = ttk.Separator(main_frame, orient='horizontal')
        separator2.pack(fill='x', pady=(0, 15))
        
        # Начисления
        salaries_label = tk.Label(main_frame, text="Начислено по сотрудникам:", 
                                 font=(styles.DEFAULT_FONT, 11, 'bold'), 
                                 fg='#1e293b', bg='white')
        salaries_label.pack(anchor='w', pady=(0, 10))
        
        # Список сотрудников с зарплатой
        employees_frame = tk.Frame(main_frame, bg='white')
        employees_frame.pack(fill='both', expand=True, pady=(0, 15))
        
        if employees_salary:
            for emp_id, data in employees_salary.items():
                employee = data['employee']
                salary = data['salary']
                orders = data.get('orders') or []

                # Имя показываем здесь и в закрытии смены: это разговор
                # о деньгах человека. В нарядах и чеках он остаётся номером
                count = f" — нарядов: {len(orders)}" if orders else ''
                emp_text = (f"• {employee.title}{count}"
                            f"    {salary:,.0f} руб.".replace(',', ' '))
                emp_label = tk.Label(employees_frame, text=emp_text,
                                    font=(styles.DEFAULT_FONT, 10, 'bold'),
                                    fg='#1e293b', bg='white', anchor='w')
                emp_label.pack(anchor='w', pady=(6, 2))

                # Разбор: номер наряда, машина, начислено. Тот же вид,
                # что на дашборде, — иначе мастер придёт спорить о разнице
                for row in orders:
                    plate = row['license_plate'] or '—'
                    line = (f"      №{row['order_id']}   {plate}"
                            f"   {row['amount']:,.0f} руб.".replace(',', ' '))
                    if row.get('skipped'):
                        line += ("   · не начисляется: "
                                 + ', '.join(row['skipped']))
                    tk.Label(employees_frame, text=line,
                             font=(styles.DEFAULT_FONT, 9),
                             fg='#64748b', bg='white', anchor='w').pack(anchor='w')
        else:
            no_emp_label = tk.Label(employees_frame, text="Пока нет начислений за эту смену", 
                                   font=(styles.DEFAULT_FONT, 10), 
                                   fg='#94a3b8', bg='white')
            no_emp_label.pack(anchor='w')
        
        # Разделитель
        separator3 = ttk.Separator(main_frame, orient='horizontal')
        separator3.pack(fill='x', pady=(0, 15))
        
        # Итого
        total_text = f"Всего начислено: {total_salary:,.0f} руб.".replace(',', ' ')
        total_label = tk.Label(main_frame, text=total_text, 
                              font=(styles.DEFAULT_FONT, 12, 'bold'), 
                              fg='#2563eb', bg='white')
        total_label.pack(pady=(0, 20))
        
        # Кнопка OK
        ok_btn = styles.create_button(main_frame, "Закрыть", dialog.destroy, 'Primary.TButton')
        ok_btn.pack()
    
    def close_shift(self):
        """Закрывает текущую смену и показывает информационное окно"""
        current_shift = self.shift_service.get_current_shift()
        
        if not current_shift:
            messagebox.showerror("Ошибка", "Нет открытой смены")
            return
        
        # Подтверждение. Неоплаченные наряды не теряются: останутся
        # открытыми и попадут в ту смену, в которой их пробьют
        question = "Вы действительно хотите закрыть текущую смену?"
        try:
            from services.order_service import OrderService
            unpaid = len(OrderService(self.db).unpaid_orders())
        except Exception:
            self.db.rollback()
            unpaid = 0
        if unpaid:
            question += (f"\n\nНеоплаченных нарядов: {unpaid}. Они останутся открытыми "
                         f"и попадут в ту смену, в которой их пробьют.")
        confirm = messagebox.askyesno(
            "Подтверждение", 
            question,
            icon='question'
        )
        
        if not confirm:
            return

        # Пересчёт кассы обязателен: без него смену не закрыть
        from ui.cash_tab import CountDialog
        counting = CountDialog(self.frame, self.db, current_shift)
        self.frame.wait_window(counting.dialog)
        if not counting.ok:
            return

        try:
            # Закрываем смену
            result = self.shift_service.close_shift(current_shift.id)

            # Сводка по смене уходит владельцу в Telegram.
            # Отправка идёт в фоне: сбой связи не должен мешать закрытию.
            try:
                from services.shift_report_service import ShiftReportService
                self.db.refresh(current_shift)
                ShiftReportService(self.db).send_summary(current_shift)
            except Exception as e:
                log.error(f"Сводку по смене отправить не удалось: {e}")

            # Смена закрыта — копия базы на сервер, всегда
            try:
                from config import get_db_file_path
                from services import cloud_backup
                cloud_backup.upload_in_background(get_db_file_path(), force=True)
            except Exception as e:
                log.error(f"Копия базы на сервер не запущена: {e}")

            # Формируем информационное окно
            dialog = tk.Toplevel(self.frame)
            dialog.title("Смена закрыта")
            dialog.geometry("450x400")
            dialog.configure(bg='white')
            styles.center_window(dialog, self.frame.winfo_toplevel())
            dialog.transient(self.frame.winfo_toplevel())
            dialog.grab_set()
            
            # Основной контейнер
            main_frame = ttk.Frame(dialog, style='White.TFrame')
            main_frame.pack(fill='both', expand=True, padx=30, pady=20)
            
            # Заголовок
            title_label = tk.Label(main_frame, text="✓ Смена закрыта успешно!", 
                                  font=(styles.DEFAULT_FONT, 14, 'bold'), 
                                  fg='#10b981', bg='white')
            title_label.pack(pady=(0, 20))
            
            # Разделитель
            separator1 = ttk.Separator(main_frame, orient='horizontal')
            separator1.pack(fill='x', pady=(0, 15))
            
            # Информация о периоде
            shift = result['shift']
            duration_hours = result['duration_hours']
            hours = int(duration_hours)
            minutes = int((duration_hours - hours) * 60)
            
            period_text = (f"Период: {shift.start_time.strftime('%d.%m.%Y %H:%M')} - \n"
                          f"{shift.end_time.strftime('%d.%m.%Y %H:%M')} ({hours}ч {minutes}м)")
            
            period_label = tk.Label(main_frame, text=period_text, 
                                   font=(styles.DEFAULT_FONT, 11), 
                                   fg='#1e293b', bg='white', justify='left')
            period_label.pack(anchor='w', pady=(0, 15))
            
            # Разделитель
            separator2 = ttk.Separator(main_frame, orient='horizontal')
            separator2.pack(fill='x', pady=(0, 15))
            
            # Начисления
            salaries_label = tk.Label(main_frame, text="Начислено зарплаты:", 
                                     font=(styles.DEFAULT_FONT, 11, 'bold'), 
                                     fg='#1e293b', bg='white')
            salaries_label.pack(anchor='w', pady=(0, 10))
            
            # Список сотрудников с зарплатой
            employees_frame = tk.Frame(main_frame, bg='white')
            employees_frame.pack(fill='both', expand=True, pady=(0, 15))
            
            employees_data = result['employees']
            for emp_id, data in employees_data.items():
                employee = data['employee']
                salary = data['salary']
                orders = data.get('orders') or []

                count = f" — нарядов: {len(orders)}" if orders else ''
                emp_text = (f"• {employee.title}{count}"
                            f"    {salary:,.0f} руб.".replace(',', ' '))
                emp_label = tk.Label(employees_frame, text=emp_text,
                                    font=(styles.DEFAULT_FONT, 10, 'bold'),
                                    fg='#1e293b', bg='white', anchor='w')
                emp_label.pack(anchor='w', pady=(6, 2))

                for row in orders:
                    plate = row['license_plate'] or '—'
                    line = (f"      №{row['order_id']}   {plate}"
                            f"   {row['amount']:,.0f} руб.".replace(',', ' '))
                    if row.get('skipped'):
                        line += ("   · не начисляется: "
                                 + ', '.join(row['skipped']))
                    tk.Label(employees_frame, text=line,
                             font=(styles.DEFAULT_FONT, 9),
                             fg='#64748b', bg='white', anchor='w').pack(anchor='w')
            
            if not employees_data:
                no_emp_label = tk.Label(employees_frame, text="Нет начислений", 
                                       font=(styles.DEFAULT_FONT, 10), 
                                       fg='#94a3b8', bg='white')
                no_emp_label.pack(anchor='w')
            
            # Разделитель
            separator3 = ttk.Separator(main_frame, orient='horizontal')
            separator3.pack(fill='x', pady=(0, 15))
            
            # Итого
            total_salary = result['total_salary']
            total_text = f"Всего начислено: {total_salary:,.0f} руб.".replace(',', ' ')
            total_label = tk.Label(main_frame, text=total_text, 
                                  font=(styles.DEFAULT_FONT, 12, 'bold'), 
                                  fg='#2563eb', bg='white')
            total_label.pack(pady=(0, 20))
            
            # Кнопка OK
            ok_btn = styles.create_button(main_frame, "OK", dialog.destroy, 'Primary.TButton')
            ok_btn.pack()
            
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не удалось закрыть смену: {str(e)}")
        finally:
            # Всегда обновляем интерфейс, даже при ошибке
            self.update_shift_status()
            self.refresh_employees()
