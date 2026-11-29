"""
Учёт времени работы и автосохранение состава наряда.

Плановое время, отсчёт фактического, автосохранение состава и
показ мастеров, занятых на наряде.
"""
from tkinter import messagebox

from utils import retry_after_rollback
from logger import log

class OrderTimingMixin:
    """Время наряда и сохранение его состава."""

    def refresh_time_display(self):
        """
        Показать плановое время и, если состав менялся, каким оно станет.

        Мастер должен видеть, что его правки ещё не учтены в очереди —
        иначе он решит, что программа сломалась, или уйдёт, не сохранив.
        """
        # Только мойка — время мойки, а не норматив шиномонтажа: «станет
        # 10 мин» у мойки на полтора часа только путало (27.11.2026)
        from services import directions
        if directions.TIRE not in directions.parse(self.order.directions) \
                and directions.WASH in directions.parse(self.order.directions):
            from services.wash_timing import WashTiming, minutes_text
            timing = WashTiming(self.db)
            minutes = timing.order_minutes(self.order)
            self.time_label.config(text=f"Мойка: {minutes_text(minutes)}" if minutes else "")
            waiting = self.order.wash_started_at is None and self.order.status != 'paid'
            self.unsaved_label.config(
                text="⚠ «Сохранить» — пойдёт отсчёт мойки"
                if waiting and not (self.order.planned_minutes or 0) else "")
            self.cancel_autosave()
            return
        try:
            saved = self.order.planned_minutes or 0
            current = self.order_service.calculate_planned_minutes(self.order.id)
        except Exception as e:
            log.error(f"Не удалось посчитать время наряда: {e}")
            return

        self.time_label.config(text=f"Время: {saved} мин" if saved else "Время: не сохранено")

        if current != saved:
            self.unsaved_label.config(
                text=f"⚠ не сохранено — станет {current} мин")
            self.schedule_autosave()
        else:
            self.unsaved_label.config(text="")
            self.cancel_autosave()

    def schedule_autosave(self):
        """
        Отложенное сохранение состава: мастер обязательно когда-нибудь
        забудет нажать кнопку, а тогда очередь занизит время для ВСЕХ
        ожидающих, а не только для этого наряда.

        Срабатывает только когда правки прекратились, поэтому скачков
        не создаёт: состав к этому моменту уже устоялся.
        """
        from services.settings_service import SettingsService

        self.cancel_autosave()
        try:
            minutes = SettingsService(self.db).get_int('order_autosave_minutes')
        except Exception:
            minutes = 3

        if minutes <= 0:
            return  # автосохранение выключено настройкой

        self._autosave_job = self.frame.after(
            minutes * 60 * 1000, lambda: self.save_composition(silent=True))

    def cancel_autosave(self):
        if self._autosave_job is not None:
            try:
                self.frame.after_cancel(self._autosave_job)
            except Exception:
                pass
            self._autosave_job = None

    def save_composition(self, silent=False):
        """
        Зафиксировать состав наряда и пересчитать плановое время.

        Позиции в базу пишутся сразу при добавлении — кнопка на это не влияет.
        Она означает «состав согласован с клиентом, можно менять время».
        """
        self.cancel_autosave()
        # Без открытой смены наряд не меняется (правило владельца 27.10.2026):
        # автосохранение молча пропускаем, по кнопке — подсказка
        from ui.order_screen.shift_guard import shift_open, SHIFT_CLOSED
        if not shift_open(self.db):
            if not silent:
                messagebox.showwarning("Смена закрыта", SHIFT_CLOSED)
            return
        try:
            minutes = self.order_service.save_order_composition(self.order.id)
            self.db.refresh(self.order)
            self.refresh_time_display()
            # Мойка: «Сохранить» запускает отсчёт, когда выбраны пост,
            # услуги и мойщики (решение владельца 13.11.2026). Автосохранение
            # отсчёт не запускает — только кнопка
            if not silent:
                wash_note = self._start_wash()
                messagebox.showinfo("Наряд сохранён",
                                    f"Состав согласован.\nПлановое время: {minutes} мин" + wash_note)
        except Exception as e:
            self.db.rollback()
            if not silent:
                messagebox.showerror("Ошибка", f"Не удалось сохранить наряд: {e}")
            else:
                log.error(f"Автосохранение наряда не удалось: {e}")

    def _start_wash(self):
        """
        Пустить отсчёт на постах — мойки и шиномонтажа (когда он по постам);
        вернуть строки для сообщения.
        """
        from services import directions
        from services.wash_timing import lanes
        from utils import get_moscow_time, as_naive
        today = as_naive(get_moscow_time()).date()
        notes = ''
        for timing in lanes(self.db):
            if timing.DIRECTION not in directions.parse(self.order.directions):
                continue
            started = timing.start_if_ready(self.order)
            if started:
                due = timing.due(self.order)
                notes += (f"\n\n{timing.TITLE}: отсчёт пошёл — пост {timing._post(self.order)} занят до "
                          f"{timing.when_text(due, today)}")
            elif timing._start(self.order) is None and self.order.status != 'paid':
                missing = timing.missing(self.order)
                if missing:
                    notes += f"\n\n{timing.TITLE}: отсчёт не начат — выберите: " + ', '.join(missing)
                elif timing.ahead(self.order):
                    _begin, end = timing.forecast(self.order)
                    notes += (f"\n\n{timing.TITLE}: пост занят — отсчёт пойдёт сам, когда освободится; "
                              f"готова ≈ {timing.when_text(end, today)}")
        if hasattr(self, 'refresh_wash_timer'):
            self.refresh_wash_timer()
        if hasattr(self, '_wash_changed'):
            self._wash_changed()
        return notes

    def update_employees_display(self):
        """Обновляет отображение сотрудников, работающих над нарядом"""
        from models import SalaryTransaction

        def collect():
            """
            Вернуть (текст, цвет) для строки мастеров.

            Подпись «Мастера:» обязательна: без неё в наряде висели голые
            «№1, №2», и понять, что это номера работающих сотрудников,
            было невозможно.
            """
            if self.order.status == 'paid':
                # По оплаченному наряду мастера известны из начислений
                transactions = self.db.query(SalaryTransaction).filter(
                    SalaryTransaction.work_order_id == self.order.id
                ).all()
                if not transactions:
                    return '', '#64748b'
                ids = []
                for t in transactions:
                    if str(t.employee_id) not in ids:
                        ids.append(str(t.employee_id))
                return "Мастера: №" + ", №".join(ids), '#64748b'

            # По неоплаченному — из тех, кто был на смене при создании
            if self.order.employee_ids:
                ids = self.order.employee_ids.split(',')
                return "Мастера: №" + ", №".join(ids), '#059669'

            return "Мастера не назначены", '#dc2626'

        try:
            text, colour = retry_after_rollback(self.db, collect)
        except Exception as e:
            log.error(f"Не удалось показать сотрудников наряда: {e}")
            text, colour = '', '#64748b'

        self.employees_label.config(text=text, foreground=colour)
