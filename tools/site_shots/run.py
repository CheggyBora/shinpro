"""
Снимки программы для сайта zaezd.app.

    .venv/Scripts/python.exe tools/site_shots/run.py <группа> [id снимка ...]

Группа — файл scenes_<группа>.py рядом: в нём
    KIND = 'program' | 'server'
    SEEDS = [функция(db, ctx)]          — своё наполнение пробной точки
    SCENES = {'id-снимка': функция(s)}  — открыть, нажать, вернуть s.grab(...)
Снимки — server/app/web/site/s/shots/<id>.webp; выноски (кружки с цифрами
на картинке) — tools/site_shots/callouts_<группа>.json, их берёт tools/site_build.py.
"""
import importlib
import json
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
SHOTS = os.path.join(ROOT, 'server', 'app', 'web', 'site', 's', 'shots')
CALLOUTS = os.path.join(HERE, 'callouts_{}.json')
sys.path.insert(0, HERE)

import cdp  # noqa: E402


class Stage:
    """То, что получает каждая сцена: браузер и адреса пробной точки."""

    def __init__(self, browser, base, token, ctx):
        self.b, self.base, self.token, self.ctx = browser, base, token, ctx

    def page(self, path, wait=1.5, theme='light'):
        """Открыть раздел программы: page('orders'), page('settings?page=what')."""
        path = path.lstrip('/')
        # Адрес может отличаться только ключом после «#» — без пустой страницы
        # раздел не перезагрузится и на снимке останется окно прошлой сцены
        self.b.go('about:blank', 0.1)
        self.b.go(f'{self.base}/{path}#token={self.token}&theme={theme}', wait)
        return self

    def grab(self, clip=None, pad=0, callouts=()):
        """
        Снимок: всё окно, CSS-селектор (кусок экрана с элементом) или
        (x, y, w, h). callouts — селекторы для кружков с цифрами по порядку
        (None — без кружка); положение считается в процентах от снимка.
        """
        b = self.b
        if isinstance(clip, str):
            r = b.rect(clip)
            if not r:
                raise RuntimeError(f'Нет на экране: {clip}')
            x, y = max(0, r['x'] - pad), max(0, r['y'] - pad)
            w = min(b.width - x, r['w'] + pad * 2)
            h = min(b.height - y, r['h'] + pad * 2)
            area = (x, y, w, h)
        elif clip:
            area = clip
        else:
            area = (0, 0, b.width, b.height)
        dots = []
        for sel in callouts:
            r = b.rect(sel) if sel else None
            if not r:
                dots.append(None)
                continue
            # Кружок — слева от элемента, на уровне первой строки, чтобы не
            # закрывать надпись; у левого края места нет — тогда над ним
            cx, cy = r['x'] - 26, r['y'] + min(r['h'], 36) / 2
            # Кнопка в ряду кнопок — слева сосед, кружок над ней
            if r['w'] < 220 and r['h'] < 60 and r['y'] - 40 >= area[1]:
                cx, cy = r['x'] + r['w'] / 2, r['y'] - 20
            elif cx - 18 < area[0]:
                cx, cy = r['x'] + min(r['w'], 80) / 2, r['y'] - 22
            if cy - 18 < area[1]:
                cy = r['y'] + min(r['h'], 36) / 2
                cx = max(cx, area[0] + 20)
            dots.append([round((cx - area[0]) / area[2] * 100, 1), round((cy - area[1]) / area[3] * 100, 1)])
        img = b.image(area)
        return img, dots


def _write_callouts(group, found):
    path = CALLOUTS.format(group)
    data = {}
    if os.path.exists(path):
        data = json.load(open(path, encoding='utf-8'))
    data.update(found)
    json.dump(data, open(path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, sort_keys=True)


def main():
    group, only = sys.argv[1], set(sys.argv[2:])
    mod = importlib.import_module(f'scenes_{group}')
    kind = getattr(mod, 'KIND', 'program')
    if kind == 'program':
        import demo_program
        base, token = demo_program.start(group, getattr(mod, 'SEEDS', ()))
        ctx = demo_program.CTX
    else:
        base, token, ctx = mod.start()
    browser = cdp.Browser(*getattr(mod, 'WINDOW', (1440, 900)), resolve=getattr(mod, 'RESOLVE', None))
    stage = Stage(browser, base, token, ctx)
    done, failed, found = [], [], {}
    try:
        for shot_id, scene in mod.SCENES.items():
            if only and shot_id not in only:
                continue
            try:
                out = scene(stage)
                img, dots = out if isinstance(out, tuple) else (out, [])
                cdp.save(img, os.path.join(SHOTS, f'{shot_id}.webp'))
                if any(dots):
                    found[shot_id] = dots
                done.append(shot_id)
                print('OK  ', shot_id, flush=True)
            except Exception as e:
                failed.append(shot_id)
                print('FAIL', shot_id, '—', e, flush=True)
                traceback.print_exc(limit=2)
                try:
                    browser.js('document.querySelectorAll("dialog[open]").forEach(d => d.close())')
                except Exception:
                    pass
    finally:
        browser.close()
        if hasattr(mod, 'stop'):
            mod.stop()
    _write_callouts(group, found)
    print(f'\nГотово {len(done)}, не вышло {len(failed)}: {" ".join(failed)}')
    os._exit(1 if failed else 0)


if __name__ == '__main__':
    main()
