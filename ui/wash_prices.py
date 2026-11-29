"""
Прайс мойки: услуги и цены по классу машины (services/directions.py).

Открывается из «Прайс-листа» кнопкой «Мойка», когда мойка включена.
Цена правится двойным щелчком и сохраняется сразу — с записью в журнал
действий, как и правка цен шиномонтажа.

Товар мойки (ароматизатор, салфетки) — с одной ценой на все классы и
необязательной закупкой; зарплата с него не начисляется. Склад включён —
товар заводится и на складе, цена у них общая (docs/stock.md).
"""
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

import styles
from models import Service
from services import directions
from services.wash_timing import PALETTE, service_color


class ServiceEditor:
    """
    Услуга мойки: цена и время по классу машины и цвет на графике постов
    (макет «Прайс мойки», согласован 27.11.2026). Время подставляется в
    наряд по классу; там его можно поменять для конкретной машины.
    """

    def __init__(self, parent, db, service, on_saved=None):
        self.db, self.service, self.on_saved = db, service, on_saved
        self.dialog = tk.Toplevel(parent)
        self.dialog.title(service.name)
        self.dialog.configure(bg=styles.COLORS['bg_card'])
        self.dialog.transient(parent.winfo_toplevel())
        self.dialog.grab_set()
        body = ttk.Frame(self.dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=18, pady=14)
        styles.create_label(body, service.name, 'CardHeading.TLabel').grid(row=0, column=0, columnspan=3,
                                                                          sticky='w', pady=(0, 8))
        for column, title in enumerate(('Класс', 'Цена, ₽', 'Время, мин')):
            ttk.Label(body, text=title, background=styles.COLORS['bg_card'],
                      foreground=styles.COLORS['text_secondary'],
                      font=(styles.DEFAULT_FONT, 9, 'bold')).grid(row=1, column=column, sticky='w', padx=(0, 12))
        self.entries = {}
        for row, wash_class in enumerate(directions.WASH_CLASSES, start=2):
            ttk.Label(body, text=directions.class_title(wash_class), background=styles.COLORS['bg_card'],
                      font=styles.FONTS['normal']).grid(row=row, column=0, sticky='w', pady=3, padx=(0, 12))
            price = ttk.Entry(body, width=10, font=styles.FONTS['normal'], justify='right')
            price.insert(0, f'{getattr(service, f"price_{wash_class}") or 0:g}')
            price.grid(row=row, column=1, sticky='w', padx=(0, 12))
            minutes = ttk.Entry(body, width=8, font=styles.FONTS['normal'], justify='right')
            minutes.insert(0, str(getattr(service, f'minutes_{wash_class}') or 0))
            minutes.grid(row=row, column=2, sticky='w')
            self.entries[wash_class] = (price, minutes)
        colors = tk.Frame(body, bg=styles.COLORS['bg_card'])
        colors.grid(row=7, column=0, columnspan=3, sticky='w', pady=(12, 0))
        tk.Label(colors, text='Цвет на графике постов:', bg=styles.COLORS['bg_card'],
                 font=styles.FONTS['normal']).pack(side='left', padx=(0, 8))
        self.color = service_color(service)
        self.swatches = {}
        for color in PALETTE:
            swatch = tk.Label(colors, bg=color, width=2, height=1, cursor='hand2',
                              highlightthickness=3, highlightbackground=styles.COLORS['bg_card'])
            swatch.pack(side='left', padx=2)
            swatch.bind('<Button-1>', lambda e, c=color: self._pick(c))
            self.swatches[color] = swatch
        self._pick(self.color)
        ttk.Label(body, text='Время подставляется в наряд по классу машины. В наряде его можно\n'
                             'поменять для конкретной машины — прайс от этого не меняется.',
                  background=styles.COLORS['bg_card'], foreground=styles.COLORS['text_secondary'],
                  font=(styles.DEFAULT_FONT, 9)).grid(row=8, column=0, columnspan=3, sticky='w', pady=(10, 0))
        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.grid(row=9, column=0, columnspan=3, sticky='e', pady=(12, 0))
        styles.create_button(buttons, 'Отмена', self.dialog.destroy, 'Secondary.TButton').pack(side='right')
        styles.create_button(buttons, 'Сохранить', self.save, 'Primary.TButton').pack(side='right', padx=(0, 8))
        styles.center_window(self.dialog, parent.winfo_toplevel())

    def _pick(self, color):
        self.color = color
        for value, swatch in self.swatches.items():
            swatch.config(highlightbackground=styles.COLORS['text'] if value == color
                          else styles.COLORS['bg_card'])

    def save(self):
        values = {}
        for wash_class, (price, minutes) in self.entries.items():
            title = directions.class_title(wash_class).lower()
            try:
                values[wash_class] = (float(price.get().replace(',', '.').replace(' ', '') or 0),
                                      int(minutes.get().strip() or 0))
            except ValueError:
                messagebox.showerror('Прайс мойки', f'{title}: цена — числом, время — целым числом минут',
                                     parent=self.dialog)
                return
            if values[wash_class][0] < 0 or not 0 <= values[wash_class][1] <= 24 * 60 * 7:
                messagebox.showerror('Прайс мойки', f'{title}: цена не меньше 0, время — от 0 до недели',
                                     parent=self.dialog)
                return
        service = self.service
        changes = []
        for wash_class, (price, minutes) in values.items():
            title = directions.class_title(wash_class)
            old_price = getattr(service, f'price_{wash_class}') or 0
            old_minutes = getattr(service, f'minutes_{wash_class}') or 0
            if round(old_price, 2) != round(price, 2):
                changes.append(f'{title}: {old_price:.0f} → {price:.0f} ₽')
            if old_minutes != minutes:
                changes.append(f'{title}: {old_minutes} → {minutes} мин')
            setattr(service, f'price_{wash_class}', price)
            setattr(service, f'minutes_{wash_class}', minutes)
        if self.color != service_color(service) or service.color is None:
            if service.color is not None:
                changes.append('цвет')
            service.color = self.color
        self.db.commit()
        self.dialog.destroy()
        if self.on_saved:
            self.on_saved(service, changes)


class WashPrices:
    def __init__(self, parent, db):
        self.db = db
        self.dialog = tk.Toplevel(parent)
        self.dialog.title('Прайс мойки')
        self.dialog.geometry('900x540')
        self.dialog.configure(bg=styles.COLORS['bg_card'])
        self.dialog.transient(parent.winfo_toplevel())
        body = ttk.Frame(self.dialog, style='White.TFrame')
        body.pack(fill='both', expand=True, padx=16, pady=14)
        styles.create_label(body, 'Прайс мойки', 'CardHeading.TLabel').pack(anchor='w')
        ttk.Label(body, text='Цена и время — по классу машины, у товара цена одна на все. '
                             'Двойной щелчок по услуге — цена, время и цвет на графике постов.',
                  font=styles.FONTS['small'], foreground=styles.COLORS['text_secondary'],
                  background=styles.COLORS['bg_card']).pack(anchor='w', pady=(2, 10))

        columns = ['Услуга'] + [directions.WASH_CLASS_TITLES[c] for c in directions.WASH_CLASSES]
        self.tree = ttk.Treeview(body, columns=columns, show='headings', height=14)
        self.tree.heading('Услуга', text='Услуга')
        self.tree.column('Услуга', width=260, anchor='w')
        for title in columns[1:]:
            self.tree.heading(title, text=title)
            self.tree.column(title, width=140, anchor='center')
        self.tree.pack(fill='both', expand=True)
        self.tree.bind('<Double-1>', self.edit_price)

        buttons = ttk.Frame(body, style='White.TFrame')
        buttons.pack(fill='x', pady=(10, 0))
        for text, command in (('+ Услуга', self.add), ('+ Товар', self.add_goods),
                              ('Переименовать', self.rename),
                              ('Цена в наряде', self.toggle_editable),
                              ('Убрать', self.remove)):
            styles.create_button(buttons, text, command, 'Secondary.TButton').pack(side='left', padx=(0, 6))
        styles.create_button(buttons, 'Закрыть', self.dialog.destroy,
                             'Secondary.TButton').pack(side='right')
        self.load()
        styles.center_window(self.dialog, parent.winfo_toplevel())

    def services(self):
        return self.db.query(Service).filter(
            Service.direction == directions.WASH,
            Service.is_active.isnot(False)).order_by(Service.is_goods, Service.name).all()

    def load(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        for service in self.services():
            if service.is_goods:
                price = f'{service.flat_price or 0:.0f}'
                values = [f'{service.name} · товар'] + [price] * len(directions.WASH_CLASSES)
                self.tree.insert('', 'end', values=values, tags=(str(service.id),))
                continue
            # Плавающая цена: вписывают в наряде, цена класса — только подсказка.
            # Рядом с ценой — минуты: столько машина займёт пост
            title = f'{service.name} · цена в наряде' if service.editable_price else service.name
            values = ['■ ' + title] + [
                f'{getattr(service, f"price_{c}") or 0:.0f} ₽ · {getattr(service, f"minutes_{c}") or 0} мин'
                for c in directions.WASH_CLASSES]
            # Строка — цветом услуги на графике постов
            color_tag = f'c{service.id}'
            self.tree.tag_configure(color_tag, foreground=service_color(service))
            self.tree.insert('', 'end', values=values, tags=(str(service.id), color_tag))

    def _selected(self):
        chosen = self.tree.selection()
        if not chosen:
            messagebox.showinfo('Прайс мойки', 'Выберите услугу', parent=self.dialog)
            return None
        service_id = int(self.tree.item(chosen[0])['tags'][0])
        return self.db.query(Service).filter(Service.id == service_id).first()

    def _log(self, text):
        try:
            from services.audit_service import AuditService
            AuditService(self.db).log(AuditService.PRICE_CHANGE, text, entity_type='service')
        except Exception:
            self.db.rollback()

    def edit_price(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return
        self.tree.selection_set(row)
        service = self._selected()
        if service is None:
            return
        if service.is_goods:
            self.edit_goods(service)
            return
        ServiceEditor(self.dialog, self.db, service, on_saved=self._edited)

    def _edited(self, service, changes):
        if changes:
            self._log(f'Мойка «{service.name}»: ' + '; '.join(changes))
        self.load()

    def add(self):
        name = simpledialog.askstring('Новая услуга мойки', 'Название:', parent=self.dialog)
        name = (name or '').strip()
        if not name:
            return
        if self.db.query(Service).filter(Service.name == name, Service.direction == directions.WASH,
                                         Service.is_active.isnot(False)).first():
            messagebox.showerror('Прайс мойки', 'Такая услуга уже есть', parent=self.dialog)
            return
        editable = messagebox.askyesno(
            'Новая услуга мойки',
            f'«{name}»: цену вписывать в наряде (плавающая)?\n\n'
            'Да — цену ставят в наряде, цены по классам будут подсказкой.\n'
            'Нет — цена по классу машины из прайса.', parent=self.dialog)
        self.db.add(Service(name=name, vehicle_type='all', direction=directions.WASH,
                            editable_price=editable, is_active=True))
        self.db.commit()
        self._log(f'Мойка: добавлена услуга «{name}»' + (' (цена в наряде)' if editable else ''))
        self.load()

    def toggle_editable(self):
        """Плавающая цена вкл/выкл: в наряде цену такой услуги можно вписать свою."""
        service = self._selected()
        if service is None:
            return
        if service.is_goods:
            messagebox.showinfo('Прайс мойки', 'У товара цена одна — двойной щелчок по цене',
                                parent=self.dialog)
            return
        turn_on = not service.editable_price
        question = (f'«{service.name}»: цену вписывать в наряде?\n\n'
                    'Цены по классам останутся подсказкой.' if turn_on else
                    f'«{service.name}»: снова брать цену по классу из прайса?')
        if not messagebox.askyesno('Цена в наряде', question, parent=self.dialog):
            return
        service.editable_price = turn_on
        self.db.commit()
        self._log(f'Мойка «{service.name}»: цена ' + ('в наряде' if turn_on else 'по прайсу'))
        self.load()

    def _stock_item(self, service):
        from models.stock import StockItem
        return self.db.query(StockItem).filter(StockItem.service_id == service.id,
                                               StockItem.is_active.isnot(False)).first()

    def _ask_goods(self, name='', price='', purchase=''):
        name = simpledialog.askstring('Товар мойки', 'Название:', initialvalue=name,
                                      parent=self.dialog)
        name = (name or '').strip()
        if not name:
            return None
        price = simpledialog.askfloat('Товар мойки', f'{name}: цена, ₽', minvalue=0,
                                      initialvalue=price or None, parent=self.dialog)
        if price is None:
            return None
        purchase = simpledialog.askstring('Товар мойки', 'Закупка, ₽ (можно пусто):',
                                          initialvalue=purchase, parent=self.dialog)
        purchase = (purchase or '').strip().replace(',', '.')
        try:
            purchase = float(purchase) if purchase else None
        except ValueError:
            messagebox.showerror('Товар мойки', 'Закупка — числом или пусто', parent=self.dialog)
            return None
        return name, price, purchase

    def add_goods(self):
        answer = self._ask_goods()
        if answer is None:
            return
        name, price, purchase = answer
        if self.db.query(Service).filter(Service.name == name, Service.direction == directions.WASH,
                                         Service.is_active.isnot(False)).first():
            messagebox.showerror('Прайс мойки', 'Такая позиция уже есть', parent=self.dialog)
            return
        from services.stock_service import StockService
        stock = StockService(self.db)
        if stock.enabled():
            from models.stock import GOODS
            stock.save_item(None, direction=directions.WASH, kind=GOODS, name=name,
                            price=price, purchase_price=purchase, unit='шт')
        else:
            self.db.add(Service(name=name, vehicle_type='all', direction=directions.WASH,
                                is_goods=True, flat_price=price, purchase_price=purchase or 0.0,
                                is_active=True))
            self.db.commit()
        self._log(f'Мойка: добавлен товар «{name}», {price:.0f} ₽')
        self.load()

    def edit_goods(self, service):
        old = service.flat_price or 0
        answer = self._ask_goods(service.name, old,
                                 f'{service.purchase_price:g}' if service.purchase_price else '')
        if answer is None:
            return
        name, price, purchase = answer
        item = self._stock_item(service)
        if item is not None:
            from services.stock_service import StockService
            StockService(self.db).save_item(item, name=name, price=price,
                                            purchase_price=purchase if purchase is not None else '')
        else:
            service.name, service.flat_price = name, price
            service.purchase_price = purchase or 0.0
            self.db.commit()
        self._log(f'Мойка, товар «{name}»: {old:.0f} → {price:.0f} ₽')
        self.load()

    def rename(self):
        service = self._selected()
        if service is None:
            return
        name = simpledialog.askstring('Переименовать', 'Новое название:',
                                      initialvalue=service.name, parent=self.dialog)
        name = (name or '').strip()
        if not name or name == service.name:
            return
        old = service.name
        service.name = name
        item = self._stock_item(service)
        if item is not None:
            item.name = name
        self.db.commit()
        self._log(f'Мойка: «{old}» → «{name}»')
        self.load()

    def remove(self):
        service = self._selected()
        if service is None:
            return
        if not messagebox.askyesno('Прайс мойки', f'Убрать «{service.name}» из прайса?',
                                   parent=self.dialog):
            return
        # Не удаляем: по ней могут быть закрытые наряды
        service.is_active = False
        item = self._stock_item(service)
        if item is not None:
            item.is_active = False
        self.db.commit()
        self._log(f'Мойка: убрана услуга «{service.name}»')
        self.load()
