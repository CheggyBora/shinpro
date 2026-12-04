"""Таблицы сервера."""
from app.models.account import (Account, AccountPayment, Shop, AccountDomain,
                                ConnectCode, ConnectAttempt)
from app.models.client import Client, Car, Device, LoginCode
from app.models.plan import Plan, BalanceMove, License
from app.models.notice import (Notice, TITLES, KIND_BOOKED, KIND_REMINDER,
                               KIND_CANCELLED, KIND_MOVED, KIND_STORAGE,
                               KIND_SEASON, KIND_READY, KIND_STATUS, KIND_QUEUE,
                               KIND_ARRIVE, KIND_LATE, KIND_REVIEW, KIND_ARRIVED,
                               ABOUT_AUTUMN, ABOUT_SPRING,
                               WAITING, SENT, FAILED, SKIPPED,
                               BY_TELEGRAM, BY_PUSH)
from app.models.photo import (MasterDevice, OpenOrder, OrderPhoto, Arrival,
                              ShopService, WorkOffer, MasterEvent)
from app.models.desk import DeskCommand, OrderChat, OrderMessage
from app.models.push import PushSubscription
from app.models.live import LiveTicket
from app.models.task import (Task, Counterparty, PartnerMessage, PartnerQuote, CATEGORIES, CATEGORY_TITLES,
                             SOURCES)
from app.models.stock import StockItem
from app.models.cash import CashOrder, DepositMove
from app.models.bot import TelegramChat
from app.models.links import ShopClient, ShopCar
from app.models.shop import (Appointment, BookingDay, StoredSet, Visit,
                             VisitItem, SalaryAccrual, SalaryPayout,
                             ShopEmployee, ShopShift, QueueSnapshot, ShopSetting,
                             PENDING, TAKEN, REJECTED)

from app.models.staff import (StaffUser, StaffAction, ROLE_OWNER, ROLE_ADMIN,
                              ROLE_TITLES, ROLE_PERMISSIONS, ALL_PERMISSIONS,
                              PERMISSION_TITLES, PERM_REVENUE, PERM_ORDERS,
                              PERM_SALARY_ALL, PERM_SALARY_PAY,
                              PERM_BOOKING, PERM_STORAGE, PERM_CLIENTS,
                              PERM_STAFF, PERM_CALENDAR, PERM_STOCK, PERM_CASH, PERM_CASH_EDIT,
                              PERM_CALENDAR_EDIT, PERM_PARTNERS, PERM_PARTNERS_EDIT,
                              PERM_BOOKING_EDIT, PERM_STAFF_VIEW, EDIT_IMPLIES, SECTIONS,
                              REPORTS, REPORT_KINDS)

__all__ = [
    'PartnerMessage', 'PartnerQuote', 'DeskCommand', 'OrderChat', 'OrderMessage',
    'TelegramChat',
    'Account', 'AccountPayment', 'Shop', 'AccountDomain', 'ConnectCode', 'ConnectAttempt',
    'Client', 'Car', 'Device', 'LoginCode', 'Plan', 'BalanceMove', 'License',
    'Notice', 'TITLES', 'BY_TELEGRAM', 'BY_PUSH', 'KIND_BOOKED', 'KIND_REMINDER', 'KIND_CANCELLED', 'KIND_MOVED',
    'KIND_STORAGE', 'KIND_SEASON', 'KIND_READY', 'KIND_STATUS', 'KIND_QUEUE', 'KIND_ARRIVE', 'KIND_LATE', 'KIND_REVIEW', 'KIND_ARRIVED',
    'ABOUT_AUTUMN', 'ABOUT_SPRING',
    'WAITING', 'SENT', 'FAILED', 'SKIPPED',
    'MasterDevice', 'OpenOrder', 'OrderPhoto', 'Arrival', 'ShopService', 'WorkOffer', 'MasterEvent',
    'PushSubscription', 'LiveTicket',
    'Task', 'Counterparty', 'CATEGORIES', 'CATEGORY_TITLES', 'SOURCES',
    'StockItem', 'CashOrder', 'DepositMove',
    'Appointment', 'BookingDay', 'StoredSet', 'Visit', 'VisitItem',
    'SalaryAccrual', 'SalaryPayout', 'ShopEmployee', 'ShopShift',
    'QueueSnapshot',
    'ShopSetting', 'PENDING', 'TAKEN', 'REJECTED',
    'StaffUser', 'StaffAction', 'ROLE_OWNER', 'ROLE_ADMIN', 'ROLE_TITLES',
    'ROLE_PERMISSIONS', 'ALL_PERMISSIONS', 'PERMISSION_TITLES',
    'PERM_REVENUE', 'PERM_ORDERS', 'PERM_SALARY_ALL', 'PERM_SALARY_PAY',
    'PERM_BOOKING', 'PERM_STORAGE', 'PERM_CLIENTS', 'PERM_STAFF',
    'PERM_CALENDAR', 'PERM_STOCK', 'PERM_CASH', 'PERM_CASH_EDIT', 'REPORTS', 'REPORT_KINDS',
    'PERM_CALENDAR_EDIT', 'PERM_PARTNERS', 'PERM_PARTNERS_EDIT', 'PERM_BOOKING_EDIT',
    'PERM_STAFF_VIEW', 'EDIT_IMPLIES', 'SECTIONS',
]
