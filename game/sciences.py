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
    Science("urochnoe", "Урочное дело", "жалование −15%",
            140, {}, 14400, "hozyaystvo"),
    # Описания читает список раздела («Название — описание (цена)»), поэтому
    # в самих описаниях нет длинного тире: оно рвало строку на три части
    # и читалось как три разных обещания (20.09).
    Science("myto", "Мыто", "пошлина с чужой добычи, что прошла мимо твоих земель",
            120, {}, 12600, "hozyaystvo"),
    Science("gostiny", "Гостиный двор", "на бросовой продаже теряешь вдвое меньше золота",
            110, {}, 12600, "hozyaystvo"),
    # --- 📜 Знания ---
    # Ступени ветки: каждая следующая дороже и заметно сильнее предыдущей.
    # (Суммарный эффект всех трёх — +110% — не изменился.)
    Science("pismennost", "Письменность", "+25% очков науки",
            85, {}, 12600, "znaniya"),
    Science("letopisanie", "Летописание", "+35% очков науки",
            100, {}, 14400, "znaniya"),
    Science("knizhnica", "Книжная изба", "+50% очков науки",
            120, {}, 16200, "znaniya"),
    # --- ⚔️ Ратное дело ---
    Science("ratnoe", "Ратное дело", "+10% атака войска",
            80, {}, 10800, "ratnoe"),
    Science("druzhina", "Дружинная выучка", "+15% атака войска",
            110, {}, 14400, "ratnoe"),
    Science("voinstvo", "Воинство", "+10% здоровье всех воинов",
            100, {}, 13200, "ratnoe"),
    Science("konnoe", "Коневодство", "+15% атака конницы",
            95, {}, 12600, "ratnoe"),
    Science("taran", "Таранное дело", "бьёшь тараном на четверть сильнее",
            130, {}, 14400, "ratnoe"),
    Science("oboznoe", "Обозное дело", "+25% к грузоподъёмности рати",
            110, {}, 12600, "ratnoe"),
    Science("vityazhiy", "Витяжий устав", "ранение витязя короче на четверть, выкуп дешевле на четверть",
            120, {}, 13200, "ratnoe"),
    # --- 🛡 Оборона ---
    Science("krepostnoe", "Крепостное дело", "+25% к прочности Стены",
            85, {}, 12000, "oborona"),
    Science("zasechnoe", "Засечное дело", "+30% оборона",
            115, {}, 15000, "oborona"),
    Science("taynaya_strazha", "Тайная стража", "+30% к силе Тайной службы",
            90, {}, 13200, "oborona"),
    Science("nabat", "Набат", "дозор видит чужую рать в полтора раза дальше",
            140, {}, 14400, "oborona"),
    # --- 🏹 Походы и разведка ---
    Science("dorozhnoe", "Дорожное дело", "Марши и разведка на 20% быстрее",
            75, {}, 10800, "pokhody"),
    # Имя говорило про осаду, которой в игре нет, а даёт эта наука долю грабежа.
    # Код (`osadnoe`) не тронут: уже изучённое остаётся у игрока, меняется надпись.
    Science("osadnoe", "Мародерство", "+10% к доле грабежа",
            100, {}, 14400, "pokhody"),
    Science("putevoe", "Путевое знание", "Марши на 30% быстрее",
            130, {}, 16800, "pokhody"),
    Science("yasnoglazie", "Ясновидение", "Доклады о чужом войске вдвое точнее",
            90, {}, 12600, "pokhody"),
    Science("sledopyt", "Следопытство", "Лазутчики на 25% реже попадаются",
            80, {}, 12000, "pokhody"),
    Science("lozhny_sled", "Ложный след", "чужие доклады о твоём городе на треть неточнее",
            160, {}, 16200, "pokhody"),
    Science("dvoynoy_agent", "Двойной агент", "узнаёшь, чьи лазутчики ходили к тебе",
            150, {}, 16200, "pokhody"),
    # --- 💰 Торговля ---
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


def science_rate_multiplier(learned: set) -> float:
    mult = 1.0
    if "pismennost" in learned:
        mult += 0.25
    if "letopisanie" in learned:
        mult += 0.35
    if "knizhnica" in learned:
        mult += 0.50
    return mult


def defense_multiplier(learned: set) -> float:
    """Усиление обороны от наук. «Крепостное дело» сюда не входит: оно даёт
    не проценты обороны, а прочность самой Стены (см. game/wall.py)."""
    mult = 1.0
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


# Разброс донесений — не здесь: его считает `game/intel.py` сразу с обеих
# сторон (своя Гильдия разведчиков и науки — против чужой Тайной службы).


def sell_gain_multiplier(learned: set) -> float:
    return 1.20 if "pribyl" in learned else 1.0


# ── Науки в дыры (20.09): числа — в game/balance ──

def carry_multiplier(learned: set) -> float:
    """«Обозное дело»: грузоподъёмность рати и отряда."""
    from game.balance import CARRY_SCIENCE_MULT
    return CARRY_SCIENCE_MULT if "oboznoe" in learned else 1.0


def upkeep_multiplier(learned: set) -> float:
    """«Урочное дело»: жалование войску — доля от общего."""
    from game.balance import UPKEEP_SCIENCE_MULT
    return UPKEEP_SCIENCE_MULT if "urochnoe" in learned else 1.0


def ram_skill_multiplier(learned: set) -> float:
    """«Таранное дело»: работа тарана, когда он вообще есть у рати."""
    from game.balance import RAM_SCIENCE_MULT
    return RAM_SCIENCE_MULT if "taran" in set(learned or ()) else 1.0


def recon_multiplier(learned: set) -> float:
    """«Набат»: во сколько раз дальше бьёт дозор города."""
    from game.balance import RECON_SCIENCE_MULT
    return RECON_SCIENCE_MULT if "nabat" in learned else 1.0


def deception_multiplier(learned: set) -> float:
    """«Ложный след»: насколько грубее чужие доклады о тебе."""
    from game.balance import DECEPTION_SCIENCE_MULT
    return DECEPTION_SCIENCE_MULT if "lozhny_sled" in learned else 1.0


def wound_multiplier(learned: set) -> float:
    """«Витяжий устав»: какой срок ранения остаётся витязю."""
    from game.balance import WOUND_SCIENCE_MULT
    return WOUND_SCIENCE_MULT if "vityazhiy" in learned else 1.0


def ransom_multiplier(learned: set) -> float:
    """«Витяжий устав»: цена выкупа павшего витязя."""
    from game.balance import RANSOM_SCIENCE_MULT
    return RANSOM_SCIENCE_MULT if "vityazhiy" in learned else 1.0


def sell_loss_refund(learned: set) -> float:
    """«Гостиный двор»: какую часть потери бросового сбыта игрок забирает назад."""
    from game.balance import SELL_LOSS_REFUND
    return SELL_LOSS_REFUND if "gostiny" in learned else 0.0


