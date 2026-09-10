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
    defense: int = 0
    role: str = ""
    # Скорость хода: множитель времени пути отряда (<1 — быстрее, >1 — медленнее).
    # Итоговое время марша считается по среднему, взвешенному по числу воинов:
    # конница тянет отряд вперёд, обоз его придерживает.
    speed: float = 1.0


UNITS = [
    UnitSlot(
        "carrier", "Обозники", "Возят добычу из чужих земель.",
        {"gold": 25, "wood": 10}, {"grain": 0.1},
        train_sec=15, req_building="izby", capacity=50,
        attack=(0, 0), health=8, defense=2,
        role="🛡 Небоевой род: возят добычу из походов, в бою не участвуют.",
        speed=1.3,
    ),
    UnitSlot(
        "melee", "Пехота", "Основная сила любого ополчения.",
        {"gold": 52, "wood": 13, "iron": 9, "grain": 9}, {"gold": 0.2, "grain": 0.2},
        train_sec=30, req_building="dvor_druzhiny", attack=(2, 3), health=10, defense=6,
        role="🛡 Ощетиненный строй: пока пехоты не меньше половины вражеской конницы, она гасит часть входящего урона.",
    ),
    UnitSlot(
        "cavalry", "Конница", "Быстрые и тяжёлые удары с седла.",
        {"gold": 119, "grain": 21, "iron": 18}, {"gold": 0.4, "grain": 0.4},
        train_sec=45, req_building="konushnya", attack=(3, 4), health=15, defense=7,
        role="⚡ Удар с ходу: на первый контакт, если конницы больше, враг дезорганизован — часть его атаки гаснет.",
        speed=0.6,
    ),
    UnitSlot(
        "ranged", "Стрелки", "Не подпускают врага на шаг: бьют издалека, но хрупкие.",
        {"gold": 130, "wood": 40, "iron": 10}, {"gold": 0.3, "grain": 0.3},
        train_sec=40, req_building="strelkovy_dvor", attack=(25, 35), health=6, defense=2,
        role="🏹 Град стрел: первый залп до сближения ратей бьёт полной силой.",
    ),
    UnitSlot(
        "flying", "Ловчие птицы", "Глаза князя: быстры и не знают засек, держат удар.",
        {"gold": 210, "wood": 40, "grain": 40}, {"gold": 0.5, "grain": 0.3},
        train_sec=60, req_building="ptichy_dvor", attack=(4, 6), health=20, defense=5,
        role="👁 Глаз князя: снижают вражеские бонусы против родов в бою.",
        speed=0.5,
    ),
    UnitSlot(
        "healer", "Целители", "Возвращают раненых в строй.",
        {"gold": 200, "grain": 35}, {"gold": 1.0, "grain": 3.0},
        train_sec=90, req_building="izba_znaharya", attack=(0, 1), health=10, defense=4,
        role="💚 Вытаскивают раненых из сечи: после боя возвращают часть потерь обратно в строй.",
    ),
    UnitSlot(
        "caster", "Жрецы", "Благословляют войско перед боем и призывают силу богов.",
        {"gold": 107, "stone": 80}, {"gold": 2.1, "grain": 2.0},
        train_sec=120, req_building="dvor_volkhvov", attack=(3, 4), health=5, defense=3,
        role="🕯 Не вступает в рукопашную: +1% атаки за каждого жреца (до +10%). «Двор волхвов» усиливает всю рать по своему уровню.",
    ),
    UnitSlot(
        "mercenary", "Наёмники", "Стеклянная пушка: весь урон — первым ударом, дальше гибнут.",
        {"gold": 60}, {"gold": 0.8},
        train_sec=30, req_building="torgovye_ryady", req_level=3,
        attack=(18, 24), health=1, defense=0,
        role="⚡ Стеклянная пушка: в первом ударе наносят всю свою атаку и затем погибают целиком, не возвращаясь лекарями. Нанимается только за золото.",
        speed=0.9,
    ),
]

UNIT_BY_CODE = {u.code: u for u in UNITS}


def army_speed(army: dict) -> float:
    """Скорость отряда: средняя по воинам, взвешенная численностью родов.

    Конница тянет отряд вперёд, обозники его придерживают. Поддержка
    (целители, жрецы) идёт в ногу с ратью. Пример: 10 конных + 10 пешых
    дадут (0.6 + 1.0) / 2 = 0.8 — путь займёт на пятую часть меньше.
    """
    total = 0
    weighted = 0.0
    for code, cnt in (army or {}).items():
        if cnt <= 0:
            continue
        u = UNIT_BY_CODE.get(code)
        if not u:
            continue
        total += cnt
        weighted += cnt * u.speed
    if total <= 0:
        return 1.0
    return weighted / total

RU_FALLBACK = {
    "carrier": "обозники",
    "melee": "пехота",
    "cavalry": "конница",
    "ranged": "стрелки",
    "flying": "ловчие птицы",
    "healer": "целители",
    "caster": "жрецы",
    "mercenary": "наёмники",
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
