"""
Наряд целиком с телефона (решение владельца 03.12.2026, docs/phone_orders.md).

Две половины:

    команды     телефон просит («создай наряд», «добавь услугу»), программа
                цеха забирает команду сразу, выполняет и отвечает. Наряд как
                жил в цеху, так и живёт: сервер только передаёт
    страница    /n/<ссылка> — клиент видит свой наряд, снимки, отвечает на
                предложения и пишет. Ни Telegram, ни входа не нужно: ссылку
                ему показывают с телефона QR-кодом или шлют сообщением
"""
import json
import secrets
from datetime import timedelta

from sqlalchemy import func

from app.models import (Account, BY_TELEGRAM, DeskCommand, OpenOrder, OrderChat,
                        OrderMessage, OrderPhoto, Shop, WorkOffer)
from app.models.account import ROLE_LK
from app.models.photo import COVER, STORAGE
from app.utils import now as shop_now

# Сколько телефон ждёт ответа цеха и когда отдаём команду второй раз
WAIT_SECONDS = 20
AGAIN_SECONDS = 6
# Программа не спрашивала столько секунд — компьютер выключен или нет связи
SILENT_SECONDS = 70
# Клиент написал, а с телефона не прочитали — говорим приёмщику
REMIND_MINUTES = 3
# Старше — переписка закончилась, машина давно уехала
CHAT_DAYS = 3

SHOP_SIDE = 'shop'
CLIENT_SIDE = 'client'

OFFLINE = ('Программа в цеху не на связи. Проверьте, что компьютер включён, '
           'программа открыта и есть интернет')


class DeskError(Exception):
    """Понятная сотруднику причина отказа."""


# ----------------------------------------------------------------------
# Команды цеху
# ----------------------------------------------------------------------

def online(shop):
    return (shop.desk_seen_at is not None
            and shop.desk_seen_at > shop_now() - timedelta(seconds=SILENT_SECONDS))


def ask(db, shop, person, op, args):
    """Положить команду. Возвращает её номер — телефон ждёт ответ по нему."""
    if not online(shop):
        raise DeskError(OFFLINE)
    # Вчерашние команды хранить незачем
    db.query(DeskCommand).filter(
        DeskCommand.shop_id == shop.id,
        DeskCommand.created_at < shop_now() - timedelta(days=1)).delete(synchronize_session=False)
    row = DeskCommand(shop_id=shop.id, employee_local_id=person.local_id,
                      author=(person.name or f'№{person.local_id}')[:80], op=str(op or '')[:30],
                      args=json.dumps(args or {}, ensure_ascii=False), created_at=shop_now())
    db.add(row)
    db.commit()
    return row.id


def answer_of(db, command_id):
    """Ответ цеха: None — ещё нет."""
    row = db.get(DeskCommand, command_id)
    if row is None or row.answered_at is None:
        return None
    return {'ok': bool(row.ok), 'answer': json.loads(row.answer or 'null')}


def give_up(db, command_id):
    """Телефон не дождался: невыполненную команду снимаем."""
    row = db.get(DeskCommand, command_id)
    if row is None:
        return OFFLINE
    row.cancelled = True
    db.commit()
    if row.taken_at is None:
        return OFFLINE
    return 'Цех не успел ответить. Обновите список машин — наряд мог уже измениться'


def seen(db, shop_id):
    db.query(Shop).filter(Shop.id == shop_id).update(
        {'desk_seen_at': shop_now()}, synchronize_session=False)
    db.commit()


def payouts_waiting(db, shop_id):
    """Владелец отметил зарплату или пополнил депозит, а программа ещё не забрала."""
    from app.services import deposits
    from app.models import PENDING, SalaryPayout
    return db.query(SalaryPayout.id).filter(SalaryPayout.shop_id == shop_id,
                                            SalaryPayout.sync_state == PENDING).first() is not None \
        or deposits.waiting(db, shop_id)


def take(db, shop_id):
    """Команды, которые цеху пора выполнить."""
    now = shop_now()
    rows = db.query(DeskCommand).filter(
        DeskCommand.shop_id == shop_id,
        DeskCommand.answered_at.is_(None),
        DeskCommand.cancelled.is_(False),
        DeskCommand.created_at > now - timedelta(seconds=WAIT_SECONDS),
        (DeskCommand.taken_at.is_(None))
        | (DeskCommand.taken_at < now - timedelta(seconds=AGAIN_SECONDS))).order_by(
        DeskCommand.id).all()
    result = []
    for row in rows:
        row.taken_at = now
        result.append({'id': row.id, 'op': row.op, 'args': json.loads(row.args or '{}'),
                       'employee_local_id': row.employee_local_id, 'author': row.author})
    if rows:
        db.commit()
    return result


def reply(db, shop, command_id, ok, answer):
    row = db.query(DeskCommand).filter(DeskCommand.id == command_id,
                                       DeskCommand.shop_id == shop.id).first()
    if row is None:
        return False
    if row.answered_at is None:
        row.ok = bool(ok)
        row.answer = json.dumps(answer, ensure_ascii=False)
        row.answered_at = shop_now()
        db.commit()
    return True


# ----------------------------------------------------------------------
# Страница наряда для клиента
# ----------------------------------------------------------------------

def chat_of(db, shop, order_local_id, plate=None, create=False):
    row = db.query(OrderChat).filter(
        OrderChat.shop_id == shop.id,
        OrderChat.order_local_id == order_local_id).order_by(OrderChat.id.desc()).first()
    # Базу цеха завели заново — номера нарядов пошли с начала: чужая
    # переписка новому клиенту достаться не должна
    if row is not None and plate and row.license_plate != plate:
        row = None
    if row is None and create:
        row = OrderChat(shop_id=shop.id, order_local_id=order_local_id, license_plate=plate,
                        token=secrets.token_urlsafe(12), created_at=shop_now())
        db.add(row)
        db.commit()
    return row


def reached(db, shop, order_local_id, plate=None):
    """Клиент открывал страницу наряда: снимки и вопросы он там увидит."""
    if order_local_id is None:
        return False
    if plate is None:
        row = db.query(OpenOrder).filter(OpenOrder.shop_id == shop.id,
                                         OpenOrder.local_id == order_local_id).first()
        plate = row.license_plate if row is not None else None
    chat = chat_of(db, shop, order_local_id, plate)
    return chat is not None and chat.opened_at is not None


def link(db, shop, chat):
    from app.services import onboarding
    account = db.get(Account, shop.account_id) if shop.account_id else None
    base = onboarding.addresses(db, account).get(ROLE_LK) if account is not None else None
    return f'{base}/n/{chat.token}' if base else f'/n/{chat.token}'


def _message(row):
    return {'id': row.id, 'side': row.side, 'author': row.author, 'text': row.text,
            'created_at': row.created_at.isoformat(), 'read': row.read_at is not None}


def messages(db, chat):
    return db.query(OrderMessage).filter(OrderMessage.chat_id == chat.id).order_by(
        OrderMessage.id).all()


def add_message(db, chat, side, text, author=None):
    text = (text or '').strip()[:1000]
    if not text:
        raise DeskError('Напишите сообщение')
    row = OrderMessage(chat_id=chat.id, side=side, author=(author or '')[:80] or None,
                       text=text, created_at=shop_now())
    db.add(row)
    db.commit()
    return row


READY_TEXT = 'Машина готова, можно забирать'


def say(db, shop, order_local_id, plate, text):
    """Статус строкой в переписке. Клиент страницу не открывал — False."""
    if not order_local_id or not reached(db, shop, order_local_id, plate):
        return False
    chat = chat_of(db, shop, order_local_id, plate)
    add_message(db, chat, SHOP_SIDE, text)
    return True


def say_ready(db, shop, order_local_id, plate=None):
    """«Готово» на странице наряда. Клиент её не открывал — False."""
    if not reached(db, shop, order_local_id, plate):
        return False
    chat = chat_of(db, shop, order_local_id, plate)
    last = db.query(OrderMessage).filter(
        OrderMessage.chat_id == chat.id, OrderMessage.side == SHOP_SIDE).order_by(
        OrderMessage.id.desc()).first()
    # Готов шиномонтаж, потом мойка — второй раз то же самое не пишем
    if last is None or last.text != READY_TEXT:
        add_message(db, chat, SHOP_SIDE, READY_TEXT)
    return True


def _read(db, chat, side):
    """Прочитали то, что написала другая сторона."""
    changed = db.query(OrderMessage).filter(
        OrderMessage.chat_id == chat.id, OrderMessage.side == side,
        OrderMessage.read_at.is_(None)).update({'read_at': shop_now()}, synchronize_session=False)
    if changed:
        db.commit()


def unread(db, shop):
    """Наряд → сколько непрочитанных от клиента: отметкой у машины в телефоне."""
    rows = db.query(OrderChat.order_local_id, func.count(OrderMessage.id)).join(
        OrderMessage, OrderMessage.chat_id == OrderChat.id).filter(
        OrderChat.shop_id == shop.id, OrderMessage.side == CLIENT_SIDE,
        OrderMessage.read_at.is_(None)).group_by(OrderChat.order_local_id).all()
    return {order_id: count for order_id, count in rows}


def staff_view(db, shop, row, client=None):
    """Переписка глазами сотрудника; открыл — значит прочитал."""
    chat = chat_of(db, shop, row.local_id, row.license_plate, create=True)
    result = {'messages': [_message(item) for item in messages(db, chat)],
              'link': link(db, shop, chat),
              'opened': chat.opened_at is not None,
              'shop': _shop_title(db, shop)}
    _read(db, chat, CLIENT_SIDE)
    return result


def _shop_title(db, shop):
    from app.services import branding
    account = db.get(Account, shop.account_id) if shop.account_id else None
    return branding.brand_name(db, account, shop)


def write(db, shop, row, author, text, client=None):
    """Сообщение клиенту: на страницу наряда и, если подключён, — уведомлением."""
    from html import escape

    from app.services import notices, telegram, webpush

    chat = chat_of(db, shop, row.local_id, row.license_plate, create=True)
    message = add_message(db, chat, SHOP_SIDE, text, author)
    account = db.get(Account, shop.account_id) if shop.account_id else None
    channel = notices.channel_for(db, client, account) if client is not None else None
    url = link(db, shop, chat)
    title = _shop_title(db, shop) or ''
    try:
        if channel == BY_TELEGRAM:
            telegram.send_message(
                account, client.telegram_chat_id,
                f'<b>{escape(title)}</b>\n{escape(row.license_plate)}\n{escape(message.text)}',
                buttons=[('Ответить', url)] if url.startswith('http') else None)
        elif channel:
            webpush.send(db, client, title, message.text, url=f'/n/{chat.token}',
                         tag=f'chat-{chat.id}')
    except Exception:
        # Уведомление не ушло — сообщение всё равно ждёт на странице наряда
        channel = None
    if channel is None and chat.opened_at is not None:
        channel = 'page'
    return {'message': _message(message), 'channel': channel}


def by_token(db, token):
    if not token or len(token) > 64:
        return None
    return db.query(OrderChat).filter(OrderChat.token == token).first()


def _since(chat):
    """Снимок могли прислать раньше, чем показали клиенту ссылку."""
    return chat.created_at - timedelta(days=1)


def _media(db, chat):
    return db.query(OrderPhoto).filter(
        OrderPhoto.shop_id == chat.shop_id, OrderPhoto.order_local_id == chat.order_local_id,
        OrderPhoto.license_plate == chat.license_plate,
        OrderPhoto.kind.notin_([COVER, STORAGE]),
        OrderPhoto.created_at >= _since(chat)).order_by(OrderPhoto.id).all()


def client_media(db, chat, photo_id):
    for row in _media(db, chat):
        if row.id == photo_id:
            return row
    return None


def client_view(db, chat):
    """Что видит клиент. Открыл — сотруднику это видно."""
    from app.services import branding, master

    shop = db.get(Shop, chat.shop_id)
    account = db.get(Account, shop.account_id) if shop.account_id else None
    now = shop_now()
    if chat.opened_at is None:
        chat.opened_at = now
    chat.seen_at = now
    db.commit()

    row = db.query(OpenOrder).filter(
        OpenOrder.shop_id == shop.id, OpenOrder.local_id == chat.order_local_id,
        OpenOrder.license_plate == chat.license_plate).first()
    state, ready = 'gone', None
    if row is not None:
        state = master._state(row, master._pending_starts(db, shop))
        if state == 'work' and row.started_at is not None and row.planned_minutes:
            due = row.started_at + timedelta(minutes=row.planned_minutes)
            ready = due.strftime('%H:%M') if due > now else None

    offers = db.query(WorkOffer).filter(
        WorkOffer.shop_id == shop.id, WorkOffer.order_local_id == chat.order_local_id,
        WorkOffer.license_plate == chat.license_plate,
        WorkOffer.created_at >= _since(chat)).order_by(WorkOffer.id).all()
    result = {
        'shop': _shop_title(db, shop), 'color': branding.brand_color(account),
        'license_plate': chat.license_plate, 'state': state, 'ready': ready,
        'services': master._lines(row.services) if row is not None else [],
        'media': [{'id': item.id, 'media': item.media or 'photo', 'comment': item.comment,
                   'author': item.author, 'created_at': item.created_at.isoformat()}
                  for item in _media(db, chat)],
        'offers': [{'token': item.token, 'items': master.offer_items(item), 'total': item.total,
                    'comment': item.comment, 'author': item.author, 'state': item.state,
                    'created_at': item.created_at.isoformat()} for item in offers],
        'messages': [_message(item) for item in messages(db, chat)],
        'can_write': chat.created_at > now - timedelta(days=CHAT_DAYS),
    }
    _read(db, chat, SHOP_SIDE)
    return result


def client_write(db, chat, text):
    now = shop_now()
    if chat.created_at <= now - timedelta(days=CHAT_DAYS):
        raise DeskError('Переписка закончена. Позвоните нам')
    recent = db.query(OrderMessage).filter(
        OrderMessage.chat_id == chat.id, OrderMessage.side == CLIENT_SIDE,
        OrderMessage.created_at > now - timedelta(minutes=10)).count()
    if recent >= 30:
        raise DeskError('Слишком много сообщений. Подождите немного или позвоните')
    return add_message(db, chat, CLIENT_SIDE, text)


# ----------------------------------------------------------------------
# Приёмщику: клиент пишет, а с телефона никто не читает
# ----------------------------------------------------------------------

def notes(db, shop):
    """Непрочитанное дольше трёх минут — один раз окном на компьютере."""
    now = shop_now()
    rows = db.query(OrderMessage, OrderChat).join(
        OrderChat, OrderMessage.chat_id == OrderChat.id).filter(
        OrderChat.shop_id == shop.id, OrderMessage.side == CLIENT_SIDE,
        OrderMessage.read_at.is_(None), OrderMessage.reminded_at.is_(None),
        OrderMessage.created_at < now - timedelta(minutes=REMIND_MINUTES),
        OrderMessage.created_at > now - timedelta(days=1)).order_by(OrderMessage.id).all()
    found = {}
    for message, chat in rows:
        message.reminded_at = now
        item = found.setdefault(chat.id, {'order_local_id': chat.order_local_id,
                                          'license_plate': chat.license_plate, 'texts': []})
        item['texts'].append(message.text)
    if rows:
        db.commit()
    return list(found.values())
