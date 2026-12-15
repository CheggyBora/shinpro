#!/usr/bin/env python3
"""
Прогнать все тесты.

    python tests/run_all.py

Каждый тест запускается отдельным процессом: они работают с разными
временными базами, а config.py читает адрес базы один раз при импорте.
"""
import os
import subprocess
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))

TESTS = [
    ('Нормализация номеров и телефонов', 'test_normalization.py'),
    ('Время смены и защита от двойной оплаты', 'test_timezone_and_payment.py'),
    ('Клиенты, машины и поиск', 'test_clients.py'),
    ('Группы клиентов: кому предлагать допы', 'test_client_groups.py'),
    ('Арифметика чека', 'test_receipt_math.py'),
    ('Расходники и база для зарплаты', 'test_consumables.py'),
    ('Имена сотрудников и разбор начислений', 'test_employee_names.py'),
    ('Категории мастеров: кому с каких услуг', 'test_master_roles.py'),
    ('Выдача зарплаты и ведомость', 'test_payout.py'),
    ('Экран выдачи зарплаты', 'test_payout_ui.py'),
    ('Планирование времени и посты', 'test_planning.py'),
    ('Скидка на отдельную услугу', 'test_item_discount.py'),
    ('Накопительная скидка клиента', 'test_client_discount.py'),
    ('Товары: вентиль, грузик, грибок', 'test_goods.py'),
    ('Выбор колеса для ремонта и правки', 'test_wheels.py'),
    ('Запись клиентов', 'test_appointments.py'),
    ('Посты записи и лента времени', 'test_booking.py'),
    ('Экран записи', 'test_booking_ui.py'),
    ('Посты: раздача постов, запись по сезону', 'test_live_queue.py'),
    ('Посты и запись вместо живой очереди: перевод настроек', 'test_posts_migration.py'),
    ('Запись держит свой пост: машина с улицы — только если успевает', 'test_post_reservation.py'),
    ('Календарь задач, склад, покраска, Telegram', 'test_calendar.py'),
    ('Календарь: цех, сервер и дашборд', 'test_calendar_sync.py'),
    ('Наряд проводится сменой, в которой пробит', 'test_shift_carryover.py'),
    ('Мойка: направления, прайс, посты, зарплата', 'test_wash.py'),
    ('Мойка: время на постах, «Готово», график', 'test_wash_timing.py'),
    ('Посты шиномонтажа и мойки в одном окне, перевод машины', 'test_post_board.py'),
    ('Новый вид: экран «Наряды» (сервер и действия)', 'test_webui.py'),
    ('Новый вид: наряд целиком (Ещё, фото, хранение, оплата, наряд по фото)', 'test_webui_orders_full.py'),
    ('Новый вид: раздел «Запись» (лента, запись, очередь)', 'test_webui_booking.py'),
    ('Новый вид: раздел «Касса» (ордера, партнёры)', 'test_webui_cash.py'),
    ('Новый вид: раздел «Отчёты» (сводка, наряды, мастера)', 'test_webui_reports.py'),
    ('Новый вид: раздел «Прайс» (цены, свойства, мойка)', 'test_webui_price.py'),
    ('Новый вид: раздел «Клиенты» (карточка, история, возврат)', 'test_webui_clients.py'),
    ('Новый вид: раздел «Сотрудники» (смена, зарплата, выплаты)', 'test_webui_staff.py'),
    ('Новый вид: раздел «Хранение шин» (приём, выдача, склад)', 'test_webui_storage.py'),
    ('Новый вид: раздел «Календарь» (задачи, разделы, машина)', 'test_webui_calendar.py'),
    ('Новый вид: раздел «Склад» (остатки, приход, расход)', 'test_webui_stock.py'),
    ('Новый вид: раздел «Магазин» (витрина, продажа, оплата)', 'test_webui_shop.py'),
    ('Окна: закрыл — вернулся туда, откуда открыл', 'test_windows_back.py'),
    ('Новый вид: раздел «Покраска» (калькулятор, партнёр)', 'test_webui_paint.py'),
    ('Новый вид: раздел «Настройки» (все группы, редакторы, ключи)', 'test_webui_settings.py'),
    ('Посты при открытии смены: шиномонтаж и мойка, не спрашивать, закрыть', 'test_shift_posts.py'),
    ('Наряды с телефона', 'test_phone_orders.py'),
    ('Классы машин: свои списки, общие, цены не теряются', 'test_vehicle_classes.py'),
    ('Новый вид — главное окно: старое спрятано, закрыли — вышли', 'test_new_look_main.py'),
    ('Скрыть, вернуть, удалить — шиномонтаж, мойка, магазин', 'test_catalog_delete.py'),
    ('Заказчики и депозит: пополнение, оплата, возврат, акт', 'test_deposit.py'),
    ('Тариф точки: закрытое прячется, замочки, вернули — всё на месте', 'test_tariff.py'),
    ('Первый запуск на новой точке и обновление программы', 'test_first_run.py'),
    ('Уровни тарифа в цеху: Старт, Стандарт, Бизнес', 'test_levels.py'),
    ('Запись на мойку в цеху', 'test_booking_wash_shop.py'),
    ('Склад и база зарплаты', 'test_stock.py'),
    ('Окна склада', 'test_stock_ui.py'),
    ('Касса: ордера, остаток, пересчёт', 'test_cash.py'),
    ('Наряд по фото: цех и обложка', 'test_arrivals_shop.py'),
    ('Отчёты сходятся: возвраты и мастера', 'test_review_reports.py'),
    ('Наряды не пропадают при отключении питания', 'test_durability.py'),
    ('Запись видна сразу с обеих сторон', 'test_booking_live.py'),
    ('Обмен с сервером приложения', 'test_sync.py'),
    ('Подключение точки по коду из дашборда', 'test_connect_code.py'),
    ('Кабинет мастера: ПИН, прайс, «Начал»/«Готово», согласия', 'test_master_shop.py'),
    ('Рабочий день — это смена: отчёты и зарплата', 'test_workday_shop.py'),
    ('Смена закрывается в 9:05, без смены наряд не меняется', 'test_shift_autoclose.py'),
    ('Режим «Без постов — только запись» по умолчанию', 'test_no_posts_mode.py'),
    ('Прайс: добавить, переименовать, скрыть, свойства на все типы', 'test_price_list.py'),
    ('Календарь: комментарии, время с–до, месяц', 'test_calendar_views.py'),
    ('Время наряда: создан и пробит', 'test_order_times.py'),
    ('Раздельная оплата: наличные + карта', 'test_split_payment.py'),
    ('Свои способы оплаты: комиссия, номер операции, отчёты', 'test_payment_methods.py'),
    ('Справочник марок и моделей', 'test_car_catalog.py'),
    ('Свой бренд партнёра: значок и название', 'test_own_brand.py'),
    ('Быстрые кнопки: задача и Telegram одной кнопкой', 'test_quick_buttons.py'),
    ('Пробная рассылка в Telegram', 'test_tg_sample.py'),
    ('Настройки на новой точке: сохраняются сразу', 'test_settings_fresh.py'),
    ('Обмен не падает от длинных строк', 'test_sync_long_values.py'),
    ('Разделы задач и Telegram по разделам', 'test_task_sections.py'),
    ('Поиск «что помню»: наряды и хранение', 'test_search.py'),
    ('Зарплата администратора: со всего наряда', 'test_admin_salary.py'),
    ('Мойка: прайс, расходники, склад — весь путь', 'test_wash_stock.py'),
    ('Магазин: карточки, продажа, начисления, склад', 'test_shop.py'),
    ('Магазин: экраны, продажа, блок в наряде', 'test_shop_ui.py'),
    ('Зарплата: все настройки разом, ручной расчёт', 'test_salary_matrix.py'),
    ('Зарплата: экраны — администратор, мойщики, продавец', 'test_salary_ui.py'),
    ('Зарплата, склад и касса — полная проверка, ручной расчёт', 'test_salary_full.py'),
    ('Бот организации на сервере — сторона программы', 'test_org_bot.py'),
    ('Работы у партнёров: статусы, зарплата, оплата партнёру', 'test_partners.py'),
    ('Цена партнёра: без неё не пробить, возврат работы', 'test_partner_refund.py'),
    ('Работы у партнёров: экраны', 'test_partners_ui.py'),
    ('Контроль в отчётах и выработка мастеров', 'test_control.py'),
    ('Копия базы на сервере и восстановление', 'test_cloud_backup.py'),
    ('QR для отзыва при пробитии', 'test_review_qr.py'),
    ('Едут со склада и «Приехало»', 'test_storage_transit.py'),
    ('Отчёты людям из «Доступа» дашборда', 'test_staff_reports.py'),
    ('Проверка ключа звонков пробным звонком', 'test_flashcall_check.py'),
    ('Срочная досылка важного', 'test_sync_nudge.py'),
    ('Тестовый запуск без связи', 'test_offline_mode.py'),
    ('Время правки настроек', 'test_settings_stamps.py'),
    ('Записи через сервер', 'test_booking_remote.py'),
    ('Отчёты и выгрузка', 'test_reports.py'),
    ('Сводка по смене и Telegram', 'test_shift_report.py'),
    ('Рекомендации мастера', 'test_recommendations.py'),
    ('Возврат, сторно, гарантия', 'test_refund.py'),
    ('Возврат по услугам, галочками', 'test_refund_items.py'),
    ('Наклейки и термочек', 'test_labels.py'),
    ('Реквизиты, кнопки услуг, журнал, получатели', 'test_tech_debt.py'),
    ('Получатели сводки из бота', 'test_telegram_people.py'),
    ('Окно настроек и порядок кнопок', 'test_settings_ui.py'),
    ('Настройки как отдельный раздел', 'test_settings_tab.py'),
    ('Вставка при русской раскладке', 'test_clipboard.py'),
    ('PIN-код и журнал действий', 'test_auth_and_audit.py'),
    ('Хранение шин', 'test_tire_storage.py'),
    ('С чистого листа, хранение из старой программы', 'test_start_over.py'),
    ('Второй телефон клиента', 'test_second_phone.py'),
    ('Свои услуги сотрудника поверх категории', 'test_employee_services.py'),
    ('Комплексы услуг: одна кнопка — несколько строк', 'test_service_packages.py'),
    ('Срок хранения и напоминание о нём', 'test_storage_term.py'),
    ('Калькулятор покраски дисков', 'test_paint.py'),
    ('Резервное копирование базы', 'test_backup.py'),
    ('Запуск программы при открытой смене', 'test_app_starts.py'),
    ('Экран администратора', 'test_admin_ui.py'),
    ('Интерфейс наряда', 'test_order_ui.py'),
    ('Клиенты и карточка клиента', 'test_clients_tab.py'),
    ('Миграция базы', 'test_migration.py'),
    ('Обновление программы на рабочей базе', 'test_upgrade.py'),
    ('Очистка рабочих данных', 'test_clear_data.py'),
    ('Устойчивость к кодировке консоли', 'test_console_output.py'),
]


def main():
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    results = []

    for title, filename in TESTS:
        print('=' * 70)
        print(f'  {title}')
        print('=' * 70)

        result = subprocess.run(
            [sys.executable, os.path.join(TESTS_DIR, filename)],
            cwd=TESTS_DIR, env=env
        )
        results.append((title, result.returncode == 0))
        print()

    print('=' * 70)
    print('  ИТОГ')
    print('=' * 70)
    for title, ok in results:
        print(f"  {'OK   ' if ok else 'СБОЙ '} {title}")

    failed = [title for title, ok in results if not ok]
    if failed:
        print(f'\nПровалено наборов: {len(failed)} из {len(results)}')
        sys.exit(1)

    print(f'\nВсе наборы пройдены ({len(results)}).')


if __name__ == '__main__':
    main()
