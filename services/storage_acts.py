"""
Акты хранения шин: приёма (с чеком) и выдачи — PDF в папке receipts.

Перенесены из старого экрана «Хранение шин» (владелец 18.12.2026: старые
экраны убрать): документы те же, что печатались всегда. Сумму дают снаружи
(19.12.2026): в наряде её правят, а storage.price — цена на день приёма.
"""
import os
import sys

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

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


def print_receipt(storage, price, copies=2):
    """Акт приёма. price — сколько взяли (TireStorageService.price_of)."""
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
        c.drawRightString(width-50, y, f"{int(price)} ₽")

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

def print_release_receipt(storage, price, copies=2):
    """Акт выдачи. price — сколько взяли (TireStorageService.price_of)."""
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
        c.drawRightString(width-50, y, f"{int(price)} ₽")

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
