"""
Невидимый браузер (Edge) для снимков программы на сайт.

Edge запускается без окна, управляем им по протоколу отладки (CDP):
открыть адрес, выполнить JS (нажать кнопку), дождаться, снять
нужный кусок экрана в файл. Окна пользователя не попадают в снимок.
"""
import asyncio
import base64
import io
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request

import websockets
from PIL import Image

EDGE = [r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe']


def _free_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Browser:
    """Одна вкладка невидимого Edge. Все методы — обычные (не async)."""

    def __init__(self, width=1440, height=900, scale=1.5, resolve=None):
        self.loop = asyncio.new_event_loop()
        self.port = _free_port()
        self.profile = tempfile.mkdtemp(prefix='zaezd_shots_')
        exe = next(p for p in EDGE if os.path.exists(p))
        args = [exe, '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run',
                '--no-default-browser-check', f'--remote-debugging-port={self.port}',
                f'--user-data-dir={self.profile}', f'--window-size={width},{height}', 'about:blank']
        if resolve:
            args.insert(1, f'--host-resolver-rules={resolve}')
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ws = None
        for _ in range(100):
            try:
                pages = json.load(urllib.request.urlopen(f'http://127.0.0.1:{self.port}/json/list', timeout=1))
                ws = next(p['webSocketDebuggerUrl'] for p in pages if p.get('type') == 'page')
                break
            except Exception:
                time.sleep(0.1)
        if not ws:
            raise RuntimeError('Edge не запустился')
        self.ws = self.loop.run_until_complete(websockets.connect(ws, max_size=2 ** 28))
        self.seq = 0
        self.send('Page.enable')
        self.send('Runtime.enable')
        self.size(width, height, scale)

    # --- протокол ---------------------------------------------------------
    async def _call(self, method, params):
        self.seq += 1
        my = self.seq
        await self.ws.send(json.dumps({'id': my, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get('id') == my:
                if 'error' in msg:
                    raise RuntimeError(f'{method}: {msg["error"]}')
                return msg.get('result', {})

    def send(self, method, params=None):
        return self.loop.run_until_complete(self._call(method, params))

    # --- действия ---------------------------------------------------------
    def size(self, width, height, scale=1.5, mobile=False):
        self.width, self.height, self.scale = width, height, scale
        self.send('Emulation.setDeviceMetricsOverride',
                  {'width': width, 'height': height, 'deviceScaleFactor': scale, 'mobile': mobile})
        if mobile:
            self.send('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})
        else:
            self.send('Emulation.setTouchEmulationEnabled', {'enabled': False})

    def go(self, url, wait=1.2):
        self.send('Page.navigate', {'url': url})
        self.until('document.readyState === "complete"')
        time.sleep(wait)

    def js(self, code, wait=0.0):
        """Выполнить JS (можно await); вернуть значение последнего выражения."""
        res = self.send('Runtime.evaluate', {'expression': code, 'awaitPromise': True,
                                             'returnByValue': True, 'replMode': True})
        if res.get('exceptionDetails'):
            d = res['exceptionDetails']
            raise RuntimeError(f'JS: {d.get("exception", {}).get("description") or d.get("text")}\n{code[:300]}')
        if wait:
            time.sleep(wait)
        return res.get('result', {}).get('value')

    def until(self, cond, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(f'!!({cond})'):
                    return True
            except RuntimeError:
                pass
            time.sleep(0.15)
        raise TimeoutError(f'Не дождался: {cond}')

    def click(self, target, wait=0.6, within='document'):
        """Нажать: CSS-селектор или видимый текст кнопки/ссылки (точное или начало)."""
        ok = self.js(f'''(() => {{
          const t = {json.dumps(target)}; const root = {within};
          let el = null;
          try {{ el = root.querySelector(t); }} catch (e) {{}}
          if (!el) {{
            const all = [...root.querySelectorAll('button, a, [role=button], label, summary, .tab, [data-tab], li, span, div')]
              .filter((x) => x.offsetParent !== null);
            const txt = (x) => (x.innerText || x.textContent || '').trim().replace(/\\s+/g, ' ');
            el = all.find((x) => txt(x) === t) || all.find((x) => txt(x).startsWith(t) && x.children.length < 4);
          }}
          if (!el) return false;
          el.scrollIntoView({{block: 'center'}});
          el.click();
          return true;
        }})()''')
        if not ok:
            raise RuntimeError(f'Не нашёл, что нажать: {target}')
        time.sleep(wait)

    def fill(self, selector, value, wait=0.3):
        self.js(f'''(() => {{
          const el = document.querySelector({json.dumps(selector)});
          if (!el) throw new Error('нет поля ' + {json.dumps(selector)});
          el.focus(); el.value = {json.dumps(value)};
          el.dispatchEvent(new Event('input', {{bubbles: true}}));
          el.dispatchEvent(new Event('change', {{bubbles: true}}));
        }})()''', wait)

    def rect(self, selector):
        """Положение элемента в CSS-пикселях окна: x, y, w, h (или None)."""
        return self.js(f'''(() => {{
          const el = document.querySelector({json.dumps(selector)});
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return {{x: r.left, y: r.top, w: r.width, h: r.height}};
        }})()''')

    def image(self, clip=None):
        """Снимок окна (или куска clip = x, y, w, h в CSS-пикселях) как PIL.Image."""
        params = {'format': 'png', 'captureBeyondViewport': False}
        if clip:
            x, y, w, h = clip
            params['clip'] = {'x': x, 'y': y, 'width': w, 'height': h, 'scale': 1}
        data = self.send('Page.captureScreenshot', params)['data']
        return Image.open(io.BytesIO(base64.b64decode(data))).convert('RGB')

    def close(self):
        try:
            self.loop.run_until_complete(self.ws.close())
        except Exception:
            pass
        self.proc.terminate()
        try:
            self.proc.wait(5)
        except Exception:
            self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)


def save(img, path, max_width=2160):
    """Сохранить снимок для сайта: webp, не шире max_width."""
    if img.width > max_width:
        img = img.resize((max_width, round(img.height * max_width / img.width)), Image.LANCZOS)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, 'WEBP', quality=82, method=6)
    return path


def phone_frame(screens, bg=(244, 242, 236), gap=60):
    """Один или несколько снимков телефона — в рамке телефона на светлом поле."""
    from PIL import ImageDraw
    frames = []
    for s in screens:
        pad, radius = 22, 70
        w, h = s.width + pad * 2, s.height + pad * 2
        body = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(body)
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius, fill=(22, 24, 28, 255))
        mask = Image.new('L', s.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, s.width - 1, s.height - 1), radius - pad, fill=255)
        body.paste(s, (pad, pad), mask)
        frames.append(body)
    width = sum(f.width for f in frames) + gap * (len(frames) + 1)
    height = max(f.height for f in frames) + gap * 2
    width = max(width, round(height * 1.25))          # не уже 5:4 — на сайте не выйдет «столбом»
    canvas = Image.new('RGB', (width, height), bg)
    x = (width - (sum(f.width for f in frames) + gap * (len(frames) - 1))) // 2
    for f in frames:
        canvas.paste(f, (x, (height - f.height) // 2), f)
        x += f.width + gap
    return canvas
