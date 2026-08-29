from dataclasses import dataclass

NATION_UNIT_DISCOUNT = {
    "pechenegs": {"cavalry": 0.75},
}


@dataclass(frozen=True)
class UnitSlot:
    code: str
    title: str
    desc: str
    cost: dict
    salary: dict
    train_sec: int
    req_building: str
    req_level: int = 1
    capacity: int = 0
    attack: tuple | None = None
    health: int = 10


UNITS = [
    UnitSlot(
        "carrier", "Обозники", "Возят добычу из чужих земель.",
        {"gold": 25, "wood": 10}, {"grain": 0.1},
        train_sec=15, req_building="izby", capacity=50,
    ),
    UnitSlot(
        "melee", "Пехота", "Основная сила любого ополчения.",
        {"gold": 60, "wood": 15, "iron": 10, "grain": 10}, {"gold": 0.2, "grain": 0.2},
        train_sec=30, req_building="dvor_druzhiny", attack=(2, 3), health=10,
    ),
    UnitSlot(
        "cavalry", "Конница", "Быстрые и тяжёлые удары с седла.",
        {"gold": 85, "grain": 15, "iron": 13}, {"gold": 0.4, "grain": 0.4},
        train_sec=45, req_building="konushnya", attack=(3, 4), health=15,
    ),
    UnitSlot(
        "ranged", "Стрелки", "Не подпускают врага на шаг.",
        {"gold": 120, "wood": 40, "iron": 10}, {"gold": 0.3, "grain": 0.3},
        train_sec=40, req_building="strelkovy_dvor", attack=(5, 8), health=7,
    ),
    UnitSlot(
        "flying", "Ловчие птицы", "Глаза князя: быстры и не знают засек.",
        {"gold": 118, "wood": 20, "grain": 20}, {"gold": 0.5, "grain": 0.3},
        train_sec=60, req_building="ptichy_dvor", attack=(4, 6), health=14,
    ),
    UnitSlot(
        "healer", "Целители", "Возвращают раненых в строй.",
        {"gold": 200, "grain": 35}, {"gold": 1.0, "grain": 3.0},
        train_sec=90, req_building="izba_znaharya", attack=(0, 1), health=10,
    ),
    UnitSlot(
        "caster", "Жрецы", "Волхвы и камы: духи слушаются немногих.",
        {"gold": 107, "stone": 80}, {"gold": 2.1, "grain": 2.0},
        train_sec=120, req_building="kapishche", attack=(4, 6), health=6,
    ),
    UnitSlot(
        "mercenary", "Наёмники", "Служат тому, кто платит.",
        {"gold": 300}, {"gold": 3.0, "grain": 1.0},
        train_sec=60, req_building="torgovye_ryady", req_level=3,
        attack=(6, 9), health=16,
    ),
    UnitSlot(
        "unique", "Уникальное войско", "Гордость народа.",
        {"gold": 500, "iron": 100, "stone": 100}, {"gold": 5.0, "grain": 5.0},
        train_sec=180, req_building="gorodishe", req_level=3,
        attack=(6, 8), health=25,
    ),
]

UNIT_BY_CODE = {u.code: u for u in UNITS}

RU_FALLBACK = {
    "carrier": "обозники",
    "melee": "пехота",
    "cavalry": "конница",
    "ranged": "стрелки",
    "flying": "ловчие птицы",
    "healer": "целители",
    "caster": "жрецы",
    "mercenary": "наёмники",
    "unique": "уникальное войско",
}


def ru_name(code: str, nation_units: dict | None = None) -> str:
    if nation_units and code in nation_units:
        return nation_units[code]
    return RU_FALLBACK.get(code, code)

UNIT_ALIASES = {
    "обозники": "carrier",
    "пехота": "melee",
    "конница": "cavalry",
    "стрелки": "ranged",
    "птицы": "flying",
    "ловчие": "flying",
    "целители": "healer",
    "жрецы": "caster",
    "волхвы": "caster",
    "наемники": "mercenary",
    "наёмники": "mercenary",
    "варяги": "mercenary",
    "уникальные": "unique",
    "уникальное": "unique",
}


def resolve_unit(query: str):
    query = (query or "").strip().lower()
    if not query:
        return None
    if query in UNIT_ALIASES:
        return UNIT_BY_CODE[UNIT_ALIASES[query]]
    for u in UNITS:
        if query == u.title.lower() or u.title.lower().startswith(query[:5]):
            return u
    return None


def unit_cost(u: UnitSlot, nation: str) -> dict:
    disc = NATION_UNIT_DISCOUNT.get(nation, {}).get(u.code)
    if not disc:
        return u.cost
    return {res: max(1, int(amount * disc)) for res, amount in u.cost.items()}
