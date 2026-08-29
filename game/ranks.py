from game.buildings import BUILDINGS
from game.sciences import SCIENCES
from game.units import UNIT_BY_CODE

# Звания игрока: от первого дружинника до правителя державы.
TITLES = [
    ("Дружинник", 0),
    ("Воевода", 1500),
    ("Княжич", 4000),
    ("Князь", 9000),
    ("Великий князь", 18000),
]

SCIENCE_RATING = 600
SILVER_RATING = 20


def _building_cost_sum(b) -> int:
    return sum(b.base_cost.values())


def compute_rating(player, levels: dict, learned: set) -> int:
    """Рейтинг славы: застройка, знания и серебро.

    Армия сознательно не учитывается: войско постоянно уходит в походы,
    гарнизоны и экспедиции, и рейтинг не должен «проседать», когда воины
    покидают город.
    """
    rating = 0
    for b in BUILDINGS:
        lvl = levels.get(b.code, {}).get("level", 0)
        rating += _building_cost_sum(b) * 0.5 * lvl
    rating += len(learned) * SCIENCE_RATING
    rating += player["silver"] * SILVER_RATING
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
