"""
Двигатель программы (владелец 18.12.2026: старые экраны убрать совсем).

Раньше всё это делало спрятанное старое окно. Теперь экранов старого вида
нет: программа — это окно нового вида (Edge), а здесь то, что работает
за ним, пока программа открыта:

  · обмен с сервером: по расписанию, срочная досылка, очередь, задачи,
    нажатия мастеров и ответы клиентов, склад, записи на сегодня;
  · Telegram: досылка сообщений;
  · забытая смена закрывается сама;
  · сообщения приёмщику («Клиент согласен», «Клиент пишет») — окном поверх;
  · закрыли окно нового вида — программа закрывается.

Окно нового вида не открылось — программа так и говорит и даёт открыть
ещё раз. Старого окна, куда раньше уходили в этом случае, больше нет.

Tk здесь — только часы (after) и окна-сообщения: окна Tk можно трогать
лишь из главного потока, поэтому сигналы из других потоков идут через
очередь (in_main).
"""
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

from config import get_db
from logger import log

LIVE_SECONDS = 20
OPEN_WAIT_SECONDS = 60       # окно нового вида должно отозваться за минуту
CLOSED_SECONDS = 10          # переход между разделами — страница уходит и приходит


class Engine:
    def __init__(self, root):
        self.root = root
        self.db = get_db()
        self._from_threads = queue.Queue()
        self.live_running = None
        self.live_result = 0
        self.master_result = None
        self.telegram_running = None
        self.sync_running = False
        self.sync_soon = None
        self.sync_failures = 0
        self.url = None
        self._opened_at = None
        self._empty_since = None

        # Свои разделы задач и переименованные встроенные
        try:
            from services import task_sections
            task_sections.refresh(self.db)
        except Exception as e:
            self.db.rollback()
            log.error(f"Разделы задач не прочитались: {e}")

        # Наряды с телефона — ждём команды в своём потоке (03.12.2026)
        from services import phone_desk
        phone_desk.start()

        self.root.after(300, self._drain_threads)
        self.root.after(5 * 1000, self._live_tick)

        # Правки в новом виде: очередь — серверу сразу, человек у въезда ждёт
        import importlib
        from webui import server
        for name in ('booking_api',) + server.SECTION_MODULES:
            try:
                module = importlib.import_module('webui.' + name)
            except ModuleNotFoundError:
                continue
            if hasattr(module, 'on_changed'):
                module.on_changed = lambda what: self.in_main(lambda: self._section_changed(what))

        # Забытую смену закрываем при запуске и потом раз в минуту
        self.check_overdue_shift()
        self.root.after(60 * 1000, self._periodic_shift_check)

        # Обмен с сервером: первый — через полминуты, сначала окно
        self.schedule_sync(first=True)
        from services import sync_nudge, calendar_service, telegram_outbox
        sync_nudge.set_runner(lambda delay_ms, reason: self.in_main(
            lambda: self.sync_soon_after(delay_ms, reason)))
        calendar_service.ON_CHANGE = lambda: self.in_main(lambda: self.root.after(1500, self._start_live_sync))
        telegram_outbox.ON_QUEUED = lambda: self.in_main(lambda: self.root.after(300, self._start_telegram))

    # ------------------------------------------------------------------
    # Сигналы из других потоков
    # ------------------------------------------------------------------

    def in_main(self, action):
        """Выполнить в главном потоке: сразу, если мы в нём, иначе — на ближайшем такте."""
        if threading.current_thread() is threading.main_thread():
            return action()
        self._from_threads.put(action)
        return True

    def _drain_threads(self):
        while True:
            try:
                action = self._from_threads.get_nowait()
            except queue.Empty:
                break
            try:
                action()
            except Exception as e:
                log.warning(f'Сигнал из другого потока не выполнился: {e}')
        try:
            self.root.after(300, self._drain_threads)
        except tk.TclError:
            pass   # программу закрыли

    def _section_changed(self, what):
        try:
            self.db.expire_all()
        except Exception:
            pass
        if what == 'queue':
            self.root.after(1500, self._start_live_sync)

    # ------------------------------------------------------------------
    # Окно нового вида
    # ------------------------------------------------------------------

    def open_window(self):
        """Поднять сервер нового вида и открыть окно. Не вышло — сказать и предложить ещё раз."""
        from webui import server, launcher
        try:
            self.url = self.url or server.start()
            launcher.open_window(self.url, 1440, 860)
        except Exception as e:
            log.error(f'Окно программы не открылось: {e}')
            self._not_opened()
            return False
        self._opened_at = time.monotonic()
        self._empty_since = None
        self.root.after(3000, self._watch_window)
        log.info('Окно программы открыто')
        return True

    def _not_opened(self):
        again = messagebox.askretrycancel(
            'Окно программы не открылось',
            'Окно программы не открылось.\n\n«Повторить» — открыть ещё раз, «Отмена» — закрыть программу.',
            parent=self.root)
        if again:
            self.open_window()
        else:
            self.close()

    def _watch_window(self):
        """Закрыли окно — закрываем программу; за минуту не отозвалось — сказать."""
        from webui import server
        now = time.monotonic()
        if not server.ever_seen:
            if now - self._opened_at > OPEN_WAIT_SECONDS:
                log.warning('Окно программы не отозвалось за минуту')
                self._not_opened()
                return
        elif server.pages_open() == 0:
            if self._empty_since is None:
                self._empty_since = now
            elif now - self._empty_since > CLOSED_SECONDS:
                log.info('Окно программы закрыто — программа закрывается')
                self.close()
                return
        else:
            self._empty_since = None
        self.root.after(2000, self._watch_window)

    def close(self):
        from webui import server
        try:
            server.stop()
        finally:
            self.root.destroy()

    # ------------------------------------------------------------------
    # Очередь, задачи, мастера, склад, записи — часто и в своём потоке
    # ------------------------------------------------------------------

    def _live_tick(self):
        if not self._start_live_sync() and self.live_running is None:
            # Обмена нет — очередь всё равно живёт: звать и снимать вызовы
            self._queue_housekeeping()
        self._start_telegram()
        self.root.after(LIVE_SECONDS * 1000, self._live_tick)

    def _sync_on(self):
        try:
            from services.sync_service import SyncService
            return SyncService(self.db).is_enabled()
        except Exception:
            self.db.rollback()
            return False

    def _start_live_sync(self):
        if self.live_running is not None or not self._sync_on():
            return False

        def worker():
            from config import SessionLocal
            from services.sync_service import SyncService
            db = SessionLocal()
            try:
                try:
                    self.live_result = SyncService(db).live_exchange()
                except Exception as e:
                    log.warning(f"Обмен очередью не удался: {e}")
                    self.live_result = 0
                try:
                    SyncService(db).tasks_exchange()
                except Exception as e:
                    log.warning(f"Задачи календаря не обменялись: {e}")
                try:
                    # «Начал» / «Готово» с телефона и ответы клиентов мастерам
                    self.master_result = SyncService(db).master_exchange()
                except Exception as e:
                    db.rollback()
                    log.warning(f"Нажатия мастеров и ответы клиентов не получены: {e}")
                try:
                    SyncService(db).stock_exchange()
                except Exception as e:
                    log.warning(f"Остатки склада не отправлены: {e}")
                try:
                    # «Я на месте» с телефона — в цеху сразу
                    from datetime import date
                    from services.booking_api import BookingApi
                    from services import directions
                    BookingApi(db).get_day(date.today())
                    if directions.wash_on(db):
                        BookingApi(db).get_day(date.today(), 'wash')
                except Exception as e:
                    log.warning(f"Записи на сегодня не обновились: {e}")
            finally:
                db.close()

        self.live_running = threading.Thread(target=worker, daemon=True)
        self.live_running.start()
        self.root.after(500, self._live_poll)
        return True

    def _live_poll(self):
        if self.live_running is not None and self.live_running.is_alive():
            self.root.after(500, self._live_poll)
            return
        self.live_running = None
        try:
            from models import LiveQueueEntry, Appointment
            for obj in list(self.db.identity_map.values()):
                if isinstance(obj, Appointment):
                    self.db.expunge(obj)
                elif isinstance(obj, LiveQueueEntry):
                    self.db.expire(obj)
            result, self.master_result = self.master_result, None
            for title, text in (result or {}).get('notes') or ():
                self.note(title, text)
            if self._queue_housekeeping():
                # Позванные должны узнать сразу, а не через 20 секунд
                self.root.after(1000, self._start_live_sync)
        except Exception as e:
            self.db.rollback()
            log.warning(f"Не удалось обновить очередь после обмена: {e}")

    def _queue_housekeeping(self):
        """Сгоревшие вызовы снимаем и следующего зовём сами. Изменилось ли что-то."""
        try:
            from services.live_queue_service import LiveQueueService
            service = LiveQueueService(self.db)
            return bool(len(service.expire_calls()) + service.auto_call())
        except Exception as e:
            self.db.rollback()
            log.warning(f"Очередь не обслужилась: {e}")
            return False

    def note(self, title, text):
        """
        Сообщение приёмщику поверх программы, не блокирующее: можно дописать
        наряд и закрыть, когда прочтёт.
        """
        window = tk.Toplevel(self.root)
        window.title(title)
        window.configure(bg='#ffffff')
        window.attributes('-topmost', True)
        tk.Label(window, text=title, font=('Segoe UI', 13, 'bold'), bg='#ffffff', fg='#111827',
                 anchor='w').pack(fill='x', padx=20, pady=(16, 8))
        tk.Label(window, text=text, justify='left', wraplength=440, font=('Segoe UI', 11),
                 bg='#ffffff', fg='#111827').pack(anchor='w', padx=20)
        tk.Button(window, text='Понятно', command=window.destroy, font=('Segoe UI', 11),
                  bg='#2563eb', fg='#ffffff', activebackground='#1d4ed8', activeforeground='#ffffff',
                  relief='flat', padx=16, pady=4).pack(anchor='e', padx=20, pady=(14, 16))
        window.bind('<Escape>', lambda e: window.destroy())
        try:
            window.bell()
        except Exception:
            pass
        return window

    # ------------------------------------------------------------------
    # Telegram
    # ------------------------------------------------------------------

    def _start_telegram(self):
        if self.telegram_running is not None and self.telegram_running.is_alive():
            return False
        try:
            from services import telegram_outbox
            if not telegram_outbox.pending(self.db):
                return False
        except Exception:
            self.db.rollback()
            return False

        def worker():
            from config import SessionLocal
            from services import telegram_outbox
            db = SessionLocal()
            try:
                telegram_outbox.flush(db)
            except Exception as e:
                log.warning(f"Сообщения в Telegram не дослались: {e}")
            finally:
                db.close()

        self.telegram_running = threading.Thread(target=worker, daemon=True)
        self.telegram_running.start()
        return True

    # ------------------------------------------------------------------
    # Обмен с сервером
    # ------------------------------------------------------------------

    def schedule_sync(self, first=False):
        from services.sync_service import INTERVAL_MINUTES
        self.root.after(30 * 1000 if first else INTERVAL_MINUTES * 60 * 1000, self._periodic_sync)

    def _periodic_sync(self):
        self._start_sync()
        self.schedule_sync()

    def sync_soon_after(self, delay_ms, reason):
        """Выйти на связь через delay_ms пачкой: три правки за десять секунд — одна отправка."""
        if not self._sync_on() or self.sync_soon is not None or self.sync_running:
            return False
        log.info(f"Срочный обмен: {reason}")
        self.sync_soon = self.root.after(delay_ms, self._nudged_sync)
        return True

    def _nudged_sync(self):
        self.sync_soon = None
        self._start_sync()

    def _start_sync(self):
        if self.sync_running:
            return
        try:
            from services.sync_service import SyncService
            service = SyncService(self.db)
            if not service.is_enabled():
                return
            self.sync_running = True
            service.run_in_background(on_done=self._sync_done)
        except Exception as e:
            self.sync_running = False
            log.error(f"Не удалось запустить обмен: {e}")

    def _sync_done(self, success, result):
        """Итог обмена (из другого потока). Нет интернета — молчим, только в журнал."""
        def show():
            self.sync_running = False
            if success:
                if self.sync_failures:
                    log.info("Связь с сервером восстановлена")
                self.sync_failures = 0
            else:
                self.sync_failures += 1
                if self.sync_failures == 5:
                    log.warning(f"Обмен не удаётся пятый раз подряд: {result}")
        self.in_main(show)

    # ------------------------------------------------------------------
    # Смена
    # ------------------------------------------------------------------

    def _periodic_shift_check(self):
        self.check_overdue_shift()
        self.root.after(60 * 1000, self._periodic_shift_check)

    def check_overdue_shift(self):
        """Закрыть забытую смену и отправить сводку. Сбой работе не мешает."""
        try:
            from services.shift_report_service import ShiftReportService
            closed = ShiftReportService(self.db).autoclose_if_needed()
            if closed:
                log.info(f"Смена №{closed.id} закрыта автоматически")
        except Exception as e:
            self.db.rollback()
            log.error(f"Проверка забытой смены не удалась: {e}")
