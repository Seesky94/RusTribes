from dataclasses import dataclass


@dataclass(frozen=True)
class Science:
    code: str
    title: str
    effect: str
    sp: int
    cost: dict
    sec: int
    resource: str | None = None


SCIENCES = [
    # --- Экономика ---
    Science("pashennoe", "Пашенное дело", "+15% еда",
            30, {}, 900, "grain"),
    Science("lesnoe", "Лесное ремесло", "+15% дерево",
            30, {}, 900, "wood"),
    Science("kamennoe", "Камнетёсное дело", "+15% камень",
            45, {}, 1200, "stone"),
    Science("zheleznoe", "Железное дело", "+15% железо",
            60, {}, 1500, "iron"),
    Science("torgovoe", "Торговый устав", "+15% золото",
            70, {}, 1500, "gold"),
    Science("solevarenie", "Солеварение", "+50% серебра с варниц",
            90, {}, 2100, "silver"),
    # --- Наука ---
    Science("pismennost", "Письменность", "+30% очков науки",
            85, {}, 2100),
    Science("knizhnica", "Книжная изба", "+50% очков науки",
            120, {}, 2700),
    # --- Военные ---
    Science("ratnoe", "Ратное дело", "+10% атака войска",
            80, {}, 1800),
    Science("druzhina", "Дружинная выучка", "+15% атака войска",
            110, {}, 2400),
    Science("strelkovoe", "Стрелковое дело", "+20% атака дальнобойных",
            95, {}, 2100),
    Science("voinstvo", "Воинство", "+10% здоровье всех воинов",
            100, {}, 2200),
    # --- Походы ---
    Science("dorozhnoe", "Дорожное дело", "Марши и разведка на 20% быстрее",
            75, {}, 1800),
    Science("osadnoe", "Осадное дело", "+10% к доле грабежа",
            100, {}, 2400),
    Science("putevoe", "Путевое знание", "Марши на 30% быстрее",
            130, {}, 2800),
    # --- Оборона ---
    Science("krepostnoe", "Крепостное дело", "+20% оборона от частокола",
            85, {}, 2000),
    Science("zasechnoe", "Засечное дело", "+30% оборона",
            115, {}, 2500),
    # --- Разведка ---
    Science("yasnoglazie", "Ясновидение", "Разведка показывает точное войско",
            90, {}, 2100),
    Science("podslushka", "Подслушка", "Шпионаж на 40% быстрее",
            70, {}, 1600),
    # --- Торговля ---
    Science("gostiny_dvor", "Гостиный двор", "+25% к продаже на рынке",
            80, {}, 1900),
    Science("kupechestvo", "Купечество", "-20% цен покупки на рынке",
            95, {}, 2200),
    # --- Найм (многоуровневая, дорогая; каждый уровень +1 очередь) ---
    Science("voysko1", "Войсковая выучка I", "+1 очередь найма (итого 2)",
            200, {"gold": 800}, 3600),
    Science("voysko2", "Войсковая выучка II", "+1 очередь найма (итого 3)",
            300, {"gold": 1500}, 5400),
    Science("voysko3", "Войсковая выучка III", "+1 очередь найма (итого 4)",
            450, {"gold": 2500}, 7200),
    Science("voysko4", "Войсковая выучка IV", "+1 очередь найма (итого 5)",
            650, {"gold": 4000}, 9000),
    Science("voysko5", "Войсковая выучка V", "+1 очередь найма (итого 6)",
            900, {"gold": 6000}, 10800),
]

SCIENCE_BY_CODE = {s.code: s for s in SCIENCES}


def prod_multiplier(resource: str, learned: set) -> float:
    mult = 1.0
    if resource == "grain" and "pashennoe" in learned:
        mult += 0.15
    if resource == "wood" and "lesnoe" in learned:
        mult += 0.15
    if resource == "stone" and "kamennoe" in learned:
        mult += 0.15
    if resource == "iron" and "zheleznoe" in learned:
        mult += 0.15
    if resource == "gold" and "torgovoe" in learned:
        mult += 0.15
    if resource == "silver" and "solevarenie" in learned:
        mult += 0.50
    return mult


def attack_multiplier(learned: set) -> float:
    mult = 1.0
    if "ratnoe" in learned:
        mult += 0.10
    if "druzhina" in learned:
        mult += 0.15
    return mult


def ranged_attack_multiplier(learned: set) -> float:
    mult = attack_multiplier(learned)
    if "strelkovoe" in learned:
        mult += 0.20
    return mult


def health_multiplier(learned: set) -> float:
    return 1.10 if "voinstvo" in learned else 1.0


def march_multiplier(learned: set) -> float:
    mult = 1.0
    if "dorozhnoe" in learned:
        mult *= 0.8
    if "putevoe" in learned:
        mult *= 0.7
    return max(0.3, mult)


def loot_share_bonus(learned: set) -> float:
    return 0.10 if "osadnoe" in learned else 0.0


def science_rate_multiplier(learned: set) -> float:
    mult = 1.0
    if "pismennost" in learned:
        mult += 0.30
    if "knizhnica" in learned:
        mult += 0.50
    return mult


def defense_multiplier(learned: set) -> float:
    mult = 1.0
    if "krepostnoe" in learned:
        mult += 0.20
    if "zasechnoe" in learned:
        mult += 0.30
    return mult
