from dataclasses import dataclass


@dataclass(frozen=True)
class Science:
    code: str
    title: str
    effect: str
    sp: int
    cost: dict
    sec: int
    group: str


# Группы исследований: порядок определяет порядок кнопок в меню.
SCIENCE_GROUPS = [
    ("hozyaystvo", "🌾 Хозяйство"),
    ("znaniya", "📜 Знания"),
    ("ratnoe", "⚔️ Ратное дело"),
    ("oborona", "🛡 Оборона"),
    ("pokhody", "🏹 Походы и разведка"),
    ("torgovlya", "💰 Торговля"),
    ("voysko", "🎖 Войско"),
]
GROUP_BY_CODE = dict(SCIENCE_GROUPS)

SCIENCES = [
    # --- 🌾 Хозяйство ---
    Science("pashennoe", "Пашенное дело", "+15% еда",
            30, {}, 5400, "hozyaystvo"),
    Science("lesnoe", "Лесное ремесло", "+15% дерево",
            30, {}, 5400, "hozyaystvo"),
    Science("kamennoe", "Камнетёсное дело", "+15% камень",
            45, {}, 7200, "hozyaystvo"),
    Science("zheleznoe", "Железное дело", "+15% железо",
            60, {}, 9000, "hozyaystvo"),
    Science("torgovoe", "Торговый устав", "+15% золото",
            70, {}, 9000, "hozyaystvo"),
    Science("solevarenie", "Солеварение", "+50% серебра с варниц",
            90, {}, 12600, "hozyaystvo"),
    Science("zhitnitsa", "Житница", "+20% к вместимости амбаров",
            70, {}, 10800, "hozyaystvo"),
    Science("skotovodstvo", "Скотоводство", "+50% к восстановлению населения",
            75, {}, 10800, "hozyaystvo"),
    # --- 📜 Знания ---
    Science("pismennost", "Письменность", "+30% очков науки",
            85, {}, 12600, "znaniya"),
    Science("knizhnica", "Книжная изба", "+50% очков науки",
            120, {}, 16200, "znaniya"),
    Science("letopisanie", "Летописание", "+25% очков науки",
            100, {}, 14400, "znaniya"),
    # --- ⚔️ Ратное дело ---
    Science("ratnoe", "Ратное дело", "+10% атака войска",
            80, {}, 10800, "ratnoe"),
    Science("druzhina", "Дружинная выучка", "+15% атака войска",
            110, {}, 14400, "ratnoe"),
    Science("strelkovoe", "Стрелковое дело", "+20% атака дальнобойных",
            95, {}, 12600, "ratnoe"),
    Science("voinstvo", "Воинство", "+10% здоровье всех воинов",
            100, {}, 13200, "ratnoe"),
    Science("konnoe", "Коневодство", "+15% атака конницы",
            95, {}, 12600, "ratnoe"),
    # --- 🛡 Оборона ---
    Science("krepostnoe", "Крепостное дело", "+20% оборона от частокола",
            85, {}, 12000, "oborona"),
    Science("zasechnoe", "Засечное дело", "+30% оборона",
            115, {}, 15000, "oborona"),
    Science("taynaya_strazha", "Тайная стража", "+30% к шансу Тайной службы",
            90, {}, 13200, "oborona"),
    # --- 🏹 Походы и разведка ---
    Science("dorozhnoe", "Дорожное дело", "Марши и разведка на 20% быстрее",
            75, {}, 10800, "pokhody"),
    Science("osadnoe", "Осадное дело", "+10% к доле грабежа",
            100, {}, 14400, "pokhody"),
    Science("putevoe", "Путевое знание", "Марши на 30% быстрее",
            130, {}, 16800, "pokhody"),
    Science("yasnoglazie", "Ясновидение", "Разведка точнее: разброс войска втрое меньше",
            90, {}, 12600, "pokhody"),
    Science("podslushka", "Подслушка", "Шпионаж на 40% быстрее",
            70, {}, 9600, "pokhody"),
    Science("sledopyt", "Следопытство", "Лазутчики на 25% реже попадаются",
            80, {}, 12000, "pokhody"),
    # --- 💰 Торговля ---
    Science("gostiny_dvor", "Гостиный двор", "+25% к продаже на рынке",
            80, {}, 11400, "torgovlya"),
    Science("kupechestvo", "Купечество", "-20% цен покупки на рынке",
            95, {}, 13200, "torgovlya"),
    Science("pribyl", "Торговая прибыль", "+20% золота от бросовой продажи ресурсов",
            75, {}, 10800, "torgovlya"),
    # --- 🎖 Войско (многоуровневая, дорогая; каждый уровень +1 очередь) ---
    Science("voysko1", "Войсковая выучка I", "+1 очередь найма (итого 2)",
            200, {"gold": 800}, 10800, "voysko"),
    Science("voysko2", "Войсковая выучка II", "+1 очередь найма (итого 3)",
            300, {"gold": 1500}, 5400, "voysko"),
    Science("voysko3", "Войсковая выучка III", "+1 очередь найма (итого 4)",
            450, {"gold": 2500}, 7200, "voysko"),
    Science("voysko4", "Войсковая выучка IV", "+1 очередь найма (итого 5)",
            650, {"gold": 4000}, 9000, "voysko"),
    Science("voysko5", "Войсковая выучка V", "+1 очередь найма (итого 6)",
            900, {"gold": 6000}, 10800, "voysko"),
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


def cavalry_attack_multiplier(learned: set) -> float:
    return 1.0 + (0.15 if "konnoe" in learned else 0.0)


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
    if "letopisanie" in learned:
        mult += 0.25
    return mult


def defense_multiplier(learned: set) -> float:
    mult = 1.0
    if "krepostnoe" in learned:
        mult += 0.20
    if "zasechnoe" in learned:
        mult += 0.30
    return mult


def storage_multiplier(learned: set) -> float:
    return 1.20 if "zhitnitsa" in learned else 1.0


def population_recovery_multiplier(learned: set) -> float:
    return 1.50 if "skotovodstvo" in learned else 1.0


def antispy_multiplier(learned: set) -> float:
    return 1.30 if "taynaya_strazha" in learned else 1.0


def spy_resistance(learned: set) -> float:
    """Множитель шанса лазутчика попасться: 0.75 со «Следопытством»."""
    return 0.75 if "sledopyt" in learned else 1.0


def sell_gain_multiplier(learned: set) -> float:
    return 1.20 if "pribyl" in learned else 1.0


def scout_spread(learned: set) -> float:
    """Разброс доклада разведки (±% от истины).

    «Ясновидение» сужает разброс, но точное число невозможно никогда:
    минимум ±10%.
    """
    return 0.10 if "yasnoglazie" in learned else 0.30