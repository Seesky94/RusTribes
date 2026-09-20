from dataclasses import dataclass

from game.balance import (
    CARRY_PER_CARRIER, CARRY_PER_CAVALRY, CARRY_PER_FLYING, CARRY_PER_MELEE,
    CARRY_PER_RANGED, COMBAT_SLOTS, DURABILITY_ATTACK_WEIGHT,
)


def combat_count(army: dict) -> int:
    """Только боевые рода: обоз, лекари и жрецы не держат строй сами по себе.

    Считается и в бою (кто ещё в строю), и в летописи (сколько уцелело),
    поэтому живёт рядом с родами войск, а не в одном из этих двух модулей.
    """
    return sum(n for c, n in army.items() if c in COMBAT_SLOTS and n > 0)


def deployment(army: dict) -> dict:
    """Автоматически распределяет каждого ратника ровно в один сектор."""
    cavalry = army.get("cavalry", 0)
    flying = army.get("flying", 0)
    return {
        "левое крыло": {"cavalry": (cavalry + 1) // 2, "flying": (flying + 1) // 2},
        "центр": {"melee": army.get("melee", 0)},
        "правое крыло": {"cavalry": cavalry // 2, "flying": flying // 2},
        "второй эшелон": {"ranged": army.get("ranged", 0)},
        "тыл": {"caster": army.get("caster", 0), "healer": army.get("healer", 0)},
        "глубокий тыл": {"carrier": army.get("carrier", 0)},
        "передовая ударная линия": {"mercenary": army.get("mercenary", 0)},
    }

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
    # Грузоподъёмность: сколько единиц ресурсов увозит один воин этого рода.
    # Вместимость рати — сумма по всем воинам (`army_carry`), поэтому обоз
    # решает, сколько добычи уедет: один обозник заменяет дюжину пеших.
    capacity: int = 0
    attack: tuple | None = None
    health: int = 10
    defense: int = 0
    role: str = ""
    # Как род называют в донесениях о чужом войске: «около тысячи всадников».
    # Родительный падеж множественного числа — доклад всегда говорит «около …»
    # и «из них …» (см. game/intel.living_units).
    intel_word: str = ""
    # Скорость хода: множитель времени пути отряда (<1 — быстрее, >1 — медленнее).
    # Итоговое время марша считается по среднему, взвешенному по числу воинов:
    # конница тянет отряд вперёд, обоз его придерживает.
    speed: float = 1.0


UNITS = [
    UnitSlot(
        "carrier", "Обозники",
        "Везут добычу из чужих земель; под стеной тянут обоз и таран.",
        {"gold": 25, "wood": 10}, {"grain": 0.1},
        train_sec=15, req_building="izby", capacity=CARRY_PER_CARRIER,
        attack=(0, 0), health=8, defense=2,
        role="🛠 Обозное дело: возят добычу, а под стеной"
             " становятся прислугой обоза и тарана.",
        intel_word="обозников", speed=1.3,
    ),
    UnitSlot(
        "melee", "Пехота", "Основа рати: держат строй и принимают удар на себя.",
        {"gold": 52, "wood": 13, "iron": 9, "grain": 9}, {"gold": 0.2, "grain": 0.2},
        train_sec=30, req_building="dvor_druzhiny", capacity=CARRY_PER_MELEE,
        attack=(2, 3), health=10, defense=6,
        role="🛡 Строй щитов: пока пехоты вдвое больше, чем вражеской конницы,"
             " копейщики встречают всадников щетиной копий — конный наскок гаснет о строй.",
        intel_word="пехотинцев",
    ),
    UnitSlot(
        "cavalry", "Конница", "Быстрая сила рати: бьёт первой и мнёт чужой строй.",
        {"gold": 119, "grain": 21, "iron": 18}, {"gold": 0.4, "grain": 0.4},
        train_sec=45, req_building="konushnya", capacity=CARRY_PER_CAVALRY,
        attack=(3, 4), health=15, defense=7,
        role="⚡ Первый наскок: если конницы больше, чем у врага, она на первом"
             " сходе расстраивает чужие ряды — вражеский удар слабеет.",
        intel_word="всадников", speed=0.6,
    ),
    UnitSlot(
        "ranged", "Стрелки",
        "Дальний бой: бьют врага, покуда рати не сошлись вплотную.",
        {"gold": 130, "wood": 40, "iron": 10}, {"gold": 0.3, "grain": 0.3},
        train_sec=40, req_building="strelkovy_dvor", capacity=CARRY_PER_RANGED,
        attack=(25, 35), health=6, defense=2,
        role="🏹 Лучники: пока рати врозь — главная сила рати, а в рукопашной"
             " беспомощны.",
        intel_word="стрелков",
    ),
    UnitSlot(
        "flying", "Ловчие птицы",
        "Быстрее всех в рати и бьют сверху: ни засек, ни рек им нет преграды.",
        {"gold": 210, "wood": 40, "grain": 40}, {"gold": 0.5, "grain": 0.3},
        train_sec=60, req_building="ptichy_dvor", capacity=CARRY_PER_FLYING,
        attack=(4, 6), health=20, defense=5,
        role="🦅 Соколиная охота: кружат над полем, срывают чужое построение, а"
             " чужих лучников бьют прямо в их же строю. Покуда небо наше.",
        intel_word="ловчих птиц", speed=0.5,
    ),
    UnitSlot(
        "healer", "Целители", "Возвращают раненых в строй.",
        {"gold": 200, "grain": 35}, {"gold": 1.0, "grain": 3.0},
        train_sec=90, req_building="izba_znaharya", attack=(0, 1), health=10, defense=4,
        role="💚 Вытаскивают раненых из сечи: после боя возвращают часть потерь обратно в строй.",
        intel_word="целителей",
    ),
    # Целители, жрецы и наёмники — не обоз: добычи не увозят (capacity=0).
    UnitSlot(
        "caster", "Жрецы",
        "Просят у богов удачи и победы: рать идёт в бой благословлённой.",
        {"gold": 107, "stone": 80}, {"gold": 2.1, "grain": 2.0},
        train_sec=120, req_building="dvor_volkhvov", attack=(3, 4), health=5, defense=3,
        role="🕯 Сила богов: в рукопашную не идут, а творят обряд над всей ратью —"
             " каждый волхв прибавляет ей крепости.",
        intel_word="жрецов",
    ),
    UnitSlot(
        "mercenary", "Наёмники",
        "Войско авангарда: идут впереди рати и бьют всей силой сразу.",
        {"gold": 60}, {"gold": 0.8},
        train_sec=30, req_building="torgovye_ryady", req_level=3,
        attack=(18, 24), health=1, defense=0,
        role="⚔ Авангард: бьют всей силой в самом начале сечи, а после остаются"
             " на поле.",
        intel_word="наёмников", speed=0.9,
    ),
]

UNIT_BY_CODE = {u.code: u for u in UNITS}


def avg_attack(u) -> float:
    """Средняя атака рода (для родов без атаки — ноль)."""
    if not u.attack:
        return 0.0
    return (u.attack[0] + u.attack[1]) / 2


def unit_durability(u) -> float:
    """Живучесть рода: (здоровье + броня) × строевая стойкость.

    Это и есть единица боевой меры: и нападение, и оборона считаются по ней,
    поэтому число у одного и того же войска одинаково с обеих сторон.
    """
    return (u.health + u.defense) * (1 + avg_attack(u) / DURABILITY_ATTACK_WEIGHT)


# Боевые рода: они стоят в строю и дерутся. Обоз, лекари и жрецы в схватке
# не участвуют — они в тылу, поэтому в боевую меру не входят никому: ни
# нападающему, ни обороняющемуся. Иначе у защитника «в бою» оказывался весь
# его обоз, и даже зеркальные рати бились неравно.
COMBAT_CODES = ("melee", "cavalry", "ranged", "flying", "mercenary")


def army_strength(army: dict, hero_mult: dict | None = None) -> float:
    """Боевая мера рати — одна шкала и для нападения, и для обороны.

    Складывает живучесть боевых родов (game.units.unit_durability). Раньше
    нападение и оборона мерились разными мерами: одно и то же войско «весило»
    в обороне в 1,5–3 раза больше, чем в нападении, и даже зеркальные рати
    бились с перекосом. Теперь у обеих сторон одно число.
    """
    total = 0.0
    for code, cnt in (army or {}).items():
        if code not in COMBAT_CODES:
            continue
        u = UNIT_BY_CODE.get(code)
        if u is None or cnt <= 0:
            continue
        mult = (hero_mult or {}).get(code, 1.0)
        total += unit_durability(u) * cnt * mult
    return round(total)


def army_carry(army: dict, carry_mult: float = 1.0, learned=None) -> int:
    """Сколько добычи увезёт рать: сумма грузоподъёмности всех воинов.

    Каждый род несёт по-своему (`UnitSlot.capacity`): обозник — 120, конный —
    20, пеший — 10, ловчая птица — 2; жрецы, целители и наёмники не несут
    ничего. Раньше вместимость считалась по одному числу обозников плюс
    «базовая» вместимость рати — теперь это честная сумма по родам.

    carry_mult — от витязей и знамён, learned — науки («Обозное дело»):
    своя наука множит вместимость у любого носителя.
    """
    from game.sciences import carry_multiplier

    total = 0
    for code, cnt in (army or {}).items():
        if cnt <= 0:
            continue
        u = UNIT_BY_CODE.get(code)
        if u is not None:
            total += u.capacity * cnt
    return int(total * carry_mult * carry_multiplier(set(learned or ())))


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


def speed_display(u) -> int:
    """Скорость юнита для игрока: пеший род = 10, быстрее = больше.

    Внутри игры speed — множитель ВРЕМЕНИ пути (меньше = быстрее),
    игрокам она показывается в привычной шкале скорости: 10 / множитель.
    Примеры: пехота 1.0 → 10, конница 0.6 → 17, ловчие птицы 0.5 → 20,
    наёмники 0.9 → 11, обозники 1.3 → 8.
    """
    return int(round(10.0 / u.speed)) if u.speed else 10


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

# Как род войск пишется в текстовых командах. Первое имя рода — канон
# (оно же в RU_FALLBACK), остальные — короткие формы, чтобы игрок не подбирал
# слова: «птицы», «обоз», «лекари» вместо «ловчие птицы», «обозники»,
# «целители». Справку («инфо») собирает command_names() — она же и сторож.
UNIT_ALIASES = {
    "обозники": "carrier",
    "обоз": "carrier",
    "обозник": "carrier",
    "пехота": "melee",
    "пехотинец": "melee",
    "ратники": "melee",
    "конница": "cavalry",
    "кони": "cavalry",
    "всадники": "cavalry",
    "стрелки": "ranged",
    "стрелок": "ranged",
    "лучники": "ranged",
    "птицы": "flying",
    "птица": "flying",
    "птиц": "flying",
    "ловчие": "flying",
    "соколы": "flying",
    "целители": "healer",
    "целитель": "healer",
    "лекари": "healer",
    "жрецы": "caster",
    "жрец": "caster",
    "волхвы": "caster",
    "наемники": "mercenary",
    "наёмники": "mercenary",
    "наемник": "mercenary",
    "наёмник": "mercenary",
    "варяги": "mercenary",
}


def command_names(code: str) -> list:
    """Как род войск писать в командах: [канон, ...короткие формы].

    Для справки и для проверки, что всё перечисленное реально понимается.
    """
    canon = RU_FALLBACK.get(code, code)
    groups = {}
    for a, c in UNIT_ALIASES.items():
        if c != code or a == canon:
            continue
        groups.setdefault(a.replace("е", "ё"), []).append(a)
    # «наемники»/«наёмники» — один и тот же род: в справке оставляем форму с «ё».
    seen, extra = {canon.replace("е", "ё")}, []
    for key in sorted(groups):
        if key in seen:
            continue
        seen.add(key)
        forms = groups[key]
        extra.append(next((f for f in forms if "ё" in f), forms[0]))
    return [canon] + extra


def resolve_unit(query: str):
    """Род войска по тексту команды: «пехоту», «птиц», «обоз», полное имя."""
    query = (query or "").strip().lower()
    if not query:
        return None
    if query in UNIT_ALIASES:
        return UNIT_BY_CODE[UNIT_ALIASES[query]]
    # Падежи и усечения («пехоту», «конницу», «стрелков»): ищем по началу
    # названия, а для коротких форм — по началу короткого имени.
    for u in UNITS:
        if query == u.title.lower() or u.title.lower().startswith(query[:5]):
            return u
    for alias, code in UNIT_ALIASES.items():
        if len(alias) >= 4 and alias.startswith(query[:5]):
            return UNIT_BY_CODE[code]
    return None


def resolve_unit_button(text: str):
    """Строгое распознавание рода: точное название или короткая форма.

    Отдельно от resolve_unit: у той есть поиск по началу слова для команд
    вида «нанять пехоту», и свободный текст («пехоты маловато») так путать
    нельзя — кнопки «Найма» подписаны именно родами войск.
    """
    q = (text or "").strip().lower()
    if not q:
        return None
    if q in UNIT_ALIASES:
        return UNIT_BY_CODE[UNIT_ALIASES[q]]
    for u in UNITS:
        if q == u.title.lower():
            return u
    return None


def unit_cost(u: UnitSlot, nation: str) -> dict:
    disc = NATION_UNIT_DISCOUNT.get(nation, {}).get(u.code)
    if not disc:
        return u.cost
    return {res: max(1, int(amount * disc)) for res, amount in u.cost.items()}
