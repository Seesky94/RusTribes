# -*- coding: utf-8 -*-
"""Именные витязи: конфиг, подвиги, бафы и флаги механик.

Один витязь на род войск. Открывается подвигом (победы с родом в отряде),
привязан к роду и участвует только в PvP и обороне города. Подробности —
в docs/HEROES.md; здесь — рабочий код.
"""
from game.balance import CASTER_HERO_MULT

# Рода, которые держат строй (для правила участия «доля боевого состава»).
COMBAT_SLOTS = ("melee", "cavalry", "ranged", "flying", "mercenary")

# Минимальная доля рода в боевом составе ИЛИ порог в штуках — иначе витязь
# не выходит: мелкие рейды героя не трогают.
MIN_SHARE = 0.25
MIN_COUNT = 10

# Сколько длится ранение и сколько стоит мгновенный/долгий выкуп.
# «Витяжий устав» сокращает и срок, и цену — см. `wound_seconds`/`ransom_fast`.
WOUND_SECONDS = 8 * 3600
RANSOM_FAST = 12
RANSOM_SLOW = 5


def wound_seconds(learned=None) -> int:
    """Сколько витязь лежит раненым. «Витяжий устав» сокращает срок."""
    from game.sciences import wound_multiplier
    return int(round(WOUND_SECONDS * wound_multiplier(set(learned or ()))))


def ransom_fast(learned=None) -> int:
    """Цена мгновенного выкупа павшего витязя."""
    from game.sciences import ransom_multiplier
    return max(1, int(round(RANSOM_FAST * ransom_multiplier(set(learned or ())))))


def ransom_slow(learned=None) -> int:
    """Цена долгого выкупа — с тем же уставом она тоже ниже."""
    from game.sciences import ransom_multiplier
    return max(1, int(round(RANSOM_SLOW * ransom_multiplier(set(learned or ())))))

HEROES = [
    {
        "code": "hoten",
        "slot": "melee",
        "title": "Хотен Столбовой",
        "deed": 10,
        "deed_desc": "10 побед, где пехота в отряде",
        "bonus": {"attack": 0.08},
        "mechanic": "shield",  # «Стена щитов»: пехотный щит держит удар крепче
    },
    {
        "code": "vseslav",
        "slot": "cavalry",
        "title": "Всеслав Быконогий",
        "deed": 10,
        "deed_desc": "10 побед, где конница в отряде",
        "bonus": {"attack": 0.08, "defense": 0.08},
        "mechanic": "disorg",  # «Таран»: конный удар сминает строй сильнее
    },
    {
        "code": "gorazd",
        "slot": "ranged",
        "title": "Горазд Око",
        "deed": 10,
        "deed_desc": "10 побед со стрелками в отряде",
        "bonus": {"attack": 0.08},
        "mechanic": "volley",  # «Двойной залп»: первый залп бьёт дважды
    },
    {
        "code": "vysogor",
        "slot": "flying",
        "title": "Высогор Птицелов",
        "deed": 5,
        "deed_desc": "5 побед с ловчими птицами в отряде",
        "bonus": {"attack": 0.08},
        # «Глаз князя»: чужое построение срывается на 65% вместо 50%, а его
        # соколы не делят небо ни с кем — охота всегда идёт в полную силу.
        "mechanic": "suppress",
    },
    {
        "code": "taislava",
        "slot": "healer",
        "title": "Таислава Знахарка",
        "deed": 15,
        "deed_desc": "15 побед с целителями в отряде",
        "bonus": {"heal": 0.25},
        "mechanic": "hospital",  # «Полевой госпиталь»: лечение ×1.5, целители живучи
    },
    {
        "code": "zareslav",
        "slot": "caster",
        "title": "Зареслав Вещий",
        "deed": 10,
        "deed_desc": "10 побед с жрецами в отряде",
        # «Слово вещее»: вклад жрецов в силу рати усиливается в 1.5 раза.
        "bonus": {"caster": CASTER_HERO_MULT - 1.0},
        "mechanic": "spirit",  # «Крепит строй»: рать не рассыпается под ударом
    },
    {
        "code": "torvald",
        "slot": "mercenary",
        "title": "Торвальд Бесстрашный",
        "deed": 10,
        # Наёмников водят отдельным ударом, а не в победной рати: победа тут
        # не требуется, считается сам бой, где они пошли в первую атаку.
        "deed_desc": "10 боёв, где наёмники ударили первыми",
        "deed_metric": "mercenary_strikes",
        "bonus": {"attack": 0.25},
        "mechanic": "survive",  # «Не всё решает смерть»: 25% наёмников выживают
    },
    {
        "code": "mikula",
        "slot": "carrier",
        "title": "Микула Гужевой",
        "deed": 30,
        "deed_desc": "30 успешных походов",
        "deed_metric": "total_wins",
        "bonus": {"carry": 0.15},
        "mechanic": "overload",  # «Перегруз»: обоз увозит на 25% сверх предела
    },
]

HERO_BY_CODE = {h["code"]: h for h in HEROES}

# Фирменные механики, которые видны в бою. В отчёт о бое уходит только
# НАЗВАНИЕ механики: игроку не напоминают правил («первый залп бьёт дважды»,
# «часть наёмников переживает первый удар») — разбор витязя он читает в его
# карточке. Второе значение в паре — для справок и тестов, в текст боя не
# попадает. Микула («Перегруз») сюда не входит: он про грузоподъёмность
# обоза, а не про сечу.
MECHANIC_RULES = {
    "shield": ("«Стена щитов»", "пехота держит удар крепче"),
    "disorg": ("«Таран»", "конный удар сминает строй врага"),
    "volley": ("«Двойной залп»", "первый залп бьёт дважды"),
    "suppress": ("«Глаз князя»", "ловчие птицы срывают чужое построение"),
    "hospital": ("«Полевой госпиталь»", "целители выхаживают в полтора раза больше"),
    "spirit": ("«Крепит строй»", "рать держится в строю, покуда витязь с нею"),
    "survive": ("«Не всё решает смерть»", "часть наёмников переживает первый удар"),
}


def mechanic_rules(flags) -> list:
    """Названия витяжьих механик, что были в бою: ««Таран»», ««Двойной залп»».

    Отчёт говорит, ЧТО сработало, а не как оно устроено: правило игрок читает
    в карточке витязя. Порядок — как в MECHANIC_RULES, чтобы отчёт одного и
    того же боя не переставлялся от раза к разу. Незнакомые флаги (в том числе
    «overload») молча пропускаются.
    """
    have = set(flags or ())
    return [name for flag, (name, _effect) in MECHANIC_RULES.items() if flag in have]


def _hero_key(text: str) -> str:
    """Имя витязя без регистра, «ё», знаков и лишних пробелов.

    Игрок набирает имя с телефона как придётся: «Зареслав вещий», «ЗАРЕСЛАВ»,
    «(Зареслав Вещий)», «Зареслав  Вещий». Для сравнения всё это — одно имя.
    """
    low = (text or "").lower().replace("ё", "е")
    clean = "".join(ch if (ch.isalnum() or ch.isspace()) else " " for ch in low)
    return " ".join(clean.split())


def resolve_hero_code(text: str):
    """Принимает код витязя или его русское имя — целиком, по слову или с опечаткой в хвосте.

    «Зареслав», «Зареслав вещий», «Зареслава» (лишняя буква на конце) и
    «вещий» — всё это Зареслав Вещий. Сравнение идёт по началу имени, но не
    короче четырёх букв: «го» не должно становиться Гораздом.
    """
    key = _hero_key(text)
    if not key:
        return None
    if key in HERO_BY_CODE:
        return key
    words = key.split()
    for h in HEROES:
        title = _hero_key(h["title"])
        if key == title:
            return h["code"]
        for word in title.split():
            # «Зареслав», «Зареслав ве», «Зареслава» — по началу слова, но не
            # короче четырёх букв: «го» не должно становиться Гораздом.
            if len(key) >= 4 and len(word) >= 4 and (
                    word.startswith(key) or key.startswith(word)):
                return h["code"]
        # Одно слово имени целиком («Вещий», «Птицелов»).
        if len(words) == 1 and len(key) >= 3 and key in title.split():
            return h["code"]
    return None


def hero_goes(hero: dict, army: dict) -> bool:
    """Выходит ли витязь с этой ратью: его род в отряде в достаточной доле.

    Доля считается от боевого состава; для небоевых родов (лекари, жрецы,
    обоз) — от всего войска. Минимум MIN_COUNT штук или MIN_SHARE доли.
    """
    slot = hero["slot"]
    count = army.get(slot, 0)
    if count <= 0:
        return False
    if count >= MIN_COUNT:
        return True
    total = sum(n for c, n in army.items() if n > 0)
    combat = sum(n for c, n in army.items() if c in COMBAT_SLOTS and n > 0)
    base = combat if slot in COMBAT_SLOTS else total
    return base > 0 and count / base >= MIN_SHARE


def heroes_for_army(heroes: list, army: dict) -> list:
    """Коды витязей, которые идут с ратью (дома, здоровы, род в достаточной доле)."""
    out = []
    for h in heroes:
        if h["state"] != "home" or h["dead"]:
            continue
        wounded = h.get("wounded_until") or 0
        if wounded > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if cfg and hero_goes(cfg, army):
            out.append(h["code"])
    return out


def attack_mult(heroes: list) -> dict:
    """{slot: множитель атаки} от здоровых витязей (в бою они с ратью)."""
    mult = {}
    for h in heroes:
        if h["dead"] or (h.get("wounded_until") or 0) > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if not cfg:
            continue
        bonus = cfg.get("bonus", {}).get("attack")
        if bonus:
            mult[cfg["slot"]] = 1.0 + bonus
    return mult


def defense_mult(heroes: list) -> dict:
    """{slot: множитель обороны} от здоровых витязей."""
    mult = {}
    for h in heroes:
        if h["dead"] or (h.get("wounded_until") or 0) > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if not cfg:
            continue
        bonus = cfg.get("bonus", {}).get("defense")
        if bonus:
            mult[cfg["slot"]] = 1.0 + bonus
    return mult


def hero_flags(heroes: list) -> set:
    """Коды фирменных механик, активных у здоровых витязей."""
    return {HERO_BY_CODE[h["code"]]["mechanic"] for h in heroes
            if h["code"] in HERO_BY_CODE and not h["dead"]
            and not ((h.get("wounded_until") or 0) > 0)}


def heal_mult(heroes: list) -> float:
    """Множитель бюджета лечения (Таислава: баф +25% и госпиталь ×1.5)."""
    m = 1.0
    for h in heroes:
        if h["dead"] or (h.get("wounded_until") or 0) > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if not cfg:
            continue
        m *= 1.0 + cfg.get("bonus", {}).get("heal", 0.0)
        if cfg.get("mechanic") == "hospital":
            m *= 1.5
    return m


def carry_mult(heroes: list) -> float:
    """Множитель грузоподъёмности (Микула)."""
    m = 1.0
    for h in heroes:
        if h["dead"] or (h.get("wounded_until") or 0) > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if cfg:
            m *= 1.0 + cfg.get("bonus", {}).get("carry", 0.0)
    return m


def caster_mult(heroes: list) -> float:
    """Множитель вклада жрецов в силу рати (Зареслав Вещий: ×1.5).

    Действует и в атаке, и в обороне: витязь-покровитель волхвов усиливает
    молитву всей рати, а не одного её крыла.
    """
    m = 1.0
    for h in heroes:
        if h["dead"] or (h.get("wounded_until") or 0) > 0:
            continue
        cfg = HERO_BY_CODE.get(h["code"])
        if cfg:
            m *= 1.0 + cfg.get("bonus", {}).get("caster", 0.0)
    return m


def pvp_kwargs(heroes: list) -> dict:
    """Параметры для resolve_pvp от списка активных витязей."""
    return {
        "atk_hero_flags": hero_flags(heroes),
        "atk_hero_mult": attack_mult(heroes),
        "atk_heal_mult": heal_mult(heroes),
        "atk_caster_mult": caster_mult(heroes),
        "atk_carry_mult": carry_mult(heroes),
    }


def def_kwargs(heroes: list) -> dict:
    """Параметры обороны для resolve_pvp от списка активных витязей."""
    return {
        "def_hero_flags": hero_flags(heroes),
        "def_hero_mult": defense_mult(heroes),
        "def_heal_mult": heal_mult(heroes),
        "def_caster_mult": caster_mult(heroes),
    }


def win_slots(army: dict) -> list:
    """Рода, за которые начисляется победа: всё, что реально было в рати."""
    return [c for c, n in (army or {}).items() if n > 0]


# Ключ счётчика подвигов «бой, где наёмники ударили первыми» (Торвальд).
MERC_STRIKE_KEY = "mercenary_strike"


def mercenaries_struck(army: dict) -> bool:
    """Пошли ли наёмники в первую атаку в этом бою."""
    return (army or {}).get("mercenary", 0) > 0


def deed_progress(cfg: dict, wins: int = 0, win_battles: dict | None = None,
                  deeds: dict | None = None) -> int:
    """Сколько бойцов подвига уже набрано (не больше самого подвига).

    Метрика задаётся в конфиге витязя: `total_wins` (общие победы, Микула),
    `mercenary_strikes` (удары наёмников, Торвальд) или по умолчанию победы
    с его родом в рати.
    """
    metric = cfg.get("deed_metric", "win_slots")
    if metric == "total_wins":
        value = wins
    elif metric == "mercenary_strikes":
        value = (deeds or {}).get(MERC_STRIKE_KEY, 0)
    else:
        value = (win_battles or {}).get(cfg["slot"], 0)
    return min(cfg["deed"], int(value or 0))


def deed_earned(cfg: dict, wins: int = 0, win_battles: dict | None = None,
                deeds: dict | None = None) -> bool:
    """Выполнен ли подвиг витязя."""
    return deed_progress(cfg, wins, win_battles, deeds) >= cfg["deed"]


def heroes_participating(heroes: list, army: dict) -> list:
    """Коды витязей, чей род реально в рати (для ранения при поражении)."""
    return [h["code"] for h in heroes
            if h["code"] in HERO_BY_CODE and hero_goes(HERO_BY_CODE[h["code"]], army)]