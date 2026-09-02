from dataclasses import dataclass

NATION_PROD_BONUS = {
    "polyane": {"gold": 1.25},
    "slovene": {"wood": 1.25},
    "vyatichi": {"iron": 1.25, "grain": 1.10},
    "pechenegs": {"grain": 1.20},
}


@dataclass(frozen=True)
class Building:
    code: str
    title: str
    emoji: str
    desc: str
    prod_resource: str | None
    prod_per_level: float
    base_cost: dict
    cost_mult: float = 1.5
    max_level: int = 10
    build_sec_base: int = 60
    build_sec_mult: float = 1.6


BUILDINGS = [
    Building(
        "gorodishe", "Городище", "🏰", "Княж двор. Чем выше, тем выше потолок уровней прочих зданий.",
        None, 0,
        {"wood": 200, "stone": 150}, cost_mult=2.0, max_level=5,
        build_sec_base=3000, build_sec_mult=2.0,
    ),
    Building(
        "izby", "Избы", "🏠", "Дворы дают население: рабочие и ополчение. Люди кормят войско — каждый житель растит долю еды в час.",
        "people", 80,
        {"wood": 120, "gold": 30}, build_sec_base=45,
    ),
    Building(
        "kleti", "Клети", "📦", "Амбары хранят богатства от сырости и воров.",
        "storage", 2500,
        {"wood": 100, "stone": 60}, build_sec_base=40,
    ),
    Building(
        "dvor_drovoseka", "Двор дровосека", "🪵", "Рубит и возит лес.",
        "wood", 12,
        {"wood": 60, "gold": 40},
    ),
    Building(
        "melnica", "Мельница", "🌾", "Молет зерно и ускоряет сбор урожая: +10% еды от населения за уровень.",
        "grain", 10,
        {"wood": 90, "stone": 30},
    ),
    Building(
        "pashni", "Пашни", "🌱", "Вспаханные поля за острогом: урожай населения растёт. +15% еды от населения за уровень.",
        None, 0,
        {"wood": 70, "grain": 40}, build_sec_base=40,
    ),
    Building(
        "kamenolomnya", "Каменоломня", "🪨", "Ломает дикий камень.",
        "stone", 8,
        {"wood": 110, "gold": 50},
    ),
    Building(
        "rudnik", "Рудник", "⛏", "Копает болотную руду на железо.",
        "iron", 6,
        {"wood": 130, "stone": 80, "gold": 60},
    ),
    Building(
        "torgovye_ryady", "Торговые ряды", "🛒", "Гостинец купцов: золото течёт рекой.",
        "gold", 7,
        {"wood": 100, "stone": 70, "gold": 30},
    ),
    Building(
        "dvor_druzhiny", "Дружинный двор", "⚔", "Здесь встают под знамя отроки и дружинники.",
        None, 0,
        {"wood": 150, "stone": 50},
    ),
    Building(
        "konushnya", "Конюшня", "🐎", "Конные витязи и степные наездники.",
        None, 0,
        {"wood": 160, "stone": 80, "gold": 60},
    ),
    Building(
        "strelkovy_dvor", "Стрелковый двор", "🏹", "Лучники тешатся меткостью.",
        None, 0,
        {"wood": 170, "stone": 60},
    ),
    Building(
        "ptichy_dvor", "Птичий двор", "🦅", "Сокольничьи выучивают ловчих птиц.",
        None, 0,
        {"wood": 140, "gold": 90},
    ),
    Building(
        "izba_znaharya", "Изба знахаря", "🧪", "Травы, заговоры и вправленные кости.",
        None, 0,
        {"wood": 130, "grain": 60},
    ),
    Building(
        "kapishche", "Капище", "🔮", "Идолы молчат, но волхвы слышат их: капище питает науку и открывает исследования.",
        None, 0,
        {"wood": 200, "stone": 150, "gold": 100},
    ),
    Building(
        "dvor_volkhvov", "Двор волхвов", "🔮", "Волхвы призывают силу родовых богов: за каждый уровень — новое усиление всей рати.",
        None, 0,
        {"wood": 200, "stone": 150, "gold": 100},
    ),
    Building(
        "chastokol", "Частокол", "🛡", "Заострённые брёвна по краю городища.",
        "defense", 6,
        {"wood": 120, "stone": 100},
    ),
    Building(
        "spy_guild", "Гильдия лазутчиков", "🕵", "Тихие люди знают всё раньше всех.",
        None, 0,
        {"wood": 160, "gold": 120},
    ),
    Building(
        "scout_guild", "Гильдия разведчиков", "🔍", "Выслеживают дикие племена и отыскивают древние курганы.",
        None, 0,
        {"wood": 140, "grain": 80},
    ),
    Building(
        "antispy_guild", "Тайная служба", "🗝", "Ловит шпионов противника. Чем выше, тем больше лазутчиков гибнет.",
        None, 0,
        {"wood": 150, "stone": 120},
    ),
    Building(
        "zolotoy_priisk", "Золотой прииск", "💰", "Моет золото из речных песков. Главный источник золота.",
        "gold", 8,
        {"wood": 140, "stone": 90, "grain": 40},
    ),
]

BUILDING_BY_CODE = {b.code: b for b in BUILDINGS}
BUILDING_BY_TITLE = {b.title.lower(): b for b in BUILDINGS}

CATEGORIES = {
    "gorodishe": {
        "title": "🏰 Городище",
        "desc": "Главное здание, свитки и шпионаж",
        "codes": ["gorodishe", "chastokol"],
        "also": "scrolls",
    },
    "dobyva": {
        "title": "⛏ Добывающие",
        "codes": ["dvor_drovoseka", "melnica", "pashni", "kamenolomnya", "rudnik", "zolotoy_priisk"],
    },
    "obshie": {
        "title": "🏘 Общие",
        "codes": ["izby", "kleti", "torgovye_ryady", "kapishche"],
    },
    "voennye": {
        "title": "⚔ Военные",
        "codes": ["dvor_druzhiny", "konushnya", "strelkovy_dvor", "ptichy_dvor", "izba_znaharya", "dvor_volkhvov"],
    },
    "gildii": {
        "title": "🕵 Гильдии",
        "codes": ["spy_guild", "scout_guild", "antispy_guild"],
    },
}

def buildings_by_category(cat: str):
    codes = CATEGORIES.get(cat, {}).get("codes", [])
    return [BUILDING_BY_CODE[c] for c in codes if c in BUILDING_BY_CODE]

BASE_STORAGE_CAP = 5000


def _soft_growth(mult: float, n: int) -> float:
    """Рост за уровень: до 8-го шага обычный, дальше вдвое медленнее.

    Иначе 12-й уровень добывающего здания стоит ~1.4^11 ≈ 58× базы
    и становится недостижимым: при добыче 144/ч его не окупить.
    """
    if n > 8:
        n = 8 + (n - 8) / 2
    return mult ** n


def cost_for(b: Building, level: int) -> dict:
    mult = _soft_growth(b.cost_mult, level - 1)
    return {res: int(amount * mult) for res, amount in b.base_cost.items()}


def prod_for(b: Building, level: int, nation: str) -> float:
    if not b.prod_resource or b.prod_resource in ("storage", "people") or level == 0:
        return 0
    bonus = NATION_PROD_BONUS.get(nation, {}).get(b.prod_resource, 1.0)
    return round(b.prod_per_level * level * bonus, 1)


def build_time_sec(b: Building, target_level: int) -> int:
    """Время стройки: база здания × табличный множитель уровня.

    Нижние уровни почти как раньше, верхние — в разы дольше: полная прокачка
    города (10 ур. зданий и 5 ур. Городища) — это не пара дней, а долгий путь.
    """
    return max(30, int(b.build_sec_base * BUILD_TIME_MULT.get(int(target_level), 1)))


# Множитель времени стройки по целевому уровню (для всех зданий).
BUILD_TIME_MULT = {
    1: 1,
    2: 2,
    3: 5,
    4: 12,
    5: 30,
    6: 80,
    7: 220,
    8: 700,
    9: 2000,
    10: 6000,
}


def storage_cap(kleti_level: int) -> int:
    """Общая вместимость каждого ресурса; десятый уровень = 90 000."""
    level = max(0, min(10, int(kleti_level or 0)))
    return BASE_STORAGE_CAP + level * 8500


# --- Дополнительные бонусы зданий без прямой добычи ---

# Военные дворы ускоряют найм своего рода войск на TRAIN_BONUS_PCT % за уровень.
TRAIN_BONUS_UNITS = {
    "dvor_druzhiny": "Пехота",
    "konushnya": "Конница",
    "strelkovy_dvor": "Стрелки",
    "ptichy_dvor": "Ловчие птицы",
    "izba_znaharya": "Целители",
    "dvor_volkhvov": "Жрецы",
}
TRAIN_BONUS_PCT = 3
SPY_BONUS_PCT = 5
ANTISPY_CATCH_PCT = 4

# Радиус патруля Гильдии разведчиков по уровням (уровни 6–10 — продолжение шкалы).
PATROL_RADII = {1: 5, 2: 10, 3: 15, 4: 20, 5: 30,
                6: 40, 7: 50, 8: 65, 9: 80, 10: 100}


def patrol_radius(guild_level: int) -> int:
    return PATROL_RADII.get(int(guild_level or 0), 5)


def extra_bonus_text(b, level: int) -> str | None:
    """Описание бонуса за уровень для зданий без прямой добычи."""
    if level <= 0:
        return None
    if b.code == "dvor_volkhvov":
        return "Усиление рати: {} · Найм Жрецы на {}% быстрее".format(
            _volkhvy_text(level), level * TRAIN_BONUS_PCT)
    if b.code == "kapishche":
        return "Наука +{}/ч".format(round(level * __import__("config").SCIENCE_KAPISHCHE_BASE, 1))
    if b.code in TRAIN_BONUS_UNITS:
        return "Найм {} на {}% быстрее".format(TRAIN_BONUS_UNITS[b.code], level * TRAIN_BONUS_PCT)
    if b.code == "pashni":
        return "+{}% еды от населения".format(level * 15)
    if b.code == "scout_guild":
        return "Патруль радиусом {} клеток".format(patrol_radius(level))
    if b.code == "spy_guild":
        return "Шпионаж на {}% быстрее".format(level * SPY_BONUS_PCT)
    if b.code == "antispy_guild":
        return "Ловит лазутчиков с шансом {}%".format(level * ANTISPY_CATCH_PCT)
    return None


def volkhvy_buffs(level: int) -> dict:
    """Усиление войска от «Двора волхвов» по уровню здания.

    Уровень 1 — атака +1%; уровень 2 — ещё здоровье +1%; уровень 3 — ещё
    броня +1; дальше каждый уровень добавляет +0.2% к атаке и здоровью
    вплоть до 10 уровня.
    """
    level = max(0, int(level or 0))
    scaling = max(0, level - 3) * 0.002
    return {
        "attack": (0.01 + scaling) if level >= 1 else 0.0,
        "health": (0.01 + scaling) if level >= 2 else 0.0,
        "armor": 1 if level >= 3 else 0,
    }


def _volkhvy_text(level: int) -> str:
    parts = []
    for code, label in (("attack", "атака"), ("health", "здоровье"), ("armor", "броня")):
        v = volkhvy_buffs(level)[code]
        if v:
            if code == "armor":
                parts.append("{} +{}".format(label, int(v)))
            else:
                parts.append("{} +{}%".format(label, round(v * 100, 1)))
    return ", ".join(parts)


def train_bonus(levels, unit_code: str) -> float:
    """Множитель времени найма: 1.0 — без бонуса, меньше — быстрее."""
    from game.units import UNIT_BY_CODE
    u = UNIT_BY_CODE.get(unit_code)
    if u and u.req_building in TRAIN_BONUS_UNITS:
        lvl = levels.get(u.req_building, {}).get("level", 0)
        return max(0.55, 1.0 - lvl * TRAIN_BONUS_PCT / 100.0)
    return 1.0


def spy_speed_mult(spy_guild_level: int) -> float:
    return max(0.5, 1.0 - int(spy_guild_level or 0) * SPY_BONUS_PCT / 100.0)


def antispy_catch_chance(antispy_level: int) -> float:
    return min(0.9, int(antispy_level or 0) * ANTISPY_CATCH_PCT / 100.0)
