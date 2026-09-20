from game.buildings import BUILDINGS
from game.estates import TYPE_BY_CODE

# Звания игрока: от первого дружинника до правителя державы.
TITLES = [
    ("Дружинник", 0),
    ("Воевода", 1500),
    ("Княжич", 4000),
    ("Князь", 9000),
    ("Великий князь", 18000),
]

SCIENCE_RATING = 600

# Серебро в славе считается по ДОБЫТОМУ за всю службу (players.silver_earned), а
# не по остатку в казне: остаток мерил не развитие, а бережливость — топ списка
# занимал тот, кто просто копил, и любой свиток или выкуп витязя ронял его славу.
# Вес небольшой: знак серебра — очко.
SILVER_RATING = 1

# Внешние владения — то, за что идут драки: каждое даёт славу по своему тиру.
ESTATE_RATING_BY_TIER = {1: 250, 2: 600, 3: 1050}
# Серебряный промысел — редкость на всю карту (пять на весь мир), потому его
# владение и весит втрое против обычной делянки того же тира.
SILVER_ESTATE_MULT = 3


def _building_cost_sum(b) -> int:
    return sum(b.base_cost.values())


def _field(row, name, default=0):
    """Поле ряда как из словаря, так и из sqlite3.Row."""
    try:
        value = row[name]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def estate_rating(estates) -> int:
    """Слава за внешние владения: тир владения, а серебряный промысел — втрое."""
    total = 0
    for e in estates or []:
        tier = max(1, min(3, int(_field(e, "tier", 1) or 1)))
        worth = ESTATE_RATING_BY_TIER.get(tier, ESTATE_RATING_BY_TIER[1])
        kind = _field(e, "type", None)
        typ = TYPE_BY_CODE.get(kind) if kind else None
        if typ is not None and typ.resource == "silver":
            worth *= SILVER_ESTATE_MULT
        total += worth
    return total


def compute_rating(player, levels: dict, learned: set, estates=None) -> int:
    """Рейтинг славы: застройка, знания, добытое серебро и внешние владения.

    Армия сознательно не учитывается: войско постоянно уходит в походы,
    гарнизоны и экспедиции, и рейтинг не должен «проседать», когда воины
    покидают город.
    """
    rating = 0
    for b in BUILDINGS:
        lvl = levels.get(b.code, {}).get("level", 0)
        rating += _building_cost_sum(b) * 0.5 * lvl
    rating += len(learned) * SCIENCE_RATING
    rating += _field(player, "silver_earned") * SILVER_RATING
    rating += estate_rating(estates)
    return int(rating)


def title_for(rating: int) -> str:
    current = TITLES[0][0]
    for name, threshold in TITLES:
        if rating >= threshold:
            current = name
    return current


def progress_line(rating: int) -> str:
    current_name, current_thr = TITLES[0]
    next_tuple = None
    for name, thr in TITLES:
        if rating >= thr:
            current_name, current_thr = name, thr
        elif next_tuple is None:
            next_tuple = (name, thr)
    if next_tuple is None:
        return f"{current_name} — высший чин"
    nname, nthr = next_tuple
    left = max(0, nthr - rating)
    pct = min(100, int(100 * (rating - current_thr) / max(1, nthr - current_thr)))
    return f"{current_name} → {nname}: {left} очков ({pct}%)"
