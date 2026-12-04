from utils import make_output_safe

# ДО всего остального: программа не должна падать из-за того,
# что консоль не умеет печатать символ «✓» в своей кодировке
make_output_safe()

import tkinter as tk
from tkinter import messagebox
from ui import MainWindow
from config import init_db, get_db_file_path
from init_data import initialize_data
from services.backup_service import create_backup
import os
from logger import log, cleanup_old_logs


def set_app_icon(root):
    """
    Логотип в заголовке окна, на панели задач и у всех диалогов, а не
    перо Tk. Нет файла или не Windows — остаётся как было.
    """
    import sys

    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, 'assets', 'app.ico')
    if not os.path.exists(path):
        return
    try:
        # Без своего AppUserModelID Windows при запуске из Python
        # показывает на панели задач значок интерпретатора
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('rif.tireshop')
    except Exception:
        pass
    try:
        root.iconbitmap(default=path)
    except Exception as e:
        log.warning(f"Значок окна не поставился: {e}")


if __name__ == "__main__":
    # Первая строка в журнале — метка запуска: по ней видно границу
    # между сеансами работы, когда разбираем вчерашнюю проблему
    log.info("=" * 60)
    log.info("Запуск программы")
    cleanup_old_logs()
    # Хвосты прошлого обновления (TireShop.old.exe) — убрать
    try:
        from services import updater
        updater.cleanup()
    except Exception as e:
        log.error(f"Файлы прошлого обновления не убраны: {e}")

    # Сохраняем переменные окружения X-сервера для открытия PDF (только для Linux/Replit)
    import platform
    if platform.system() != 'Windows':
        display = os.environ.get('DISPLAY', '')
        xauthority = os.environ.get('XAUTHORITY', '')
        log.debug(f"X Server: DISPLAY={display}, XAUTHORITY={xauthority}")

        # Сохраняем в файл для использования в subprocess
        try:
            with open('/tmp/x_display.env', 'w') as f:
                f.write(f"DISPLAY={display}\n")
                f.write(f"XAUTHORITY={xauthority}\n")
        except:
            pass  # Не критично, если не удалось

    # Программу скачали и запустили из «Загрузок» — предложить поставить
    # её на место (C:\RIF) с ярлыком на рабочем столе (30.11.2026)
    try:
        from services import install_place
        install_place.offer()
    except SystemExit:
        raise
    except Exception as e:
        log.error(f"Перенос программы не предложен: {e}")

    # Новая база — первый запуск на точке: мастер и «Лайт» до ответа сервера
    fresh_db = False
    try:
        _db_file = get_db_file_path()
        fresh_db = bool(_db_file) and not os.path.exists(_db_file)
    except Exception:
        pass

    # Резервная копия базы ДО инициализации: если что-то пойдёт не так
    # при обновлении программы, будет к чему вернуться
    try:
        db_file = get_db_file_path()
        if db_file:
            backup_path = create_backup(db_file)
            if backup_path:
                log.info(f"Резервная копия базы: {backup_path}")
    except Exception as e:
        # Не смогли сделать копию — это плохо, но работать не мешает
        log.error(f"Не удалось создать резервную копию: {e}")

    try:
        init_db()
        initialize_data()
    except Exception as e:
        log.error(f"Ошибка инициализации БД: {e}")

    # Рядом положили старую базу: начать с чистого листа, кроме хранения
    try:
        from services import start_over
        start_over.offer()
    except Exception as e:
        log.error(f"Перенос хранения не предложен: {e}")

    try:
        from config import get_db
        from webui import welcome_api
        _session = get_db()
        try:
            welcome_api.mark_install(_session, fresh_db)
        finally:
            _session.close()
    except Exception as e:
        log.error(f"Первый запуск не отмечен: {e}")

    # Копия базы — ещё и на сервер (каждый час, пока программа открыта): умрёт диск —
    # базу поднимут на новом компьютере (решение владельца 13.11.2026)
    try:
        from services import cloud_backup
        if db_file:
            cloud_backup.keep_sending(db_file)
    except Exception as e:
        log.error(f"Копия базы на сервер не запущена: {e}")

    # Ярлык на рабочем столе — под бренд точки или «Заезд» (02.12.2026).
    # В фоне: PowerShell думает секунду, окно ждать не должно
    def _shortcut():
        from config import get_db
        from services import brand_service
        session = get_db()
        try:
            brand_service.refresh_shortcut(session)
        except Exception as e:
            log.warning(f"Ярлык не обновлён: {e}")
        finally:
            session.close()
    try:
        import threading
        threading.Thread(target=_shortcut, daemon=True).start()
    except Exception as e:
        log.error(f"Ярлык не проверен: {e}")

    # Новая версия программы — проверка раз в день (03.12.2026)
    try:
        from services import updater
        updater.start_background()
    except Exception as e:
        log.error(f"Проверка обновлений не запущена: {e}")

    root = tk.Tk()
    set_app_icon(root)
    app = MainWindow(root)
    # Новый вид — главное окно (владелец 29.11.2026). Выключить можно
    # настройкой ui_new_main = 0 — тогда, как раньше, старое окно
    try:
        from services.settings_service import SettingsService
        if SettingsService(app.db).get('ui_new_main', '1') != '0':
            app.start_new_look_main()
    except Exception as e:
        log.error(f"Новый вид не запущен, работаем в старом окне: {e}")
    try:
        root.mainloop()
    except Exception:
        # Падение с окном — самое неприятное для мастера: экран просто
        # исчезает. Хотя бы след в журнале должен остаться
        log.exception("Программа завершилась с ошибкой")
        raise
    log.info("Программа закрыта")
