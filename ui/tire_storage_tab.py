import tkinter as tk
from tkinter import ttk, messagebox
from services.tire_storage_service import TireStorageService
from datetime import datetime
import styles
import os
import sys
from utils import get_moscow_time, normalize_plate
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.fonts import addMapping
from reportlab.lib.utils import ImageReader
from logger import log

def register_dejavu_fonts():
    """Регистрирует шрифт DejaVu Sans для PDF документов с поддержкой кириллицы"""
    if getattr(sys, 'frozen', False):
        # PyInstaller создаёт временную папку sys._MEIPASS для упакованных ресурсов
        base_path = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    else:
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    fonts_dir = os.path.join(base_path, "fonts")
    font_path = os.path.join(fonts_dir, 'DejaVuSans.ttf')
    
    try:
        if 'DejaVuSans' not in pdfmetrics.getRegisteredFontNames():
            if os.path.exists(font_path):
                pdfmetrics.registerFont(TTFont('DejaVuSans', font_path))
            else:
                raise FileNotFoundError(f"Файл шрифта не найден: {font_path}")
        
        return 'DejaVuSans'
    except Exception as e:
        log.error(f"Ошибка регистрации шрифта DejaVu: {e}")
        return 'Helvetica'

def get_logo_path():
    """Возвращает путь к логотипу компании"""
    if getattr(sys, 'frozen', False):
        base_path = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    else:
        base_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    return os.path.join(base_path, "assets", "logo.jpg")

def draw_company_header(c, width, height, font_name):
    """Рисует шапку компании с логотипом и информацией"""
    y = height - 40
    
    # Логотип слева
    logo_path = get_logo_path()
    if os.path.exists(logo_path):
        try:
            logo = ImageReader(logo_path)
            c.drawImage(logo, 50, y - 60, width=60, height=60, preserveAspectRatio=True, mask='auto')
        except Exception as e:
            log.error(f"Ошибка загрузки логотипа: {e}")
    
    # Информация о компании справа — из настроек, а не из кода
    from services.company_service import get_company
    company = get_company()

    company_x = width - 50
    c.setFont(font_name, 10)
    for text_line in company.header_lines():
        c.drawRightString(company_x, y, text_line)
        y -= 15

    # Заголовок по центру
    y = height - 110
    if company.name:
        c.setFont(font_name, 24)
        c.drawCentredString(width/2, y, company.name)

    y -= 22
    if company.slogan:
        c.setFont(font_name, 11)
        c.drawCentredString(width/2, y, company.slogan)

    return y - 30  # Возвращаем y-позицию для продолжения контента

VEHICLE_TYPES = {'Легковой': 'car', 'Джип/Кроссовер/Пикап': 'suv',
                 'Категория С (коммерческий)': 'truck'}
VEHICLE_TITLES = {value: key for key, value in VEHICLE_TYPES.items()}


class TireStorageTab:
    def __init__(self, parent, db):
        self.db = db
        self.service = TireStorageService(db)
        self.frame = ttk.Frame(parent, style='BG.TFrame')
        
        self.nav = styles.NavBar(self.frame, compact=True)
        self.nav.pack(fill='x')

        content = tk.Frame(self.frame, bg=styles.COLORS['bg'])
        content.pack(fill='both', expand=True)

        accept_frame = ttk.Frame(content, style='BG.TFrame')
        release_frame = ttk.Frame(content, style='BG.TFrame')

        self.setup_accept_tab(accept_frame)
        self.setup_release_tab(release_frame)

        self.nav.add('Приём на хранение', accept_frame)
        self.nav.add('Выдача с хранения', release_frame)
    
    def setup_accept_tab(self, parent):
        card = styles.create_card_frame(parent)
        card.pack(fill='both', expand=True, padx=15, pady=15)
        
        card_inner = ttk.Frame(card, style='White.TFrame')
        card_inner.pack(fill='both', expand=True, padx=20, pady=20)
        
        styles.create_label(card_inner, "Приём шин на хранение", 'CardHeading.TLabel').pack(anchor='w', pady=(0, 15))
        
        form_frame = ttk.Frame(card_inner, style='White.TFrame')
        form_frame.pack(fill='x', pady=5)
        
        row1 = ttk.Frame(form_frame, style='White.TFrame')
        row1.pack(fill='x', pady=5)
        styles.create_label(row1, "Номер автомобиля:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.car_number_entry = styles.create_entry(row1, width=20)
        self.car_number_entry.pack(side='left', padx=(0, 20))
        
        styles.create_label(row1, "Вод. удостоверение:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.driver_license_entry = styles.create_entry(row1, width=20)
        self.driver_license_entry.pack(side='left')

        # Кто сдал: чтобы на складе и в Telegram было видно, чей комплект.
        # Из наряда подставляется само (docs/calendar.md)
        row_client = ttk.Frame(form_frame, style='White.TFrame')
        row_client.pack(fill='x', pady=5)
        styles.create_label(row_client, "Клиент:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.client_name_entry = styles.create_entry(row_client, width=26)
        self.client_name_entry.pack(side='left', padx=(0, 20))
        styles.create_label(row_client, "Телефон:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.client_phone_entry = styles.create_entry(row_client, width=18)
        self.client_phone_entry.pack(side='left', padx=(0, 20))
        styles.create_label(row_client, "Транспорт:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.vehicle_var = tk.StringVar(value='Легковой')
        ttk.Combobox(row_client, textvariable=self.vehicle_var,
                     values=list(VEHICLE_TYPES.keys()), state='readonly', width=24,
                     font=styles.FONTS['normal']).pack(side='left')
        self.prefilled_client_id = None
        self.after_accept = None
        
        row1a = ttk.Frame(form_frame, style='White.TFrame')
        row1a.pack(fill='x', pady=5)
        styles.create_label(row1a, "Тип хранения:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.storage_type_var = tk.StringVar(value='Шины')
        storage_combo = ttk.Combobox(row1a, textvariable=self.storage_type_var, 
                                     values=['Шины', 'Шины с дисками'], 
                                     state='readonly', width=18, font=styles.FONTS['normal'])
        storage_combo.pack(side='left')
        storage_combo.bind('<<ComboboxSelected>>', self.on_storage_type_change)
        
        self.wheel_type_row = ttk.Frame(form_frame, style='White.TFrame')
        styles.create_label(self.wheel_type_row, "Тип дисков:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.wheel_type_var = tk.StringVar(value='Литые')
        wheel_type_combo = ttk.Combobox(self.wheel_type_row, textvariable=self.wheel_type_var, 
                                        values=['Литые', 'Штампованные'], 
                                        state='readonly', width=18, font=styles.FONTS['normal'])
        wheel_type_combo.pack(side='left')
        
        row2 = ttk.Frame(form_frame, style='White.TFrame')
        row2.pack(fill='x', pady=5)
        styles.create_label(row2, "Диаметр:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.diameter_var = tk.StringVar(value='R16')
        diameter_values = [f'R{i}' for i in range(13, 25)]
        diameter_combo = ttk.Combobox(row2, textvariable=self.diameter_var, 
                                      values=diameter_values, 
                                      state='readonly', width=10, font=styles.FONTS['normal'])
        diameter_combo.pack(side='left', padx=(0, 20))
        diameter_combo.bind('<<ComboboxSelected>>', self.update_price)
        
        styles.create_label(row2, "Марка шины:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.brand_entry = styles.create_entry(row2, width=30)
        self.brand_entry.pack(side='left')
        
        row3 = ttk.Frame(form_frame, style='White.TFrame')
        row3.pack(fill='x', pady=5)
        styles.create_label(row3, "Повреждения:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.damage_entry = styles.create_entry(row3, width=50)
        self.damage_entry.pack(side='left')
        
        row4 = ttk.Frame(form_frame, style='White.TFrame')
        row4.pack(fill='x', pady=5)
        styles.create_label(row4, "Износ шины:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.wear_entry = styles.create_entry(row4, width=30)
        self.wear_entry.pack(side='left')
        
        row5 = ttk.Frame(form_frame, style='White.TFrame')
        row5.pack(fill='x', pady=5)
        styles.create_label(row5, "Комментарии:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.comments_entry = styles.create_entry(row5, width=70)
        self.comments_entry.pack(side='left')
        
        # Комплект надо отвезти на склад — задача в календарь и сообщение
        # в Telegram. Пусто — не ставим (лежит здесь же)
        row_move = ttk.Frame(form_frame, style='White.TFrame')
        row_move.pack(fill='x', pady=5)
        styles.create_label(row_move, "Отвезти на склад:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.to_warehouse_entry = styles.create_entry(row_move, width=12)
        self.to_warehouse_entry.pack(side='left', padx=(0, 10))
        self._default_warehouse_day()
        ttk.Label(row_move, text="дата ДД.ММ.ГГГГ — задача в календарь; пусто — не ставить",
                  font=styles.FONTS['small'], foreground=styles.COLORS['text_secondary'],
                  background=styles.COLORS['bg_card']).pack(side='left')

        price_frame = ttk.Frame(card_inner, style='White.TFrame')
        price_frame.pack(fill='x', pady=15)
        styles.create_label(price_frame, "Цена хранения:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.price_label = styles.create_label(price_frame, "5000 ₽", 'CardHeading.TLabel')
        self.price_label.pack(side='left')
        
        btn_frame = ttk.Frame(card_inner, style='White.TFrame')
        btn_frame.pack(fill='x', pady=10)
        styles.create_button(btn_frame, "Оплатить", 
                           self.process_storage_payment, 'Success.TButton').pack(side='left')
    
    def setup_release_tab(self, parent):
        card = styles.create_card_frame(parent)
        card.pack(fill='both', expand=True, padx=15, pady=15)
        
        card_inner = ttk.Frame(card, style='White.TFrame')
        card_inner.pack(fill='both', expand=True, padx=20, pady=20)
        
        styles.create_label(card_inner, "Выдача шин с хранения", 'CardHeading.TLabel').pack(anchor='w', pady=(0, 15))
        
        search_frame = ttk.Frame(card_inner, style='White.TFrame')
        search_frame.pack(fill='x', pady=5)
        styles.create_label(search_frame, "Номер, телефон, имя, марка:", 'Card.TLabel').pack(side='left', padx=(0, 10))
        self.search_car_entry = styles.create_entry(search_frame, width=20)
        self.search_car_entry.pack(side='left', padx=(0, 10))
        self.search_car_entry.bind('<Return>', lambda e: self.search_storage())
        styles.create_button(search_frame, "Найти", self.search_storage, 'Primary.TButton').pack(side='left')

        # Наклейку можно перепечатать в любой момент: отклеилась,
        # затёрлась или комплект переложили
        styles.create_button(search_frame, "Печать наклейки",
                             self.print_label_for_selected,
                             'Secondary.TButton').pack(side='left', padx=(10, 0))

        # Кому звонить. Напоминание владельцу уходит само, но звонок
        # приёмщика работает лучше — а для звонка нужен список
        styles.create_button(search_frame, "Истекает хранение",
                             self.show_expiring,
                             'Secondary.TButton').pack(side='left', padx=(10, 0))

        styles.create_label(card_inner, "Все комплекты (на хранении и выданные):", 'Card.TLabel').pack(anchor='w', pady=(15, 5))
        
        tree_frame = ttk.Frame(card_inner, style='White.TFrame')
        tree_frame.pack(fill='both', expand=True, pady=5)
        
        self.storage_tree = ttk.Treeview(tree_frame, 
                                         columns=('ID', 'Номер авто', 'Тип', 'Диаметр', 'Марка', 'Цена', 'Дата приёма', 'Лежит до', 'Статус', 'Дата выдачи'), 
                                         show='headings', height=10)
        self.storage_tree.heading('ID', text='№')
        self.storage_tree.heading('Номер авто', text='Номер авто')
        self.storage_tree.heading('Тип', text='Тип')
        self.storage_tree.heading('Диаметр', text='Диаметр')
        self.storage_tree.heading('Марка', text='Марка')
        self.storage_tree.heading('Цена', text='Цена')
        self.storage_tree.heading('Дата приёма', text='Дата приёма')
        self.storage_tree.heading('Лежит до', text='Лежит до')
        self.storage_tree.heading('Статус', text='Статус')
        self.storage_tree.heading('Дата выдачи', text='Дата выдачи')
        
        self.storage_tree.column('ID', width=40)
        self.storage_tree.column('Номер авто', width=90)
        self.storage_tree.column('Тип', width=130)
        self.storage_tree.column('Диаметр', width=70)
        self.storage_tree.column('Марка', width=120)
        self.storage_tree.column('Цена', width=80)
        self.storage_tree.column('Дата приёма', width=130)
        self.storage_tree.column('Лежит до', width=100)
        self.storage_tree.column('Статус', width=90)
        self.storage_tree.column('Дата выдачи', width=130)
        
        self.storage_tree.pack(side='left', fill='both', expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient='vertical', command=self.storage_tree.yview)
        scrollbar.pack(side='right', fill='y')
        self.storage_tree.config(yscrollcommand=scrollbar.set)
        
        # Настройка цветовой схемы для выданных комплектов
        self.storage_tree.tag_configure('released', foreground='#94a3b8')

        # Срок на исходе — жёлтым, вышел — красным. Владельцу уходит
        # напоминание, но звонок от приёмщика работает лучше, и для
        # этого надо видеть, кому звонить, не открывая каждый комплект
        self.storage_tree.tag_configure('expiring', foreground='#b45309')
        self.storage_tree.tag_configure('overdue', foreground='#b91c1c')
        
        btn_frame = ttk.Frame(card_inner, style='White.TFrame')
        btn_frame.pack(fill='x', pady=10)
        styles.create_button(btn_frame, "Выдать комплект", 
                           self.release_storage, 'Success.TButton').pack(side='left')
        # Комплект лежит на складе — заказать к дате: задача в календарь
        # и сообщение в Telegram тому, кто возит (docs/calendar.md)
        styles.create_button(btn_frame, "Заказать со склада",
                             self.order_from_warehouse, 'Primary.TButton').pack(side='left', padx=(10, 0))
        # Что едет со склада — и «Приехало», когда привезли (13.11.2026)
        self.transit_button = styles.create_button(btn_frame, "Едут со склада",
                                                   self.open_transit, 'Secondary.TButton')
        self.transit_button.pack(side='left', padx=(10, 0))
        # Приняли — отвезти на склад (раньше задача календаря, 13.11.2026)
        styles.create_button(btn_frame, "Надо отвезти на склад", self.open_to_warehouse,
                             'Secondary.TButton').pack(side='left', padx=(10, 0))
        
        # Загружаем все комплекты при создании вкладки
        self.search_storage()
    
    def update_price(self, event=None):
        diameter = self.diameter_var.get()
        price = self.service.calculate_price(diameter)
        self.price_label.config(text=f"{int(price)} ₽")
    
    def on_storage_type_change(self, event=None):
        storage_type = self.storage_type_var.get()
        if storage_type == 'Шины с дисками':
            self.wheel_type_row.pack(fill='x', pady=5, after=self.wheel_type_row.master.winfo_children()[0])
        else:
            self.wheel_type_row.pack_forget()
    
    def process_storage_payment(self):
        """Показывает диалог оплаты для приёма на хранение"""
        import platform
        
        # Проверяем обязательные поля
        car_number = normalize_plate(self.car_number_entry.get())
        if not car_number:
            messagebox.showerror("Ошибка", "Введите номер автомобиля")
            return
        
        # Получаем цену
        diameter = self.diameter_var.get()
        price = self.service.calculate_price(diameter)
        
        # Создаём диалог оплаты
        dialog = tk.Toplevel(self.frame)
        dialog.title("Оплата хранения")
        dialog.geometry("400x300")
        dialog.configure(bg=styles.COLORS['bg'])
        styles.center_window(dialog, self.frame.winfo_toplevel())
        
        content = ttk.Frame(dialog, style='White.TFrame')
        content.pack(fill='both', expand=True, padx=20, pady=20)
        
        total_label = styles.create_label(content, f"Сумма к оплате: {int(price)} ₽", 'CardHeading.TLabel')
        total_label.pack(pady=(0, 20))
        total_label.configure(font=(styles.DEFAULT_FONT, 16, 'bold'), foreground=styles.COLORS['primary'])
        
        payment_var = tk.StringVar(value='cash')
        
        radio_frame = ttk.Frame(content, style='White.TFrame')
        radio_frame.pack(fill='x', pady=(0, 20))
        
        ttk.Radiobutton(radio_frame, text="Наличные", variable=payment_var, value='cash').pack(anchor='w', pady=5)
        ttk.Radiobutton(radio_frame, text="Безналичный расчёт", variable=payment_var, value='card').pack(anchor='w', pady=5)
        
        def pay_and_process():
            """Оплата и создание документов"""
            try:
                payment_method = payment_var.get()
                log.debug(f"DEBUG: Starting payment with method={payment_method}, price={price}")
                self.accept_storage_with_payment(payment_method, price)
                dialog.destroy()
            except Exception as e:
                import traceback
                error_details = traceback.format_exc()
                log.error(f"ERROR in pay_and_process: {error_details}")
                messagebox.showerror("Ошибка", str(e))
        
        # Кнопка оплаты
        button_frame = ttk.Frame(content, style='White.TFrame')
        button_frame.pack(fill='x', pady=(10, 0))
        
        styles.create_button(button_frame, "Оплатить", pay_and_process, 'Success.TButton').pack(fill='x')
    
    def accept_storage_with_payment(self, payment_method, price):
        """Принимает на хранение с оплатой и создаёт все документы"""
        import platform
        from services.order_service import OrderService
        from services.print_service import PrintService
        from datetime import datetime
        
        car_number = normalize_plate(self.car_number_entry.get())
        driver_license = self.driver_license_entry.get().strip()
        storage_type = self.storage_type_var.get()
        diameter = self.diameter_var.get()
        brand = self.brand_entry.get().strip()
        damage = self.damage_entry.get().strip()
        wear = self.wear_entry.get().strip()
        comments = self.comments_entry.get().strip()

        wheel_type = None
        if storage_type == 'Шины с дисками':
            wheel_type = self.wheel_type_var.get()

        client_name = self.client_name_entry.get().strip()
        client_phone = self.client_phone_entry.get().strip()
        vehicle_type = VEHICLE_TYPES.get(self.vehicle_var.get(), 'car')
        try:
            from services.calendar_service import parse_day, TaskError
            warehouse_text = self.to_warehouse_entry.get().strip()
            warehouse_day = parse_day(warehouse_text) if warehouse_text else None
        except TaskError as e:
            messagebox.showerror("Ошибка", str(e))
            return

        try:
            # 1. Создаём наряд (WorkOrder) для статистики
            log.debug(f"DEBUG: Step 1 - Creating work order for car {car_number}")
            order_service = OrderService(self.db)
            # create_client=False: раньше сюда подставлялось имя вида
            # "Хранение (Шины с дисками)", и на каждую приёмку в базу клиентов
            # падала служебная запись. Хранение — это не клиент. Клиента
            # из наряда привязываем — он настоящий
            work_order = order_service.create_order(
                license_plate=car_number,
                wheel_diameter=diameter,
                vehicle_type=vehicle_type,
                client_id=self.prefilled_client_id,
                create_client=False
            )
            log.debug(f"DEBUG: Work order created: ID={work_order.id}")
            
            # 2. Создаём запись в хранилище с привязкой к наряду
            log.debug(f"DEBUG: Step 2 - Creating storage record")
            storage = self.service.accept_storage(
                car_number, driver_license, storage_type, diameter, brand, damage, wear, comments, wheel_type,
                client_id=self.prefilled_client_id, client_name=client_name,
                client_phone=client_phone, vehicle_type=vehicle_type
            )
            self._remember_license(driver_license)
            log.debug(f"DEBUG: Storage created: ID={storage.id}")

            # Сервис работает в той же сессии, что и вкладка, поэтому
            # перезапрашивать запись больше не нужно

            # Привязываем наряд к записи хранилища
            storage.work_order_id = work_order.id
            self.db.commit()
            self.db.refresh(storage)
            log.debug(f"DEBUG: Storage linked to work order")
            
            # 3. Добавляем услугу "Хранение шин" в наряд
            log.debug(f"DEBUG: Step 3 - Adding storage service to work order")
            from models import Service, WorkOrderItem
            storage_service = self.db.query(Service).filter(Service.name == 'Хранение шин').first()
            
            if storage_service:
                log.debug(f"DEBUG: Found storage service: ID={storage_service.id}")
                # Используем существующую услугу хранения
                storage_item = WorkOrderItem(
                    work_order_id=work_order.id,
                    service_id=storage_service.id,
                    quantity=1,
                    price=price,
                    discount_percent=0
                )
                self.db.add(storage_item)
                self.db.flush()
                log.debug(f"DEBUG: Storage service item added to work order")
            else:
                raise ValueError("Услуга 'Хранение шин' не найдена в базе данных. Обратитесь к администратору.")
            
            # 4. Оплачиваем наряд БЕЗ начисления зарплаты
            log.debug(f"DEBUG: Step 4 - Marking work order as paid")
            work_order.paid_at = get_moscow_time()
            work_order.payment_method = payment_method
            work_order.total_amount = price
            work_order.status = 'paid'
            self.db.commit()
            self.db.refresh(work_order)
            log.debug(f"DEBUG: Work order marked as paid")
            
            # 5. Генерируем чек оплаты
            log.debug(f"DEBUG: Step 5 - Generating receipt")
            print_service = PrintService()
            items = order_service.get_order_items(work_order.id)
            log.debug(f"DEBUG: Got {len(items)} items for receipt")
            receipt_file = print_service.generate_receipt(work_order, items, price)
            log.debug(f"DEBUG: Receipt generated: {receipt_file}")
            
            # 6. Показываем диалог с чеком
            log.debug(f"DEBUG: Step 6 - Showing receipt dialog")
            # Отвезти на склад — задача и сообщение. Не вышло — приёмка
            # всё равно состоялась: деньги взяли, комплект лежит
            if warehouse_day is not None:
                try:
                    self._task_to_warehouse(storage, warehouse_day)
                except Exception as e:
                    log.error(f"Задача «отвезти на склад» не поставлена: {e}")

            self.show_receipt_dialog(receipt_file, storage, payment_method)
            
            # Очищаем поля
            self.car_number_entry.delete(0, tk.END)
            self.driver_license_entry.delete(0, tk.END)
            self.brand_entry.delete(0, tk.END)
            self.damage_entry.delete(0, tk.END)
            self.wear_entry.delete(0, tk.END)
            self.comments_entry.delete(0, tk.END)
            self.client_name_entry.delete(0, tk.END)
            self.client_phone_entry.delete(0, tk.END)
            self.prefilled_client_id = None
            self._default_warehouse_day()
            log.debug(f"DEBUG: Storage payment process completed successfully")
            
        except Exception as e:
            import traceback
            error_details = traceback.format_exc()
            log.error(f"ERROR in accept_storage_with_payment: {error_details}")
            self.db.rollback()
            messagebox.showerror("Ошибка", str(e))
    
    # ------------------------------------------------------------------
    # Из наряда, склад, календарь (docs/calendar.md)
    # ------------------------------------------------------------------

    def _default_warehouse_day(self):
        from datetime import timedelta
        self.to_warehouse_entry.delete(0, tk.END)
        tomorrow = get_moscow_time() + timedelta(days=1)
        self.to_warehouse_entry.insert(0, tomorrow.strftime('%d.%m.%Y'))

    @staticmethod
    def _put(entry, value):
        entry.delete(0, tk.END)
        if value:
            entry.insert(0, value)

    def prefill_accept(self, order):
        """Форма приёма, заполненная из наряда и карточки клиента."""
        from utils import format_phone
        self.nav.select(0)
        client = order.client
        self._put(self.car_number_entry, order.car.license_plate)
        self._put(self.driver_license_entry, client.driver_license if client else '')
        self._put(self.client_name_entry, client.name if client else '')
        self._put(self.client_phone_entry, format_phone(client.phone) if client and client.phone else '')
        self.prefilled_client_id = client.id if client else None
        self.vehicle_var.set(VEHICLE_TITLES.get(order.vehicle_type, 'Легковой'))
        if order.wheel_diameter:
            self.diameter_var.set(order.wheel_diameter)
            self.update_price()
        self.brand_entry.focus_set()

    def prefill_release(self, order):
        """Выдача: номер уже вбит, комплекты машины — в списке."""
        self.nav.select(1)
        self._put(self.search_car_entry, order.car.license_plate)
        self.search_storage()
        for item in self.storage_tree.get_children():
            if 'released' not in self.storage_tree.item(item)['tags']:
                self.storage_tree.selection_set(item)
                self.storage_tree.see(item)
                break

    def _remember_license(self, driver_license):
        """Вписали водительское при приёме — запоминаем за клиентом."""
        if not driver_license or not self.prefilled_client_id:
            return
        from models import Client
        client = self.db.query(Client).filter(Client.id == self.prefilled_client_id).first()
        if client is not None and not client.driver_license:
            client.driver_license = driver_license
            self.db.commit()

    def _task_to_warehouse(self, storage, day):
        from services.calendar_service import CalendarService, storage_title
        from services import telegram_outbox
        from utils import format_phone
        CalendarService(self.db).storage_to_warehouse(storage, day, created_by='Цех')
        who = ' · '.join(x for x in (storage.client_name,
                                     format_phone(storage.client_phone) if storage.client_phone else '') if x)
        telegram_outbox.queue(self.db, 'storage',
                              f'<b>Отвезти на склад</b>\n{day:%d.%m} · №{storage.id} — {storage_title(storage)}\n'
                              f'{storage.car_number}' + (f' · {who}' if who else ''))

    def order_from_warehouse(self):
        """Заказать комплект со склада к дате и времени."""
        selected = self.storage_tree.selection()
        if not selected:
            messagebox.showerror("Ошибка", "Выберите комплект в списке")
            return
        if 'released' in self.storage_tree.item(selected[0])['tags']:
            messagebox.showwarning("Склад", "Этот комплект уже выдан")
            return
        storage_id = self.storage_tree.item(selected[0])['values'][0]
        storage = self.service.get_storage_by_id(storage_id)
        if storage is None:
            return
        WarehouseOrderDialog(self.frame, self.db, storage)

    def show_receipt_dialog(self, receipt_file, storage, payment_method):
        """Показывает диалог для печати/просмотра чека и актов"""
        import platform
        
        dialog = tk.Toplevel(self.frame)
        dialog.title("Документы готовы")
        dialog.geometry("450x250")
        dialog.configure(bg=styles.COLORS['bg'])
        
        # Делаем диалог модальным и поверх основного окна
        dialog.transient(self.frame.winfo_toplevel())
        dialog.grab_set()
        
        styles.center_window(dialog, self.frame.winfo_toplevel())
        
        # Поднимаем окно наверх и даем фокус
        dialog.lift()
        dialog.focus_force()
        
        content = ttk.Frame(dialog, style='White.TFrame')
        content.pack(fill='both', expand=True, padx=20, pady=20)
        
        title_label = styles.create_label(content, f"Оплата хранения #{storage.id}", 'CardHeading.TLabel')
        title_label.pack(pady=(0, 10))
        
        payment_text = "Наличные" if payment_method == 'cash' else "Безналичный расчёт"
        info_label = styles.create_label(content, f"Способ оплаты: {payment_text}\nСумма: {int(storage.price)} ₽", 'Card.TLabel')
        info_label.pack(pady=(0, 20))
        
        def print_all_documents():
            """Печать чека оплаты и акта приёма"""
            try:
                log.debug(f"DEBUG: Starting print process")
                
                # Генерируем акт приёма (2 копии)
                self.print_receipt(storage, copies=2)
                storage_act = f"receipts/storage_{storage.id}.pdf"
                log.debug(f"DEBUG: Documents ready - Receipt: {receipt_file}, Storage act: {storage_act}")
                
                if platform.system() == 'Windows':
                    # Открываем и печатаем чек оплаты (1 экземпляр)
                    receipt_abs = os.path.abspath(receipt_file)
                    log.debug(f"DEBUG: Opening receipt: {receipt_abs}")
                    try:
                        os.startfile(receipt_abs, "print")
                    except Exception as e:
                        log.error(f"WARNING: Auto-print failed for receipt: {e}")
                        os.startfile(receipt_abs)
                    
                    # Открываем и печатаем акт приёма (2 экземпляра в одном PDF)
                    storage_act_abs = os.path.abspath(storage_act)
                    log.debug(f"DEBUG: Opening storage act: {storage_act_abs}")
                    try:
                        os.startfile(storage_act_abs, "print")
                    except Exception as e:
                        log.error(f"WARNING: Auto-print failed for storage act: {e}")
                        os.startfile(storage_act_abs)
                    
                    messagebox.showinfo("Печать", f"Комплект #{storage.id} принят на хранение!\n\n✓ Чек оплаты (1 экз.)\n✓ Акт приёма (2 экз.)\n\nДокументы отправлены на печать.\nЕсли автопечать не сработала - напечатайте вручную.")
                else:
                    try:
                        import subprocess
                        subprocess.run(['lp', receipt_file], check=True)
                        subprocess.run(['lp', storage_act], check=True)
                        messagebox.showinfo("Успех", f"Комплект #{storage.id} принят на хранение!\n\nДокументы отправлены на печать")
                    except:
                        messagebox.showinfo("Успех", f"Комплект #{storage.id} принят на хранение!\n\nДокументы сохранены")
                
                dialog.destroy()
                log.debug(f"DEBUG: Print process completed")
                
            except Exception as e:
                import traceback
                log.error(f"ERROR in print_all_documents: {traceback.format_exc()}")
                messagebox.showerror("Ошибка печати", f"Ошибка: {str(e)}\n\nДокументы сохранены в папке receipts/")
        
        # Кнопка печати
        button_frame = ttk.Frame(content, style='White.TFrame')
        button_frame.pack(fill='x', pady=(10, 0))

        styles.create_button(button_frame, "Печать документов", print_all_documents,
                             'Success.TButton').pack(fill='x', expand=True)

        # Наклейка на комплект — только если печать наклеек включена
        # в настройках: без принтера этикеток кнопка только мешала бы
        from services.label_service import LabelService
        if LabelService(self.db).is_enabled():
            styles.create_button(button_frame, "Печать наклейки",
                                 lambda: self.print_storage_label(storage),
                                 'Secondary.TButton').pack(fill='x', expand=True,
                                                           pady=(6, 0))

    def print_storage_label(self, storage):
        """Напечатать наклейку на комплект шин."""
        from services.label_service import LabelService
        from services import ClientService

        try:
            client = ClientService(self.db).find_by_plate(storage.car_number)
            service = LabelService(self.db)
            path = service.generate_storage_label(storage, client=client)
        except Exception as e:
            self.db.rollback()
            messagebox.showerror("Ошибка", f"Не удалось собрать наклейку:\n{e}")
            return

        if service.print_file(path):
            messagebox.showinfo("Наклейка", "Наклейка отправлена на печать")
        else:
            messagebox.showwarning(
                "Наклейка",
                f"Не удалось отправить на печать.\nФайл сохранён:\n{path}")

    def print_label_for_selected(self):
        """Напечатать наклейку для комплекта, выбранного в списке."""
        from services.label_service import LabelService

        selection = self.storage_tree.selection()
        if not selection:
            messagebox.showinfo("Выбор", "Выберите комплект в списке")
            return

        storage_id = int(self.storage_tree.item(selection[0])['values'][0])
        storage = self.service.get_storage_by_id(storage_id)
        if not storage:
            messagebox.showerror("Ошибка", "Комплект не найден")
            return

        if not LabelService(self.db).is_enabled():
            messagebox.showinfo(
                "Печать наклеек выключена",
                "Включите её в настройках:\nПрайс-лист → Настройки → Печать")
            return

        self.print_storage_label(storage)

    def show_expiring(self, days=30):
        """Комплекты, у которых срок на исходе или уже вышел."""
        rows = self.service.expiring(days=days)

        self.search_car_entry.delete(0, 'end')
        self._fill_tree(rows)

        if not rows:
            messagebox.showinfo(
                "Хранение",
                f"В ближайшие {days} дней срок ни у кого не кончается.")

    def open_transit(self):
        TransitDialog(self.frame, self.db, on_change=self.search_storage)

    def open_to_warehouse(self):
        TransitDialog(self.frame, self.db, on_change=self.search_storage, mode='to_warehouse')

    def search_storage(self):
        # Поиск «что помню»: кусок номера, телефон, имя, марка, № комплекта
        storages = self.service.search(self.search_car_entry.get())

        self._fill_tree(storages)

    def _fill_tree(self, storages):
        """Показать в списке именно эти комплекты, и ничего больше."""
        for item in self.storage_tree.get_children():
            self.storage_tree.delete(item)
        
        for storage in storages:
            # Определяем статус и дату выдачи
            status_text = "На хранении" if storage.status == 'stored' else "Выдан"
            if storage.status == 'stored' and storage.delivery_state == 'ordered':
                status_text = ("Едет к " + storage.delivery_for.strftime('%d.%m')) \
                    if storage.delivery_for else "Едет со склада"
            elif storage.status == 'stored' and storage.delivery_state == 'arrived':
                status_text = "Привезли"
            elif storage.status == 'stored' and storage.warehouse_state == 'to_send':
                status_text = "Отвезти на склад"

            release_date = storage.released_date.strftime('%d.%m.%Y %H:%M') if storage.released_date else '-'
            deadline = storage.expires_at.strftime('%d.%m.%Y') if storage.expires_at else '-'
            
            # Вставляем строку с тегом для хранения статуса
            item_id = self.storage_tree.insert('', 'end', 
                values=(
                    storage.id,
                    storage.car_number,
                    storage.storage_type,
                    storage.diameter,
                    storage.brand or '-',
                    f"{int(storage.price)} ₽",
                    storage.accepted_date.strftime('%d.%m.%Y %H:%M'),
                    deadline,
                    status_text,
                    release_date
                ),
                tags=(storage.status,)
            )
            
            # Выделяем выданные комплекты серым цветом
            if storage.status == 'released':
                self.storage_tree.item(item_id, tags=('released',))
            elif storage.expires_at:
                left = (storage.expires_at - get_moscow_time()).days
                if left < 0:
                    self.storage_tree.item(item_id, tags=('overdue',))
                elif left <= 14:
                    self.storage_tree.item(item_id, tags=('expiring',))
    
    def release_storage(self):
        import platform
        
        selected = self.storage_tree.selection()
        if not selected:
            messagebox.showerror("Ошибка", "Выберите комплект для выдачи")
            return
        
        storage_id = self.storage_tree.item(selected[0])['values'][0]
        item_tags = self.storage_tree.item(selected[0])['tags']
        
        # Проверяем статус комплекта
        if item_tags and 'released' in item_tags:
            messagebox.showwarning("Предупреждение", "Этот комплект уже был выдан!")
            return
        
        try:
            # Выдаём комплект (обновляет status='released' и released_date)
            storage = self.service.release_storage(storage_id)
            
            # Наряд остаётся со статусом 'paid' - информация о выдаче хранится в TireStorage
            
            if storage:
                self.print_release_receipt(storage)
                filepath = f"receipts/release_{storage.id}.pdf"
                
                # Диалог выбора действия
                dialog = tk.Toplevel(self.frame)
                dialog.title("Документ готов")
                dialog.geometry("400x200")
                dialog.configure(bg=styles.COLORS['bg'])
                
                # Делаем диалог модальным и поверх основного окна
                dialog.transient(self.frame.winfo_toplevel())
                dialog.grab_set()
                
                styles.center_window(dialog, self.frame.winfo_toplevel())
                
                # Поднимаем окно наверх и даем фокус
                dialog.lift()
                dialog.focus_force()
                
                content = ttk.Frame(dialog, style='White.TFrame')
                content.pack(fill='both', expand=True, padx=20, pady=20)
                
                title_label = styles.create_label(content, f"Акт выдачи #{storage.id} создан", 'CardHeading.TLabel')
                title_label.pack(pady=(0, 20))
                
                def print_release_doc():
                    try:
                        log.debug(f"DEBUG: Starting print process for release act: {filepath}")
                        
                        if platform.system() == 'Windows':
                            filepath_abs = os.path.abspath(filepath)
                            log.debug(f"DEBUG: Opening release act: {filepath_abs}")
                            try:
                                os.startfile(filepath_abs, "print")
                            except Exception as e:
                                log.error(f"WARNING: Auto-print failed: {e}")
                                os.startfile(filepath_abs)
                            
                            messagebox.showinfo("Печать", f"Комплект #{storage.id} выдан!\n\n✓ Акт выдачи (2 экз.)\n\nДокумент отправлен на печать.\nЕсли автопечать не сработала - напечатайте вручную.")
                        else:
                            try:
                                import subprocess
                                subprocess.run(['lp', filepath], check=True)
                                messagebox.showinfo("Успех", f"Комплект #{storage.id} выдан.\nДокумент отправлен на печать")
                            except:
                                messagebox.showinfo("Успех", f"Комплект #{storage.id} выдан.\nДокумент сохранён")
                        
                        dialog.destroy()
                        self.search_storage()
                        log.debug(f"DEBUG: Print completed")
                        
                    except Exception as e:
                        import traceback
                        log.error(f"ERROR in print_release_doc: {traceback.format_exc()}")
                        messagebox.showerror("Ошибка печати", f"Ошибка: {str(e)}\n\nДокумент сохранён: {filepath}")
                
                button_frame = ttk.Frame(content, style='White.TFrame')
                button_frame.pack(fill='x')
                
                styles.create_button(button_frame, "Печать документов", print_release_doc, 'Success.TButton').pack(fill='x', expand=True)
            else:
                messagebox.showerror("Ошибка", "Комплект не найден")
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))
    
    def print_receipt(self, storage, copies=2):
        if not os.path.exists('receipts'):
            os.makedirs('receipts')
        
        # Регистрируем семейство шрифтов DejaVu Sans
        font_name = register_dejavu_fonts()
        
        filename = f'receipts/storage_{storage.id}.pdf'
        c = canvas.Canvas(filename, pagesize=letter)
        
        width, height = letter
        
        for copy in range(copies):
            if copy > 0:
                c.showPage()
            
            # Шапка с логотипом и информацией о компании
            y = draw_company_header(c, width, height, font_name)
            
            # Название документа
            c.setFont(font_name, 16)
            c.drawCentredString(width/2, y, "АКТ ПРИЁМА ШИН НА ХРАНЕНИЕ")
            
            y -= 25
            c.setFont(font_name, 12)
            c.drawCentredString(width/2, y, f"№ {storage.id} от {storage.accepted_date.strftime('%d.%m.%Y %H:%M')}")
            
            y -= 40
            c.line(50, y, width-50, y)
            
            # Информация об автомобиле
            y -= 30
            c.setFont(font_name, 12)
            c.drawString(50, y, f"Номер автомобиля:")
            c.setFont(font_name, 14)
            c.drawString(250, y, storage.car_number)
            
            if storage.driver_license:
                y -= 25
                c.setFont(font_name, 12)
                c.drawString(50, y, f"Водительское удостоверение:")
                c.setFont(font_name, 14)
                c.drawString(250, y, storage.driver_license)
            
            y -= 30
            c.line(50, y, width-50, y)
            
            # Информация о шинах
            y -= 30
            c.setFont(font_name, 12)
            c.drawString(50, y, "Информация о шинах:")
            
            y -= 25
            c.drawString(50, y, f"Тип хранения:")
            c.drawString(250, y, storage.storage_type)
            
            y -= 20
            # Размер шин со штуками; разноширокий — обе оси (02.12.2026)
            from services import tire_sizes
            c.drawString(50, y, "Размер:" if tire_sizes.load(getattr(storage, 'sizes', None)) else "Диаметр:")
            c.drawString(250, y, tire_sizes.label(storage) or storage.diameter)
            
            if storage.wheel_type:
                y -= 20
                c.drawString(50, y, f"Тип дисков:")
                c.drawString(250, y, storage.wheel_type)
            
            y -= 20
            c.drawString(50, y, f"Марка шины:")
            c.drawString(250, y, storage.brand or '-')
            
            y -= 20
            c.drawString(50, y, f"Износ:")
            c.drawString(250, y, storage.wear or '-')
            
            y -= 20
            c.drawString(50, y, f"Повреждения:")
            c.drawString(250, y, storage.damage or 'нет')
            
            if storage.comments:
                y -= 25
                c.drawString(50, y, f"Комментарии:")
                c.setFont(font_name, 11)
                c.drawString(250, y, storage.comments[:50])
            
            y -= 30
            c.line(50, y, width-50, y)
            
            # Стоимость
            y -= 35
            c.setFont(font_name, 16)
            c.drawString(50, y, "СТОИМОСТЬ ХРАНЕНИЯ:")
            c.drawRightString(width-50, y, f"{int(storage.price)} ₽")
            
            y -= 10
            c.line(50, y, width-50, y)
            
            # Подпись и экземпляр
            y -= 50
            c.setFont(font_name, 11)
            c.drawString(50, y, "Принял: _________________")
            c.drawRightString(width-50, y, "Сдал: _________________")
            
            y = 80
            c.setFont(font_name, 10)
            c.drawCentredString(width/2, y, f"Экземпляр {copy + 1} из {copies}")
        
        c.save()
    
    def print_release_receipt(self, storage, copies=2):
        if not os.path.exists('receipts'):
            os.makedirs('receipts')
        
        # Регистрируем семейство шрифтов DejaVu Sans
        font_name = register_dejavu_fonts()
        
        filename = f'receipts/release_{storage.id}.pdf'
        c = canvas.Canvas(filename, pagesize=letter)
        
        width, height = letter
        
        for copy in range(copies):
            if copy > 0:
                c.showPage()
            
            # Шапка с логотипом и информацией о компании
            y = draw_company_header(c, width, height, font_name)
            
            # Название документа
            c.setFont(font_name, 16)
            c.drawCentredString(width/2, y, "АКТ ВЫДАЧИ ШИН С ХРАНЕНИЯ")
            
            y -= 25
            c.setFont(font_name, 12)
            c.drawCentredString(width/2, y, f"№ {storage.id}")
            
            y -= 40
            c.line(50, y, width-50, y)
            
            # Даты
            y -= 30
            c.setFont(font_name, 12)
            c.drawString(50, y, f"Дата приёма:")
            c.drawString(250, y, storage.accepted_date.strftime('%d.%m.%Y %H:%M'))
            
            y -= 20
            c.drawString(50, y, f"Дата выдачи:")
            c.setFont(font_name, 14)
            c.drawString(250, y, storage.released_date.strftime('%d.%m.%Y %H:%M'))
            
            y -= 30
            c.line(50, y, width-50, y)
            
            # Информация об автомобиле
            y -= 30
            c.setFont(font_name, 12)
            c.drawString(50, y, f"Номер автомобиля:")
            c.setFont(font_name, 14)
            c.drawString(250, y, storage.car_number)
            
            if storage.driver_license:
                y -= 25
                c.setFont(font_name, 12)
                c.drawString(50, y, f"Водительское удостоверение:")
                c.setFont(font_name, 14)
                c.drawString(250, y, storage.driver_license)
            
            y -= 30
            c.line(50, y, width-50, y)
            
            # Информация о шинах
            y -= 30
            c.setFont(font_name, 12)
            c.drawString(50, y, "Информация о шинах:")
            
            y -= 25
            c.drawString(50, y, f"Тип хранения:")
            c.drawString(250, y, storage.storage_type)
            
            y -= 20
            # Размер шин со штуками; разноширокий — обе оси (02.12.2026)
            from services import tire_sizes
            c.drawString(50, y, "Размер:" if tire_sizes.load(getattr(storage, 'sizes', None)) else "Диаметр:")
            c.drawString(250, y, tire_sizes.label(storage) or storage.diameter)
            
            if storage.wheel_type:
                y -= 20
                c.drawString(50, y, f"Тип дисков:")
                c.drawString(250, y, storage.wheel_type)
            
            y -= 20
            c.drawString(50, y, f"Марка шины:")
            c.drawString(250, y, storage.brand or '-')
            
            if storage.comments:
                y -= 25
                c.drawString(50, y, f"Комментарии:")
                c.setFont(font_name, 11)
                c.drawString(250, y, storage.comments[:50])
            
            y -= 30
            c.line(50, y, width-50, y)
            
            # Стоимость
            y -= 35
            c.setFont(font_name, 16)
            c.drawString(50, y, "СТОИМОСТЬ ХРАНЕНИЯ:")
            c.drawRightString(width-50, y, f"{int(storage.price)} ₽")
            
            y -= 10
            c.line(50, y, width-50, y)
            
            # Подпись и экземпляр
            y -= 50
            c.setFont(font_name, 11)
            c.drawString(50, y, "Выдал: _________________")
            c.drawRightString(width-50, y, "Получил: _________________")
            
            y = 80
            c.setFont(font_name, 10)
            c.drawCentredString(width/2, y, f"Экземпляр {copy + 1} из {copies}")
        
        c.save()


class WarehouseOrderDialog:
    """
    Заказать комплект со склада: к какому дню и часу он нужен в цеху и
    зачем. Ставит задачу «Привезти со склада» и пишет в Telegram тому,
    кто возит (docs/calendar.md).
    """

    def __init__(self, parent, db, storage):
        from datetime import timedelta
        from services.calendar_service import storage_title
        self.db = db
        self.storage = storage
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("Заказать со склада")
        self.dialog.configure(bg=styles.COLORS['bg_card'])
        self.dialog.transient(parent.winfo_toplevel())
        body = ttk.Frame(self.dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=18, pady=16)
        styles.create_label(body, f"№{storage.id} · {storage_title(storage)}",
                            'CardHeading.TLabel').pack(anchor='w')
        who = storage.car_number + (f" · {storage.client_name}" if storage.client_name else '')
        styles.create_label(body, who, 'Card.TLabel').pack(anchor='w', pady=(2, 10))

        form = ttk.Frame(body, style='White.TFrame')
        form.pack(fill='x')
        styles.create_label(form, "Нужен в цеху:", 'Card.TLabel').grid(row=0, column=0, sticky='w', pady=4)
        when = ttk.Frame(form, style='White.TFrame')
        when.grid(row=0, column=1, sticky='w', padx=(10, 0))
        self.day = styles.create_entry(when, width=12)
        self.day.pack(side='left')
        self.day.insert(0, (get_moscow_time() + timedelta(days=1)).strftime('%d.%m.%Y'))
        self.time = styles.create_entry(when, width=7)
        self.time.pack(side='left', padx=(8, 0))
        self.time.insert(0, '10:00')
        styles.create_label(form, "Зачем:", 'Card.TLabel').grid(row=1, column=0, sticky='w', pady=4)
        self.why = styles.create_entry(form, width=40)
        self.why.grid(row=1, column=1, sticky='w', padx=(10, 0))
        self.why.insert(0, "Запись на перекидку")

        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(fill='x', pady=(14, 0))
        styles.create_button(buttons, "Заказать", self.save, 'Primary.TButton').pack(side='right')
        styles.create_button(buttons, "Отмена", self.dialog.destroy,
                             'Secondary.TButton').pack(side='right', padx=(0, 6))
        styles.center_window(self.dialog, parent.winfo_toplevel())
        self.dialog.grab_set()

    def save(self):
        from services.calendar_service import CalendarService, TaskError, parse_day, clean_time, storage_title
        from services import telegram_outbox
        from utils import format_phone
        try:
            day = parse_day(self.day.get())
            time = clean_time(self.time.get())
            why = self.why.get().strip() or None
            CalendarService(self.db).storage_from_warehouse(self.storage, day, time, why, created_by='Цех')
        except TaskError as e:
            messagebox.showerror("Склад", str(e), parent=self.dialog)
            return
        except Exception as e:
            self.db.rollback()
            messagebox.showerror("Склад", f"Не удалось заказать: {e}", parent=self.dialog)
            return
        storage = self.storage
        who = ' · '.join(x for x in (storage.client_name,
                                     format_phone(storage.client_phone) if storage.client_phone else '') if x)
        text = (f"<b>Привезти со склада</b>\nк {day:%d.%m}" + (f" в {time}" if time else '') +
                f"\n№{storage.id} — {storage_title(storage)}\n{storage.car_number}" +
                (f" · {who}" if who else '') + (f"\nЗачем: {why}" if why else ''))
        telegram_outbox.queue(self.db, 'storage', text)
        self.dialog.destroy()
        messagebox.showinfo("Склад", "Заказано: задача в календаре, сообщение отправлено в Telegram")


class TransitDialog:
    """
    Едут со склада (решение владельца 13.11.2026): заказанные комплекты по
    дате. Привезли — «Приехало»: задача «Привезти» сделана, клиенту
    приходит «колёса приехали, ждём вас на записи».
    """

    def __init__(self, parent, db, on_change=None, mode='transit'):
        from services.tire_storage_service import TireStorageService
        self.db, self.on_change, self.mode = db, on_change, mode
        self.service = TireStorageService(db)
        sending = mode == 'to_warehouse'
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("Надо отвезти на склад" if sending else "Едут со склада")
        self.dialog.configure(bg=styles.COLORS['bg_card'])
        self.dialog.transient(parent.winfo_toplevel())
        body = ttk.Frame(self.dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=18, pady=14)
        styles.create_label(body, "Приняли на хранение — отвезти на склад" if sending
                            else "Заказаны со склада и ещё не приехали", 'CardHeading.TLabel').pack(anchor='w')
        styles.create_label(body, "Отвезли — выберите комплект и нажмите «Отвезли»." if sending
                            else "Привезли — выберите комплект и нажмите «Приехало»: клиенту придёт, "
                                 "что колёса на месте и когда его ждём.", 'Muted.TLabel').pack(anchor='w', pady=(2, 8))
        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(side='bottom', fill='x', pady=(10, 0))
        styles.create_button(buttons, "Отвезли" if sending else "Приехало", self.arrived,
                             'Success.TButton').pack(side='left')
        styles.create_button(buttons, "Закрыть", self.dialog.destroy, 'Secondary.TButton').pack(side='right')
        self.tree = ttk.Treeview(body, columns=('id', 'when', 'plate', 'set', 'client'), show='headings', height=10)
        for key, title, width in (('id', '№', 50), ('when', 'Отвезти до' if sending else 'К дате', 120),
                                  ('plate', 'Номер авто', 110),
                                  ('set', 'Комплект', 260), ('client', 'Клиент', 200)):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor='w' if key in ('set', 'client') else 'center')
        self.tree.pack(fill='both', expand=True)
        self.tree.tag_configure('late', foreground='#b91c1c')
        self.fill()
        styles.center_window(self.dialog, parent.winfo_toplevel())

    def fill(self):
        from services.calendar_service import storage_title
        self.tree.delete(*self.tree.get_children())
        now = get_moscow_time()
        sending = self.mode == 'to_warehouse'
        rows = self.service.to_warehouse() if sending else self.service.in_transit()
        for row in rows:
            moment = row.warehouse_due if sending else row.delivery_for
            when = moment.strftime('%d.%m %H:%M').replace(' 00:00', '') if moment else '—'
            late = moment is not None and moment.replace(tzinfo=None) < now.replace(tzinfo=None)
            self.tree.insert('', 'end', iid=str(row.id), values=(
                row.id, when, row.car_number, storage_title(row),
                ' · '.join(x for x in (row.client_name, row.client_phone) if x)),
                tags=('late',) if late else ())
        if not self.tree.get_children():
            self.tree.insert('', 'end', iid='empty', values=(
                '', '', '', 'Отвозить нечего' if sending else 'Ничего не едет', ''))

    def arrived(self):
        from models import TireStorage
        chosen = [i for i in self.tree.selection() if i != 'empty']
        if not chosen:
            messagebox.showinfo("Едут со склада", "Выберите комплект в списке.", parent=self.dialog)
            return
        for item in chosen:
            row = self.db.query(TireStorage).get(int(item))
            try:
                if self.mode == 'to_warehouse':
                    self.service.mark_sent(row)
                else:
                    self.service.mark_arrived(row, by='Цех')
            except ValueError as e:
                messagebox.showerror("Едут со склада", str(e), parent=self.dialog)
                return
        self.fill()
        if self.on_change:
            self.on_change()
        if self.mode != 'to_warehouse':
            messagebox.showinfo("Едут со склада", "Отмечено: приехало. Клиенту придёт сообщение, "
                                                  "что колёса на месте.", parent=self.dialog)
