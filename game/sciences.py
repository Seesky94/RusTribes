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
    Science("pashennoe", "Пашенное дело", "пашут глубже: еды +15%",
            30, {}, 5400, "hozyaystvo"),
    Science("lesnoe", "Лесное ремесло", "лес валят с толком: дерева +15%",
            30, {}, 5400, "hozyaystvo"),
    Science("kamennoe", "Камнетёсное дело", "камень тешут ровнее: камня +15%",
            45, {}, 7200, "hozyaystvo"),
    Science("zheleznoe", "Железное дело", "руду плавят чище: железа +15%",
            60, {}, 9000, "hozyaystvo"),
    Science("torgovoe", "Торговый устав", "торг идёт бойчее: золота +15%",
            70, {}, 9000, "hozyaystvo"),
    Science("solevarenie", "Солеварение", "соляные варницы дают серебра +50%",
            90, {}, 12600, "hozyaystvo"),
    Science("zhitnitsa", "Житница", "амбары берут больше: +20% вместимости",
            70, {}, 10800, "hozyaystvo"),
    Science("skotovodstvo", "Скотоводство", "полон возвращается домой: +50%",
            75, {}, 10800, "hozyaystvo"),
    Science("urochnoe", "Урочное дело", "рать служит дешевле: жалование −15%",
            140, {}, 14400, "hozyaystvo"),
    # Описания читает список раздела («Название — описание (цена)»), поэтому
    # в самих описаниях нет длинного тире: оно рвало строку на три части
    # и читалось как три разных обещания (20.09). Двоеточие внутри — можно:
    # оно отделяет дело от числа («пашут глубже: еды +15%»), а не второе
    # обещание.
    Science("myto", "Мыто", "пошлина с чужой добычи, что прошла мимо твоих земель",
            120, {}, 12600, "hozyaystvo"),
    Science("gostiny", "Гостиный двор", "на бросовой продаже теряешь вдвое меньше",
            110, {}, 12600, "hozyaystvo"),
    # --- 📜 Знания ---
    # Ступени ветки: каждая следующая дороже и заметно сильнее предыдущей.
    # (Суммарный эффект всех трёх — +110% — не изменился.)
    Science("pismennost", "Письменность", "грамота идёт впрок: науки +25%",
            85, {}, 12600, "znaniya"),
    Science("letopisanie", "Летописание", "летописи учат: науки +35%",
            100, {}, 14400, "znaniya"),
    Science("knizhnica", "Книжная изба", "изба полна книг: науки +50%",
            120, {}, 16200, "znaniya"),
    # --- ⚔️ Ратное дело ---
    Science("ratnoe", "Ратное дело", "рать бьёт в бою: атака +10%",
            80, {}, 10800, "ratnoe"),
    Science("druzhina", "Дружинная выучка", "дружина держит строй: атака +15%",
            110, {}, 14400, "ratnoe"),
    Science("voinstvo", "Воинство", "рать выносливее: здоровья +10%",
            100, {}, 13200, "ratnoe"),
    Science("konnoe", "Коневодство", "конница бьёт с ходу: +15%",
            95, {}, 12600, "ratnoe"),
    Science("taran", "Таранное дело", "таран бьёт в стену: +25%",
            130, {}, 14400, "ratnoe"),
    Science("oboznoe", "Обозное дело", "обоз везёт больше: +25%",
            110, {}, 12600, "ratnoe"),
    Science("vityazhiy", "Витяжий устав", "витязь встаёт скорее, выкуп дешевле: −25%",
            120, {}, 13200, "ratnoe"),
    # --- 🛡 Оборона ---
    Science("krepostnoe", "Крепостное дело", "стена держит осаду: прочность +25%",
            85, {}, 12000, "oborona"),
    Science("zasechnoe", "Засечное дело", "засеки держат подступы: оборона +30%",
            115, {}, 15000, "oborona"),
    Science("taynaya_strazha", "Тайная стража", "свои люди слушают чужое зорче: служба сильнее на 30%",
            90, {}, 13200, "oborona"),
    Science("nabat", "Набат", "дозор видит дальше: +50%",
            140, {}, 14400, "oborona"),
    # --- 🏹 Походы и разведка ---
    Science("dorozhnoe", "Дорожное дело", "рать и разведчики в пути: −20% времени",
            75, {}, 10800, "pokhody"),
    # Имя говорило про осаду, которой в игре нет, а даёт эта наука долю грабежа.
    # Код (`osadnoe`) не тронут: уже изучённое остаётся у игрока, меняется надпись.
    Science("osadnoe", "Мародерство", "грабёж щедрее: +10%",
            100, {}, 14400, "pokhody"),
    Science("putevoe", "Путевое знание", "знают короткие пути: −30% времени",
            130, {}, 16800, "pokhody"),
    Science("yasnoglazie", "Ясновидение", "доклады о войске вдвое точнее",
            90, {}, 12600, "pokhody"),
    Science("sledopyt", "Следопытство", "свои лазутчики попадаются реже на 25%",
            80, {}, 12000, "pokhody"),
    Science("lozhny_sled", "Ложный след", "чужие доклады о тебе грубее на треть",
            160, {}, 16200, "pokhody"),
    Science("dvoynoy_agent", "Двойной агент", "видно, чьи лазутчики ходили к тебе",
            150, {}, 16200, "pokhody"),
    # --- 💰 Торговля ---
    Science("pribyl", "Торговая прибыль", "бросовая продажа даёт на 20% больше",
            75, {}, 10800, "torgovlya"),
    # --- 🎖 Войско (многоуровневая, дорогая; каждый уровень +1 очередь) ---
    Science("voysko1", "Войсковая выучка I", "найм в две очереди",
            200, {"gold": 800}, 10800, "voysko"),
    Science("voysko2", "Войсковая выучка II", "найм в три очереди",
            300, {"gold": 1500}, 5400, "voysko"),
    Science("voysko3", "Войсковая выучка III", "найм в четыре очереди",
            450, {"gold": 2500}, 7200, "voysko"),
    Science("voysko4", "Войсковая выучка IV", "найм в пять очередей",
            650, {"gold": 4000}, 9000, "voysko"),
    Science("voysko5", "Войсковая выучка V", "найм в шесть очередей",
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


