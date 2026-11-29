"""
Новый вид — главное окно (владелец 29.11.2026: «зачем нам старый вид»).

  · при запуске старое окно прячется, сервер нового вида работает;
  · страница отзывается (пульс) — программа живёт; переход между
    разделами (ушли и сразу пришли) программу не закрывает;
  · последнюю страницу закрыли — через ~10 секунд программа закрывается;
  · без ключа «закрыли» не считается.
"""
import json
import os
import time
import tkinter as tk
import urllib.request

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('new_look_main')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

from config import init_db
init_db()

from ui import MainWindow
from webui import server

root = tk.Tk()
app = MainWindow(root)

# Окно браузера в тесте не открываем: только сервер
opened = {}


def fake_open():
    opened['url'] = server.start()
    return True


app.orders_tab.open_new_look = fake_open
closed_flag = []
_destroy = root.destroy
root.destroy = lambda: (closed_flag.append(1), _destroy())
check('новый вид открылся', app.start_new_look_main() and 'url' in opened)
root.update()
check('старое окно спрятано', root.state() == 'withdrawn', root.state())

base = opened['url'].split('/orders')[0]
token = opened['url'].split('token=')[1]


def ping(page):
    req = urllib.request.Request(f'{base}/api/ping?page={page}', headers={'X-Token': token})
    with urllib.request.urlopen(req) as res:
        return json.loads(res.read())


def bye(page, key=None):
    req = urllib.request.Request(f'{base}/bye?t={key if key is not None else token}&page={page}',
                                 data=b'', method='POST')
    with urllib.request.urlopen(req) as res:
        return res.status


ping('orders')
check('страница отозвалась — одна открыта', server.pages_open() == 1)
check('«закрыли» без ключа не считается', bye('orders', key='wrong-key') == 204 and server.pages_open() == 1)

# Переход между разделами: ушли с «Нарядов» и пришли в «Запись»
bye('orders')
ping('booking')


def run_for(seconds):
    global closed_flag
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if closed_flag:
            return True      # окно закрыто — программа завершилась
        try:
            root.update()
        except tk.TclError:
            return True
        time.sleep(0.1)
    return False


check('переход между разделами программу не закрывает', not run_for(14))
bye('booking')
closed = run_for(25)
check('последнюю страницу закрыли — программа закрылась сама', closed)
finish()
