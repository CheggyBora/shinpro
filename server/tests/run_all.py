#!/usr/bin/env python3
"""
Прогнать все тесты сервера.

    cd server && python tests/run_all.py

Каждый набор — отдельный процесс: они работают с разными временными
базами, а настройки читаются один раз при импорте.
"""
import os
import subprocess
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))

TESTS = [
    ('Миграции базы сервера', 'test_migrations.py'),
    ('Вход, запись, хранение, история, очередь', 'test_api.py'),
    ('Страница записи по ссылке', 'test_public.py'),
    ('Одно время — одна машина', 'test_overbook.py'),
    ('Посты и часы: кто позже, тот и прав', 'test_settings_race.py'),
    ('Вход по звонку', 'test_call_login.py'),
    ('Дашборд: вход персонала и права', 'test_staff.py'),
    ('Дашборд: выручка, мастера, наряды', 'test_dashboard.py'),
    ('Две точки и два заказчика не видят друг друга', 'test_tenancy.py'),
    ('Свой адрес у каждой организации', 'test_domains.py'),
    ('Запуск точки по коду: заказчики, скачивание, подключение', 'test_onboarding.py'),
    ('Кабинет мастера: вход, видео, согласования, заработок', 'test_master.py'),
    ('Наряд с телефона: команды цеху, страница клиента', 'test_phone_orders.py'),
    ('Рабочий день — это смена: дашборд, касса', 'test_workday.py'),
    ('Запись без постов: N машин в час', 'test_hourly_booking.py'),
    ('Календарь: комментарии и время «до»', 'test_calendar_notes.py'),
    ('Время наряда: создан и пробит', 'test_order_times.py'),
    ('Раздельная оплата: наличные + карта', 'test_split_payment.py'),
    ('Свои способы оплаты: названия, комиссия, номер операции', 'test_payment_methods.py'),
    ('Номер машины не короче, чем в цеху', 'test_plate_length.py'),
    ('Разделы задач: свои, названия, получатели', 'test_task_sections.py'),
    ('Магазин в дашборде: строки, начисления, фильтр', 'test_shop_dashboard.py'),
    ('Аналитика по направлениям и Excel', 'test_analytics.py'),
    ('Депозиты заказчиков в дашборде', 'test_deposits.py'),
    ('Бот организации на сервере', 'test_org_bot.py'),
    ('Свой бренд партнёра в программе', 'test_own_brand.py'),
    ('Запись шиномонтажа по сезону', 'test_booking_season.py'),
    ('Работы у партнёров: бот, кабинет, дашборд, цена клиенту', 'test_partner_work.py'),
    ('Отзывы: ссылки, галочка при оплате, не дубль', 'test_reviews.py'),
    ('Контроль в сводке и выработка мастеров', 'test_control_dashboard.py'),
    ('Копия базы цеха на сервере', 'test_backup.py'),
    ('Точка начинает с чистого листа', 'test_start_over.py'),
    ('Второй телефон клиента, адреса «Заезда» у главной', 'test_second_phone.py'),
    ('Вызов со склада и «колёса приехали»', 'test_storage_arrival.py'),
    ('Клиент находит свои шины на хранении', 'test_storage_find.py'),
    ('Фото колёс при сдаче на хранение', 'test_storage_photos.py'),
    ('Тарифы и баланс', 'test_plans.py'),
    ('Регистрация на сайте по почте', 'test_signup.py'),
    ('Обновление программы и «Запуск»', 'test_launch.py'),
    ('Сайт программы на корне домена', 'test_site.py'),
    ('Главная организация — «Заезд», РИФ — клиент', 'test_platform_home.py'),
    ('Уровни тарифов по умолчанию', 'test_tiers.py'),
    ('Лицензия для сервера клиента', 'test_license.py'),
    ('Сервер для клиента: сборка и обновления', 'test_client_package.py'),
    ('Доступ: только звонок, смена номера, права, отчёты людям', 'test_staff_access.py'),
    ('Доступ: смотреть и редактировать отдельно', 'test_staff_edit.py'),
    ('Оплата пользования программой', 'test_billing.py'),
    ('Время шиномонтажа, а не машины', 'test_time.py'),
    ('Напоминания клиенту в Telegram', 'test_telegram.py'),
    ('Уведомления в браузере', 'test_webpush.py'),
    ('«Машина готова» клиенту', 'test_ready.py'),
    ('Фото из цеха от мастера к клиенту', 'test_photos.py'),
    ('Живая очередь по QR', 'test_live.py'),
    ('Хранение и сезонная перекидка', 'test_campaigns.py'),
    ('Удаление точки и заказчика', 'test_drop.py'),
    ('Календарь задач: обмен, дашборд, кабинет, сводка', 'test_tasks.py'),
    ('Запись на мойку', 'test_booking_wash.py'),
    ('Склад: снимок из цеха и дашборд', 'test_stock.py'),
    ('Мойка на дашборде: деление нарядов по строкам', 'test_wash_dashboard.py'),
    ('Касса: ордера из цеха и дашборд', 'test_cash.py'),
    ('Наряд по фото машины: номер, цех, обложка', 'test_arrivals.py'),
    ('Исправления по ревью: доступы, точки сети, выдачи', 'test_review_fixes.py'),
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
            cwd=os.path.dirname(TESTS_DIR), env=env)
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
