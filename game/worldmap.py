import random
import zlib

SIZE = 200
SEED = 20260825

TERRAIN = [
    ("🟩", 60),
    ("🌲", 14),
    ("🌾", 8),
    ("⛰", 4),
    ("💧", 8),
]

TERRAIN_VARIANTS = {
    "🟩": ["🟩", "🟩", "🟩", "🟩", "🍀"],
    "🌲": ["🌲", "🌲", "🌳"],
    "🌾": ["🟩", "🟩"],
    "⛰": ["⛰", "🏔"],
    "💧": ["🌊", "🌊", "🟦"],
}

VARIANT_BASE = {}
for _base, _vars in TERRAIN_VARIANTS.items():
    for _v in _vars:
        VARIANT_BASE[_v] = _base

TERRAIN_NAMES = {
    "🟩": "луга",
    "🌲": "леса",
    "🌾": "степи",
    "⛰": "каменные холмы",
    "💧": "реки и озёра",
    "🌊": "реки и озёра",
    "🟦": "реки и озёра",
}

BIOMES = {
    "snow": {"emoji": "⬜", "name": "тундра", "y_max": 34},
    "desert": {"emoji": "🟨", "name": "степь", "y_min": 166},
    "temperate": {"emoji": "🟩", "name": "луга", "y_min": 35, "y_max": 165},
}

BIOME_BONUSES = {
    "snow": {"stone": 1.10, "iron": 1.08, "grain": 0.80, "wood": 0.90},
    "desert": {"stone": 1.15, "grain": 0.85, "wood": 0.90, "gold": 1.08},
    "temperate": {},
}

def biome_at_y(y: int) -> str:
    if y <= 34:
        return "snow"
    if y >= 166:
        return "desert"
    return "temperate"

def biome_square(y: int) -> str:
    return BIOMES[biome_at_y(y)]["emoji"]

def biome_name(y: int) -> str:
    return BIOMES[biome_at_y(y)]["name"]

def biome_bonus(resource: str, y: int) -> float:
    return BIOME_BONUSES.get(biome_at_y(y), {}).get(resource, 1.0)

HOME_MARK = "🏠"
CITY_MARK = "🏰"
TARGET_MARK = "🎯"
ENEMY_MARK = "⚔"
KURGAN_MARK = "⛏"
ARCHKURGAN_MARK = "💀"
# Крепость братчины — свой знак на всю игру: он стоит и на кнопках крепости,
# и в её карточках. Город носит «🏰», крепость — «🏯».
KEEP_MARK = "🏯"
# Своя рать в пути: тот же знак, что и у походов в «Армии» и «Текущих делах»,
# — поход читается одним словом на всех экранах.
MARCH_MARK = "🚩"

VIEW_RADIUS = 5
LOCATION_SIZE = 10


def frame_bounds(cx: int, cy: int, size: int = SIZE) -> tuple:
    """Границы кадра карты, выровненного по сетке локаций 10×10.

    Кадр всегда совпадает с одной локацией, поэтому объекты (владения,
    лимиты генерации) не «перетекают» на соседние кадры.
    """
    cx = max(0, min(size - 1, int(cx)))
    cy = max(0, min(size - 1, int(cy)))
    x0, y0 = (cx // LOCATION_SIZE) * LOCATION_SIZE, (cy // LOCATION_SIZE) * LOCATION_SIZE
    x1, y1 = min(size - 1, x0 + LOCATION_SIZE - 1), min(size - 1, y0 + LOCATION_SIZE - 1)
    return x0, y0, x1, y1


def _cluster_hash(x: int, y: int) -> int:
    cx, cy = x >> 1, y >> 1
    return zlib.crc32(f"{SEED}:{cx}:{cy}".encode()) % 100000


def terrain_at(x: int, y: int) -> str:
    if not (0 <= x < SIZE and 0 <= y < SIZE):
        return "⬛"
    total = sum(w for _, w in TERRAIN)
    t = _cluster_hash(x, y) % total
    acc = 0
    base = TERRAIN[0][0]
    for ch, w in TERRAIN:
        acc += w
        if t < acc:
            base = ch
            break
    variants = TERRAIN_VARIANTS[base]
    v = _cluster_hash(x * 3 + 11, y * 3 + 7) % len(variants)
    return variants[v]


def terrain_base(ch: str) -> str:
    return VARIANT_BASE.get(ch, ch)


def terrain_name(ch: str) -> str:
    return TERRAIN_NAMES.get(terrain_base(ch), "дальние земли")


def render_viewport(
    cx: int,
    cy: int,
    cities: dict,
    home_xy: tuple | None = None,
    marker_xy: tuple | None = None,
    radius: int = VIEW_RADIUS,
    enemy_xy: tuple | None = None,
    kurgans: dict | None = None,
    estates: dict | None = None,
    camps: dict | None = None,
    sites: dict | None = None,
    archkurgan_xy: tuple | None = None,
    keeps: dict | None = None,
    armies: dict | None = None,
) -> str:
    """Рисует область 10×10 вокруг центра (cx-5..cx+4) в рамке.

    armies — свои рати в пути: {(x, y): знак}. Идут поверх дома и городов:
    игрок ищет на карте именно их, а не вывеску клетки, где рать шагает.
    """
    xs = [x for x in range(cx - 5, cx + 5) if 0 <= x < SIZE] or [cx]
    ys = [y for y in range(cy - 5, cy + 5) if 0 <= y < SIZE] or [cy]

    width = len(xs)
    top = "┌" + "──" * width + "┐"
    bottom = "└" + "──" * width + "┘"
    lines = [top]
    for j in ys:
        cells = []
        for i in xs:
            if enemy_xy == (i, j):
                ch = ENEMY_MARK
            elif archkurgan_xy == (i, j):
                ch = ARCHKURGAN_MARK
            elif marker_xy == (i, j):
                ch = TARGET_MARK
            elif armies and armies.get((i, j)):
                ch = armies[(i, j)]
            elif home_xy == (i, j):
                ch = HOME_MARK
            elif cities.get((i, j)):
                ch = CITY_MARK
            elif keeps and keeps.get((i, j)):
                # Крепость братчины стоит на карте как обычное селение — её
                # видят все, и её можно осмотреть (карточка чужой крепости).
                ch = KEEP_MARK
            elif kurgans and kurgans.get((i, j)):
                ch = KURGAN_MARK
            elif estates and estates.get((i, j)):
                # Значение — либо метка ("🧂" у соляного промысла, за который
                # дерутся), либо просто True: тогда обычный знак владения.
                mark = estates[(i, j)]
                ch = mark if isinstance(mark, str) else "🏞"
            elif camps and camps.get((i, j)):
                ch = "🔥"
            elif sites and sites.get((i, j)):
                ch = sites[(i, j)]
            else:
                base = terrain_base(terrain_at(i, j))
                if base == "🟩":
                    ch = biome_square(j)
                else:
                    ch = terrain_at(i, j)
            cells.append(ch)
        lines.append("│" + "".join(cells) + "│")
    lines.append(bottom)
    return "\n".join(lines)


def distance(ax: int, ay: int, bx: int, by: int) -> int:
    return max(abs(ax - bx), abs(ay - by))


def is_special_cell(x: int, y: int) -> bool:
    """Особые клетки мира: углы карты и место Архикургана (100;100).

    На них нельзя селиться и ставить объекты — иначе карточки накладываются
    друг на друга (город поверх Архикургана, владение в углу карты и т.п.).
    """
    from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
    if x == ARCHKURGAN_X and y == ARCHKURGAN_Y:
        return True
    return x in (0, SIZE - 1) and y in (0, SIZE - 1)


def random_free_coords(occupied=None, min_dist: int = 6, blocked: set | None = None) -> tuple:
    """Свободная точка мира.

    Принимает список кортежей (x, y) либо словарь {vk_id: (x, y)} от
    db.get_all_city_coords() — иначе распаковка ключей словаря падала и
    новые игроки оставались без координат.
    blocked — клетки, которые нельзя занимать точно (владения, лагеря).
    Особые клетки (Архикурган, углы карты) не выбираются никогда.
    """
    if occupied is None:
        occupied = []
    coords = list(occupied.values()) if isinstance(occupied, dict) else list(occupied)
    blocked = set(blocked or ())
    for _ in range(1000):
        x = random.randint(4, SIZE - 5)
        y = random.randint(4, SIZE - 5)
        if is_special_cell(x, y) or (x, y) in blocked:
            continue
        if all(distance(x, y, ox, oy) >= min_dist for ox, oy in coords):
            return x, y
    for _ in range(1000):
        x = random.randint(4, SIZE - 5)
        y = random.randint(4, SIZE - 5)
        if not is_special_cell(x, y) and (x, y) not in blocked:
            return x, y
    return 4, SIZE // 2


def scout_duration(dist: int) -> int:
    return 90 + dist * 25


TERRAIN_SPEED = {"⛰": 1.5, "💧": 0.8}


def path_multiplier(x0: int, y0: int, x1: int, y1: int, samples: int = 8) -> float:
    """Средний множитель скорости пути по рельефу между двумя точками."""
    mults = []
    for i in range(1, samples + 1):
        t = i / (samples + 1)
        xi = round(x0 + (x1 - x0) * t)
        yi = round(y0 + (y1 - y0) * t)
        ch = terrain_base(terrain_at(xi, yi))
        mults.append(TERRAIN_SPEED.get(ch, 1.0))
    return sum(mults) / len(mults)


def travel_seconds(x0: int, y0: int, x1: int, y1: int,
                   base: int, per_dist: int, speed_mult: float = 1.0,
                   army: dict | None = None) -> int:
    """Время пути: базовое время старта плюс цена каждой пройденной клетки.

    army — состав отряда: время считается по его средней скорости
    (game.units.army_speed). Конница ускоряет поход, обозники замедляют.
    """
    from game.season import march_multiplier as _season_march
    d = distance(x0, y0, x1, y1)
    terr = path_multiplier(x0, y0, x1, y1)
    if army:
        from game.units import army_speed
        speed_mult = speed_mult * army_speed(army)
    # Одна клетка — отдельный участок пути. Дистанция не может исчезнуть
    # из формулы даже при коротком маршруте или одинаковом базовом времени.
    return max(30, int((base + max(0, d) * per_dist * terr) * speed_mult * _season_march()))


def movement_seconds(x0: int, y0: int, x1: int, y1: int,
                     seconds_per_cell: int = 60, speed_mult: float = 1.0) -> int:
    """Единый расчёт перемещения по клеткам для навигации и UI."""
    d = distance(x0, y0, x1, y1)
    return max(0, int(d * path_multiplier(x0, y0, x1, y1) * seconds_per_cell * speed_mult))
