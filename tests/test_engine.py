"""
Программа без старых экранов (владелец 18.12.2026): «старое убираем, чтобы
не вылезло». Программа — только окно нового вида, за ним двигатель
(engine.py): обмен, сообщения, смена, закрытие.

  · запуск: старого окна нет вовсе, папки ui/ и старых стилей нет, main.py
    их не знает, выключателя «старый вид» нет;
  · программа поднимается и при открытой смене;
  · окно не отозвалось за минуту — «Окно программы не открылось»:
    «Повторить» открывает ещё раз, «Отмена» закрывает программу;
  · переход между разделами программу не закрывает, закрыли последнюю
    страницу — программа закрывается сама; «закрыли» без ключа не считается;
  · сообщение приёмщику — окном поверх; сигналы из других потоков
    выполняются в главном.
"""
import json
import os
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import messagebox

import _setup
from _setup import use_temp_db, check, finish

use_temp_db('engine')
_setup.silence_dialogs()
os.environ['TIRE_NO_PRINT'] = '1'

ROOT = _setup.PROJECT_DIR

print('=== Старого вида нет ===')
main_src = open(os.path.join(ROOT, 'main.py'), encoding='utf-8').read()
check('папки старых экранов нет', not os.path.exists(os.path.join(ROOT, 'ui')))
check('старых стилей нет', not os.path.exists(os.path.join(ROOT, 'styles.py')))
check('main.py запускает двигатель, старое окно не знает',
      'from engine import Engine' in main_src and 'MainWindow' not in main_src and 'ui_new_main' not in main_src)
used = []
for folder in ('', 'services', 'webui', 'tools'):
    path = os.path.join(ROOT, folder)
    for name in os.listdir(path):
        if name.endswith('.py'):
            text = open(os.path.join(path, name), encoding='utf-8').read()
            if 'from ui' in text or 'import ui.' in text or 'import styles' in text:
                used.append(os.path.join(folder, name))
check('никто не берёт старые экраны', not used, str(used))
server_src = open(os.path.join(ROOT, 'webui', 'server.py'), encoding='utf-8').read()
check('«открыть наряд в старом окне» убрано', 'classic' not in server_src)

from config import init_db, SessionLocal
from init_data import initialize_data
from models import Shift

init_db()
initialize_data()
db = SessionLocal()
db.add(Shift(status='open'))
db.commit()
db.close()

import engine
from webui import server, launcher

opened = []
launcher.open_window = lambda url, *a, **k: opened.append(url) or True

root = tk.Tk()
root.withdraw()
closed_flag = []
_destroy = root.destroy
root.destroy = lambda: (closed_flag.append(1), _destroy())

print('\n=== Запуск ===')
try:
    app = engine.Engine(root)
    check('двигатель построен при открытой смене', True)
except Exception as e:
    check('двигатель построен при открытой смене', False, f'{type(e).__name__}: {e}')
    raise
check('окно программы открыто', app.open_window() and len(opened) == 1 and '/orders' in opened[0], str(opened))
root.update()
check('Tk-окно не видно', root.state() == 'withdrawn', root.state())


def run_for(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if closed_flag:
            return True
        try:
            root.update()
        except tk.TclError:
            return True
        time.sleep(0.05)
    return False


print('\n=== Сигнал из другого потока и сообщение приёмщику ===')
done = []
threading.Thread(target=lambda: app.in_main(lambda: done.append(threading.current_thread() is threading.main_thread()))).start()
run_for(1)
check('сигнал из потока выполнен в главном', done == [True], str(done))
note = app.note('Клиент согласен', 'А123ВС77 · наряд №5\nДобавлено в наряд: Балансировка')
root.update()
texts = [w.cget('text') for w in note.winfo_children() if isinstance(w, tk.Label)]
check('сообщение — окном поверх, с текстом', note.attributes('-topmost') and 'Клиент согласен' in texts
      and any('Балансировка' in t for t in texts), str(texts))
note.destroy()

print('\n=== Окно не отозвалось ===')
asked = []
answers = [True, False]
messagebox.askretrycancel = lambda title, text, **k: asked.append(title) or answers.pop(0)
engine.OPEN_WAIT_SECONDS = 1
server.ever_seen = False
app._opened_at = time.monotonic() - 5
app._not_opened()
check('«Повторить» — окно открывается ещё раз', asked == ['Окно программы не открылось'] and len(opened) == 2,
      f'{asked} {len(opened)}')
check('«Отмена» — программа закрывается', run_for(8) and asked == ['Окно программы не открылось'] * 2, str(asked))

print('\n=== Закрыли окно — программа закрылась ===')
closed_flag.clear()
root = tk.Tk()
root.withdraw()
_destroy2 = root.destroy
root.destroy = lambda: (closed_flag.append(1), _destroy2())
engine.OPEN_WAIT_SECONDS = 60
app = engine.Engine(root)
app.open_window()
base = app.url.split('/orders')[0]
token = app.url.split('token=')[1]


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
bye('orders')
ping('booking')
check('переход между разделами программу не закрывает', not run_for(14))
bye('booking')
check('последнюю страницу закрыли — программа закрылась сама', run_for(25))
finish()
