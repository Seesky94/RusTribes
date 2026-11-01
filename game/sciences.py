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
    Science("pashennoe", "Пашенное дело", "Плуг берёт глубже, и хлеба с пашни на 15% больше",
            30, {}, 5400, "hozyaystvo"),
    Science("lesnoe", "Лесное ремесло", "Топор бьёт точнее, и брёвен выходит на 15% больше",
            30, {}, 5400, "hozyaystvo"),
    Science("kamennoe", "Камнетёсное дело", "Камень тешут ровнее: с обрыва берут на 15% больше",
            45, {}, 7200, "hozyaystvo"),
    Science("zheleznoe", "Железное дело", "Руду плавят чище: железа на 15% больше",
            60, {}, 9000, "hozyaystvo"),
    Science("torgovoe", "Торговый устав", "Торг идёт бойчее, и золота прибавляется на 15%",
            70, {}, 9000, "hozyaystvo"),
    Science("solevarenie", "Солеварение", "Варницы кипят гуще: серебра с промыслов на 50% больше",
            90, {}, 12600, "hozyaystvo"),
    Science("zhitnitsa", "Житница", "Амбары берут на 20% больше добра",
            70, {}, 10800, "hozyaystvo"),
    Science("skotovodstvo", "Скотоводство", "Полон идёт домой на 50% быстрее",
            75, {}, 10800, "hozyaystvo"),
    Science("urochnoe", "Урочное дело", "Рать служит дешевле: жалование меньше на 15%",
            140, {}, 14400, "hozyaystvo"),
    # Описания читает список раздела («Название — описание (цена)»), поэтому
    # в самих описаниях нет длинного тире: оно рвало строку на три части
    # и читалось как три разных обещания (20.09). Двоеточие внутри — можно:
    # оно отделяет дело от числа («Руду плавят чище: железа на 15% больше»),
    # а не второе обещание.
    Science("myto", "Мыто", "Пошлина с чужой добычи, что прошла мимо твоих земель",
            120, {}, 12600, "hozyaystvo"),
    Science("gostiny", "Гостиный двор", "На бросовой продаже теряешь вдвое меньше",
            110, {}, 12600, "hozyaystvo"),
    # --- 📜 Знания ---
    # Ступени ветки: каждая следующая дороже и заметно сильнее предыдущей.
    # (Суммарный эффект всех трёх — +110% — не изменился.)
    Science("pismennost", "Письменность", "Грамота идёт впрок: науки прибавляют 25%",
            85, {}, 12600, "znaniya"),
    Science("letopisanie", "Летописание", "Летописи учат: науки прибавляют 35%",
            100, {}, 14400, "znaniya"),
    Science("knizhnica", "Книжная изба", "Изба полна книг: науки прибавляют 50%",
            120, {}, 16200, "znaniya"),
    # --- ⚔️ Ратное дело ---
    Science("ratnoe", "Ратное дело", "Ратники бьют дружнее: атака +10%",
            80, {}, 10800, "ratnoe"),
    Science("druzhina", "Дружинная выучка", "Дружина держит строй: атака +15%",
            110, {}, 14400, "ratnoe"),
    Science("voinstvo", "Воинство", "Рать дольше стоит в сече: здоровья +10%",
            100, {}, 13200, "ratnoe"),
    Science("konnoe", "Коневодство", "Конница бьёт с ходу на 15% сильнее",
            95, {}, 12600, "ratnoe"),
    Science("taran", "Таранное дело", "Таран бьёт в стену на 25% сильнее",
            130, {}, 14400, "ratnoe"),
    Science("oboznoe", "Обозное дело", "Обоз берёт на 25% больше груза",
            110, {}, 12600, "ratnoe"),
    Science("vityazhiy", "Витяжий устав", "Витязь встаёт скорее: ранение короче, выкуп дешевле на четверть",
            120, {}, 13200, "ratnoe"),
    # --- 🛡 Оборона ---
    Science("krepostnoe", "Крепостное дело", "Стена держит осаду: прочность выше на 25%",
            85, {}, 12000, "oborona"),
    Science("zasechnoe", "Засечное дело", "Засеки держат подступы: оборона выше на 30%",
            115, {}, 15000, "oborona"),
    Science("taynaya_strazha", "Тайная стража", "Свои люди слушают зорче: чужие доклады грубее на 30%",
            90, {}, 13200, "oborona"),
    Science("nabat", "Набат", "Дозор видит на 50% дальше",
            140, {}, 14400, "oborona"),
    # --- 🏹 Походы и разведка ---
    Science("dorozhnoe", "Дорожное дело", "Дорога короче на 20%: рать и разведка идут скорее",
            75, {}, 10800, "pokhody"),
    # Имя говорило про осаду, которой в игре нет, а даёт эта наука долю грабежа.
    # Код (`osadnoe`) не тронут: уже изучённое остаётся у игрока, меняется надпись.
    Science("osadnoe", "Мародерство", "С грабежа приходит на 10% больше",
            100, {}, 14400, "pokhody"),
    Science("putevoe", "Путевое знание", "Короткие пути режут дорогу на 30%",
            130, {}, 16800, "pokhody"),
    Science("yasnoglazie", "Ясновидение", "Доклады о войске вдвое точнее",
            90, {}, 12600, "pokhody"),
    Science("sledopyt", "Следопытство", "Свои лазутчики попадаются на 25% реже",
            80, {}, 12000, "pokhody"),
    Science("lozhny_sled", "Ложный след", "Чужие доклады о тебе грубее на треть",
            160, {}, 16200, "pokhody"),
    Science("dvoynoy_agent", "Двойной агент", "Видно, чьи лазутчики ходили к тебе",
            150, {}, 16200, "pokhody"),
    # --- 💰 Торговля ---
    Science("pribyl", "Торговая прибыль", "Бросовая продажа даёт на 20% больше",
            75, {}, 10800, "torgovlya"),
    # --- 🎖 Войско (многоуровневая, дорогая; каждый уровень +1 очередь) ---
    Science("voysko1", "Войсковая выучка I", "Две очереди найма",
            200, {"gold": 800}, 10800, "voysko"),
    Science("voysko2", "Войсковая выучка II", "Три очереди найма",
            300, {"gold": 1500}, 5400, "voysko"),
    Science("voysko3", "Войсковая выучка III", "Четыре очереди найма",
            450, {"gold": 2500}, 7200, "voysko"),
    Science("voysko4", "Войсковая выучка IV", "Пять очередей найма",
            650, {"gold": 4000}, 9000, "voysko"),
    Science("voysko5", "Войсковая выучка V", "Шесть очередей найма",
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


