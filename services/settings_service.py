"""
Настройки программы, хранящиеся в базе.

Раньше значения из таблицы settings доставались вручную в каждом месте,
где понадобились, с разбором строк и своими значениями по умолчанию.
Здесь всё в одном месте: имя настройки, значение по умолчанию и тип.
"""
from models import Settings
from services.company_service import COMPANY_DEFAULTS
from utils import get_moscow_time

# Настройки этапа планирования времени.
# Значения по умолчанию подобраны так, чтобы программа работала
# осмысленно сразу, до того как их настроят под конкретный шиномонтаж.
DEFAULTS = {
    # Сколько минут закладывается на наряд сверх услуг:
    # приём машины, оформление, заезд и выезд с поста
    'order_base_minutes': '10',

    # Сколько постов открыто по умолчанию при открытии смены
    'default_posts': '2',
    # Спрашивать при открытии смены, сколько постов работает (03.12.2026)
    'shift_ask_posts': '1',
    'shift_ask_wash_posts': '1',

    # Как клиент подтверждает свой номер при первом входе в кабинет.
    #
    # Ключи лежат здесь, а не на сервере, по одной причине: менять их
    # должен владелец, а не тот, у кого есть доступ к серверу по SSH.
    # Уезжают обменом вместе с остальными настройками.
    #
    # Звонок: человек звонит на выданный номер, вызов сбрасывается до
    # соединения. Дешевле SMS и быстрее — ждать и перепечатывать нечего
    'call_provider': 'off',
    'call_token': '',

    # SMS: запасной путь для тех, кто не может позвонить — скрытый
    # номер, корпоративный тариф с запретом исходящих, роуминг
    'sms_provider': 'off',
    'sms_key': '',

    # Имя отправителя в SMS. Согласовывается у провайдера; пусто —
    # сообщение придёт с его общего номера
    'sms_sender': '',

    # Сколько постов под запись на дни, которые отдельно не настраивали.
    # Приёмщик задаёт посты по дням на экране записи, но на все дни
    # вперёд этого не сделать — дальше работает это число. Единица
    # осторожна: лучше пообещать меньше, чем не успеть
    'booking_posts': '1',

    # Запас к расчётному времени в процентах: реальность всегда медленнее
    # норматива, лучше приятно удивить клиента, чем задержать
    'queue_buffer_percent': '15',

    # Через сколько минут без изменений состав наряда считается
    # устоявшимся и сохраняется сам. 0 — выключить автосохранение.
    'order_autosave_minutes': '3',

    # Во сколько закрывается забытая смена. Программа закроет её сама
    # и посчитает итоги до того, как откроют новую.
    # Смена закрывается каждое утро в 9:05 (правило владельца 27.10.2026)
    'shift_autoclose_time': '09:05',
    'shift_autoclose_enabled': '1',

    # Отправлять ли сводку по смене в Telegram при закрытии
    'shift_report_to_telegram': '1',
    # Депозиты и оплата партнёрам — под ПИНом администратора
    'cash_pin': '1',

    # Папка для выгрузки отчётов. Пусто — рядом с программой.
    'export_folder': '',

    # Бот для отправки отчётов. Получатели — списком в JSON,
    # telegram_chat_id остался для совместимости со старыми настройками
    'telegram_bot_token': '',
    'telegram_chat_id': '',
    'telegram_recipients': '',

    # Печать наклеек на комплекты шин. Выключена, пока нет принтера
    # этикеток: при выключении всё работает как раньше.
    'label_printing_enabled': '0',
    'label_size': '58x40',

    # Чек на термопринтере вместо листа A4
    'thermal_receipt_enabled': '0',
    'thermal_receipt_width': '58',

    # Раскладка кнопок услуг в наряде. Пусто — раскладка по умолчанию,
    # см. services/service_layout.py
    'service_button_layout': '',

    # Сколько времени закладывать на запись. Услуги при записи по телефону
    # ещё неизвестны, но колёса в сборе или россыпью — известно почти
    # всегда, и это главная разница по времени.
    # Направления объекта: шиномонтаж и мойка (services/directions.py)
    'direction_tire': '1',
    'direction_wash': '0',
    'wash_posts': '2',
    'tire_assign_employees': '0',
    # Склад и база зарплаты (docs/stock.md). minus — «выручка минус
    # расходники», как было; revenue — «от выручки»
    'stock_enabled': '0',
    # Наряд по фото и обложка — у каждого направления свой тумблер
    # (docs/order_photo.md)
    'arrival_photo_tire': '0',
    'arrival_photo_wash': '0',
    'salary_base_tire': 'minus',
    'salary_base_wash': 'minus',
    # Запись на мойку — своя (docs/booking_wash.md)
    'wash_booking_enabled': '0',
    'wash_booking_posts': '2',
    'wash_booking_opens_at': '09:00',
    'wash_booking_closes_at': '21:00',
    'wash_booking_slot_step': '30',
    'wash_booking_minutes': '30',
    # Сводка задач владельцу в Telegram (шлёт сервер)
    'task_digest_enabled': '1',
    'task_digest_morning': '09:00',
    'task_digest_evening': '20:00',
    # Базовый режим — без постов: онлайн-запись (N машин в час), машина
    # просто приезжает, мастера работают в общий котёл. Посты и живая
    # очередь — «Всегда» или «По сезону» (решение владельца 28.10.2026)
    'live_queue_enabled': '0',
    # Посты шиномонтажа и запись по сезону (решение владельца 02.12.2026):
    # вместо «Посты и очередь всегда / по сезону / без постов»
    'tire_posts_enabled': '0',
    'booking_season': '0',
    # Время работы — отдельно от часов записи: по нему часы постов, если
    # у поста свои не заданы, и сетка календаря
    'tire_work_opens_at': '09:00',
    'tire_work_closes_at': '21:00',
    'wash_work_opens_at': '09:00',
    'wash_work_closes_at': '21:00',
    'booking_minutes_assembled': '30',   # колёса в сборе — перекидка
    'booking_minutes_tires': '60',       # только шины — разбортовка каждого
    'booking_minutes_unknown': '60',     # не выяснили — считаем по долгому

    # Шаг сетки окон, которые предлагаем клиенту. Час: на полчаса
    # не успеть даже перекидку с приёмом и выдачей машины
    'booking_slot_step': '60',
    'booking_lead_hours': '2',

    # Часы, в которые вообще предлагаем записаться. В сезон шиномонтаж
    # работает почти круглосуточно, и окна должны это отражать.
    # 24:00 — до полуночи включительно
    'booking_opens_at': '07:00',
    'booking_closes_at': '24:00',

    # Принимаем ли запись через интернет. Выключают, когда точка
    # закрыта, работает только по звонку или ещё не готова пускать
    # клиентов. Уезжает на сервер при обмене
    'booking_enabled': '1',

    # За сколько дней записываться, если человек просит достать свой
    # комплект со склада. Комплект надо найти, привезти с хранения и
    # подготовить — в тот же день это не делается, и обещать клиенту
    # завтрашнее утро значит обмануть его или сорвать работу склада.
    # Ноль — выдавать в любой день, как обычную запись
    'storage_lead_days': '2',

    # Хранение шин. Срок считается от дня приёмки; шесть месяцев — это
    # сезон: приняли весной, забирать осенью. Ноль — срок не ставить
    'storage_months': '6',

    # За сколько дней до конца срока предупредить владельца
    'storage_warn_days': '7',

    # Сезонная перекидка. Осенью зовём заранее: когда ляжет снег,
    # запись будет на неделю вперёд, и человек либо отстоит очередь,
    # либо поедет на летней. Весной наоборот — позже: переобувшийся
    # в марте попадёт под возвратные заморозки.
    # День и месяц, когда уходит напоминание
    'season_autumn_at': '01.10',
    'season_spring_at': '10.04',
    'season_reminders_enabled': '1',

    # Обмен с сервером приложения. Выключен, пока сервера нет:
    # без него программа работает ровно как раньше.
    'sync_enabled': '0',
    'sync_server_url': '',
    'sync_server_key': '',
    'sync_last_success': '',
}

# Реквизиты организации живут рядом с остальными настройками,
# а их состав и значения по умолчанию — в company_service
DEFAULTS.update(COMPANY_DEFAULTS)


class SettingsService:
    def __init__(self, db):
        self.db = db

    def get(self, key, default=None):
        """Значение настройки строкой."""
        setting = self.db.query(Settings).filter(Settings.key == key).first()
        if setting and setting.value is not None:
            return setting.value
        if default is not None:
            return default
        return DEFAULTS.get(key)

    def get_raw(self, key):
        """
        Значение как оно есть в базе, без подмены на значение по умолчанию.

        Нужно там, где пустая строка — осмысленный ответ («не печатать это
        поле»), а не «настройку ещё не заводили». Возвращает None, если
        настройки в базе нет.
        """
        setting = self.db.query(Settings).filter(Settings.key == key).first()
        return setting.value if setting else None

    def get_int(self, key, default=None):
        try:
            return int(float(self.get(key, default)))
        except (TypeError, ValueError):
            fallback = default if default is not None else DEFAULTS.get(key, 0)
            return int(float(fallback))

    def get_float(self, key, default=None):
        try:
            return float(self.get(key, default))
        except (TypeError, ValueError):
            fallback = default if default is not None else DEFAULTS.get(key, 0)
            return float(fallback)

    def set(self, key, value, commit=True):
        setting = self.db.query(Settings).filter(Settings.key == key).first()
        if setting:
            if setting.value == str(value):
                # Записать то же самое — значит сдвинуть метку времени
                # и тем самым «выиграть» у дашборда, ничего не поменяв.
                # Окно настроек сохраняет все поля сразу, так что без
                # этой проверки любое сохранение отменяло бы правку
                # владельца, сделанную из дашборда.
                # Но commit всё равно делаем: этим вызовом часто
                # закрывают пачку правок, сделанных с commit=False
                if commit:
                    self.db.commit()
                return
            setting.value = str(value)
            setting.changed_at = get_moscow_time()
        else:
            self.db.add(Settings(key=key, value=str(value),
                                 changed_at=get_moscow_time()))
        if commit:
            self.db.commit()

    # Что считается выключением. Всё остальное — включено, в том числе
    # пустое и непонятное. Выключенный приём записи закрывает точку для
    # клиентов, и приходить к этому из-за сбоя нельзя: выключают
    # осознанно, галочкой здесь или кнопкой в дашборде
    OFF = ('0', 'false', 'no', 'нет', 'выкл')

    def is_on(self, key):
        """Включена ли настройка-выключатель."""
        return str(self.get(key, '')).strip().lower() not in self.OFF

    def changed_at(self, key):
        """Когда настройку поменяли в цеху. None — ни разу с обновления."""
        setting = self.db.query(Settings).filter(Settings.key == key).first()
        return setting.changed_at if setting else None

    def adopt(self, key, value, changed_at, commit=True):
        """
        Принять значение, пришедшее с сервера.

        Метку времени берём серверную, а не ставим «сейчас»: иначе цех
        всегда оказывался бы прав последним, и правка из дашборда
        уезжала бы обратно при следующем же обмене.
        """
        setting = self.db.query(Settings).filter(Settings.key == key).first()
        if setting:
            setting.value = str(value)
            setting.changed_at = changed_at
        else:
            self.db.add(Settings(key=key, value=str(value),
                                 changed_at=changed_at))
        if commit:
            self.db.commit()

    def ensure_defaults(self):
        """Завести отсутствующие настройки со значениями по умолчанию."""
        created = 0
        # Работавшая точка без заведённых реквизитов печатала прежние
        # (services/company_service.LEGACY_COMPANY) — они и остаются
        from models import WorkOrder
        from services.company_service import LEGACY_COMPANY
        worked = self.db.query(WorkOrder.id).first() is not None
        for key, value in DEFAULTS.items():
            if not self.db.query(Settings).filter(Settings.key == key).first():
                if worked and key in LEGACY_COMPANY:
                    value = LEGACY_COMPANY[key]
                self.db.add(Settings(key=key, value=value))
                created += 1

        # Смена закрывается в 9:05 (правило владельца 27.10.2026). Прежнее
        # значение по умолчанию 09:00 переводим один раз; если владелец
        # потом поставит своё время, второй раз не тронем
        moved = self.db.query(Settings).filter(Settings.key == 'shift_autoclose_905').first()
        if moved is None:
            row = self.db.query(Settings).filter(Settings.key == 'shift_autoclose_time').first()
            if row is not None and row.value == '09:00':
                row.value = '09:05'
            self.db.add(Settings(key='shift_autoclose_905', value='1'))
            created += 1

        # Вторые строки одной позиции на один тип машины (второй
        # «Шиномонтаж» у легкового) — скрываем один раз, решение 28.10.2026
        merged = self.db.query(Settings).filter(Settings.key == 'price_duplicates_merged').first()
        if merged is None:
            from services.price_list_service import merge_duplicates
            merge_duplicates(self.db)
            self.db.add(Settings(key='price_duplicates_merged', value='1'))
            created += 1

        if created:
            self.db.commit()
        return created
