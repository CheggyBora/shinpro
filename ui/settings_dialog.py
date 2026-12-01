"""
Окно настроек программы.

Открывается из прайс-листа, то есть уже под PIN-кодом: здесь задаются
вещи, влияющие на деньги, на печатные документы и на то, куда уходят
отчёты.

Разделов стало много, поэтому содержимое прокручивается, а кнопки
«Сохранить» и «Закрыть» закреплены снизу и всегда на виду.
"""
import os
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from services import TelegramService, TelegramError, Recipient
from services.settings_service import SettingsService
from services.export_service import get_default_exports_dir
from services.label_service import LABEL_SIZES
from services.company_service import COMPANY_FIELDS
import styles


def _looks_like_time(value):
    """«07:00» или «24:00». Полночь пишем как 24:00 — так понятнее, что
    это конец дня, а не его начало."""
    try:
        hours, minutes = [int(part) for part in str(value).split(':')]
    except (ValueError, AttributeError):
        return False
    if hours == 24:
        return minutes == 0
    return 0 <= hours <= 23 and 0 <= minutes <= 59


def _minutes_of(value):
    """«07:00» в минуты от полуночи. «24:00» — конец суток, 1440."""
    hours, minutes = [int(part) for part in str(value).split(':')]
    return hours * 60 + minutes


def _looks_like_day_month(value):
    """
    «01.10» — день и месяц без года.

    Год не спрашиваем: напоминание о перекидке повторяется каждый год, и
    заставлять приёмщика раз в год лезть в настройки — верный способ
    получить сезон без напоминаний.
    """
    try:
        day, month = [int(part) for part in str(value).split('.')]
    except (ValueError, AttributeError):
        return False

    if not 1 <= month <= 12:
        return False

    # 31 число есть не в каждом месяце, но тридцатое — везде, кроме
    # февраля. Для напоминания о сезоне такая точность излишня:
    # проверяем грубо, а невозможную дату просто пропустим при рассылке
    return 1 <= day <= 31


def _no_posts(db):
    from services.live_queue_service import LiveQueueService
    return LiveQueueService(db).no_posts()


def open_settings(parent, db):
    """Открыть окно настроек. Возвращает окно."""
    return SettingsDialog(parent, db).dialog


class SettingsDialog:
    def __init__(self, parent, db, host=None, on_lock=None):
        """
        Настройки программы.

        host — рамка, в которую встроиться. Без него открывается своим
        окном, как раньше. Встроенные настройки нужны разделу в главном
        меню: окно поверх окна читается хуже, а настроек стало много.
        """
        self.db = db
        self.settings = SettingsService(db)
        self.telegram = TelegramService(db)
        self.embedded = host is not None

        # Поля собираются из разных разделов в общие словари: сохранение
        # читает их все сразу. Заводим здесь, а не в том разделе, который
        # строится первым, — порядок разделов менялся уже дважды
        self.numeric_fields = {}
        self.time_fields = {}
        self.text_fields = {}
        # Ключ поля → (раздел, подпись): чтобы сказать, что именно не
        # сохранилось и где это искать
        self.field_info = {}
        self._building = None

        if self.embedded:
            # Окно верхнего уровня всё равно нужно: к нему привязываются
            # вложенные диалоги — выбор папки, ввод числа, вопросы
            self.dialog = host.winfo_toplevel()
            outer = ttk.Frame(host, style='White.TFrame')
            outer.pack(fill='both', expand=True)
        else:
            self.dialog = tk.Toplevel(parent)
            self.dialog.title("Настройки")
            self.dialog.geometry("860x760")
            self.dialog.configure(bg=styles.COLORS['bg'])
            self.dialog.transient(parent.winfo_toplevel())
            self.dialog.grab_set()
            styles.center_window(self.dialog, parent.winfo_toplevel())

            outer = ttk.Frame(self.dialog, style='White.TFrame')
            outer.pack(fill='both', expand=True)

        heading = ttk.Frame(outer, style='White.TFrame')
        heading.pack(fill='x', padx=22, pady=(14, 4))
        styles.create_label(heading, "Настройки", 'CardHeading.TLabel').pack(side='left')
        if on_lock is not None:
            styles.create_button(heading, "Закрыть доступ", on_lock,
                                 'Secondary.TButton').pack(side='right')

        # Две группы: как работает эта точка — и программа со связью
        # (решение владельца 29.10.2026). Восемнадцать кнопок в столбик не
        # влезали в экран 1366×768: нижние — «SMS и звонки», «Telegram»,
        # «Связь» — уходили за край, и прокрутить их было нельзя
        self._build_sections(outer, [
            ('Эта точка', [
                ('Что работает', 'Шиномонтаж и мойка, склад, наряд по фото',
                 [self._build_what_works]),
                ('Приём машин', 'Посты и очередь, запись через интернет, мойка',
                 [self._build_live_queue, self._build_booking, self._build_wash]),
                ('Наряды', 'Как ведётся наряд, кнопки услуг, выбор колеса',
                 [self._build_orders, self._build_service_buttons,
                  self._build_wheel_services]),
                ('Мастера и зарплата', 'Кто делит наряд, от чего считается, категории',
                 [self._build_masters, self._build_employee_roles]),
                ('Смена и касса', 'Закрытие смены, посты, статьи ордеров',
                 [self._build_shift, self._build_cash]),
                ('Клиенты и хранение', 'Группы клиентов, хранение шин и сезон',
                 [self._build_client_groups, self._build_storage]),
                ('Календарь', 'Разделы задач: свои, переименовать, скрыть',
                 [self._build_task_sections]),
                ('Контрагенты', 'Поставщики и с кем работаете по задачам',
                 [self._build_counterparties]),
                ('Реквизиты и печать', 'Реквизиты, печать, папка для отчётов',
                 [self._build_company, self._build_printing, self._build_export_folder]),
            ]),
            ('Программа и связь', [
                ('Связь с сервером', 'Подключение по коду, дашборд и сайт записи',
                 [self._build_sync]),
                ('Telegram', 'Бот, кому какие сообщения',
                 [self._build_telegram]),
                ('Вход по звонку', 'Подтверждение номера в дашборде и на сайте записи',
                 [self._build_verify]),
            ]),
        ])

        # --- Кнопки: закреплены снизу, не уезжают вместе с содержимым ---
        buttons = ttk.Frame(outer, style='White.TFrame')
        buttons.pack(fill='x', padx=22, pady=(10, 18))
        styles.create_button(buttons, "Сохранить", self.save,
                             'Primary.TButton').pack(
            side='left', fill='x', expand=True, padx=(0, 6))

        # Встроенным настройкам закрываться некуда — это целый раздел,
        # а не окно поверх работы
        if not self.embedded:
            styles.create_button(buttons, "Закрыть", self.dialog.destroy,
                                 'Secondary.TButton').pack(
                side='left', fill='x', expand=True, padx=(6, 0))

    # ------------------------------------------------------------------
    # Каркас
    # ------------------------------------------------------------------

    def _build_sections(self, parent, groups):
        """
        Слева — список разделов по группам, справа — выбранный раздел.

        Список сам прокручивается: на маленьком экране он не должен уходить
        за край. Все разделы строятся сразу, а не по нажатию: в них лежат
        поля, которые читает сохранение, и строить их лениво значило бы
        сохранять только то, куда человек успел заглянуть.
        """
        body = ttk.Frame(parent, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=22, pady=(4, 0))

        side_holder = tk.Frame(body, bg=styles.COLORS['bg'], width=230)
        side_holder.pack(side='left', fill='y')
        side_holder.pack_propagate(False)
        side_canvas = tk.Canvas(side_holder, bg=styles.COLORS['bg'], highlightthickness=0, bd=0)
        side_canvas.pack(fill='both', expand=True)
        side = tk.Frame(side_canvas, bg=styles.COLORS['bg'])
        side_window = side_canvas.create_window((0, 0), window=side, anchor='nw')
        side.bind('<Configure>', lambda e: side_canvas.configure(
            scrollregion=side_canvas.bbox('all')))
        side_canvas.bind('<Configure>', lambda e: side_canvas.itemconfigure(
            side_window, width=e.width))

        def side_wheel(event):
            if side.winfo_height() > side_canvas.winfo_height():
                side_canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')
        side_holder.bind('<Enter>', lambda e: self.dialog.bind_all('<MouseWheel>', side_wheel))
        side_holder.bind('<Leave>', lambda e: self.dialog.unbind_all('<MouseWheel>'))

        holder = ttk.Frame(body, style='White.TFrame')
        holder.pack(side='left', fill='both', expand=True, padx=(16, 0))

        self._pages = {}
        self._page_builds = {}
        self._buttons = {}

        def paint(title, chosen):
            item, mark, label = self._buttons[title]
            bg = styles.COLORS['bg_card'] if chosen else styles.COLORS['bg']
            for widget in (item, label):
                widget.configure(bg=bg)
            mark.configure(bg=styles.COLORS['primary'] if chosen else bg)
            label.configure(fg=styles.COLORS['primary'] if chosen else styles.COLORS['text'],
                            font=(styles.DEFAULT_FONT, 10, 'bold' if chosen else 'normal'))

        def open_section(title):
            for name, page in self._pages.items():
                page.pack_forget()
                paint(name, name == title)
            self._pages[title].pack(fill='both', expand=True)

        self.open_section = open_section
        first = None
        for group, sections in groups:
            tk.Label(side, text=group.upper(), bg=styles.COLORS['bg'], anchor='w',
                     fg=styles.COLORS['text_secondary'],
                     font=(styles.DEFAULT_FONT, 8, 'bold')).pack(
                fill='x', padx=(10, 0), pady=(10 if first else 2, 4))
            for title, about, builders in sections:
                page = self._scrollable_body(holder)
                self._pages[title] = page.master.master
                # Заголовок раздела и одна строка — что здесь лежит
                tk.Label(page, text=title, bg=styles.COLORS['bg_card'], fg=styles.COLORS['text'],
                         font=(styles.DEFAULT_FONT, 15, 'bold')).pack(anchor='w', pady=(4, 0))
                ttk.Label(page, text=about, font=(styles.DEFAULT_FONT, 9),
                          background=styles.COLORS['bg_card'],
                          foreground=styles.COLORS['text_secondary']).pack(anchor='w', pady=(0, 2))
                self._building = title
                for build in builders:
                    build(page)
                self._building = None
                self._page_builds[title] = (page, builders)

                item = tk.Frame(side, bg=styles.COLORS['bg'], cursor='hand2')
                item.pack(fill='x', pady=1)
                mark = tk.Frame(item, width=4, bg=styles.COLORS['bg'])
                mark.pack(side='left', fill='y')
                # Пояснение — в заголовке раздела, а в списке только имя:
                # с подписями список снова не влезал в экран
                label = tk.Label(item, text=title, anchor='w', bg=styles.COLORS['bg'],
                                 fg=styles.COLORS['text'], font=(styles.DEFAULT_FONT, 10),
                                 padx=10, pady=6)
                label.pack(fill='x')
                for widget in (item, label):
                    widget.bind('<Button-1>', lambda e, t=title: open_section(t))
                self._buttons[title] = (item, mark, label)
                first = first or title

        open_section(first)

    def _scrollable_body(self, parent):
        """Прокручиваемая область: разделов больше, чем влезает в окно."""
        holder = tk.Frame(parent, bg=styles.COLORS['bg_card'])
        holder.pack(fill='both', expand=True)

        canvas = tk.Canvas(holder, bg=styles.COLORS['bg_card'],
                           highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(holder, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True, padx=(0, 8))

        body = ttk.Frame(canvas, style='White.TFrame')
        window = canvas.create_window((0, 0), window=body, anchor='nw')

        def on_body_resize(event):
            canvas.configure(scrollregion=canvas.bbox('all'))

        def on_canvas_resize(event):
            # Содержимое тянем по ширине окна, иначе поля обрезаются
            canvas.itemconfigure(window, width=event.width)

        body.bind('<Configure>', on_body_resize)
        canvas.bind('<Configure>', on_canvas_resize)

        def on_wheel(event):
            canvas.yview_scroll(-1 if event.delta > 0 else 1, 'units')

        # Колесо привязываем на время, пока мышь над этим разделом.
        # Привязка ко всему окну работала, пока раздел был один; теперь
        # их десять, и колесо крутило бы все сразу — включая невидимые
        def grab_wheel(event):
            self.dialog.bind_all('<MouseWheel>', on_wheel)

        def release_wheel(event):
            self.dialog.unbind_all('<MouseWheel>')

        holder.bind('<Enter>', grab_wheel)
        holder.bind('<Leave>', release_wheel)
        self.dialog.bind('<Destroy>',
                         lambda e: self.dialog.unbind_all('<MouseWheel>'))

        return body

    def _section(self, parent, title):
        ttk.Separator(parent, orient='horizontal').pack(fill='x', pady=(10, 10))
        styles.create_label(parent, title, 'CardHeading.TLabel').pack(anchor='w', pady=(0, 8))

    def _hint(self, parent, text):
        ttk.Label(parent, text=text,
                  font=(styles.DEFAULT_FONT, 9),
                  background=styles.COLORS['bg_card'],
                  foreground=styles.COLORS['text_secondary'],
                  wraplength=600, justify='left').pack(anchor='w', pady=(0, 10))

    # ------------------------------------------------------------------
    # Разделы
    # ------------------------------------------------------------------

    def _build_company(self, content):
        self._section(content, "Реквизиты")
        self._hint(content,
                   "Печатаются в шапке чека и акта хранения. Переехали или "
                   "сменили телефон — поправьте здесь, программу пересобирать "
                   "не нужно. Пустое поле просто не печатается.")

        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(0, 10))
        grid.columnconfigure(1, weight=1)

        self.company_fields = {}
        for row, (key, title) in enumerate(COMPANY_FIELDS):
            styles.create_label(grid, title, 'Card.TLabel').grid(
                row=row, column=0, sticky='w', pady=3, padx=(0, 12))
            entry = styles.create_entry(grid, width=46)
            value = self.settings.get_raw(key)
            if value is None:
                value = self.settings.get(key, '') or ''
            entry.insert(0, value)
            entry.grid(row=row, column=1, sticky='ew', pady=3)
            self.company_fields[key] = entry

    def _build_sync(self, content):
        self._section(content, "Приложение для клиентов")
        self._hint(content,
                   "Пока выключено, программа работает сама по себе — как "
                   "и раньше, интернет ей не нужен.\n\n"
                   "После включения записи переезжают на сервер: их меняют "
                   "и приёмщик, и клиент из приложения, поэтому храниться "
                   "они должны в одном месте. Без интернета записать будет "
                   "нельзя — только посмотреть уже записанных. Наряды, "
                   "оплата, зарплата и печать чеков интернета не касаются "
                   "никогда.")

        from services.sync_service import SyncService
        self.sync = SyncService(self.db)

        self.sync_var = tk.BooleanVar(value=self.settings.get('sync_enabled', '0') == '1')
        ttk.Checkbutton(content, text="Обмениваться с сервером приложения",
                        variable=self.sync_var).pack(anchor='w', pady=(0, 8))

        styles.create_label(content, "Адрес сервера:",
                            'Card.TLabel').pack(anchor='w', pady=(0, 4))
        self.sync_url = styles.create_entry(content, width=52)
        self.sync_url.insert(0, self.sync.get_url())
        self.sync_url.pack(fill='x', pady=(0, 8))

        styles.create_label(content, "Ключ обмена:",
                            'Card.TLabel').pack(anchor='w', pady=(0, 4))
        self.sync_key = styles.create_entry(content, width=52)
        self.sync_key.insert(0, self.sync.get_key())
        self.sync_key.pack(fill='x', pady=(0, 8))

        sync_row = ttk.Frame(content, style='White.TFrame')
        sync_row.pack(fill='x', pady=(0, 6))
        # Код из 8 цифр вместо адреса с ключом: его выдают в дашборде,
        # ключ программа получает сама
        styles.create_button(sync_row, "Подключить по коду…", self.connect_by_code,
                             'Primary.TButton').pack(side='left', padx=(0, 8))
        styles.create_button(sync_row, "Проверить связь", self.test_sync,
                             'Secondary.TButton').pack(side='left')
        styles.create_button(sync_row, "Обменяться сейчас", self.run_sync,
                             'Secondary.TButton').pack(side='left', padx=(8, 0))
        # Компьютер сломался — на новом: код подключения, потом это
        # (решение владельца 13.11.2026)
        styles.create_button(sync_row, "Восстановить с сервера…", self.restore_from_server,
                             'Secondary.TButton').pack(side='left', padx=(8, 0))
        # Обновление программы одной кнопкой (30.11.2026)
        styles.create_button(sync_row, "Обновить программу", self.update_program,
                             'Secondary.TButton').pack(side='left', padx=(8, 0))

        # Тариф (30.11.2026): что сказал сервер при последнем обмене
        from webui.settings_api import _plan
        plan = _plan(self.db)
        if plan is not None:
            text = plan['line']
            if plan['locked']:
                text += "\nНет в тарифе: " + ', '.join(f"{x['title']} ({x['lock'].lower()})" for x in plan['locked'])
            self._hint(content, text + "\nТариф меняет владелец в дашборде, раздел «Тариф».")

        self.sync_status = ttk.Label(sync_row, text="",
                                     font=(styles.DEFAULT_FONT, 9),
                                     background=styles.COLORS['bg_card'],
                                     foreground=styles.COLORS['text_secondary'],
                                     wraplength=380, justify='left')
        self.sync_status.pack(side='left', padx=(12, 0))

        last = self.sync.last_success()
        if last:
            self.sync_status.config(
                text=f"Последний обмен: {last:%d.%m.%Y %H:%M}")

    def _build_verify(self, content):
        """
        Чем клиент подтверждает номер при первом входе в кабинет.

        Ключи здесь, а не на сервере, по одной причине: менять их
        должен владелец, а не тот, у кого есть доступ к серверу по
        SSH. Уезжают обменом вместе с остальными настройками.
        """
        self._section(content, "Подтверждение номера звонком")
        self._hint(content,
                   "Человек видит номер и кнопку «Позвонить». Вызов "
                   "сбрасывается до соединения, номер подтверждается сам — "
                   "вводить нечего, и для клиента звонок бесплатный.\n"
                   "Ключ берётся в личном кабинете flashcall.ru.\n"
                   "SMS мы не используем: пока ключ sms.ru ниже пуст, номер "
                   "подтверждается только звонком — в дашборде, на сайте записи "
                   "и при «Забыли ПИН». Без ключа flashcall.ru войти будет нельзя.")

        self._secret_row(content, 'call_token', "Ключ flashcall.ru:")
        # Ключ раньше просто сохранялся — ошибку узнавали, когда не могли
        # войти. Проверяем пробным звонком (решение владельца 30.10.2026)
        styles.create_button(content, "Проверить ключ пробным звонком", self.check_call_key,
                             'Secondary.TButton').pack(anchor='w', pady=(0, 10))

        self._section(content, "Код в SMS — запасной путь")
        self._hint(content,
                   "Нужен тем, кто не может позвонить: скрытый номер, "
                   "корпоративный тариф с запретом исходящих, роуминг.\n"
                   "Ключ берётся в личном кабинете sms.ru, раздел «API». "
                   "Имя отправителя необязательно и согласовывается у "
                   "провайдера; пусто — придёт с его общего номера.")

        self._secret_row(content, 'sms_key', "Ключ sms.ru:")

        row = ttk.Frame(content, style='White.TFrame')
        row.pack(fill='x', pady=(0, 10))
        styles.create_label(row, "Имя отправителя:", 'Card.TLabel').pack(
            side='left', padx=(0, 10))
        entry = styles.create_entry(row, width=24)
        entry.insert(0, self.settings.get('sms_sender', '') or '')
        entry.pack(side='left')
        self.text_fields['sms_sender'] = entry

        self._hint(content,
                   "Ключи уезжают на сервер при ближайшем обмене. "
                   "Поменяли — через несколько секунд работает новый.")

    def check_call_key(self):
        """Пробный звонок с ключом из поля — даже если его ещё не сохранили."""
        from ui.call_key_check import CallKeyCheck
        token = self.text_fields['call_token'].get().strip()
        if not token:
            messagebox.showinfo("Вход по звонку", "Сначала вставьте ключ flashcall.ru",
                                parent=self.dialog)
            return None
        return CallKeyCheck(self.dialog, token, self.settings.get('company_phone', '') or '',
                            on_confirmed=lambda: self.adopt_call_key(token))

    def adopt_call_key(self, token):
        """
        Пробный звонок прошёл — ключ сохраняем сразу и отдельно от всего
        окна (решение владельца 30.10.2026). Раньше он ждал общего
        «Сохранить», а тот отказывал из-за ошибки в совсем другом
        разделе — и вход по звонку молча не включался.
        """
        try:
            self.settings.set('call_token', token, commit=False)
            self.settings.set('call_provider', 'flashcall', commit=False)
            self.db.commit()
        except Exception as e:
            self.db.rollback()
            return str(e)
        from services import sync_nudge
        sync_nudge.request('ключ звонков')
        return None

    def _secret_row(self, parent, key, title):
        """
        Поле для ключа: показано точками, с кнопкой «Показать».

        Прятать его нужно не от злоумышленника — раздел и так под ПИНом,
        а от случайного взгляда: настройки открывают при людях, а ключ
        это деньги на счету провайдера.
        """
        row = ttk.Frame(parent, style='White.TFrame')
        row.pack(fill='x', pady=(0, 10))

        styles.create_label(row, title, 'Card.TLabel').pack(
            anchor='w', pady=(0, 4))

        line = ttk.Frame(row, style='White.TFrame')
        line.pack(fill='x')

        entry = styles.create_entry(line, width=52)
        entry.insert(0, self.settings.get(key, '') or '')
        entry.configure(show='•')
        entry.pack(side='left', fill='x', expand=True)

        def flip():
            shown = entry.cget('show') == ''
            entry.configure(show='•' if shown else '')
            button.config(text="Показать" if shown else "Скрыть")

        button = styles.create_button(line, "Показать", flip,
                                      'Secondary.TButton')
        button.pack(side='left', padx=(8, 0))

        self.text_fields[key] = entry

    def _build_telegram(self, content):
        """
        Telegram по шагам (решение владельца 30.10.2026): бот → люди → что
        кому → контрагенты. Раньше «Вкл/выкл» у получателя и отдельная
        таблица «кому что» дублировали друг друга, отчёта за смену в
        таблице не было, а контрагенты настраивались совсем в другом месте.
        """
        # Бот один на организацию и живёт на сервере (решение владельца
        # 13.11.2026): токен вписывают в дашборде, сюда он приходит обменом
        self._section(content, "1. Бот")
        org_bot = self.telegram.org_bot()
        self._hint(content,
                   "Бот живёт на сервере: подключают его в дашборде → «Оформление» → "
                   "«Бот в Telegram» (токен от @BotFather). Сюда он приходит при обмене, "
                   "вместе с теми, кто нажал «Старт».")
        token_row = ttk.Frame(content, style='White.TFrame')
        token_row.pack(fill='x', pady=(0, 4))
        styles.create_button(token_row, "Проверить связь" if org_bot else "Обменяться сейчас",
                             self.test_telegram, 'Secondary.TButton').pack(side='left')
        self.telegram_status = ttk.Label(content, text="", font=(styles.DEFAULT_FONT, 9),
                                         background=styles.COLORS['bg_card'],
                                         foreground=styles.COLORS['text_secondary'],
                                         wraplength=620, justify='left')
        self.telegram_status.pack(anchor='w', pady=(0, 8))
        self.telegram_status.config(
            text=(f"✓ Бот @{org_bot} работает на сервере." if org_bot
                  else "Бот ещё не подключён в дашборде."),
            foreground=styles.COLORS['success'] if org_bot else styles.COLORS['text_secondary'])

        self._section(content, "2. Люди — кто нажал «Старт» у бота")
        self._hint(content,
                   "Дайте человеку «Ссылку на бота», он нажмёт «Старт» — и появится здесь "
                   "после «Обновить список». Номера чатов вводить не нужно.")
        self.recipients_tree = ttk.Treeview(content, columns=('name', 'nick', 'gets'),
                                            show='headings', height=5)
        for column, title, width in (('name', 'Кто', 170), ('nick', 'Ник', 120),
                                     ('gets', 'Что получает', 520)):
            self.recipients_tree.heading(column, text=title)
            self.recipients_tree.column(column, width=width)
        self.recipients_tree.pack(fill='x', pady=(0, 6))
        self.recipients_tree.bind('<Double-1>', lambda e: self.edit_recipient())
        self.recipients = self.telegram.get_recipients()

        recipient_buttons = ttk.Frame(content, style='White.TFrame')
        recipient_buttons.pack(fill='x', pady=(0, 8))
        for title, command in (("Обновить список", self.fetch_recipients),
                               ("Ссылка на бота", self.show_bot_link),
                               ("Добавить вручную", self.add_recipient),
                               ("Переименовать", self.edit_recipient),
                               ("Убрать", self.remove_recipient)):
            styles.create_button(recipient_buttons, title, command,
                                 'Secondary.TButton').pack(side='left', padx=(0, 6))

        self._section(content, "3. Что кому отправлять")
        self._hint(content,
                   "Галочка — человек получает это сообщение. Сохраняется сразу.\n"
                   "Задачи из календаря уходят по разделу: задача «Покраска» — тем, кто "
                   "отмечен у «Задачи: Покраска». В самой задаче людей можно поменять — "
                   "блок «Уведомить». Разделы — в «Календаре».\n"
                   "Людям, заведённым в дашборде («Доступ»), отчёты отмечают там же — "
                   "по нику; придут вдобавок к этим.")
        self.routes_frame = ttk.Frame(content, style='White.TFrame')
        self.routes_frame.pack(fill='x', pady=(0, 6))

        digest = ttk.Frame(content, style='White.TFrame')
        digest.pack(fill='x', pady=(4, 6))
        self.digest_var = tk.BooleanVar(value=self.settings.is_on('task_digest_enabled'))
        ttk.Checkbutton(digest, text="Сводка задач: утром в",
                        variable=self.digest_var,
                        command=lambda: self.settings.set(
                            'task_digest_enabled', '1' if self.digest_var.get() else '0')
                        ).pack(side='left')
        self.digest_times = {}
        for key, after in (('task_digest_morning', 'и вечером в'), ('task_digest_evening', '')):
            entry = styles.create_entry(digest, width=6)
            entry.insert(0, self.settings.get(key) or '')
            entry.pack(side='left', padx=(6, 6))
            entry.bind('<FocusOut>', lambda e, k=key, w=entry: self.save_digest_time(k, w))
            entry.bind('<Return>', lambda e, k=key, w=entry: self.save_digest_time(k, w))
            self.digest_times[key] = entry
            if after:
                styles.create_label(digest, after, 'Card.TLabel').pack(side='left')
        styles.create_label(digest, '— кому, отмечено строкой «Сводка задач»',
                            'Card.TLabel').pack(side='left', padx=(4, 0))

        self._section(content, "4. Контрагенты в Telegram")
        self._hint(content,
                   "Задача с контрагентом приходит ему лично. Ник вписывается в "
                   "«Контрагентах»; сам контрагент один раз нажимает «Старт» у бота.")
        self.parties_tree = ttk.Treeview(content, columns=('name', 'nick', 'state'),
                                         show='headings', height=3)
        for column, title, width in (('name', 'Контрагент', 220), ('nick', 'Ник', 150),
                                     ('state', 'Связь', 320)):
            self.parties_tree.heading(column, text=title)
            self.parties_tree.column(column, width=width)
        self.parties_tree.pack(fill='x', pady=(0, 6))
        styles.create_button(content, "Открыть «Контрагенты»",
                             lambda: self.open_section('Контрагенты') if hasattr(self, 'open_section') else None,
                             'Secondary.TButton').pack(anchor='w', pady=(0, 8))
        self._refresh_recipients()

    # --- что кому -------------------------------------------------------

    def _route_rows(self):
        """Строки таблицы «что кому»: (вид, подпись)."""
        from services import telegram_outbox
        from services import task_sections
        from services import directions as _directions
        wash = _directions.wash_on(self.db)
        rows = [('shift', 'Отчёт за смену — как закрыли смену')]
        for section in task_sections.load(self.db):
            if section['hidden'] or (not wash and section['directions'] == ['wash']):
                continue
            rows.append((telegram_outbox.task_kind(section['key']), f"Задачи: {section['title']}"))
        rows += [('storage', telegram_outbox.KINDS['storage']),
                 ('paint', 'Покраска из калькулятора'),
                 ('digest', 'Сводка задач утром и вечером')]
        return rows

    def _people(self):
        return [r for r in self.recipients if r.chat_id]

    def _effective(self, kind):
        """Кто сейчас получает: отчёт за смену — включённые, остальное — по маршруту."""
        from services import telegram_outbox
        if kind == 'shift':
            return {r.chat_id for r in self._people() if r.enabled}
        return {r.chat_id for r in telegram_outbox.recipients(self.db, kind)}

    def _draw_routes(self):
        frame = self.routes_frame
        for child in frame.winfo_children():
            child.destroy()
        people = self._people()
        self.route_vars = {}
        if not people:
            self._hint(frame, "Сначала добавьте людей выше: «Ссылка на бота» → «Старт» → "
                              "«Обновить список».")
            return
        for column, person in enumerate(people, start=1):
            tk.Label(frame, text=person.title, bg=styles.COLORS['bg_card'],
                     fg=styles.COLORS['text_secondary'],
                     font=(styles.DEFAULT_FONT, 9, 'bold')).grid(row=0, column=column, padx=10)
        for row, (kind, title) in enumerate(self._route_rows(), start=1):
            styles.create_label(frame, title, 'Card.TLabel').grid(
                row=row, column=0, sticky='w', pady=2, padx=(0, 12))
            chosen = self._effective(kind)
            for column, person in enumerate(people, start=1):
                var = tk.BooleanVar(value=person.chat_id in chosen)
                self.route_vars[(kind, person.chat_id)] = var
                ttk.Checkbutton(frame, variable=var,
                                command=lambda k=kind: self.save_route(k)).grid(
                    row=row, column=column)

    def save_route(self, kind):
        """Строку сохраняем целиком — какой её видно, так и будет."""
        from services import telegram_outbox
        chosen = [chat for (k, chat), var in self.route_vars.items() if k == kind and var.get()]
        if kind == 'shift':
            # Отчёт за смену — это «включён» у получателя: от него же
            # получают всё, чему своих людей не отметили
            for person in self.recipients:
                person.enabled = person.chat_id in chosen
            self.telegram.save_recipients(self.recipients)
        else:
            telegram_outbox.set_route(self.db, kind, chosen)
        self._refresh_recipients()
        try:
            from services import sync_nudge
            sync_nudge.request('получатели Telegram')
        except Exception:
            pass

    def save_digest_time(self, key, entry):
        from services.calendar_service import clean_time, TaskError
        try:
            value = clean_time(entry.get())
        except TaskError as e:
            messagebox.showerror("Telegram", str(e), parent=self.dialog)
            return
        if value:
            self.settings.set(key, value)
            entry.delete(0, tk.END)
            entry.insert(0, value)

    def _build_export_folder(self, content):
        self._section(content, "Папка для сохранения отчётов")

        folder_row = ttk.Frame(content, style='White.TFrame')
        folder_row.pack(fill='x', pady=(0, 6))

        self.folder_entry = styles.create_entry(folder_row, width=48)
        self._remember('export_folder', 'Папка для сохранения отчётов')
        self.folder_entry.insert(0, self.settings.get('export_folder', '') or '')
        self.folder_entry.pack(side='left', fill='x', expand=True, padx=(0, 8))

        styles.create_button(folder_row, "Выбрать", self.choose_folder,
                             'Secondary.TButton').pack(side='left')

        self._hint(content,
                   f"Если не заполнено, отчёты сохраняются в папку рядом "
                   f"с программой:\n{get_default_exports_dir()}")

    def _build_cash(self, content):
        self._section(content, "Статьи кассовых ордеров")
        self._hint(content,
                   "Из этих списков выбирают статью в приходном и расходном ордере. "
                   "Убранная статья остаётся у уже проведённых ордеров. Выдача "
                   "зарплаты всегда идёт статьёй «Зарплата».")
        from ui.cash_tab import CategoriesEditor
        CategoriesEditor(content, self.db).frame.pack(anchor='w', pady=(4, 8))
        self._hint(content,
                   "При открытии смены вводят, сколько наличных в кассе, при закрытии — "
                   "пересчитывают. Без пересчёта смену из программы не закрыть.")

    def _build_shift(self, content):
        self._section(content, "Автоматическое закрытие смены")

        self.autoclose_var = tk.BooleanVar(
            value=self.settings.get('shift_autoclose_enabled', '1') == '1')
        ttk.Checkbutton(content, text="Закрывать забытую смену автоматически",
                        variable=self.autoclose_var).pack(anchor='w', pady=(0, 8))

        time_row = ttk.Frame(content, style='White.TFrame')
        time_row.pack(fill='x', pady=(0, 8))
        styles.create_label(time_row, "Время закрытия:", 'Card.TLabel').pack(side='left', padx=(0, 10))

        self.autoclose_time = tk.StringVar(
            value=self.settings.get('shift_autoclose_time', '09:05'))
        ttk.Combobox(time_row, textvariable=self.autoclose_time, width=8,
                     values=sorted([f"{h:02d}:00" for h in range(24)] + ['09:05']),
                     font=styles.FONTS['normal']).pack(side='left')

        self.report_var = tk.BooleanVar(
            value=self.settings.get('shift_report_to_telegram', '1') == '1')
        ttk.Checkbutton(content, text="Отправлять сводку по смене в Telegram",
                        variable=self.report_var).pack(anchor='w', pady=(0, 10))

        # Это про смену, а не про запись: сколько постов считается
        # работающими, когда смену открыли. Раньше поле стояло в
        # «Записи» и читалось как «постов под запись» — две разные вещи
        # с похожими названиями на одном экране
        self._section(content, "Посты при открытии смены")

        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(0, 10))
        self._numeric_grid(grid, [
            ('default_posts', 'Постов открывается по умолчанию'),
        ])

    def _build_printing(self, content):
        self._section(content, "Печать")

        self.label_var = tk.BooleanVar(
            value=self.settings.get('label_printing_enabled', '0') == '1')
        ttk.Checkbutton(content, text="Печатать наклейки на комплекты шин",
                        variable=self.label_var).pack(anchor='w', pady=(0, 6))

        label_row = ttk.Frame(content, style='White.TFrame')
        label_row.pack(fill='x', pady=(0, 10))
        styles.create_label(label_row, "Размер наклейки, мм:",
                            'Card.TLabel').pack(side='left', padx=(0, 10))
        self.label_size = tk.StringVar(value=self.settings.get('label_size', '58x40'))
        ttk.Combobox(label_row, textvariable=self.label_size, width=10,
                     values=LABEL_SIZES, font=styles.FONTS['normal']).pack(side='left')

        self.thermal_var = tk.BooleanVar(
            value=self.settings.get('thermal_receipt_enabled', '0') == '1')
        ttk.Checkbutton(content, text="Печатать чек на термопринтер вместо листа A4",
                        variable=self.thermal_var).pack(anchor='w', pady=(0, 6))

        thermal_row = ttk.Frame(content, style='White.TFrame')
        thermal_row.pack(fill='x', pady=(0, 6))
        styles.create_label(thermal_row, "Ширина ленты, мм:",
                            'Card.TLabel').pack(side='left', padx=(0, 10))
        self.thermal_width = tk.StringVar(
            value=self.settings.get('thermal_receipt_width', '58'))
        ttk.Combobox(thermal_row, textvariable=self.thermal_width, width=10,
                     values=['58', '80'], font=styles.FONTS['normal']).pack(side='left')

        self._hint(content,
                   "Печать идёт на принтер, назначенный в Windows основным. "
                   "Если принтеров два, выбор конкретного добавим, когда будет "
                   "известна модель.")

    def _build_service_buttons(self, content):
        self._section(content, "Кнопки услуг в наряде")
        self._hint(content,
                   "Кнопки берутся из прайс-листа: новая услуга получает кнопку "
                   "сама. Здесь задаётся только порядок — что в какой колонке "
                   "и на каком месте.")

        styles.create_button(content, "Настроить порядок кнопок",
                             self.open_service_layout,
                             'Secondary.TButton').pack(anchor='w', pady=(0, 10))

    def _build_booking(self, content):
        """
        Запись через интернет: принимать ли её вообще, когда и сколько.

        Вынесено в свой раздел из «Нарядов»: это другая работа. Наряды
        и очередь — про то, что происходит в цеху прямо сейчас, а запись
        — про то, что видит клиент в телефоне, и выключать её приходится
        отдельно: на ремонт, на выходные, на время, пока не разобрались.
        """
        self._section(content, "Запись через интернет")

        self.booking_var = tk.BooleanVar(
            value=self.settings.is_on('booking_enabled'))
        ttk.Checkbutton(content, text="Принимать запись через интернет",
                        variable=self.booking_var).pack(anchor='w', pady=(0, 6))

        self._hint(content,
                   "Выключите, если точка закрыта, работает только по "
                   "звонку или вы ещё не готовы пускать клиентов. "
                   "Выключение доходит до приложения при ближайшем обмене, "
                   "в течение десяти минут.\n"
                   "Уже записанные при этом никуда не денутся — они "
                   "останутся в ленте, и их надо либо принять, либо "
                   "обзвонить.")

        # Часы работы — строками «07:00»
        for key, title in (('booking_opens_at', 'Записывать с'),
                           ('booking_closes_at', 'Записывать до (24:00 — полночь)')):
            row = ttk.Frame(content, style='White.TFrame')
            row.pack(fill='x', pady=(0, 6))
            styles.create_label(row, title, 'Card.TLabel').pack(
                side='left', padx=(0, 10))
            entry = styles.create_entry(row, width=8)
            entry.insert(0, self.settings.get(key) or '')
            entry.pack(side='left')
            self.time_fields[key] = entry
            self._remember(key, title)

        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(6, 10))

        self._numeric_grid(grid, [
            # Без постов — сколько машин в час принимаем по записи
            ('booking_posts', 'Машин в час под запись' if _no_posts(self.db)
             else 'Постов под запись'),
            ('booking_slot_step', 'Шаг окон, мин'),
            ('booking_minutes_assembled', 'На колёса в сборе, мин'),
            ('booking_minutes_tires', 'На шины россыпью, мин'),
            ('booking_minutes_unknown', 'Если не выяснили, мин'),
        ])

        self._hint(content,
                   "Это общие настройки — по ним считаются все дни. "
                   "Отдельный день правится в разделе «Запись», прямо в "
                   "ленте: настроенный день главнее общего числа, потому "
                   "что приёмщик знает, кто в тот день работает.\n"
                   "Приём записи, посты и часы владелец может поменять и "
                   "из дашборда. Если поменяли с двух сторон, останется "
                   "то, что поставили позже.")

    def _numeric_grid(self, grid, fields):
        """Числовые поля столбиком. Складываются в один словарь на всё окно."""
        for row, (key, title) in enumerate(fields):
            styles.create_label(grid, title, 'Card.TLabel').grid(
                row=row, column=0, sticky='w', pady=3)
            entry = styles.create_entry(grid, width=8)
            entry.insert(0, str(self.settings.get_int(key)))
            entry.grid(row=row, column=1, sticky='w', padx=(14, 0), pady=3)
            self.numeric_fields[key] = entry
            self._remember(key, title)

    def _build_orders(self, content):
        self._section(content, "Наряды и очередь")

        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(0, 10))

        self._numeric_grid(grid, [
            ('order_base_minutes', 'Базовое время наряда, мин'),
            ('queue_buffer_percent', 'Запас к прогнозу очереди, %'),
            ('order_autosave_minutes',
             'Автосохранение наряда через, мин (0 — выкл.)'),
        ])

    def _build_what_works(self, content):
        """Что работает на точке: направления, склад, наряд по фото."""
        from services import directions
        self._section(content, "Что работает на этом объекте")
        self._hint(content,
                   "Шиномонтаж, мойка или оба. Когда работают оба, сверху в "
                   "программе появляется переключатель «Шиномонтаж | Мойка». "
                   "Сохраняется сразу.")
        from services import tariff
        self.tire_var = tk.BooleanVar(value=directions.tire_on(self.db))
        self.wash_var = tk.BooleanVar(value=directions.wash_on(self.db))
        for text, var in (("Шиномонтаж", self.tire_var), ("Мойка", self.wash_var)):
            locked = var is self.wash_var and not tariff.allowed(self.db, 'wash')
            box = ttk.Checkbutton(content, text=text + (f" — 🔒 {tariff.lock_text(self.db, 'wash')}" if locked else ''),
                                  variable=var, command=self.save_directions)
            box.pack(anchor='w', pady=2)
            if locked:
                box.state(['disabled'])

        # Магазин (решение владельца 08.11.2026): карточки товаров,
        # продажа без машины и товары в любом наряде
        self.shop_var = tk.BooleanVar(value=directions.shop_on(self.db))
        shop_locked = not tariff.allowed(self.db, 'shop')
        shop_box = ttk.Checkbutton(content, text="Магазин — продажа товаров (аксессуары и т. п.)"
                                   + (f" — 🔒 {tariff.lock_text(self.db, 'shop')}" if shop_locked else ''),
                                   variable=self.shop_var, command=self.save_shop)
        shop_box.pack(anchor='w', pady=2)
        if shop_locked:
            shop_box.state(['disabled'])
        self._hint(content,
                   "Включено — сверху появляется «Магазин»: карточки товаров с фото, "
                   "продажа без машины, а в любом наряде — «+ Товар из магазина». "
                   "Остатки магазина ведутся всегда. Кому с продаж — в «Мастерах и "
                   "зарплате».")

        self._build_stock_switch(content)
        self._build_photo_switch(content)
        closed = [f"{title} ({lock.lower()})" for key, title, lock in tariff.locked(self.db)
                  if key in ('stock', 'master')]
        if closed:
            self._hint(content, "Нет в вашем тарифе, галочки не действуют: " + '; '.join(closed) + ".")

    def _build_masters(self, content):
        """Кто делит шиномонтаж и от чего считается зарплата."""
        from services import directions
        if not directions.tire_on(self.db):
            # Только мойка — про мастеров шиномонтажа нечего настраивать
            self._build_salary_base(content)
            return
        self._section(content, "Мастера шиномонтажа")
        self.tire_assign_var = tk.BooleanVar(value=directions.tire_assign(self.db))
        assign_box = ttk.Checkbutton(content, text="Выбирать мастеров на каждый наряд",
                                     variable=self.tire_assign_var,
                                     command=lambda: directions.set_tire_assign(
                                         self.db, self.tire_assign_var.get()))
        assign_box.pack(anchor='w', pady=2)
        if directions.wash_on(self.db):
            # Смена общая с мойкой — исполнителей назначает администратор
            assign_box.state(['disabled'])
            self._hint(content, "Мойка включена — мастеров шиномонтажа всегда выбирают "
                                "в наряде: иначе мойщики со смены делили бы шиномонтаж.")
        self._hint(content,
                   "Выключено — как всегда: шиномонтаж делят все, кто был на "
                   "смене при создании наряда. Включено — наряд ставят на пост, "
                   "а в наряд кнопкой «Мастера наряда» добавляют тех, кто на нём "
                   "работает: делят только они. Мойка всегда назначается на "
                   "сотрудника в строке.")

        self._build_salary_base(content)

    def _build_photo_switch(self, content):
        from services import directions
        self._section(content, "Наряд по фото машины")
        self.photo_vars = {}
        for direction, title in (('tire', 'Шиномонтаж'), ('wash', 'Мойка')):
            var = tk.BooleanVar(value=self.settings.get(f'arrival_photo_{direction}') == '1')
            self.photo_vars[direction] = var
            ttk.Checkbutton(content, text=f"{title}: QR, номер по фото и обложка наряда",
                            variable=var,
                            command=lambda d=direction, v=var: directions.set_photo_on(
                                self.db, d, v.get())).pack(anchor='w', pady=2)
        self._hint(content,
                   "Включено — рядом с «Создать наряд» кнопка «QR»: телефон снимает "
                   "машину, номер читается сам, наряд получает обложку. Выключено — "
                   "кнопки нет, телефон это направление не предлагает, обложка не видна.")

    def _build_salary_base(self, content):
        from services import directions
        self._section(content, "От чего считается зарплата")
        self.salary_base_vars = {}
        on = directions.enabled(self.db)
        for direction, title in (('tire', 'Шиномонтаж'), ('wash', 'Мойка')):
            if direction not in on:
                continue
            row = ttk.Frame(content, style='White.TFrame')
            row.pack(fill='x', pady=2)
            styles.create_label(row, f"{title}:", 'Card.TLabel').pack(side='left')
            var = tk.StringVar(value=directions.salary_base(self.db, direction))
            self.salary_base_vars[direction] = var
            for value, text in (('revenue', 'от выручки'),
                                ('minus', 'от выручки минус расходники')):
                ttk.Radiobutton(row, text=text, value=value, variable=var,
                                command=lambda d=direction, v=var: self.settings.set(
                                    f'salary_base_{d}', v.get())).pack(side='left', padx=(10, 0))
        self._hint(content,
                   "Выручка — сумма услуги после всех скидок. Минус расходники — "
                   "то же, но без стоимости материалов услуги. Товары наряда "
                   "(вентиль, ароматизатор): при «от выручки» процент идёт и с них, "
                   "при «минус расходники» — нет.")

        row = ttk.Frame(content, style='White.TFrame')
        row.pack(fill='x', pady=(6, 2))
        styles.create_label(row, "Администратор:", 'Card.TLabel').pack(side='left')
        self.admin_base_var = tk.StringVar(value=directions.admin_salary_base(self.db))
        for value, text in (('revenue', 'от всей суммы наряда'),
                            ('minus', 'от суммы за вычетом расходников')):
            ttk.Radiobutton(row, text=text, value=value, variable=self.admin_base_var,
                            command=lambda: self.settings.set(
                                'salary_base_admin', self.admin_base_var.get())).pack(
                side='left', padx=(10, 0))
        if directions.shop_on(self.db):
            self._build_shop_salary(content)
        names = ' и '.join(t.lower() for d, t in (('tire', 'шиномонтажа'), ('wash', 'мойки'))
                           if d in on)
        self._hint(content,
                   f"Процент администратора — с выручки {names}, со всех услуг, "
                   "кроме исключённых (Категории мастеров → «Администратор»). Товары "
                   "наряда — при базе «от выручки» входят, при «минус расходники» "
                   "нет; так же у мастеров" + (" и мойщиков" if 'wash' in on else "") + ". "
                   + ("Магазин — по правилам выше. " if directions.shop_on(self.db) else "")
                   + "Начисляется тем, кто отметился на смене, сверху — мастерам "
                   "не меньше. Двое и больше на смене — процент получает выбранный в наряде. "
                   "Ставка — при создании сотрудника или «Сотрудники» → «Изменить ставку».")

    def _build_shop_salary(self, content):
        """Кому с продаж магазина и от чего (решение владельца 08.11.2026)."""
        from services import directions
        frame = ttk.Frame(content, style='White.TFrame')
        frame.pack(fill='x', pady=(10, 2))
        # Процент с продаж — одной галочкой (решение владельца 09.11.2026):
        # включён — при продаже выбирают продавца, ему и процент
        self.shop_pay_var = tk.BooleanVar(value=directions.shop_pay_on(self.db))
        ttk.Checkbutton(frame, text="Магазин: процент с продаж сотрудникам (тому, кто продал)",
                        variable=self.shop_pay_var,
                        command=lambda: directions.set_shop_pay_on(
                            self.db, self.shop_pay_var.get())).pack(anchor='w')
        # Администратору — его процент с выручки и с магазина (13.11.2026)
        self.admin_shop_var = tk.BooleanVar(value=directions.admin_shop_on(self.db))
        ttk.Checkbutton(frame, text="Администратору — его процент и с продаж магазина "
                                    "(продал сам — процент продавца второй раз не получает)",
                        variable=self.admin_shop_var,
                        command=lambda: directions.set_admin_shop_on(
                            self.db, self.admin_shop_var.get())).pack(anchor='w')
        row = ttk.Frame(frame, style='White.TFrame')
        row.pack(fill='x', pady=(2, 2))
        styles.create_label(row, "от чего:", 'Card.TLabel').pack(side='left')
        self.shop_base_var = tk.StringVar(value=directions.shop_salary_base(self.db))
        for value, text in (('sale', 'от суммы продажи'), ('margin', 'от наценки (продажа − закупка)')):
            ttk.Radiobutton(row, text=text, value=value, variable=self.shop_base_var,
                            command=lambda: self.settings.set(
                                'shop_salary_base', self.shop_base_var.get())).pack(
                side='left', padx=(10, 0))
        self._hint(frame,
                   "Включено — при продаже выбирают одного продавца (кто на смене), "
                   "ему процент по его «ставке магазина» («Сотрудники» → «Изменить ставку»). "
                   "Администратор: с галочкой выше — свой процент со всех продаж магазина, "
                   "без неё — только если продал сам. "
                   "У карточки указан бонус, ₽ — по этому товару бонус вместо процента. "
                   "Выключено — продажа просто пробивается, продавца не спрашиваем.")

    def _build_stock_switch(self, content):
        self._section(content, "Склад")
        self.stock_var = tk.BooleanVar(value=self.settings.get('stock_enabled') == '1')
        ttk.Checkbutton(content, text="Вести склад: остатки товаров и материалов",
                        variable=self.stock_var,
                        command=self.save_stock).pack(anchor='w', pady=2)
        self._hint(content,
                   "Включено — появляется раздел «Склад». При оплате наряда "
                   "списываются проданные товары и материалы по услугам, при "
                   "полном возврате — возвращаются. Остаток может уйти в минус: "
                   "главному придёт сообщение в Telegram.")
        from services import directions
        row = ttk.Frame(content, style='White.TFrame')
        row.pack(fill='x', pady=(4, 6))
        styles.create_label(row, "Если товара нет на складе:", 'Card.TLabel').pack(side='left')
        self.negative_var = tk.StringVar(value=directions.stock_negative(self.db))
        for value, text in (('warn', 'продавать с предупреждением'),
                            ('block', 'не давать продать')):
            ttk.Radiobutton(row, text=text, value=value, variable=self.negative_var,
                            command=lambda: self.settings.set(
                                'stock_negative', self.negative_var.get())).pack(
                side='left', padx=(10, 0))

    def _build_wash(self, content):
        """Посты мойки и запись на мойку."""
        from services import directions
        if not directions.wash_on(self.db):
            return  # мойка выключена — её настройки не показываем
        self._section(content, "Мойка")
        row = ttk.Frame(content, style='White.TFrame')
        row.pack(fill='x', pady=(0, 6))
        styles.create_label(row, "Постов мойки:", 'Card.TLabel').pack(side='left')
        self.wash_posts_var = tk.StringVar(value=str(directions.wash_posts(self.db)))
        posts = ttk.Spinbox(row, from_=1, to=20, width=5, textvariable=self.wash_posts_var,
                            command=self.save_wash_posts)
        posts.pack(side='left', padx=(8, 0))
        posts.bind('<FocusOut>', lambda e: self.save_wash_posts())
        self._hint(content, "Прайс мойки — в разделе «Прайс-лист», кнопка «Мойка». "
                            "Ставки мойки — в «Сотрудниках», «Изменить ставку».")

        # Часы каждого поста и запись на него (макет «Мойка — посты»,
        # согласован 27.11.2026). Время мойки идёт только в часы поста
        self._section(content, "Мойка — посты")
        self.wash_hours_box = ttk.Frame(content, style='White.TFrame')
        self.wash_hours_box.pack(fill='x', pady=(0, 4))
        self._draw_wash_hours()
        self._hint(content, "Это постоянные часы. Заболел или выходной — пост закрывают на весь день "
                            "в «Сотрудниках» → «Посты мойки…» или над графиком на «Нарядах».\n"
                            "Пост без галочки «Принимает запись» — только для тех, кто приехал сам: "
                            "в кабинете клиента его окон нет.\n"
                            "Время мойки идёт только в часы поста: ночью пауза.")

        self._section(content, "Запись на мойку")
        self.wash_booking_var = tk.BooleanVar(value=self.settings.get('wash_booking_enabled') == '1')
        ttk.Checkbutton(content, text="Принимать запись на мойку через личный кабинет",
                        variable=self.wash_booking_var,
                        command=lambda: self.settings.set(
                            'wash_booking_enabled', '1' if self.wash_booking_var.get() else '0')
                        ).pack(anchor='w', pady=2)
        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(4, 6))
        self.wash_booking_fields = {}
        for row, (key, title) in enumerate((
                ('wash_booking_opens_at', 'Запись с (ЧЧ:ММ)'),
                ('wash_booking_closes_at', 'Запись до (ЧЧ:ММ)'),
                ('wash_booking_slot_step', 'Шаг окон, мин'),
                ('wash_booking_minutes', 'Сколько занимает мойка, мин'))):
            styles.create_label(grid, title, 'Card.TLabel').grid(row=row, column=0, sticky='w', pady=2)
            entry = styles.create_entry(grid, width=8)
            entry.insert(0, self.settings.get(key) or '')
            entry.grid(row=row, column=1, sticky='w', padx=(10, 0), pady=2)
            entry.bind('<FocusOut>', lambda e, k=key, w=entry: self.save_wash_booking(k, w))
            entry.bind('<Return>', lambda e, k=key, w=entry: self.save_wash_booking(k, w))
            self.wash_booking_fields[key] = entry
        self._hint(content, "Живой очереди у мойки нет: клиент записывается на время, "
                            "«Я на месте» у мойки не показывается.")

    def save_stock(self):
        from services.stock_service import StockService
        StockService(self.db).set_enabled(self.stock_var.get())

    def save_wash_booking(self, key, entry):
        value = entry.get().strip()
        if key.endswith('_at'):
            from services.calendar_service import clean_time, TaskError
            try:
                value = clean_time(value)
            except TaskError as e:
                messagebox.showerror("Запись на мойку", str(e), parent=self.dialog)
                return
        else:
            try:
                value = str(max(1, int(value)))
            except ValueError:
                messagebox.showerror("Запись на мойку", "Нужно число", parent=self.dialog)
                return
        if value:
            self.settings.set(key, value)
            entry.delete(0, tk.END)
            entry.insert(0, value)

    def save_directions(self):
        from services import directions
        try:
            directions.set_enabled(self.db, self.tire_var.get(), self.wash_var.get())
        except ValueError as e:
            messagebox.showerror("Направления", str(e), parent=self.dialog)
            # Вернуть галочки к тому, что сохранено, а не включать шиномонтаж
            # наугад: у объекта «только мойка» экран и база расходились
            self.tire_var.set(directions.tire_on(self.db))
            self.wash_var.set(directions.wash_on(self.db))
        self._rebuild_feature_pages()

    def save_shop(self):
        from services import directions
        directions.set_shop_on(self.db, self.shop_var.get())
        self._rebuild_feature_pages()

    # Страницы, где видно только то, что включено (решение владельца 15.11.2026)
    FEATURE_PAGES = ('Мастера и зарплата', 'Приём машин')

    def _rebuild_feature_pages(self):
        """Включили/выключили направление — перестроить страницы с его настройками."""
        for title in self.FEATURE_PAGES:
            built = self._page_builds.get(title)
            if not built:
                continue
            page, builders = built
            children = page.winfo_children()
            # Заголовок и строка «что здесь» остаются, остальное — заново
            for widget in children[2:]:
                widget.destroy()
            self._building = title
            try:
                for build in builders:
                    build(page)
            finally:
                self._building = None

    def save_wash_posts(self):
        from services import directions
        try:
            value = max(1, min(20, int(self.wash_posts_var.get())))
        except ValueError:
            return
        if str(value) == str(directions.wash_posts(self.db)):
            return
        self.settings.set(directions.WASH_POSTS_KEY, str(value))
        from services.wash_timing import WashTiming
        WashTiming(self.db).sync_booking_posts()
        if hasattr(self, 'wash_hours_box') and self.wash_hours_box.winfo_exists():
            self._draw_wash_hours()

    def _draw_wash_hours(self):
        """Таблица «Пост · с · до · принимает запись»."""
        from services import directions
        from services.wash_timing import WashTiming
        box = self.wash_hours_box
        for child in box.winfo_children():
            child.destroy()
        timing = WashTiming(self.db)
        for column, title in enumerate(('Пост', 'Работает с', 'до', 'Принимает запись')):
            ttk.Label(box, text=title, background=styles.COLORS['bg_card'],
                      foreground=styles.COLORS['text_secondary'],
                      font=(styles.DEFAULT_FONT, 9, 'bold')).grid(row=0, column=column, sticky='w', padx=(0, 14))
        self.wash_hours = {}
        for post in range(1, directions.wash_posts(self.db) + 1):
            opens, closes = timing.hours(post)
            styles.create_label(box, f'Пост {post}', 'Card.TLabel').grid(row=post, column=0, sticky='w', pady=2)
            fields = []
            for column, value in ((1, opens), (2, closes)):
                entry = styles.create_entry(box, width=7)
                entry.insert(0, value)
                entry.grid(row=post, column=column, sticky='w', padx=(0, 14))
                entry.bind('<FocusOut>', lambda e, n=post: self.save_wash_hours(n))
                entry.bind('<Return>', lambda e, n=post: self.save_wash_hours(n))
                fields.append(entry)
            takes = tk.BooleanVar(value=timing.takes_booking(post))
            ttk.Checkbutton(box, variable=takes,
                            command=lambda n=post, v=takes: self.save_wash_takes(n, v.get())
                            ).grid(row=post, column=3, sticky='w')
            self.wash_hours[post] = fields

    def _draw_tire_hours(self):
        from services.wash_timing import TireTiming
        from services.live_queue_service import LiveQueueService
        box = self.tire_hours_box
        for child in box.winfo_children():
            child.destroy()
        timing = TireTiming(self.db)
        count = max(LiveQueueService(self.db).posts_total(), self.settings.get_int('default_posts', 2))
        for column, title in enumerate(('Пост', 'Работает с', 'до')):
            ttk.Label(box, text=title, background=styles.COLORS['bg_card'],
                      foreground=styles.COLORS['text_secondary'],
                      font=(styles.DEFAULT_FONT, 9, 'bold')).grid(row=0, column=column, sticky='w', padx=(0, 14))
        self.tire_hours = {}
        for post in range(1, count + 1):
            opens, closes = timing.hours(post)
            styles.create_label(box, f'Пост {post}', 'Card.TLabel').grid(row=post, column=0, sticky='w', pady=2)
            fields = []
            for column, value in ((1, opens), (2, closes)):
                entry = styles.create_entry(box, width=7)
                entry.insert(0, value)
                entry.grid(row=post, column=column, sticky='w', padx=(0, 14))
                entry.bind('<FocusOut>', lambda e, n=post: self.save_tire_hours(n))
                entry.bind('<Return>', lambda e, n=post: self.save_tire_hours(n))
                fields.append(entry)
            self.tire_hours[post] = fields

    def save_tire_hours(self, post):
        from services.wash_timing import TireTiming
        opens, closes = (entry.get() for entry in self.tire_hours[post])
        timing = TireTiming(self.db)
        if (opens.strip(), closes.strip()) == timing.hours(post):
            return
        try:
            saved = timing.set_hours(post, opens, closes)
        except ValueError as e:
            messagebox.showerror("Шиномонтаж — посты", str(e), parent=self.dialog)
            return
        for entry, value in zip(self.tire_hours[post], saved):
            entry.delete(0, tk.END)
            entry.insert(0, value)

    def save_wash_hours(self, post):
        from services.wash_timing import WashTiming
        opens, closes = (entry.get() for entry in self.wash_hours[post])
        timing = WashTiming(self.db)
        if (opens.strip(), closes.strip()) == timing.hours(post):
            return
        try:
            saved = timing.set_hours(post, opens, closes)
        except ValueError as e:
            messagebox.showerror("Мойка — посты", str(e), parent=self.dialog)
            return
        for entry, value in zip(self.wash_hours[post], saved):
            entry.delete(0, tk.END)
            entry.insert(0, value)

    def save_wash_takes(self, post, yes):
        from services.wash_timing import WashTiming
        WashTiming(self.db).set_takes_booking(post, yes)

    def _build_task_sections(self, content):
        self._section(content, "Разделы задач")
        self._hint(content,
                   "Встроенные разделы можно переименовать и скрыть, свои — добавить "
                   "(«От контрагента», «Закупка») и перекрасить. Удалить нельзя: у старых "
                   "задач раздел остаётся, а в новых скрытый не предлагается. «Рабочую» не "
                   "скрыть — в неё попадают задачи без раздела.\n"
                   "Кому уходят задачи каждого раздела — в «Telegram». Правки сохраняются "
                   "сразу и доходят до дашборда при обмене.")
        from ui.task_sections_editor import TaskSectionsEditor
        from services import directions as _directions
        self.task_sections = TaskSectionsEditor(
            content, self.db, self.dialog, wash=_directions.wash_on(self.db),
            on_change=lambda: self._refresh_recipients() if hasattr(self, 'recipients_tree') else None)

    def _build_counterparties(self, content):
        self._section(content, "Контрагенты")
        self._hint(content,
                   "Поставщики шин и расходников, правка дисков. В задаче "
                   "календаря контрагент выбирается из этого списка. "
                   "Правки здесь сохраняются сразу.")
        from ui.counterparties_editor import CounterpartiesEditor
        self.counterparties = CounterpartiesEditor(content, self.db, self.dialog)

    def _build_client_groups(self, content):
        self._section(content, "Группы клиентов")
        self._hint(content,
                   "Кому предлагать допы, а кому — только то, за чем "
                   "приехал. Группу ставят в наряде или в карточке клиента "
                   "кнопкой «⋯» рядом с именем: на экране видно только "
                   "значок, код и название — лишь когда нажмёшь. "
                   "Группы не уходят с этого компьютера: их нет ни на "
                   "сервере, ни в личном кабинете, ни на чеке.")
        self._hint(content, "Правки здесь сохраняются сразу.")

        from ui.client_groups_editor import ClientGroupsEditor
        self.client_groups = ClientGroupsEditor(content, self.db, self.dialog)

    def _build_employee_roles(self, content):
        self._section(content, "Категории мастеров")
        self._hint(content,
                   "Отмеченные услуги этой категории не начисляются. Их доля "
                   "делится только между теми в наряде, кому начисляется: "
                   "правку делал мастер — мастер и получает за неё полный "
                   "процент. Категорию сотруднику ставят на вкладке "
                   "«Сотрудники», кнопкой «Категория».")
        self._hint(content,
                   "Правки сохраняются сразу и действуют на следующие оплаты. "
                   "Уже начисленное не пересчитывается.")

        from ui.employee_roles_editor import EmployeeRolesEditor
        self.employee_roles = EmployeeRolesEditor(content, self.db, self.dialog)

    def _build_wheel_services(self, content):
        self._section(content, "Выбор колеса")
        self._hint(content,
                   "Когда в наряд пробивают услугу из списка, открывается "
                   "схема машины сверху: приёмщик отмечает колёса, на "
                   "которых делали работу. Количество в наряде встаёт по "
                   "числу колёс, а сами колёса видны в строке наряда, в чеке "
                   "и в истории машины — «Ремонт жгутом (ПЛ, ЗП)». "
                   "Не знают, какое колесо, — «Пропустить».")
        self._hint(content, "Правки здесь сохраняются сразу.")

        from ui.wheel_services_editor import WheelServicesEditor
        self.wheel_services = WheelServicesEditor(content, self.db, self.dialog)

    def _build_live_queue(self, content):
        from services import directions
        if not directions.tire_on(self.db):
            return  # очередь и посты — только у шиномонтажа
        self._section(content, "Живая очередь")
        self._hint(content,
                   "Освободившийся пост сначала идёт записанным. Машину из "
                   "очереди программа зовёт, только если ближайшая запись "
                   "останется обеспечена постами: её работа вместе с запасом "
                   "на допы закончится раньше, чем пост понадобится. Чем больше "
                   "запас, тем реже записанные ждут, но тем чаще посты "
                   "простаивают перед часом записи.")
        self._hint(content,
                   "Наряд из очереди открывается сразу с услугами за комплект — "
                   "по тому, что клиент выбрал: колёса в сборе или только шины. "
                   "Время пакетов (на дисках — 30 минут, только шины — час) "
                   "общее с записью и задаётся в разделе «Запись». "
                   "Правки здесь сохраняются сразу.")

        from ui.queue_settings_editor import QueueSettingsEditor
        self.queue_settings = QueueSettingsEditor(content, self.db, self.dialog)

        # Часы постов шиномонтажа — когда работают по постам (27.11.2026):
        # время на посту идёт только в часы поста, как у мойки
        from services.live_queue_service import LiveQueueService
        if not LiveQueueService(self.db).no_posts():
            self._section(content, "Шиномонтаж — посты")
            self.tire_hours_box = ttk.Frame(content, style='White.TFrame')
            self.tire_hours_box.pack(fill='x', pady=(0, 4))
            self._draw_tire_hours()
            self._hint(content, "Не задано — общие часы записи. Время на посту идёт только "
                                "в часы поста: ночью пауза.")

    def _build_storage(self, content):
        self._section(content, "Хранение и сезон")
        self._hint(content,
                   "По этим числам приложение само пишет владельцам: что "
                   "заканчивается хранение и что пора переобуваться. Пишет "
                   "только тем, кто подключил напоминания в кабинете.\n"
                   "Срок выдачи со склада — за сколько дней клиент должен "
                   "записаться, если просит привезти свой комплект. "
                   "Ближайшие дни в приложении при этом закрыты. 0 — выдавать "
                   "в любой день.")

        grid = ttk.Frame(content, style='White.TFrame')
        grid.pack(fill='x', pady=(0, 10))

        for row, (key, title) in enumerate([
            ('storage_months', 'Срок хранения, месяцев (0 — без срока)'),
            ('storage_warn_days', 'Предупредить за, дней'),
            ('storage_lead_days',
             'Вызов со склада за, суток (отсчёт со следующего дня: 13-го при 2 — запись с 16-го)'),
        ]):
            styles.create_label(grid, title, 'Card.TLabel').grid(
                row=row, column=0, sticky='w', pady=3)
            entry = styles.create_entry(grid, width=8)
            entry.insert(0, str(self.settings.get_int(key)))
            entry.grid(row=row, column=1, sticky='w', padx=(14, 0), pady=3)
            self.numeric_fields[key] = entry
            self._remember(key, title)

        self.season_var = tk.BooleanVar(
            value=self.settings.get('season_reminders_enabled', '1') == '1')
        ttk.Checkbutton(content, text="Звать на сезонную перекидку",
                        variable=self.season_var).pack(anchor='w', pady=(6, 6))

        # Осенью зовём заранее, весной позже — и это не прихоть:
        # осенью снег ложится внезапно и запись забивается на неделю,
        # а весной переобувшийся в марте попадёт под заморозки
        self.season_fields = {}
        for key, title in (('season_autumn_at', 'Осенью напомнить (дд.мм)'),
                           ('season_spring_at', 'Весной напомнить (дд.мм)')):
            row = ttk.Frame(content, style='White.TFrame')
            row.pack(fill='x', pady=(0, 6))
            styles.create_label(row, title, 'Card.TLabel').pack(
                side='left', padx=(0, 10))
            entry = styles.create_entry(row, width=8)
            entry.insert(0, self.settings.get(key) or '')
            entry.pack(side='left')
            self.season_fields[key] = entry
            self._remember(key, title)

    # ------------------------------------------------------------------
    # Получатели Telegram
    # ------------------------------------------------------------------

    def _refresh_recipients(self):
        """Люди, «что получает» у каждого, таблица «что кому» и контрагенты."""
        self.recipients_tree.delete(*self.recipients_tree.get_children())
        rows = self._route_rows()
        gets, tasks = {}, {}
        for kind, title in rows:
            for chat in self._effective(kind):
                if title.startswith('Задачи: '):
                    tasks.setdefault(chat, []).append(title[len('Задачи: '):])
                else:
                    gets.setdefault(chat, []).append(title.split(' — ')[0])

        def what(chat):
            # «Отчёт за смену; задачи: Рабочая, Шины; Склад…» — коротко
            parts = list(gets.get(chat, [])[:1])
            if tasks.get(chat):
                parts.append('задачи: ' + ', '.join(tasks[chat]))
            parts += gets.get(chat, [])[1:]
            return '; '.join(parts) or 'ничего'

        for index, recipient in enumerate(self.recipients):
            self.recipients_tree.insert(
                '', 'end', iid=str(index),
                values=(recipient.name or '—',
                        ('@' + recipient.username) if recipient.username else '—',
                        what(recipient.chat_id)))
        self._draw_routes()
        self._draw_parties()

    def _draw_parties(self):
        """Контрагенты с ником: подключён ли — писал ли боту."""
        tree = getattr(self, 'parties_tree', None)
        if tree is None:
            return
        tree.delete(*tree.get_children())
        from services.calendar_service import CalendarService
        for party in CalendarService(self.db).counterparties():
            if not party.telegram or party.deleted:
                continue
            state = ('✓ подключён — задачи придут лично' if self.telegram.chat_of(party.telegram)
                     else '✗ ещё не нажал «Старт» — отправьте ему «Ссылку на бота»')
            tree.insert('', 'end', values=(party.name, '@' + party.telegram, state))

    def _selected_recipient_index(self):
        selection = self.recipients_tree.selection()
        if not selection:
            messagebox.showinfo("Получатели", "Сначала выберите получателя в списке",
                                parent=self.dialog)
            return None
        return int(selection[0])

    def _ask_recipient(self, recipient=None):
        """Спросить имя и номер чата. Возвращает Recipient или None."""
        window = tk.Toplevel(self.dialog)
        window.title("Получатель отчётов")
        window.configure(bg=styles.COLORS['bg_card'])
        window.transient(self.dialog)
        window.grab_set()

        frame = ttk.Frame(window, style='White.TFrame')
        frame.pack(fill='both', expand=True, padx=20, pady=20)

        styles.create_label(frame, "Имя (для себя):", 'Card.TLabel').pack(anchor='w')
        name_entry = styles.create_entry(frame, width=34)
        name_entry.pack(fill='x', pady=(4, 10))

        styles.create_label(frame, "Номер чата:", 'Card.TLabel').pack(anchor='w')
        chat_entry = styles.create_entry(frame, width=34)
        chat_entry.pack(fill='x', pady=(4, 10))

        if recipient:
            name_entry.insert(0, recipient.name)
            chat_entry.insert(0, recipient.chat_id)

        result = {}

        def confirm():
            chat_id = chat_entry.get().strip()
            if not chat_id:
                messagebox.showerror("Получатель", "Номер чата обязателен",
                                     parent=window)
                return
            result['recipient'] = Recipient(
                chat_id, name_entry.get().strip(),
                recipient.enabled if recipient else True)
            window.destroy()

        row = ttk.Frame(frame, style='White.TFrame')
        row.pack(fill='x', pady=(6, 0))
        styles.create_button(row, "Сохранить", confirm,
                             'Primary.TButton').pack(side='left', fill='x', expand=True, padx=(0, 5))
        styles.create_button(row, "Отмена", window.destroy,
                             'Secondary.TButton').pack(side='left', fill='x', expand=True, padx=(5, 0))

        styles.center_window(window, self.dialog)
        name_entry.focus_set()
        self.dialog.wait_window(window)
        return result.get('recipient')

    def fetch_recipients(self):
        """
        Спросить у бота, кто ему писал, и пополнить список.

        Новые появляются выключенными: нажал «Старт» — ещё не значит,
        что человеку нужна сводка по смене с выручкой.
        """
        if not self.telegram.org_bot():
            messagebox.showinfo("Получатели",
                                "Бот ещё не подключён: дашборд → «Оформление» → «Бот в Telegram».",
                                parent=self.dialog)
            return

        try:
            added, seen = self.telegram.fetch_people()
        except Exception as e:
            messagebox.showerror("Получатели",
                                 f"Не удалось спросить у бота:\n{e}",
                                 parent=self.dialog)
            return

        self.recipients = self.telegram.get_recipients()
        self._refresh_recipients()

        if added:
            messagebox.showinfo(
                "Получатели",
                f"Добавлено: {added}.\n\nОтметьте в «Что кому отправлять», "
                f"что им слать.",
                parent=self.dialog)
        elif seen:
            messagebox.showinfo("Получатели",
                                "Новых нет — все, кто писал, уже в списке.",
                                parent=self.dialog)
        else:
            messagebox.showinfo(
                "Получатели",
                "Боту никто не написал.\n\nДайте человеку ссылку "
                "(кнопка «Ссылка на бота») и попросите нажать «Старт». "
                "Он появится здесь после обмена с сервером — обычно в пределах минуты.",
                parent=self.dialog)

    def show_bot_link(self):
        """Ссылку даём человеку — по ней он откроет бота и нажмёт «Старт»."""
        if not self.telegram.org_bot():
            messagebox.showinfo("Бот", "Бот ещё не подключён: дашборд → «Оформление» → "
                                       "«Бот в Telegram».", parent=self.dialog)
            return

        try:
            link = self.telegram.bot_link()
        except Exception as e:
            messagebox.showerror("Бот", f"Не удалось узнать имя бота:\n{e}",
                                 parent=self.dialog)
            return

        try:
            self.dialog.clipboard_clear()
            self.dialog.clipboard_append(link)
            copied = "\n\nСсылка скопирована — можно вставить в переписку."
        except Exception:
            copied = ""

        messagebox.showinfo(
            "Ссылка на бота",
            f"{link}\n\nОткройте её и нажмите «Старт», потом вернитесь "
            f"сюда и нажмите «Кто написал боту».{copied}",
            parent=self.dialog)

    def add_recipient(self):
        recipient = self._ask_recipient()
        if not recipient:
            return
        if any(r.chat_id == recipient.chat_id for r in self.recipients):
            messagebox.showinfo("Получатели", "Такой номер чата уже в списке",
                                parent=self.dialog)
            return
        self.recipients.append(recipient)
        self.telegram.save_recipients(self.recipients)
        self._refresh_recipients()

    def edit_recipient(self):
        index = self._selected_recipient_index()
        if index is None:
            return
        recipient = self._ask_recipient(self.recipients[index])
        if recipient:
            self.recipients[index] = recipient
            self.telegram.save_recipients(self.recipients)
            self._refresh_recipients()

    def remove_recipient(self):
        index = self._selected_recipient_index()
        if index is None:
            return
        recipient = self.recipients[index]
        if messagebox.askyesno("Получатели",
                               f"Убрать получателя «{recipient.title}»?",
                               parent=self.dialog):
            del self.recipients[index]
            self.telegram.save_recipients(self.recipients)
            self._refresh_recipients()

    # ------------------------------------------------------------------

    def _sync_answer(self, success, message):
        """Ответ обмена — из потока в интерфейс только через after."""
        self.dialog.after(0, lambda: self.sync_status.config(
            text=message,
            foreground=styles.COLORS['success'] if success
            else styles.COLORS['danger']))

    def _save_sync_settings(self):
        self.sync.save_settings(self.sync_url.get(), self.sync_key.get(),
                                self.sync_var.get())

    def update_program(self):
        """Спросить сервер о новой версии и поставить её."""
        from services import updater
        if not updater.is_frozen():
            messagebox.showinfo("Обновить программу", "Обновляется только собранная программа (TireShop.exe).",
                                parent=self.dialog)
            return
        try:
            info = updater.check(self.db)
        except Exception as e:
            messagebox.showerror("Обновить программу", f"Не получилось спросить сервер: {e}", parent=self.dialog)
            return
        if info is None:
            messagebox.showinfo("Обновить программу", "У вас последняя версия.", parent=self.dialog)
            return
        note = f"\n\n{info['note']}" if info.get('note') else ''
        if not messagebox.askyesno("Обновить программу",
                                   f"Вышла новая версия.{note}\n\nОбновить сейчас? Программа закроется "
                                   "и откроется заново, перед этим сделает копию базы.", parent=self.dialog):
            return
        try:
            updater.install(self.db)
        except updater.UpdateError as e:
            messagebox.showerror("Обновить программу", str(e), parent=self.dialog)
            return
        messagebox.showinfo("Обновить программу", "Обновляем — программа перезапустится через несколько секунд.",
                            parent=self.dialog)

    def connect_by_code(self):
        from tkinter import simpledialog
        code = simpledialog.askstring(
            "Подключить по коду",
            "Код подключения — 8 цифр.\n"
            "Его выдают в дашборде: «Точки» → «Переподключить»\n"
            "или «Заказчики» → «Код».",
            parent=self.dialog)
        if not code:
            return

        url = self.sync_url.get().strip()
        self.sync_status.config(text="Подключаемся…",
                                foreground=styles.COLORS['text_secondary'])

        def worker():
            from services.sync_service import SyncError
            try:
                answer = self.sync.connect_by_code(code, url or None)
            except SyncError as e:
                self._sync_answer(False, str(e))
                return
            except Exception as e:
                self._sync_answer(False, f"Не получилось подключиться: {e}")
                return
            self.dialog.after(0, lambda: self._connected(answer))

        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _connected(self, answer):
        """Код сработал: поля — как сохранил обмен, и куда идти дальше."""
        self.sync_url.delete(0, 'end')
        self.sync_url.insert(0, self.sync.get_url())
        self.sync_key.delete(0, 'end')
        self.sync_key.insert(0, self.sync.get_key())
        self.sync_var.set(True)
        self._sync_answer(True, f"Подключено: {answer.get('account')} — {answer.get('shop')}")

        lines = [f"Точка «{answer.get('shop')}» подключена к «{answer.get('account')}»."]
        if answer.get('admin_url'):
            line = f"\nДашборд: {answer['admin_url']}"
            if answer.get('owner_phone'):
                line += f"\nВход по номеру {answer['owner_phone']}, код придёт звонком."
            lines.append(line)
        if answer.get('lk_url'):
            lines.append(f"\nЗапись для клиентов: {answer['lk_url']}")
        messagebox.showinfo("Подключено", '\n'.join(lines), parent=self.dialog)
        # Новый компьютер с пустой базой — предложить поднять копию с сервера
        try:
            from models import WorkOrder
            if not self.db.query(WorkOrder).count():
                self.restore_from_server(fresh=True)
        except Exception:
            self.db.rollback()

    def restore_from_server(self, fresh=False):
        """Поднять базу из последней копии на сервере; текущая — рядом, damaged."""
        from config import get_db_file_path
        from services import cloud_backup
        try:
            info = cloud_backup.latest_info()
        except Exception as e:
            if not fresh:
                messagebox.showerror("Восстановить с сервера", str(e), parent=self.dialog)
            return
        if not info:
            if not fresh:
                messagebox.showinfo("Восстановить с сервера", "Копий базы на сервере нет.",
                                    parent=self.dialog)
            return
        question = (f"На сервере есть копия базы от {info['taken']}.\n\n"
                    + ("Это новый компьютер? Восстановить — вернутся наряды, клиенты, прайс, "
                       "сотрудники, склад, касса." if fresh else
                       "Заменить ею текущую базу? Всё, что сделано после этой копии, пропадёт. "
                       "Текущая база останется рядом с пометкой damaged.")
                    + "\n\nПосле восстановления программа закроется — откройте её снова.")
        if not messagebox.askyesno("Восстановить с сервера", question, parent=self.dialog):
            return
        try:
            path = get_db_file_path()
            if not path:
                raise cloud_backup.BackupError('База не в файле — восстановить нечего')
            self.db.close()
            cloud_backup.restore(path)
        except Exception as e:
            messagebox.showerror("Восстановить с сервера", f"Не получилось: {e}", parent=self.dialog)
            return
        messagebox.showinfo("Восстановить с сервера",
                            "Готово. Программа закроется — откройте её снова.", parent=self.dialog)
        os._exit(0)

    def test_sync(self):
        if not self.sync_url.get().strip() or not self.sync_key.get().strip():
            self.sync_status.config(text="Заполните адрес и ключ",
                                    foreground=styles.COLORS['danger'])
            return

        # Проверка идёт по сохранённым значениям
        self._save_sync_settings()
        self.sync_status.config(text="Проверяем связь…",
                                foreground=styles.COLORS['text_secondary'])

        def worker():
            from services.sync_service import SyncError
            try:
                state = self.sync.test_connection()
                self._sync_answer(
                    True,
                    f"Связь есть. На сервере клиентов: {state.get('clients', 0)}, "
                    f"ждут заявок: {state.get('pending_appointments', 0)}")
            except SyncError as e:
                self._sync_answer(False, str(e))
            except Exception as e:
                self._sync_answer(False, f"Не удалось проверить: {e}")

        import threading
        threading.Thread(target=worker, daemon=True).start()

    def run_sync(self):
        self._save_sync_settings()
        if not self.sync.is_enabled():
            self.sync_status.config(
                text="Сначала включите обмен и заполните адрес с ключом",
                foreground=styles.COLORS['danger'])
            return

        self.sync_status.config(text="Обмениваемся…",
                                foreground=styles.COLORS['text_secondary'])

        def done(success, result):
            if not success:
                self._sync_answer(False, str(result))
                return
            self._sync_answer(
                True,
                f"Готово. Заявок на комплекты: "
                f"{result.get('new_storage_requests', 0)}")

        self.sync.run_in_background(on_done=done)

    def open_service_layout(self):
        from ui.service_buttons_dialog import open_service_buttons
        open_service_buttons(self.dialog, self.db)

    def choose_folder(self):
        current = self.folder_entry.get().strip() or get_default_exports_dir()
        chosen = filedialog.askdirectory(
            title="Куда сохранять отчёты", initialdir=current, parent=self.dialog)
        if chosen:
            self.folder_entry.delete(0, tk.END)
            self.folder_entry.insert(0, chosen)

    def test_telegram(self):
        """Проверить связь, не блокируя окно."""
        if not self.telegram.org_bot():
            # Бота ещё нет — попросим сервер об обмене: вдруг его только
            # что подключили в дашборде
            try:
                from services import sync_nudge
                sync_nudge.request('проверка бота')
            except Exception:
                pass
            self.telegram_status.config(
                text="Бот не подключён. Подключите его в дашборде → «Оформление» → "
                     "«Бот в Telegram»; обмен уже запрошен — откройте настройки снова через минуту.",
                foreground=styles.COLORS['danger'])
            return

        self.telegram.save_recipients(self.recipients)
        self.telegram_status.config(text="Проверяем связь…",
                                    foreground=styles.COLORS['text_secondary'])

        def done(success, message):
            # Из потока в интерфейс — только через after
            self.dialog.after(0, lambda: self.telegram_status.config(
                text=message,
                foreground=styles.COLORS['success'] if success else styles.COLORS['danger']))

        def worker():
            try:
                name, result = self.telegram.test_connection()
                if result is None:
                    done(True, f"✓ Бот @{name} отвечает. Получателей пока нет: "
                               f"«Ссылка на бота» → человек жмёт «Старт» → «Обновить список».")
                else:
                    done(result.all_delivered, f"Бот @{name}. {result.summary()}")
            except TelegramError as e:
                done(False, str(e))
            except Exception as e:
                done(False, f"Не удалось проверить: {e}")

        import threading
        threading.Thread(target=worker, daemon=True).start()

    def _remember(self, key, title):
        """Запомнить, в каком разделе поле и как подписано."""
        self.field_info[key] = (self._building, title.rstrip(':'))

    def _scroll_to(self, entry):
        """Прокрутить раздел так, чтобы поле было видно, а не ниже края."""
        self.dialog.update_idletasks()
        canvas = entry.master
        while canvas is not None and canvas.winfo_class() != 'Canvas':
            canvas = canvas.master
        if canvas is None:
            return
        inner = canvas.nametowidget(canvas.itemcget(canvas.find_all()[0], 'window'))
        height = inner.winfo_height()
        if height <= canvas.winfo_height():
            return
        top = entry.winfo_rooty() - inner.winfo_rooty() - 120
        canvas.yview_moveto(max(0.0, top / height))

    def _mark(self, entry, bad):
        """Подсветить поле, которое не сохранилось, — или снять подсветку."""
        if bad:
            ttk.Style().configure('Bad.TEntry', fieldbackground='#fee2e2')
        entry.configure(style='Bad.TEntry' if bad else 'TEntry')

    def save(self):
        """
        Сохранить всё, что заполнено правильно.

        Ошибка в одном поле не останавливает остальные (решение владельца
        30.10.2026): раньше пустое время записи не давало сохранить ключ
        звонков из другого раздела — и вход по звонку молча не включался.
        Неправильное поле остаётся как было в базе, подсвечивается, а
        человеку говорим, что именно не сохранилось и где оно.
        """
        problems = []

        def bad(key, entry, text):
            problems.append((key, entry, text))
            self._mark(entry, True)

        for entry in (list(self.numeric_fields.values()) + list(self.time_fields.values())
                      + list(self.season_fields.values()) + [self.folder_entry]):
            self._mark(entry, False)

        folder = self.folder_entry.get().strip()
        folder_ok = True
        if folder and not os.path.isdir(folder):
            if not messagebox.askyesno(
                    "Папка не найдена",
                    f"Папки «{folder}» нет. Создать её?", parent=self.dialog):
                folder_ok = False
                bad('export_folder', self.folder_entry, f"папки «{folder}» нет")
            else:
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError as e:
                    folder_ok = False
                    bad('export_folder', self.folder_entry, f"папку не создать: {e}")

        try:
            for key, entry in self.numeric_fields.items():
                value = entry.get().strip()
                if not value.isdigit():
                    bad(key, entry, f"«{value}» — нужно целое число")
                    continue
                self.settings.set(key, int(value), commit=False)

            hours = {}
            for key, entry in self.time_fields.items():
                value = entry.get().strip()
                if not _looks_like_time(value):
                    bad(key, entry, f"«{value}» — нужно время, как 07:00")
                    continue
                hours[key] = value

            # Закрытие раньше открытия — окон в кабинете не будет вовсе,
            # и человек решит, что сломалась запись. Проверяем здесь, а
            # не при показе: отказ в момент сохранения понятен, а
            # пустой кабинет через неделю — нет
            opens = hours.get('booking_opens_at')
            closes = hours.get('booking_closes_at')
            if opens and closes and _minutes_of(opens) >= _minutes_of(closes):
                bad('booking_opens_at', self.time_fields['booking_opens_at'],
                    f"с {opens} до {closes} — закрытие раньше открытия; "
                    f"круглосуточно — с 00:00 до 24:00")
                self._mark(self.time_fields['booking_closes_at'], True)
                hours.pop('booking_opens_at')
                hours.pop('booking_closes_at')

            for key, value in hours.items():
                self.settings.set(key, value, commit=False)

            for key, entry in self.season_fields.items():
                value = entry.get().strip()
                if not _looks_like_day_month(value):
                    bad(key, entry, f"«{value}» — нужна дата, как 01.10")
                    continue
                self.settings.set(key, value, commit=False)

            self.settings.set('booking_enabled',
                              '1' if self.booking_var.get() else '0',
                              commit=False)

            self.settings.set('season_reminders_enabled',
                              '1' if self.season_var.get() else '0',
                              commit=False)

            for key, entry in self.company_fields.items():
                self.settings.set(key, entry.get().strip(), commit=False)

            if folder_ok:
                self.settings.set('export_folder', folder, commit=False)
            self.settings.set('shift_autoclose_enabled',
                              '1' if self.autoclose_var.get() else '0', commit=False)
            self.settings.set('shift_autoclose_time', self.autoclose_time.get(), commit=False)
            self.settings.set('shift_report_to_telegram',
                              '1' if self.report_var.get() else '0', commit=False)

            self.settings.set('label_printing_enabled',
                              '1' if self.label_var.get() else '0', commit=False)
            self.settings.set('label_size', self.label_size.get(), commit=False)
            self.settings.set('thermal_receipt_enabled',
                              '1' if self.thermal_var.get() else '0', commit=False)
            self.settings.set('thermal_receipt_width', self.thermal_width.get(), commit=False)

            # Ключи от звонков и SMS. Провайдер включается сам, как
            # только появился ключ: держать отдельный переключатель
            # «включено» значит однажды вписать ключ и не понять,
            # почему ничего не работает
            for key, entry in self.text_fields.items():
                self.settings.set(key, entry.get().strip(), commit=False)

            self.settings.set(
                'call_provider',
                'flashcall' if self.text_fields['call_token'].get().strip()
                else 'off', commit=False)
            self.settings.set(
                'sms_provider',
                'smsru' if self.text_fields['sms_key'].get().strip()
                else 'off', commit=False)
            self.telegram.save_recipients(self.recipients)
            self._save_sync_settings()

            # Часы записи, число постов и приём записи клиент видит
            # сразу. Особенно выключатель: пока он едет десять минут,
            # люди продолжают записываться на закрытую точку
            from services import sync_nudge

            sync_nudge.request('изменены настройки')

            if problems:
                lines = []
                for key, entry, text in problems:
                    section, title = self.field_info.get(key, (None, key))
                    lines.append(f"• {section + ' → ' if section else ''}{title}: {text}")
                # Открываем раздел с первой ошибкой — поле подсвечено
                first_section = self.field_info.get(problems[0][0], (None,))[0]
                if first_section and hasattr(self, 'open_section'):
                    self.open_section(first_section)
                self._scroll_to(problems[0][1])
                problems[0][1].focus_set()
                messagebox.showwarning(
                    "Сохранено не всё",
                    "Не сохранено — эти поля остались как были:\n\n"
                    + "\n".join(lines)
                    + "\n\nВсё остальное сохранено. Поправьте поля, "
                      "подсвеченные красным, и нажмите «Сохранить» ещё раз.",
                    parent=self.dialog)
                return

            messagebox.showinfo(
                "Готово",
                "Настройки сохранены.\nНазвание в шапке окна обновится "
                "после перезапуска программы.",
                parent=self.dialog)

            # Встроенные настройки — это раздел программы, закрывать его
            # после сохранения нельзя: человеку некуда деться
            if not self.embedded:
                self.dialog.destroy()
        except Exception as e:
            self.db.rollback()
            messagebox.showerror("Ошибка", f"Не удалось сохранить настройки:\n{e}",
                                 parent=self.dialog)
