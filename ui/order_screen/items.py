"""
Позиции наряда: добавление услуг, количество, цена, скидки.

Всё, что меняет состав наряда и его строки, собрано здесь: правка
количества и цены прямо в таблице, скидка на позицию, удаление строки
и перерисовка списка.
"""
import tkinter as tk
from tkinter import messagebox, simpledialog

from services import OrderService
from services.wheel_service import WheelSettings, item_title
from services.wheel_service import parse as parse_wheels
from utils import retry_after_rollback
from ui import wheel_picker
from ui.order_screen.shift_guard import needs_shift

class OrderItemsMixin:
    """Работа со списком услуг наряда."""

    @needs_shift
    def add_service_by_name(self, service_name):
        from models import Service
        vehicle_type = self.order.vehicle_type

        def find_service():
            # Сначала ищем услугу для этого типа транспорта,
            # затем общую для всех типов
            # Скрытые из прайса строки не берём: иначе вместо основной
            # цены мог попасться скрытый дубль
            found = self.db.query(Service).filter(
                Service.name == service_name,
                Service.vehicle_type == vehicle_type,
                Service.is_active.isnot(False)
            ).first()
            if not found:
                found = self.db.query(Service).filter(
                    Service.name == service_name,
                    Service.vehicle_type == 'all',
                    Service.is_active.isnot(False)
                ).first()
            return found

        try:
            service = retry_after_rollback(self.db, find_service)
        except Exception as e:
            messagebox.showerror("Ошибка", f"Ошибка добавления услуги: {str(e)}")
            return

        if service:
            self.add_service(service)
        else:
            messagebox.showerror("Ошибка", f"Услуга '{service_name}' не найдена")

    @needs_shift
    def add_service(self, service):
        # Ремонт и правка: сначала — на каком колесе. «Пропустить» —
        # добавить без колеса, «Отмена» — не добавлять: пробили по ошибке
        wheels = None
        try:
            asks = retry_after_rollback(
                self.db, lambda: WheelSettings(self.db).asks(service.name))
        except Exception:
            asks = False
        if asks:
            already = []
            for item in self.order_service.get_order_items(self.order.id):
                if item.service_id == service.id:
                    already = parse_wheels(item.wheels)
            wheels = wheel_picker.pick_wheels(
                self.frame, self.order.vehicle_type, service.name,
                already=already)
            if wheels is None:
                return

        def add():
            self.order_service.add_service_to_order(self.order.id, service.id,
                                                    wheels=wheels)
            self.refresh_items()

        try:
            retry_after_rollback(self.db, add)
        except Exception as e:
            messagebox.showerror("Ошибка", str(e))

    @needs_shift
    def on_double_click(self, event):
        # Определяем на какую колонку кликнули
        region = self.items_tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        
        column = self.items_tree.identify_column(event.x)
        selected = self.items_tree.selection()
        if not selected:
            return
        # Работа у партнёра — карточка работы, где бы ни щёлкнули
        item_id = int(self.items_tree.item(selected[0])['tags'][0])
        partner_item = next((i for i in self.order_service.get_order_items(self.order.id)
                             if i.id == item_id and getattr(i, 'partner_task_uid', None)), None)
        if partner_item is not None:
            self.open_partner_job(partner_item)
            return
        
        # Колонка по названию, а не по номеру: у мойки между ценой и
        # скидкой стоят минуты, и номера у блоков разные
        shown = self.items_tree['displaycolumns']
        if not shown or shown[0] == '#all':
            shown = self.items_tree['columns']
        try:
            name = shown[int(column.lstrip('#')) - 1]
        except (ValueError, IndexError):
            return
        # Название — у ремонта и правки переотметить колёса
        if name == 'Услуга':
            self.edit_wheels(selected[0])
        elif name == 'Кол-во':
            self.edit_quantity_inline(selected[0], event)
        elif name == 'Цена':
            self.edit_price_inline(selected[0], event)
        elif name == 'Скидка':
            self.edit_discount(selected[0])
        elif name == 'Мин':
            self.edit_minutes_inline(selected[0])
        elif name == 'Кто':
            item_id = int(self.items_tree.item(selected[0])['tags'][0])
            item = next((i for i in self.order_service.get_order_items(self.order.id)
                         if i.id == item_id), None)
            if item is not None:
                self.choose_item_employee(item)

    @needs_shift
    def edit_minutes_inline(self, item_id_str):
        """Минуты строки (мойка, шиномонтаж на постах): для этой машины, прайс не меняется."""
        from models import WorkOrderItem
        from services.wash_timing import timing_for

        item_id = int(self.items_tree.item(item_id_str)['tags'][0])
        item = self.db.query(WorkOrderItem).filter(WorkOrderItem.id == item_id).first()
        if item is None or self.order.status == 'paid':
            return
        timing = timing_for(self.db, getattr(item, 'direction', None) or 'tire')
        if not timing.is_line(item) or timing.total() <= 0:
            return
        if getattr(self, 'edit_entry', None):
            self.edit_entry.destroy()
            self.edit_entry = None
        box = self.items_tree.bbox(item_id_str, 'Мин')
        if not box:
            return
        x, y, width, height = box
        self.edit_entry = tk.Entry(self.items_tree, justify='center')
        self.edit_entry.place(x=x, y=y, width=width, height=height)
        self.edit_entry.insert(0, str(timing.line_minutes(item, self.order.wash_class)))
        self.edit_entry.select_range(0, tk.END)
        self.edit_entry.focus_set()

        def save(event=None):
            entry = self.edit_entry
            if entry is None:
                return
            value = entry.get()
            entry.destroy()
            self.edit_entry = None
            try:
                timing.set_line_minutes(item, value)
            except ValueError as e:
                messagebox.showerror('Минуты', str(e))
                return
            self.refresh_items()

        def cancel(event=None):
            if self.edit_entry is not None:
                self.edit_entry.destroy()
                self.edit_entry = None

        self.edit_entry.bind('<Return>', save)
        self.edit_entry.bind('<FocusOut>', save)
        self.edit_entry.bind('<Escape>', cancel)

    @needs_shift
    def edit_wheels(self, item_id_str):
        """Ошиблись колесом — двойной клик по названию и отметить заново."""
        from models import WorkOrderItem

        item_id = int(self.items_tree.item(item_id_str)['tags'][0])
        item = self.db.query(WorkOrderItem).filter(
            WorkOrderItem.id == item_id).first()
        if item is None or item.service is None:
            return
        if not item.wheels and not WheelSettings(self.db).asks(item.service.name):
            return

        wheels = wheel_picker.pick_wheels(
            self.frame, self.order.vehicle_type, item.service.name,
            initial=parse_wheels(item.wheels))
        if wheels is None:
            return
        try:
            self.order_service.set_item_wheels(item_id, wheels)
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
            return
        self.refresh_items()

    @needs_shift
    def edit_quantity_inline(self, item_id_str, event):
        # Получаем данные позиции
        item_id = int(self.items_tree.item(item_id_str)['tags'][0])
        item = next((i for i in self.order_service.get_order_items(self.order.id) if i.id == item_id), None)
        
        if not item:
            return
        
        # Удаляем предыдущий Entry если он есть. Поле заводится здесь же:
        # раньше его не было нигде, и двойной щелчок по «Кол-во» падал
        if getattr(self, 'edit_entry', None):
            self.edit_entry.destroy()
            self.edit_entry = None
        
        # Получаем координаты ячейки
        x, y, width, height = self.items_tree.bbox(item_id_str, 'Кол-во')
        
        # Создаём Entry поверх ячейки
        self.edit_entry = tk.Entry(self.items_tree, justify='center')
        self.edit_entry.place(x=x, y=y, width=width, height=height)
        self.edit_entry.insert(0, str(item.quantity))
        self.edit_entry.select_range(0, tk.END)
        self.edit_entry.focus_set()
        
        def save_inline(event=None):
            try:
                quantity = int(self.edit_entry.get())
                if quantity < 1:
                    messagebox.showerror("Ошибка", "Количество должно быть больше 0")
                    return
                
                # Сохраняем все остальные поля без изменений
                self.order_service.update_item_full(
                    item_id, 
                    quantity, 
                    item.price, 
                    item.discount_percent, 
                    item.comment or ""
                )
                self.refresh_items()
                
                if self.edit_entry:
                    self.edit_entry.destroy()
                    self.edit_entry = None
            except ValueError:
                messagebox.showerror("Ошибка", "Введите число")
        
        def cancel_inline(event=None):
            if self.edit_entry:
                self.edit_entry.destroy()
                self.edit_entry = None
        
        # Горячие клавиши
        self.edit_entry.bind('<Return>', save_inline)
        self.edit_entry.bind('<KP_Enter>', save_inline)
        self.edit_entry.bind('<Escape>', cancel_inline)
        self.edit_entry.bind('<FocusOut>', save_inline)

    @needs_shift
    def edit_price_inline(self, item_id_str, event):
        # Получаем данные позиции
        item_id = int(self.items_tree.item(item_id_str)['tags'][0])
        item = next((i for i in self.order_service.get_order_items(self.order.id) if i.id == item_id), None)
        
        if not item:
            return
        
        # ПРОВЕРКА: редактировать можно только если editable_price = True
        service_name = item.service.name
        if not item.service.editable_price:
            messagebox.showwarning(
                "Редактирование недоступно", 
                f"У услуги '{service_name}' цена из прайса.\n\n"
                f"Чтобы вписывать цену в наряде, включите ей «Цена в наряде» "
                f"в прайсе (у мойки — в прайсе мойки)."
            )
            return
        
        # Диалоговое окно для редактирования цены (работает везде, включая Windows)
        from tkinter import simpledialog
        
        new_price = simpledialog.askfloat(
            "Изменение цены",
            f"Введите новую цену для '{service_name}':\n(текущая цена: {item.price:.2f} ₽)",
            initialvalue=item.price,
            minvalue=0.01,
            parent=self.frame
        )
        
        if new_price is not None and new_price > 0:
            try:
                # Сохраняем новую цену
                self.order_service.update_item_full(
                    item_id, 
                    item.quantity, 
                    new_price, 
                    item.discount_percent, 
                    item.comment or ""
                )
                self.refresh_items()
            except Exception as e:
                messagebox.showerror("Ошибка", f"Не удалось изменить цену: {str(e)}")

    @needs_shift
    def edit_discount(self, item_id_str):
        """
        Скидка по отдельной услуге: двойной клик по колонке «Скидка %».

        Вводить можно любое число от нуля до максимума, заданного для этой
        услуги. Выставленное вручную значение общая скидка на наряд
        больше не перезаписывает.
        """
        item_id = int(self.items_tree.item(item_id_str)['tags'][0])
        item = next((i for i in self.order_service.get_order_items(self.order.id)
                     if i.id == item_id), None)
        if not item:
            return

        limit = self.order_service.max_discount_for(item)
        if limit <= 0:
            messagebox.showinfo(
                "Скидка недоступна",
                f"Для услуги «{item.service.name}» скидка не предусмотрена.")
            return

        value = simpledialog.askinteger(
            "Скидка на услугу",
            f"«{item.service.name}»\n\n"
            f"Скидка в процентах (от 0 до {limit}):",
            initialvalue=item.discount_percent or 0,
            minvalue=0, maxvalue=limit,
            parent=self.frame
        )
        if value is None:
            return

        try:
            self.order_service.set_item_discount(item_id, value)
            self.refresh_items()
        except ValueError as e:
            messagebox.showerror("Ошибка", str(e))
        except Exception as e:
            self.db.rollback()
            messagebox.showerror("Ошибка", f"Не удалось изменить скидку: {e}")

    @needs_shift
    def delete_item(self, event):
        selected = self.items_tree.selection()
        if not selected:
            return
        
        item_id = int(self.items_tree.item(selected[0])['tags'][0])
        self.order_service.delete_item(item_id)
        self.refresh_items()

    @needs_shift
    def apply_rim_discount(self):
        discount = int(self.rim_discount_var.get())
        self.order_service.update_rim_discount(self.order.id, discount)
        self.db.refresh(self.order)
        self.refresh_items()

    @needs_shift
    def apply_general_discount(self):
        discount = int(self.general_discount_var.get())
        self.order_service.update_general_discount(self.order.id, discount)
        self.db.refresh(self.order)
        self.refresh_items()

    def refresh_items(self):
        def reload():
            loaded = self.order_service.get_order_items(self.order.id)
            self.db.refresh(self.order)
            return loaded

        items = retry_after_rollback(self.db, reload)

        # Направления наряда поменялись — сначала перестроить блоки
        from services import directions as _directions
        trees = getattr(self, 'trees', None) or {'tire': self.items_tree}
        shop_now = any((getattr(i, 'direction', None) or 'tire') == _directions.SHOP for i in items)
        if hasattr(self, 'render_blocks') and (
                _directions.parse(self.order.directions) != getattr(self, '_rendered_directions', None)
                or shop_now != bool(getattr(self, '_has_shop', False))):
            self.render_blocks()
            trees = self.trees
        for tree in trees.values():
            for row in tree.get_children():
                tree.delete(row)

        # Обновляем значения в комбобоксах
        self.rim_discount_var.set(str(self.order.rim_discount))
        self.general_discount_var.set(str(self.order.general_discount))
        
        # Отображаем позиции
        # Считаем теми же функциями, что касса и чек, — числа на экране
        # и в распечатанном чеке всегда совпадают
        total_without_discount = 0
        for item in items:
            total_without_discount += OrderService.item_total_without_discount(item)
            item_total = OrderService.item_total(item)

            # Скидка позиции. Звёздочка означает, что её задали вручную
            # и общая скидка на наряд её не перезапишет
            discount_display = f"{item.discount_percent}%"
            if item.discount_manual:
                discount_display += " *"

            who = ''
            from services import directions as _directions
            from ui.order_screen.directions import employee_name, short_name
            from services.salary_service import ids_of
            washers = self.order_service.wash_masters(self.order)
            own = ids_of(getattr(item, 'employee_ids', None))
            if (getattr(item, 'direction', None) or 'tire') == _directions.SHOP:
                who = employee_name(self.db, item.employee_id) if item.employee_id else 'выбрать ▾'
            elif own:
                # Строку делал не тот, кто в наряде
                who = ', '.join(short_name(self.db, i) for i in own)
            elif (getattr(item, 'direction', None) or 'tire') == _directions.TIRE:
                who = 'как в наряде'
            elif (getattr(item, 'direction', None) or 'tire') == _directions.WASH and washers:
                # Мойку делят мойщики машины — у каждой строки они все
                from ui.order_screen.directions import short_name
                who = ', '.join(short_name(self.db, i) for i in washers)
            elif _directions.assigned(self.db, getattr(item, 'direction', None) or 'tire'):
                who = employee_name(self.db, item.employee_id) if item.employee_id else 'выбрать ▾'
            from ui.order_screen.blocks import block_of, PARTNER
            if block_of(item) == PARTNER:
                from services.partner_service import PartnerService, STATUS_TITLES
                job = PartnerService(self.db).job(item.partner_task_uid)
                who = STATUS_TITLES.get(job.partner_status, '') if job is not None else ''
            tree = trees.get(block_of(item)) or next(iter(trees.values()))
            from services.wash_timing import timing_for
            line_timing = timing_for(self.db, getattr(item, 'direction', None) or 'tire')
            minutes = line_timing.is_line(item) and line_timing.line_minutes(item, self.order.wash_class)
            tree.insert('', 'end', values=(
                item_title(item),
                item.quantity,
                f"{item.price:.2f}",
                discount_display,
                f"{item_total:.2f}",
                who,
                minutes if minutes is not False else ''
            ), tags=(str(item.id),))

        if hasattr(self, 'refresh_block_summaries'):
            self.refresh_block_summaries(items)
        if hasattr(self, 'refresh_wash_timer'):
            self.refresh_wash_timer()
        # Скидка на диски — только при шиномонтаже в наряде
        rim_box = getattr(self, 'rim_box', None)
        if rim_box is not None:
            tire = _directions.TIRE in _directions.parse(self.order.directions)
            if tire and not rim_box.winfo_manager():
                rim_box.pack(side='left', before=rim_box.master.winfo_children()[2])
            elif not tire and rim_box.winfo_manager():
                rim_box.pack_forget()

        total_with_discount = self.order_service.calculate_total(self.order.id)
        
        # Обновляем лейблы с ценами
        self.price_label.config(text=f"{total_without_discount:.2f} руб.")
        
        if total_with_discount < total_without_discount:
            self.discount_price_label.config(text=f"{total_with_discount:.2f} руб. со скидкой")
        else:
            self.discount_price_label.config(text="")

        # Расходники показываем, только если они есть: пока себестоимости
        # не заполнены, строка не мозолит глаза
        consumables = self.order_service.calculate_consumables(self.order.id)
        if consumables > 0:
            base = self.order_service.calculate_salary_base(self.order.id)
            self.salary_base_label.config(
                text=f"Расходники: {consumables:.0f} руб.  ·  База для ЗП: {base:.0f} руб."
            )
        else:
            self.salary_base_label.config(text="")

        self.refresh_time_display()
        
        # Обновляем список сотрудников
        self.update_employees_display()
