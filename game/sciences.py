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
            30, {}, 5400, "grain"),
    Science("lesnoe", "Лесное ремесло", "+15% дерево",
            30, {}, 5400, "wood"),
    Science("kamennoe", "Камнетёсное дело", "+15% камень",
            45, {}, 7200, "stone"),
    Science("zheleznoe", "Железное дело", "+15% железо",
            60, {}, 9000, "iron"),
    Science("torgovoe", "Торговый устав", "+15% золото",
            70, {}, 9000, "gold"),
    Science("solevarenie", "Солеварение", "+50% серебра с варниц",
            90, {}, 12600, "silver"),
    # --- Наука ---
    Science("pismennost", "Письменность", "+30% очков науки",
            85, {}, 12600),
    Science("knizhnica", "Книжная изба", "+50% очков науки",
            120, {}, 16200),
    # --- Военные ---
    Science("ratnoe", "Ратное дело", "+10% атака войска",
            80, {}, 10800),
    Science("druzhina", "Дружинная выучка", "+15% атака войска",
            110, {}, 14400),
    Science("strelkovoe", "Стрелковое дело", "+20% атака дальнобойных",
            95, {}, 12600),
    Science("voinstvo", "Воинство", "+10% здоровье всех воинов",
            100, {}, 13200),
    # --- Походы ---
    Science("dorozhnoe", "Дорожное дело", "Марши и разведка на 20% быстрее",
            75, {}, 10800),
    Science("osadnoe", "Осадное дело", "+10% к доле грабежа",
            100, {}, 14400),
    Science("putevoe", "Путевое знание", "Марши на 30% быстрее",
            130, {}, 16800),
    # --- Оборона ---
    Science("krepostnoe", "Крепостное дело", "+20% оборона от частокола",
            85, {}, 12000),
    Science("zasechnoe", "Засечное дело", "+30% оборона",
            115, {}, 15000),
    # --- Разведка ---
    Science("yasnoglazie", "Ясновидение", "Разведка показывает точное войско",
            90, {}, 12600),
    Science("podslushka", "Подслушка", "Шпионаж на 40% быстрее",
            70, {}, 9600),
    # --- Торговля ---
    Science("gostiny_dvor", "Гостиный двор", "+25% к продаже на рынке",
            80, {}, 11400),
    Science("kupechestvo", "Купечество", "-20% цен покупки на рынке",
            95, {}, 13200),
    # --- Найм (многоуровневая, дорогая; каждый уровень +1 очередь) ---
    Science("voysko1", "Войсковая выучка I", "+1 очередь найма (итого 2)",
            200, {"gold": 800}, 10800),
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
