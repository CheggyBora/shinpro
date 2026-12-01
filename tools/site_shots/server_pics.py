"""
Картинки для пробной точки сервера: «снимок» машины с номером, колёса для
листа хранения, шина с грыжей для фото клиенту. Рисуются PIL — чужих
фотографий не берём.
"""
import math
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONT = r'C:\Windows\Fonts\arialbd.ttf'


def _font(size):
    return ImageFont.truetype(FONT, size)


def _bg(w, h, top, bottom):
    img = Image.new('RGB', (w, h), top)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return img


def plate(text='А 123 ВС', region='77', scale=1.0):
    """Российский номер: белое поле, рамка, регион и RUS."""
    w, h = round(520 * scale), round(112 * scale)
    img = Image.new('RGB', (w, h), (250, 250, 248))
    d = ImageDraw.Draw(img)
    r = round(10 * scale)
    d.rounded_rectangle((0, 0, w - 1, h - 1), r, outline=(20, 20, 20), width=round(5 * scale), fill=(250, 250, 248))
    cut = round(392 * scale)
    d.line([(cut, 4), (cut, h - 4)], fill=(20, 20, 20), width=round(4 * scale))
    d.text((round(22 * scale), round(8 * scale)), text, font=_font(round(84 * scale)), fill=(15, 15, 15))
    d.text((cut + round(18 * scale), round(4 * scale)), region, font=_font(round(62 * scale)), fill=(15, 15, 15))
    d.text((cut + round(22 * scale), round(74 * scale)), 'RUS', font=_font(round(22 * scale)), fill=(15, 15, 15))
    fx, fy = cut + round(84 * scale), round(78 * scale)
    for i, c in enumerate([(255, 255, 255), (30, 80, 200), (210, 30, 30)]):
        d.rectangle((fx, fy + i * round(6 * scale), fx + round(26 * scale), fy + (i + 1) * round(6 * scale)), fill=c,
                    outline=(60, 60, 60))
    return img


def car(path):
    """Машина сзади в боксе шиномонтажа, номер крупно."""
    w, h = 1200, 900
    img = _bg(w, h, (196, 203, 212), (120, 126, 134))
    d = ImageDraw.Draw(img)
    # пол и ворота бокса
    d.rectangle((0, 640, w, h), fill=(92, 96, 102))
    for x in range(0, w, 120):
        d.line([(x, 640), (x - 200, h)], fill=(84, 88, 94), width=3)
    d.rectangle((60, 60, 1140, 600), outline=(170, 176, 184), width=6)
    # колёса
    for cx in (300, 900):
        d.rounded_rectangle((cx - 95, 560, cx + 95, 760), 40, fill=(28, 28, 30))
    # кузов
    body = (150, 300, 1050, 700)
    d.rounded_rectangle(body, 70, fill=(38, 74, 128))
    d.rounded_rectangle((230, 170, 970, 360), 80, fill=(34, 66, 116))
    d.rounded_rectangle((280, 200, 920, 340), 50, fill=(40, 52, 66))           # заднее стекло
    d.polygon([(300, 330), (900, 330), (880, 210), (320, 210)], fill=(56, 70, 88))
    for x0 in (170, 900):                                                   # фонари
        d.rounded_rectangle((x0, 390, x0 + 130, 450), 18, fill=(196, 32, 38))
        d.rounded_rectangle((x0 + 10, 398, x0 + 60, 442), 12, fill=(240, 90, 80))
    d.rounded_rectangle((150, 600, 1050, 690), 30, fill=(30, 58, 102))       # бампер
    d.rectangle((380, 470, 820, 600), fill=(26, 52, 92))                     # ниша номера
    p = plate()
    img.paste(p, (600 - p.width // 2 + 0, 478))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    img.save(path, 'JPEG', quality=90)
    return path


def wheel(path, seed=1, scuff=False):
    """Колесо в сборе на полу склада."""
    rnd = random.Random(seed)
    w, h = 900, 900
    img = _bg(w, h, (172, 168, 160), (128, 124, 118))
    d = ImageDraw.Draw(img)
    cx, cy = 450, 470
    d.ellipse((cx - 360, cy - 360, cx + 360, cy + 360), fill=(26, 26, 28))       # шина
    for a in range(0, 360, 6):                                                 # протектор по краю
        r1, r2 = 330, 360
        x1, y1 = cx + r1 * math.cos(math.radians(a)), cy + r1 * math.sin(math.radians(a))
        x2, y2 = cx + r2 * math.cos(math.radians(a + 2)), cy + r2 * math.sin(math.radians(a + 2))
        d.line([(x1, y1), (x2, y2)], fill=(44, 44, 46), width=6)
    d.ellipse((cx - 235, cy - 235, cx + 235, cy + 235), fill=(178, 182, 188))  # диск
    d.ellipse((cx - 215, cy - 215, cx + 215, cy + 215), fill=(140, 144, 150))
    for k in range(5):                                                         # спицы
        a = math.radians(k * 72 - 90)
        pts = []
        for da, r in ((-0.22, 60), (-0.12, 212), (0.12, 212), (0.22, 60)):
            pts.append((cx + r * math.cos(a + da), cy + r * math.sin(a + da)))
        d.polygon(pts, fill=(196, 200, 206))
    d.ellipse((cx - 70, cy - 70, cx + 70, cy + 70), fill=(110, 114, 120))
    d.ellipse((cx - 34, cy - 34, cx + 34, cy + 34), fill=(60, 62, 66))
    for k in range(5):
        a = math.radians(k * 72 - 54)
        d.ellipse((cx + 50 * math.cos(a) - 8, cy + 50 * math.sin(a) - 8, cx + 50 * math.cos(a) + 8,
                   cy + 50 * math.sin(a) + 8), fill=(40, 40, 44))
    d.text((cx - 150, cy - 330), '205/55 R16', font=_font(36), fill=(70, 70, 74))
    if scuff:
        for _ in range(14):
            a = math.radians(rnd.uniform(20, 60))
            r = rnd.uniform(215, 232)
            x, y = cx + r * math.cos(a), cy + r * math.sin(a)
            d.line([(x, y), (x + rnd.uniform(-14, 14), y + rnd.uniform(-14, 14))], fill=(232, 232, 230), width=3)
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    img.save(path, 'JPEG', quality=88)
    return path


def bulge(path):
    """Боковина шины с грыжей — то, что мастер снимает клиенту."""
    w, h = 1200, 900
    img = _bg(w, h, (54, 54, 58), (30, 30, 32))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 260), fill=(150, 152, 158))                          # край диска
    d.rectangle((0, 240, w, 280), fill=(110, 112, 118))
    for x in range(0, w, 40):                                                  # рёбра боковины
        d.line([(x, 300), (x + 30, h)], fill=(42, 42, 46), width=2)
    d.text((80, 330), 'TUBELESS  205/55 R16  91V', font=_font(44), fill=(84, 84, 88))
    for i in range(60, 0, -1):                                                 # грыжа
        c = 34 + round((60 - i) * 1.4)
        d.ellipse((640 - i * 3, 600 - i * 2, 640 + i * 3, 600 + i * 2), fill=(c, c, c + 2))
    d.ellipse((700, 560, 760, 590), fill=(130, 130, 134))
    img = img.filter(ImageFilter.GaussianBlur(1.2))
    d = ImageDraw.Draw(img)
    img.save(path, 'JPEG', quality=88)
    return path


def logo(path):
    """Знак «Заезд»: тёмный квадрат, жёлтая «З»-трасса."""
    s = 512
    img = Image.new('RGB', (s, s), (14, 17, 22))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), 96, fill=(14, 17, 22))
    d.line([(130, 150), (360, 150), (250, 255), (370, 360), (130, 360)], fill=(255, 205, 0), width=46, joint='curve')
    d.ellipse((350, 340, 400, 390), fill=(255, 205, 0))
    img.save(path, 'PNG')
    return path


def make_all(folder):
    os.makedirs(folder, exist_ok=True)
    return {
        'car': car(os.path.join(folder, 'car.jpg')),
        'wheel1': wheel(os.path.join(folder, 'wheel1.jpg'), 1),
        'wheel2': wheel(os.path.join(folder, 'wheel2.jpg'), 2, scuff=True),
        'bulge': bulge(os.path.join(folder, 'bulge.jpg')),
        'logo': logo(os.path.join(folder, 'logo.png')),
    }
