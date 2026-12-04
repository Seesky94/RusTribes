# -*- coding: utf-8 -*-
"""Прототип PNG-карты v7 — «плавный атлас».

Рендер без сетки клеток: каждый пиксель красится по непрерывным полям
шума — биомы перетекают друг в друга, горы грядами, вода редкими
озёрами и тонкими реками. Спокойная палитра, никаких линий-штрихов.
"""
import math
import os
import random
import sqlite3
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from game.worldmap import SIZE, biome_at_y  # noqa: E402

DB = ROOT / "data" / "game.db"
OUT = ROOT / "docs" / "map_preview.png"
CELL = 72
PAD = 52
SEED = 20260825

PAL = {
    "grass": (150, 202, 116),     # луга — сочные
    "forest": (92, 152, 80),      # лес
    "forest_d": (70, 126, 66),    # лес тёмный
    "step": (214, 194, 114),      # степь
    "mount": (162, 172, 182),     # горы
    "peak": (250, 252, 254),
    "snow": (240, 246, 250),
    "desert": (238, 210, 130),
    "water": (96, 172, 228),      # вода средняя
    "water_d": (48, 124, 200),    # глубина
    "water_l": (134, 200, 244),   # мель у берега
    "beach": (226, 208, 162),
}


def _h(ix, iy, salt):
    ix, iy = int(ix), int(iy)
    h = (ix * 374761393 + iy * 668265263 + salt * 974711 + SEED) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) / 0xFFFFFFFF


def _smooth(t):
    return t * t * (3 - 2 * t)


def noise(x, y, step, salt):
    x0 = (x // step) * step
    y0 = (y // step) * step
    fx = _smooth((x - x0) / step)
    fy = _smooth((y - y0) / step)
    a = _h(x0, y0, salt)
    b = _h(x0 + step, y0, salt)
    c = _h(x0, y0 + step, salt)
    d = _h(x0 + step, y0 + step, salt)
    return a + (b - a) * fx + (c - a) * fy + (a - b - c + d) * fx * fy


def elev(x, y):
    return 0.7 * noise(x, y, 48, 11) + 0.3 * noise(x, y, 19, 13)


def mount_field(x, y):
    return noise(x, y, 24, 71)


# Озёра: плавная «плесовая» форма — радиус меняется по углу (заливы и мысы),
# без эллипсов и без шумовой «жопности». Центры разбросаны по миру.
OZERA = []
_lr = random.Random(SEED ^ 777)
for _i in range(5):
    OZERA.append({
        "cx": 12 + _lr.random() * 176,
        "cy": 40 + _lr.random() * 110,
        "r": 2.6 + _lr.random() * 2.4,
        "a1": 0.08 + _lr.random() * 0.10,
        "a2": 0.04 + _lr.random() * 0.07,
        "p1": _lr.random() * math.tau,
        "p2": _lr.random() * math.tau,
        "i": _i,
    })


def smoothstep(e0, e1, x):
    t = max(0.0, min(1.0, (x - e0) / (e1 - e0)))
    return t * t * (3 - 2 * t)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def land_color(x, y):
    """Цвет суши в точке (плавные переходы биомов)."""
    e = elev(x, y)
    m = mount_field(x, y)

    forest_w = smoothstep(0.60, 0.78, e)
    step_w = 1.0 - smoothstep(0.24, 0.36, e)
    mount_w = smoothstep(0.80, 0.94, m)
    grass_w = max(0.0, 1.0 - forest_w - step_w - mount_w)

    col = PAL["grass"]
    col = mix(col, PAL["forest"], forest_w)
    col = mix(col, PAL["step"], step_w)
    col = mix(col, PAL["mount"], mount_w)

    # пятнистость леса — мягкие тёмные рощи
    if forest_w > 0.05:
        fs = noise(x, y, 13, 55)
        col = mix(col, PAL["forest_d"], smoothstep(0.55, 0.85, fs) * forest_w * 0.45)

    # скалы: чем выше гряда, тем светлее; вершины — белые
    col = mix(col, PAL["mount"], mount_w * 0.4)
    col = mix(col, PAL["peak"], smoothstep(0.93, 0.985, m) * mount_w)

    # широтные пояса: тундра и пустыня
    snow_w = 1.0 - smoothstep(28, 44, y)
    desert_w = smoothstep(156, 172, y)
    col = mix(col, PAL["snow"], snow_w)
    col = mix(col, PAL["desert"], desert_w * (1 - snow_w))
    return col


def _lake_dist(x, y, o):
    """Нормированное расстояние до озера: плавные заливы, без углов."""
    dx = x - o["cx"]
    dy = y - o["cy"]
    ang = math.atan2(dy, dx)
    rad = 1.0 + o["a1"] * math.sin(3 * ang + o["p1"]) + o["a2"] * math.sin(5 * ang + o["p2"])
    d0 = math.hypot(dx, dy) / (o["r"] * rad)
    # мелкая «рябь» береговой линии
    n = noise(x * 0.45, y * 0.45, 2, 40 + o["i"])
    d0 *= 1.0 + (n - 0.5) * 0.22
    return d0


def water_mask(x, y):
    """Вода в озёрах: плавные края, маска 0..1."""
    best = 0.0
    for o in OZERA:
        m = 1.0 - smoothstep(0.95, 1.4, _lake_dist(x, y, o))
        if m > best:
            best = m
    return best


def frame_pixel_color(wx, wy):
    """Цвет пикселя кадра по мировым координатам."""
    w = water_mask(wx, wy)
    if w > 0.5:
        # глубина: к берегу светлее, к середине темнее
        return mix(PAL["water_l"], PAL["water_d"], smoothstep(0.5, 1.0, w))
    col = land_color(wx, wy)
    # узкая светлая кромка сразу за границей воды
    best = 0.0
    for o in OZERA:
        d = _lake_dist(wx, wy, o)
        m = (1.0 - smoothstep(1.0, 1.18, d)) * smoothstep(1.0, 1.05, d)
        if m > best:
            best = m
    beach_w = (1 - w) * best
    col = mix(col, PAL["beach"], beach_w * 0.9)
    # мягкая светотень по рельефу: склоны к северо-западу светлее
    s = 0.35
    dz = (elev(wx + s, wy) - elev(wx - s, wy)) + (elev(wx, wy + s) - elev(wx, wy - s)) * 0.55
    f = 1.0 + dz * 1.6
    col = tuple(max(0, min(255, int(c * f))) for c in col)
    # лёгкая «бумажная» зернистость
    g = (noise(wx * 2.7, wy * 2.7, 2, 77) - 0.5) * 0.05
    col = tuple(max(0, min(255, int(c + g * 255))) for c in col)
    return col


def _river_points(idx):
    """Тонкая извилистая река."""
    start_y = 6 + _h(idx, 3, 7) * 70
    x = 8 + _h(idx, 4, 9) * 180
    pts = []
    y = start_y
    dirv = 0.0
    rnd = random.Random(SEED ^ idx * 977)
    while y < SIZE - 2:
        pts.append((x, y))
        dirv += rnd.uniform(-0.6, 0.6)
        dirv = max(-2.0, min(2.0, dirv))
        x += dirv + math.sin(y / 26.0 + idx * 2.3) * 0.9
        x = max(3, min(SIZE - 4, x))
        y += rnd.uniform(0.9, 1.5)
    return pts


RIVERS = [_river_points(i) for i in range(2)]

# ---------------------------------------------------------------------------
# Гладкие мультяшные иконки: суперсэмплинг ×4 + LANCZOS-сглаживание.
# ---------------------------------------------------------------------------


def _grad_ell(d, cx, cy, rx, ry, c1, c2, steps=14):
    """Эллипс с радиальным градиентом: снаружи c1, внутри c2."""
    for i in range(steps, 0, -1):
        t = (i - 1) / (steps - 1)
        col = tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3))
        k = i / steps
        d.ellipse([cx - rx * k, cy - ry * k, cx + rx * k, cy + ry * k], fill=col + (255,))


def _shade(d, cx, cy, w, h):
    d.ellipse([cx - w / 2, cy - h * 0.25, cx + w / 2, cy + h * 0.22], fill=(52, 60, 44, 90))


def icon_birch(S):
    """Берёза: белый ствол с полосками, светлая раскидистая крона."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.95 * S, 0.54 * S, 0.09 * S)
    d.polygon([(cx - 0.055 * S, 0.56 * S), (cx + 0.055 * S, 0.56 * S),
               (cx + 0.085 * S, 0.92 * S), (cx - 0.085 * S, 0.92 * S)], fill=(240, 238, 230, 255))
    for dy in (0.64, 0.72, 0.80, 0.87):
        d.line([cx - 0.05 * S, dy * S, cx + 0.05 * S, dy * S], fill=(120, 110, 100, 200), width=1)
    _grad_ell(d, cx - 0.11 * S, 0.53 * S, 0.13 * S, 0.11 * S, (150, 196, 128), (110, 154, 94))
    _grad_ell(d, cx + 0.12 * S, 0.56 * S, 0.11 * S, 0.10 * S, (158, 202, 134), (118, 160, 100))
    _grad_ell(d, cx, 0.42 * S, 0.16 * S, 0.13 * S, (170, 212, 144), (126, 168, 106))
    d.ellipse([cx - 0.07 * S, 0.36 * S, cx + 0.02 * S, 0.46 * S], fill=(196, 226, 168, 110))
    return img


def icon_pine(S):
    """Сосна: высокая, узкие ярусы, длинный ствол."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.95 * S, 0.56 * S, 0.09 * S)
    d.polygon([(cx - 0.05 * S, 0.60 * S), (cx + 0.05 * S, 0.60 * S),
               (cx + 0.075 * S, 0.92 * S), (cx - 0.075 * S, 0.92 * S)], fill=(126, 90, 54, 255))
    _grad_ell(d, cx, 0.80 * S, 0.22 * S, 0.105 * S, (86, 126, 74), (44, 80, 40))
    _grad_ell(d, cx, 0.615 * S, 0.165 * S, 0.085 * S, (98, 140, 84), (52, 90, 46))
    _grad_ell(d, cx, 0.45 * S, 0.115 * S, 0.07 * S, (110, 154, 94), (62, 100, 54))
    d.polygon([(cx - 0.05 * S, 0.405 * S), (cx + 0.05 * S, 0.405 * S), (cx, 0.27 * S)],
              fill=(72, 112, 62, 255))
    return img


def icon_bush(S):
    """Куст: тёмный шарик с бликом."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.72 * S, 0.62 * S, 0.14 * S)
    _grad_ell(d, cx, 0.52 * S, 0.36 * S, 0.26 * S, (118, 158, 100), (76, 114, 68))
    d.ellipse([cx - 0.16 * S, 0.34 * S, cx - 0.02 * S, 0.48 * S], fill=(146, 182, 124, 130))
    return img


def icon_rock(S):
    """Валун: серый камень с градиентом и трещиной."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.72 * S, 0.70 * S, 0.16 * S)
    d.ellipse([cx - 0.40 * S, 0.44 * S, cx + 0.40 * S, 0.92 * S], fill=(150, 156, 162, 255))
    d.ellipse([cx - 0.40 * S, 0.44 * S, cx + 0.40 * S, 0.68 * S], fill=(172, 178, 184, 255))
    d.ellipse([cx - 0.26 * S, 0.40 * S, cx - 0.02 * S, 0.58 * S], fill=(194, 200, 206, 255))
    d.line([(cx + 0.06 * S, 0.55 * S), (cx + 0.12 * S, 0.70 * S), (cx + 0.05 * S, 0.82 * S)],
           fill=(128, 134, 140, 255), width=2)
    return img


def icon_flowers(S):
    """Пучок цветов: стебли и разноцветные головки."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    for dx in (-0.14, 0.0, 0.14):
        d.line([cx + dx * S, 0.78 * S, cx + dx * S * 0.6, 0.42 * S], fill=(92, 138, 80, 255), width=2)
    for dx, col in ((-0.14, (250, 214, 90)), (0.0, (252, 252, 252)), (0.14, (232, 96, 84))):
        d.ellipse([cx + dx * S - 0.09 * S, 0.34 * S, cx + dx * S + 0.09 * S, 0.52 * S], fill=col + (255,))
        d.ellipse([cx + dx * S - 0.035 * S, 0.29 * S, cx + dx * S + 0.035 * S, 0.40 * S], fill=col + (255,))
    return img


def icon_fir(S, snow=False):
    """Ель: три яруса-«шапки», в тундре — со снегом."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.95 * S, 0.60 * S, 0.10 * S)
    d.polygon([(cx - 0.075 * S, 0.76 * S), (cx + 0.075 * S, 0.76 * S),
               (cx + 0.105 * S, 0.92 * S), (cx - 0.105 * S, 0.92 * S)], fill=(118, 84, 50, 255))
    _grad_ell(d, cx, 0.80 * S, 0.29 * S, 0.135 * S, (94, 134, 82), (50, 86, 44))
    _grad_ell(d, cx, 0.65 * S, 0.225 * S, 0.115 * S, (108, 150, 92), (60, 98, 52))
    _grad_ell(d, cx, 0.51 * S, 0.16 * S, 0.095 * S, (124, 168, 104), (74, 116, 62))
    if snow:
        for cy_, rx, top in ((0.726, 0.26, 0.668), (0.592, 0.20, 0.545), (0.468, 0.145, 0.428)):
            d.ellipse([cx - rx * S, top * S, cx + rx * S, cy_ * S], fill=(252, 252, 250, 240))
    else:
        d.ellipse([cx - 0.23 * S, 0.73 * S, cx - 0.10 * S, 0.81 * S], fill=(152, 188, 130, 110))
        d.ellipse([cx - 0.175 * S, 0.585 * S, cx - 0.075 * S, 0.655 * S], fill=(162, 198, 138, 110))
        d.ellipse([cx - 0.125 * S, 0.455 * S, cx - 0.045 * S, 0.515 * S], fill=(174, 208, 146, 110))
    return img
def icon_oak(S):
    """Дуб: пышная крона из четырёх «шаров»."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    _shade(d, cx, 0.95 * S, 0.58 * S, 0.10 * S)
    d.polygon([(cx - 0.09 * S, 0.58 * S), (cx + 0.09 * S, 0.58 * S),
               (cx + 0.115 * S, 0.90 * S), (cx - 0.115 * S, 0.90 * S)], fill=(130, 94, 56, 255))
    _grad_ell(d, cx - 0.13 * S, 0.55 * S, 0.16 * S, 0.13 * S, (154, 182, 124), (104, 138, 86))
    _grad_ell(d, cx + 0.13 * S, 0.56 * S, 0.15 * S, 0.12 * S, (146, 174, 116), (98, 130, 82))
    _grad_ell(d, cx, 0.51 * S, 0.22 * S, 0.17 * S, (168, 194, 134), (118, 152, 94))
    _grad_ell(d, cx - 0.02 * S, 0.40 * S, 0.14 * S, 0.105 * S, (182, 206, 148), (134, 164, 106))
    d.ellipse([cx - 0.10 * S, 0.365 * S, cx + 0.02 * S, 0.44 * S], fill=(204, 224, 170, 110))
    return img


def icon_castle_mine(S):
    """Свой город: белая усадьба с черепичной крышей, башней и флагом."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.93 * S
    _shade(d, cx, gnd + 0.01 * S, 0.80 * S, 0.12 * S)
    wall_w, wall_h = 0.56 * S, 0.35 * S
    wx0 = cx - wall_w / 2
    wy0 = gnd - wall_h
    # башня слева
    tx = wx0 + 0.055 * S
    d.rounded_rectangle([tx - 0.10 * S, wy0 - 0.27 * S, tx + 0.10 * S, gnd], radius=0.03 * S,
                        fill=(240, 236, 226, 255))
    d.polygon([(tx - 0.115 * S, wy0 - 0.25 * S), (tx + 0.115 * S, wy0 - 0.25 * S), (tx, wy0 - 0.43 * S)],
              fill=(96, 112, 170, 255))
    d.ellipse([tx - 0.035 * S, wy0 - 0.13 * S, tx + 0.035 * S, wy0 - 0.05 * S], fill=(92, 78, 60, 255))
    # стены с брёвнами
    d.rounded_rectangle([wx0, wy0, cx + wall_w / 2, gnd], radius=0.025 * S, fill=(252, 251, 246, 255))
    for i in range(1, 4):
        yy = wy0 + wall_h * i / 4
        d.line([wx0 + 0.015 * S, yy, cx + wall_w / 2 - 0.015 * S, yy], fill=(216, 210, 198, 255),
               width=max(1, int(0.012 * S)))
    # крыша с черепицей
    rt = wy0 - 0.32 * S
    d.polygon([(wx0 - 0.05 * S, wy0 + 0.015 * S), (cx + wall_w / 2 + 0.05 * S, wy0 + 0.015 * S), (cx, rt)],
              fill=(186, 84, 60, 255))
    for i in range(1, 5):
        t = i / 5
        yy = wy0 + 0.015 * S - (wy0 + 0.015 * S - rt) * t
        half = (wall_w / 2 + 0.05 * S) * (1 - t) + 0.035 * S
        d.line([cx - half, yy, cx + half, yy], fill=(208, 108, 78, 200), width=max(1, int(0.014 * S)))
    # окна и ворота
    for ox in (-0.13, 0.13):
        d.rounded_rectangle([cx + ox * S - 0.045 * S, wy0 + 0.055 * S, cx + ox * S + 0.045 * S, wy0 + 0.165 * S],
                            radius=0.02 * S, fill=(238, 204, 120, 255), outline=(150, 132, 96, 255), width=2)
    d.rounded_rectangle([cx - 0.065 * S, gnd - 0.16 * S, cx + 0.065 * S, gnd], radius=0.03 * S,
                        fill=(92, 76, 58, 255))
    # флаг
    fx = cx + 0.14 * S
    d.line([fx, rt + 0.02 * S, fx, rt - 0.20 * S], fill=(92, 82, 66, 255), width=max(2, int(0.022 * S)))
    d.polygon([(fx, rt - 0.20 * S), (fx + 0.14 * S, rt - 0.155 * S), (fx, rt - 0.105 * S)], fill=(206, 62, 46, 255))
    return img


def icon_castle_other(S):
    """Чужой город: песочная изба с терракотовой крышей."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.94 * S
    _shade(d, cx, gnd, 0.66 * S, 0.11 * S)
    wall_w, wall_h = 0.44 * S, 0.30 * S
    wx0 = cx - wall_w / 2
    wy0 = gnd - wall_h
    rt = wy0 - 0.26 * S
    d.polygon([(wx0 - 0.04 * S, wy0 + 0.01 * S), (cx + wall_w / 2 + 0.04 * S, wy0 + 0.01 * S), (cx, rt)],
              fill=(178, 106, 72, 255))
    for i in range(1, 4):
        t = i / 4
        yy = wy0 + 0.01 * S - (wy0 + 0.01 * S - rt) * t
        half = (wall_w / 2 + 0.04 * S) * (1 - t)
        d.line([cx - half, yy, cx + half, yy], fill=(204, 132, 94, 200), width=2)
    d.rounded_rectangle([wx0, wy0, cx + wall_w / 2, gnd], radius=0.02 * S, fill=(233, 201, 157, 255))
    d.rounded_rectangle([cx - 0.05 * S, wy0 + 0.06 * S, cx + 0.05 * S, wy0 + 0.16 * S], radius=0.02 * S,
                        fill=(238, 204, 120, 255), outline=(150, 132, 96, 255), width=2)
    d.rounded_rectangle([cx - 0.045 * S, gnd - 0.13 * S, cx + 0.045 * S, gnd], radius=0.02 * S,
                        fill=(96, 80, 62, 255))
    return img
def icon_estate(S, mine):
    """Владение: амбар с двускатной крышей и поле-грядки."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.94 * S
    _shade(d, cx, gnd, 0.62 * S, 0.10 * S)
    # грядки слева
    fx0 = cx - 0.30 * S
    d.rounded_rectangle([fx0, gnd - 0.15 * S, cx - 0.13 * S, gnd], radius=0.02 * S, fill=(152, 120, 80, 255))
    for i in range(3):
        yy = gnd - 0.15 * S + 0.05 * S * i
        d.line([fx0 + 0.015 * S, yy, cx - 0.145 * S, yy], fill=(116, 90, 60, 255), width=2)
    # амбар
    wall_w, wall_h = 0.32 * S, 0.25 * S
    wx0 = cx + 0.02 * S
    wy0 = gnd - wall_h
    roof = (100, 152, 100) if mine else (132, 136, 144)
    d.polygon([(wx0 - 0.03 * S, wy0 + 0.01 * S), (wx0 + wall_w + 0.03 * S, wy0 + 0.01 * S),
               (wx0 + wall_w / 2, wy0 - 0.17 * S)], fill=roof + (255,))
    d.line([wx0 + 0.015 * S, wy0 - 0.005 * S, wx0 + wall_w - 0.015 * S, wy0 - 0.005 * S],
           fill=(255, 255, 255, 170), width=2)
    d.rounded_rectangle([wx0, wy0, wx0 + wall_w, gnd], radius=0.02 * S, fill=(248, 244, 234, 255))
    d.rectangle([wx0 + wall_w * 0.36, wy0 + 0.04 * S, wx0 + wall_w * 0.64, wy0 + 0.09 * S],
                fill=(238, 204, 120, 255))
    d.rounded_rectangle([wx0 + wall_w * 0.26, gnd - 0.12 * S, wx0 + wall_w * 0.74, gnd], radius=0.02 * S,
                        fill=(96, 80, 62, 255))
    return img


def icon_kurgan(S):
    """Курган: земляной холм с травой и каменным входом."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.95 * S
    _shade(d, cx, gnd, 0.78 * S, 0.13 * S)
    d.ellipse([cx - 0.32 * S, gnd - 0.30 * S, cx + 0.32 * S, gnd], fill=(150, 112, 74, 255))
    d.ellipse([cx - 0.32 * S, gnd - 0.38 * S, cx + 0.32 * S, gnd - 0.08 * S], fill=(184, 148, 104, 255))
    d.ellipse([cx - 0.32 * S, gnd - 0.46 * S, cx + 0.32 * S, gnd - 0.16 * S], fill=(210, 178, 132, 255))
    d.ellipse([cx - 0.29 * S, gnd - 0.51 * S, cx + 0.29 * S, gnd - 0.30 * S], fill=(124, 160, 102, 255))
    d.rounded_rectangle([cx - 0.09 * S, gnd - 0.20 * S, cx + 0.09 * S, gnd - 0.03 * S], radius=0.05 * S,
                        fill=(58, 48, 40, 255))
    d.rectangle([cx - 0.125 * S, gnd - 0.10 * S, cx - 0.09 * S, gnd - 0.03 * S], fill=(142, 146, 152, 255))
    d.rectangle([cx + 0.09 * S, gnd - 0.10 * S, cx + 0.125 * S, gnd - 0.03 * S], fill=(142, 146, 152, 255))
    return img


def icon_camp(S):
    """Лагерь: костёр с пламенем и палатка с тёмным входом."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.95 * S
    _shade(d, cx, gnd, 0.64 * S, 0.11 * S)
    # костёр
    fx = cx - 0.20 * S
    d.polygon([(fx - 0.02 * S, gnd - 0.05 * S), (fx + 0.06 * S, gnd - 0.05 * S),
               (fx + 0.02 * S, gnd), (fx - 0.06 * S, gnd)], fill=(126, 90, 56, 255))
    d.ellipse([fx - 0.015 * S, gnd - 0.18 * S, fx + 0.065 * S, gnd - 0.09 * S], fill=(238, 140, 44, 255))
    d.ellipse([fx - 0.005 * S, gnd - 0.23 * S, fx + 0.055 * S, gnd - 0.15 * S], fill=(250, 178, 66, 255))
    d.ellipse([fx + 0.012 * S, gnd - 0.255 * S, fx + 0.045 * S, gnd - 0.20 * S], fill=(252, 214, 110, 255))
    # палатка
    px = cx + 0.12 * S
    w = 0.26 * S
    h = 0.26 * S
    d.polygon([(px - w, gnd), (px + w, gnd), (px, gnd - h)], fill=(238, 230, 206, 255))
    d.polygon([(px - w, gnd), (px, gnd), (px, gnd - h)], fill=(250, 247, 234, 255))
    d.polygon([(px - w * 0.28, gnd), (px + w * 0.28, gnd), (px, gnd - h * 0.62)], fill=(84, 70, 56, 255))
    d.line([px - w, gnd, px, gnd - h], fill=(176, 164, 140, 255), width=2)
    d.line([px, gnd - h, px, gnd - h - 0.05 * S], fill=(110, 96, 78, 255), width=2)
    d.line([px - w, gnd, px - w - 0.09 * S, gnd + 0.05 * S], fill=(150, 138, 118, 255), width=1)
    d.ellipse([px - w - 0.105 * S, gnd + 0.03 * S, px - w - 0.075 * S, gnd + 0.06 * S], fill=(110, 96, 78, 255))
    return img


def icon_arch(S):
    """Архикурган: тёмная скала с черепом и красными глазами."""
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx = 0.5 * S
    gnd = 0.94 * S
    _shade(d, cx, gnd + 0.01 * S, 0.90 * S, 0.14 * S)
    d.polygon([(cx - 0.34 * S, gnd), (cx - 0.36 * S, 0.60 * S), (cx - 0.24 * S, 0.56 * S),
               (cx - 0.18 * S, 0.42 * S), (cx, 0.32 * S), (cx + 0.16 * S, 0.38 * S),
               (cx + 0.26 * S, 0.48 * S), (cx + 0.34 * S, 0.60 * S), (cx + 0.32 * S, gnd)],
              fill=(64, 60, 58, 255))
    d.polygon([(cx - 0.34 * S, gnd), (cx - 0.36 * S, 0.60 * S), (cx - 0.24 * S, 0.56 * S),
               (cx - 0.18 * S, 0.42 * S), (cx - 0.05 * S, 0.38 * S), (cx - 0.05 * S, gnd)],
              fill=(106, 100, 96, 255))
    d.polygon([(cx - 0.34 * S, gnd), (cx - 0.36 * S, 0.60 * S), (cx - 0.22 * S, 0.58 * S), (cx - 0.20 * S, gnd)],
              fill=(138, 130, 124, 255))
    d.line([(cx + 0.05 * S, 0.40 * S), (cx + 0.10 * S, 0.53 * S), (cx + 0.06 * S, 0.66 * S)],
           fill=(42, 38, 36, 255), width=2)
    d.line([(cx - 0.12 * S, 0.50 * S), (cx - 0.16 * S, 0.62 * S), (cx - 0.10 * S, 0.76 * S)],
           fill=(42, 38, 36, 255), width=2)
    # череп
    sk_y = 0.50 * S
    d.ellipse([cx - 0.13 * S, sk_y - 0.10 * S, cx + 0.13 * S, sk_y + 0.10 * S], fill=(244, 240, 230, 255))
    d.ellipse([cx - 0.12 * S, sk_y - 0.09 * S, cx + 0.12 * S, sk_y - 0.01 * S], fill=(253, 251, 245, 255))
    for ex in (-0.06, 0.06):
        d.ellipse([cx + ex * S - 0.035 * S, sk_y - 0.05 * S, cx + ex * S + 0.035 * S, sk_y + 0.01 * S],
                  fill=(52, 44, 40, 255))
    for ex in (-0.06, 0.06):
        d.ellipse([cx + ex * S - 0.012 * S, sk_y - 0.032 * S, cx + ex * S + 0.012 * S, sk_y - 0.004 * S],
                  fill=(224, 60, 44, 255))
    d.polygon([(cx - 0.02 * S, sk_y + 0.015 * S), (cx + 0.02 * S, sk_y + 0.015 * S), (cx, sk_y + 0.045 * S)],
              fill=(52, 44, 40, 255))
    d.rectangle([cx - 0.085 * S, sk_y + 0.055 * S, cx + 0.085 * S, sk_y + 0.085 * S], fill=(52, 44, 40, 255))
    for zx in (-0.055, -0.018, 0.018, 0.055):
        d.line([cx + zx * S, sk_y + 0.05 * S, cx + zx * S, sk_y + 0.088 * S], fill=(244, 240, 230, 255), width=1)
    return img


ICONS = {}


def build_icons():
    def _b(name, fn, base, ss=4):
        ICONS[name] = fn(base * ss).resize((base, base), Image.LANCZOS)
    _b("fir", icon_fir, 46)
    _b("fir_snow", lambda S: icon_fir(S, snow=True), 46)
    _b("oak", icon_oak, 54)
    _b("castle_mine", icon_castle_mine, 64)
    _b("castle_other", icon_castle_other, 52)
    _b("estate_mine", lambda S: icon_estate(S, True), 50)
    _b("estate_other", lambda S: icon_estate(S, False), 50)
    _b("kurgan", icon_kurgan, 54)
    _b("camp", icon_camp, 54)
    _b("arch", icon_arch, 70)


def blit_icon(img, name, cx, cy):
    ic = ICONS[name]
    w, h = ic.size
    img.paste(ic, (int(cx - w / 2), int(cy - h / 2)), ic)


def draw_details(img, fx0, fy0):
    """Деревья: ели и дубы в лесах, ели со снегом в тундре, редкие дубы на лугах."""
    for j in range(10):
        for i in range(10):
            x, y = fx0 + i, fy0 + j
            e = elev(x + 0.5, y + 0.5)
            forest_w = smoothstep(0.60, 0.78, e)
            snow_w = 1.0 - smoothstep(28, 44, y + 0.5)
            desert_w = smoothstep(156, 172, y + 0.5)
            tx = x + 0.22 + _h(x, y, 99) * 0.56
            ty = y + 0.24 + _h(x, y, 100) * 0.52
            if water_mask(tx, ty) > 0.5:
                continue
            h4 = _h(x, y, 102)
            h5 = _h(x, y, 103)
            cx = PAD + (tx - fx0) * CELL
            cy = PAD + (ty - fy0) * CELL
            if forest_w > 0.35:
                blit_icon(img, "fir" if h4 < 0.5 else "oak", cx, cy)
            elif snow_w > 0.4:
                if h5 < 0.32:
                    blit_icon(img, "fir_snow", cx, cy)
            elif desert_w < 0.5 and h5 < 0.10:
                blit_icon(img, "oak", cx, cy)


def render_frame(data, fx0, fy0):
    """Попиксельный рендер кадра 10×10 + реки + объекты."""
    frame_px = PAD + 10 * CELL + PAD
    img = Image.new("RGBA", (frame_px, frame_px), (246, 243, 234, 255))
    px = img.load()
    # --- рельеф попиксельно ---
    for py in range(PAD, PAD + 10 * CELL):
        wy = fy0 + (py - PAD) / CELL
        for pxx in range(PAD, PAD + 10 * CELL):
            wx = fx0 + (pxx - PAD) / CELL
            c = frame_pixel_color(wx, wy)
            px[pxx, py] = (c[0], c[1], c[2], 255)
    d = ImageDraw.Draw(img)
    # --- реки: тонкие плавные линии ---
    for pts in RIVERS:
        line = [(PAD + (x - fx0) * CELL, PAD + (y - fy0) * CELL) for x, y in pts]
        d.line(line, fill=PAL["water"], width=4, joint="curve")
    cc = lambda x, y: (PAD + (x - fx0) * CELL, PAD + (y - fy0) * CELL)  # noqa

    # --- деревья ---
    draw_details(img, fx0, fy0)

    # --- объекты ---
    # владения
    for ex, ey, owner in data["estates_frame"]:
        cx, cy = cc(ex, ey)
        cx += CELL / 2
        cy += CELL / 2
        mine = owner == data["me"]
        blit_icon(img, "estate_mine" if mine else "estate_other", cx, cy + 2)
    # лагеря
    for lx, ly in data["camps_frame"]:
        cx, cy = cc(lx, ly)
        cx += CELL / 2
        cy += CELL / 2
        blit_icon(img, "camp", cx, cy + 1)
    # курганы
    for kx, ky in data["kurgans_frame"]:
        cx, cy = cc(kx, ky)
        cx += CELL / 2
        cy += CELL / 2 + 4
        blit_icon(img, "kurgan", cx, cy)
    # архикурган
    if fx0 <= data["arch"][0] < fx0 + 10 and fy0 <= data["arch"][1] < fy0 + 10:
        cx, cy = cc(*data["arch"])
        cx += CELL / 2
        cy += CELL / 2
        blit_icon(img, "arch", cx, cy)
    # города
    for vk, name, cxw, cyw in data["cities_frame"]:
        mine = vk == data["me"]
        cx, cy = cc(cxw, cyw)
        cx += CELL / 2
        cy += CELL / 2 - 1
        blit_icon(img, "castle_mine" if mine else "castle_other", cx, cy)


    # --- подписи и координаты ---
    fs = font_(18)
    fbig = font_(22, bold=True)
    fmed = font_(19, bold=True)
    for i in range(10):
        x = fx0 + i
        w = d.textlength(str(x), font=fs)
        d.text([PAD + i * CELL + (CELL - w) / 2, 12], str(x), fill=(150, 144, 130), font=fs)
        d.text([PAD + i * CELL + (CELL - w) / 2, frame_px - 26], str(x), fill=(150, 144, 130), font=fs)
    for j in range(10):
        y = fy0 + j
        w = d.textlength(str(y), font=fs)
        d.text([12, PAD + j * CELL + (CELL - w) / 2], str(y), fill=(150, 144, 130), font=fs)
        d.text([frame_px - 26, PAD + j * CELL + (CELL - w) / 2], str(y), fill=(150, 144, 130), font=fs)
    for vk, name, cxw, cyw in data["cities_frame"]:
        mine = vk == data["me"]
        cx, cy = cc(cxw, cyw)
        cx += CELL / 2
        cy += CELL / 2 + 26
        fnt = fbig if mine else fmed
        text = name[:15]
        w = d.textlength(text, font=fnt)
        d.rounded_rectangle([cx - w / 2 - 9, cy - 3, cx + w / 2 + 9, cy + 19], radius=10,
                            fill=(255, 255, 255, 235), outline=(196, 188, 172))
        d.text([cx - w / 2, cy + 1], text, fill=(70, 64, 54), font=fnt)
    return img.convert("RGB")


def font_(size, bold=False):
    for name in (("arialbd.ttf" if bold else "arial.ttf"), "segoeui.ttf", "tahoma.ttf"):
        try:
            return ImageFont.truetype("C:/Windows/Fonts/" + name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def main():
    import sys as _sys
    conn = sqlite3.connect("file:" + str(DB) + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    me = int((os.environ.get("MY_RPG_OWNER") or "0").split(",")[0] or 0)
    cities = [(r["vk_id"], (r["city_name"] or r["name"] or "Город"), r["map_x"], r["map_y"])
              for r in cur.execute("SELECT vk_id, name, city_name, map_x, map_y FROM players "
                                   "WHERE map_x IS NOT NULL")]
    estates_all = [(r["x"], r["y"]) for r in cur.execute("SELECT x, y FROM estates")]
    estates_owners = {(r["x"], r["y"]): r["vk_id"] for r in cur.execute("SELECT x, y, vk_id FROM estates")}
    kurgans_all = list({(r["x"], r["y"]) for r in cur.execute("SELECT x, y FROM discoveries")})
    camps = [(r["x"], r["y"]) for r in cur.execute("SELECT x, y FROM camps")]

    def build(cxw, cyw):
        fx0, fy0 = (cxw // 10) * 10, (cyw // 10) * 10
        return {
            "me": me, "cities": cities, "arch": (100, 100),
            "frame": (fx0, fy0, fx0 + 9, fy0 + 9),
            "estates_frame": [(x, y, estates_owners.get((x, y))) for x, y in estates_all
                              if fx0 <= x <= fx0 + 9 and fy0 <= y <= fy0 + 9],
            "kurgans_frame": [(x, y) for x, y in kurgans_all if fx0 <= x <= fx0 + 9 and fy0 <= y <= fy0 + 9],
            "camps_frame": [(x, y) for x, y in camps if fx0 <= x <= fx0 + 9 and fy0 <= y <= fy0 + 9],
            "cities_frame": [(v, n, x, y) for v, n, x, y in cities if fx0 <= x <= fx0 + 9 and fy0 <= y <= fy0 + 9],
        }

    demos = []
    args = [int(a) for a in _sys.argv[1:]]
    if not demos and len(args) >= 2:
        pairs = [(args[i], args[i + 1]) for i in range(0, len(args) - 1, 2)]
        for idx, (cxw, cyw) in enumerate(pairs):
            title = next((n for v, n, x, y in cities if (x // 10) * 10 == (cxw // 10) * 10
                          and (y // 10) * 10 == (cyw // 10) * 10), None)
            demos.append((cxw, cyw, title or f"Кадр {idx + 1}"))
    if not demos:
        demos = [(101, 100, "Коноха")]
    build_icons()
    images = []
    for cxw, cyw, title in demos:
        fr = render_frame(build(cxw, cyw), (cxw // 10) * 10, (cyw // 10) * 10)
        W = fr.size[0]
        hdr = "{} — кадр ({}–{}; {}–{})".format(title, (cxw // 10) * 10, (cxw // 10) * 10 + 9,
                                                (cyw // 10) * 10, (cyw // 10) * 10 + 9)
        img = Image.new("RGB", (W, fr.size[1] + 62), (246, 243, 234))
        d = ImageDraw.Draw(img)
        w = d.textlength(hdr, font=font_(22, bold=True))
        d.text([(W - w) / 2, 16], hdr, fill=(95, 90, 78), font=font_(22, bold=True))
        img.paste(fr, (0, 62))
        images.append(img)

    if len(images) >= 1:
        # убрать устаревшие файлы прошлых версий, чтобы не путались
        for stale in ("map_preview_frame.png", "map_preview_frame4.png", "map_preview_frame5.png"):
            p = ROOT / "docs" / stale
            if p.exists():
                p.unlink()
        images[0].save(OUT)
        for i, im in enumerate(images[1:], start=1):
            im.save(ROOT / "docs" / f"map_preview_frame{i}.png")
        print("OK:", OUT, images[0].size, "| кадров:", len(images))
    else:
        print("нет кадров")


if __name__ == "__main__":
    main()