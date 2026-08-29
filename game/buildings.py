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
    cost_mult: float = 1.42
    max_level: int = 10
    build_sec_base: int = 60
    build_sec_mult: float = 1.5


BUILDINGS = [
    Building(
        "gorodishe", "Городище", "🏰", "Княж двор. Чем выше, тем выше потолок уровней прочих зданий.",
        None, 0,
        {"wood": 200, "stone": 150}, cost_mult=1.85, max_level=5, build_sec_base=90,
    ),
    Building(
        "izby", "Избы", "🏠", "Дворы дают население: рабочие и ополчение. Каждый житель ест 0.08 еды в час.",
        "people", 80,
        {"wood": 120, "gold": 30}, cost_mult=1.4, max_level=15, build_sec_base=45,
    ),
    Building(
        "kleti", "Клети", "📦", "Амбары хранят богатства от сырости и воров.",
        "storage", 2500,
        {"wood": 100, "stone": 60}, cost_mult=1.4, max_level=15, build_sec_base=40,
    ),
    Building(
        "dvor_drovoseka", "Двор дровосека", "🪵", "Рубит и возит лес.",
        "wood", 12,
        {"wood": 60, "gold": 40}, max_level=12,
    ),
    Building(
        "melnica", "Мельница", "🌾", "Молет зерно, кормит людей и коней.",
        "grain", 10,
        {"wood": 90, "stone": 30}, max_level=12,
    ),
    Building(
        "kamenolomnya", "Каменоломня", "🪨", "Ломает дикий камень.",
        "stone", 8,
        {"wood": 110, "gold": 50}, max_level=12,
    ),
    Building(
        "rudnik", "Рудник", "⛏", "Копает болотную руду на железо.",
        "iron", 6,
        {"wood": 130, "stone": 80, "gold": 60}, max_level=12,
    ),
    Building(
        "torgovye_ryady", "Торговые ряды", "🛒", "Гостинец купцов: золото течёт рекой.",
        "gold", 7,
        {"wood": 100, "stone": 70, "gold": 30}, max_level=12,
    ),
    Building(
        "dvor_druzhiny", "Дружинный двор", "⚔", "Здесь встают под знамя отроки и дружинники.",
        None, 0,
        {"wood": 150, "stone": 50}, max_level=12,
    ),
    Building(
        "konushnya", "Конюшня", "🐎", "Конные витязи и степные наездники.",
        None, 0,
        {"wood": 160, "stone": 80, "gold": 60}, max_level=12,
    ),
    Building(
        "strelkovy_dvor", "Стрелковый двор", "🏹", "Лучники тешатся меткостью.",
        None, 0,
        {"wood": 170, "stone": 60}, max_level=12,
    ),
    Building(
        "ptichy_dvor", "Птичий двор", "🦅", "Сокольничьи выучивают ловчих птиц.",
        None, 0,
        {"wood": 140, "gold": 90}, max_level=12,
    ),
    Building(
        "izba_znaharya", "Изба знахаря", "🧪", "Травы, заговоры и вправленные кости.",
        None, 0,
        {"wood": 130, "grain": 60}, max_level=12,
    ),
    Building(
        "kapishche", "Капище", "🔮", "Идолы молчат, но волхвы слышат их.",
        None, 0,
        {"wood": 200, "stone": 150, "gold": 100}, max_level=12,
    ),
    Building(
        "chastokol", "Частокол", "🛡", "Заострённые брёвна по краю городища.",
        "defense", 6,
        {"wood": 120, "stone": 100}, max_level=12,
    ),
    Building(
        "spy_guild", "Гильдия лазутчиков", "🕵", "Тихие люди знают всё раньше всех.",
        None, 0,
        {"wood": 160, "gold": 120}, max_level=12,
    ),
    Building(
        "scout_guild", "Гильдия разведчиков", "🔍", "Выслеживают дикие племена и отыскивают древние курганы.",
        None, 0,
        {"wood": 140, "grain": 80}, max_level=5,
    ),
    Building(
        "antispy_guild", "Тайная служба", "🗝", "Ловит шпионов противника. Чем выше, тем больше лазутчиков гибнет.",
        None, 0,
        {"wood": 150, "stone": 120}, max_level=12,
    ),
    Building(
        "zolotoy_priisk", "Золотой прииск", "💰", "Моет золото из речных песков. Главный источник золота.",
        "gold", 8,
        {"wood": 140, "stone": 90, "grain": 40}, max_level=12,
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
        "codes": ["dvor_drovoseka", "melnica", "kamenolomnya", "rudnik", "zolotoy_priisk"],
    },
    "obshie": {
        "title": "🏘 Общие",
        "codes": ["izby", "kleti", "torgovye_ryady", "kapishche"],
    },
    "voennye": {
        "title": "⚔ Военные",
        "codes": ["dvor_druzhiny", "konushnya", "strelkovy_dvor", "ptichy_dvor", "izba_znaharya"],
    },
    "gildii": {
        "title": "🕵 Гильдии",
        "codes": ["spy_guild", "scout_guild", "antispy_guild"],
    },
}

def buildings_by_category(cat: str):
    codes = CATEGORIES.get(cat, {}).get("codes", [])
    return [BUILDING_BY_CODE[c] for c in codes if c in BUILDING_BY_CODE]

BASE_STORAGE_CAP = 3000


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
    return int(b.build_sec_base * _soft_growth(b.build_sec_mult, target_level - 1))


def storage_cap(kleti_level: int) -> int:
    return BASE_STORAGE_CAP + kleti_level * 2500
