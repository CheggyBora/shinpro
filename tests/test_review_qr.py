"""
QR для отзыва при пробитии (решение владельца 13.11.2026), окно оплаты нового вида.

  · QR ведёт на страницу отзыва, адрес программа берёт у сервера и помнит:
    нет связи — QR по прошлому адресу;
  · ссылки не вписаны — подсказка, куда их вписать.
"""
import _setup
from _setup import use_temp_db, check, finish

use_temp_db('review_qr')

from config import init_db
from services.sync_service import SyncService, SyncError
from webui import orders_api
from webui.api import ApiError

init_db()
answers = [{'url': 'https://rif.rif-service.ru/otzyv/rif', 'has_links': True}]
asked = []


def fake_call(self, method, path, payload=None, raw=False):
    asked.append(path)
    if not answers:
        raise SyncError('Нет связи с сервером')
    return answers[0]


SyncService._call = fake_call
drawn = []
orders_api._qr = lambda url: drawn.append(url) or [[1]]


def qr():
    try:
        return orders_api.review_qr()
    except ApiError as e:
        return str(e)


res = qr()
check('QR на адрес страницы отзыва от сервера', isinstance(res, dict) and drawn[-1:] == ['https://rif.rif-service.ru/otzyv/rif']
      and asked[-1] == '/sync/review-link', f'{res} {drawn}')

answers.clear()
res = qr()
check('нет связи — QR по запомненному адресу', isinstance(res, dict) and len(drawn) == 2
      and drawn[-1] == 'https://rif.rif-service.ru/otzyv/rif', f'{res} {drawn}')

answers.append({'url': 'https://rif.rif-service.ru/otzyv/rif', 'has_links': False})
res = qr()
check('ссылок нет — подсказка про дашборд', isinstance(res, str) and 'Оформление' in res, str(res))

source = open(orders_api.__file__.replace('orders_api.py', 'static/orders.js'), encoding='utf-8').read()
check('в окне оплаты нового вида есть QR для отзыва', 'review-qr' in source)
finish()
