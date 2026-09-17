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


BUILDINGS = [
    Building(
        "gorodishe", "Городище", "🏰",
        "Княжий двор в сердце города: отсюда князь правит, собирает дань и держит совет с волхвами. Каждый уровень расширяет посад — больше жителей, науки и места под постройки.",
        None, 0,
        {"wood": 200, "stone": 150}, cost_mult=2.0, max_level=5,
        build_sec_base=3000,
    ),
    Building(
        "izby", "Избы", "🏠",
        "Дворы, где живёт народ: ремесленники, пахари и ополчение. Каждый житель растит еду для войска, а угнанные в полон жители постепенно возвращаются домой сами.",
        "people", 80,
        {"wood": 120, "gold": 30}, build_sec_base=45,
    ),
    Building(
        "kleti", "Клети", "📦", "Амбары хранят богатства от сырости и воров.",
        "storage", 2500,
        {"wood": 100, "stone": 60}, build_sec_base=40,
    ),
    Building(
        "dvor_drovoseka", "Двор дровосека", "🪵",
        "Артель лесорубов валит сосну за околицей и свозит брёвна в город: из них встают стены, избы и костры.",
        "wood", 12,
        {"wood": 60, "gold": 40},
    ),
    Building(
        "melnica", "Мельница", "🌾",
        "Крылья машут над рекой, жернова мелют зерно в муку: город ест сытнее. Чем больше жителей, тем весомее её работа.",
        "grain", 10,
        {"wood": 90, "stone": 30},
    ),
    Building(
        "pashni", "Пашни", "🌱",
        "Вспаханные поля и огороды вокруг города: всё, что население выращивает для рати.",
        None, 0,
        {"wood": 70, "grain": 40}, build_sec_base=40,
    ),
    Building(
        "kamenolomnya", "Каменоломня", "🪨",
        "Ломают серый камень в ближних обрывах и тешут глыбы: из них кладут стены, башни и дома.",
        "stone", 8,
        {"wood": 110, "gold": 50},
    ),
    Building(
        "rudnik", "Рудник", "⛏", "Копает болотную руду на железо.",
        "iron", 6,
        {"wood": 130, "stone": 80, "gold": 60},
    ),
    Building(
        "torgovye_ryady", "Торговые ряды", "🛒",
        "Купцы, гости и мытари на городской площади: торг не смолкает. Чем больше в городе народа, тем богаче ряды — выручка растёт вместе с населением.",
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
        "chastokol", "Стена", "🛡",
        "Стена вокруг города: брёвна, земля и камень. Пока она цела, защитники бьют сверху и стоят крепче, а каждый новый уровень добавляет свой козырь в обороне.",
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
        "antispy_guild", "Тайная служба", "🗝",
        "Свои люди слушают чужое и шепчут чужому своё: чем выше служба, тем путанее и грубее доклады, которые враг получает о твоём городе. Чужих лазутчиков тут же ловят.",
        None, 0,
        {"wood": 150, "stone": 120},
    ),
    Building(
        "siege_guild", "Осадная гильдия", "🐏",
        "Плотники, кузнецы и самые сильные руки города: собирают таран и бьют им в чужие стены.",
        None, 0,
        {"wood": 180, "iron": 120}, build_sec_base=120,
    ),
    Building(
        "zolotoy_priisk", "Золотой прииск", "💰", "Моет золото из речных песков. Главный источник золота.",
        "gold", 8,
        {"wood": 140, "stone": 90, "grain": 40},
    ),
]

BUILDING_BY_CODE = {b.code: b for b in BUILDINGS}
BUILDING_BY_TITLE = {b.title.lower(): b for b in BUILDINGS}
# Старое название стены: игроки писали «частокол», пока здание так и звалось.
# Команды «построить частокол» и «улучшить частокол» должны работать и дальше.
BUILDING_BY_TITLE.setdefault("частокол", BUILDING_BY_CODE["chastokol"])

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
        "codes": ["spy_guild", "scout_guild", "antispy_guild", "siege_guild"],
    },
}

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
    """Вместимость амбаров без наук; десятый уровень = 90 000."""
    level = max(0, min(10, int(kleti_level or 0)))
    return BASE_STORAGE_CAP + level * 8500


def city_storage_cap(levels: dict, learned=None) -> int:
    """Вместимость амбаров города — вместе с наукой «Житница».

    Один расчёт и на показ, и на накопление: раньше экраны звали
    `storage_cap` напрямую, а тик умножал её на 1.2 за «Житницу», и на
    десятом уровне Клетей игрок видел 90 000 там, где реально копилось
    108 000.
    """
    from game.sciences import storage_multiplier

    level = (levels or {}).get("kleti", {}).get("level", 0)
    return int(storage_cap(level) * storage_multiplier(set(learned or ())))


# Торговые ряды кормятся городом: чем больше народа на площади, тем богаче
# торг. Каждая тысяча жителей удваивает выручку ряда — на полном посаде
# Торговые ряды дают вдвое больше базовой добычи.
TRADE_POP_PER_MULT = 1000


def trade_pop_mult(population: int) -> float:
    """Множитель выручки Торговых рядов от населения города."""
    return 1.0 + max(0, int(population or 0)) / TRADE_POP_PER_MULT


def building_output(b, level: int, nation: str, population: int = 0) -> float:
    """Добыча здания за час — ровно такая, какой её начисляет тик."""
    value = prod_for(b, level, nation)
    if value > 0 and getattr(b, "code", "") == "torgovye_ryady":
        value = round(value * trade_pop_mult(population), 1)
    return value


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


def bonus_parts(b, level: int) -> list | None:
    """Усиления здания списком — у кого их набирается на длинную строку.

    Перечень одной строкой уезжает вправо и не читается («оборона +30% ·
    прочность 3640 · залп со стены +15% · …»), поэтому стена и Двор волхвов
    отдают свои усиления пунктами, а карточка печатает их столбиком. None —
    у здания обычное описание (см. `extra_bonus_text`).
    """
    if level <= 0:
        return None
    if b.code == "chastokol":
        from game.wall import defense_parts
        return defense_parts(level)
    if b.code == "siege_guild":
        from game.ram import ram_parts
        return ram_parts(level)
    if b.code == "dvor_volkhvov":
        return volkhvy_lines(level)
    return None


def volkhvy_lines(level: int) -> list:
    """Усиление рати от «Двора волхвов» — по пункту на строку."""
    level = max(0, int(level or 0))
    if level <= 0:
        return []
    parts = []
    for code, label in (("attack", "атака"), ("health", "здоровье"), ("armor", "броня")):
        value = volkhvy_buffs(level)[code]
        if not value:
            continue
        parts.append("{} +{}".format(label, int(value)) if code == "armor"
                     else "{} +{}%".format(label, round(value * 100, 1)))
    parts.append("найм жрецов на {}% быстрее".format(level * TRAIN_BONUS_PCT))
    return parts


def extra_bonus_text(b, level: int) -> list | None:
    """Что даёт здание сверх прямой добычи — списком, по пункту на строку.

    У одного здания усилений бывает несколько (Мельница и добывает зерно,
    и кормит город), поэтому возвращается список, а не одна строка.
    """
    if level <= 0:
        return None
    if b.code == "kapishche":
        return ["наука +{}/ч".format(round(level * __import__("config").SCIENCE_KAPISHCHE_BASE, 1))]
    if b.code in TRAIN_BONUS_UNITS:
        return ["найм {} на {}% быстрее".format(TRAIN_BONUS_UNITS[b.code], level * TRAIN_BONUS_PCT)]
    if b.code == "pashni":
        return ["еда от населения +{}%".format(level * 15)]
    if b.code == "melnica":
        pct = int(round(__import__("config").POP_FOOD_MELNICA_BONUS * 100))
        return ["еда от населения +{}%".format(level * pct)]
    if b.code == "izby":
        # Полон возвращается не по уровню изб, а сам по себе — избам остаётся
        # лишь сказать игроку, с какой скоростью это происходит.
        return ["полон возвращается: {} жителя в час".format(
            __import__("config").POP_RECOVERY_PER_HOUR)]
    if b.code == "scout_guild":
        return ["патруль радиусом {} клеток".format(patrol_radius(level))]
    if b.code == "spy_guild":
        return ["шпионаж на {}% быстрее".format(level * SPY_BONUS_PCT)]
    if b.code == "antispy_guild":
        from game import intel
        return ["чужие доклады о городе грубее на +{}%".format(intel.antispy_extra_pct(level)),
                "чужих лазутчиков ловят с шансом {}%".format(int(level * ANTISPY_CATCH_PCT))]
    return None


def new_level_text(b, level: int) -> str | None:
    """Что даёт именно этот уровень — строка «🎁 Новое» для карточки здания.

    Хук есть ради того, чтобы перки уровней жили у своего здания. Раньше
    карточка звала перк стены независимо от того, что за здание открыто, —
    и «🎁 Новое: «Земляной вал»: прочность стены +40%» прилипало к дому, кузнице
    и всему остальному. Новые здания со своими перками добавляются сюда же.
    """
    if b.code == "chastokol":
        from game.wall import new_level_text as wall_new_level_text
        return wall_new_level_text(level)
    if b.code == "siege_guild":
        from game.ram import new_level_text as ram_new_level_text
        return ram_new_level_text(level)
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
    """Шанс, что Тайная служба перехватит чужих лазутчиков."""
    return min(0.9, int(antispy_level or 0) * ANTISPY_CATCH_PCT / 100.0)
