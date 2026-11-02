"""События на карте: деревни, засады, капища и залежи.

Это не лагеря ватаги: у каждого своя дорога. Деревню и засаду берут ратью,
капище даёт выбор дара, залежь вывозят по грузоподъёмности отряда.
"""

from dataclasses import dataclass
import random


@dataclass(frozen=True)
class SiteType:
    code: str
    title: str
    icon: str
    action: str
    action_title: str
    weight: int


SITE_TYPES = {
    "village": SiteType("village", "Деревня", "🏘", "raid",
                        "Разорить деревню", 4),
    "ambush": SiteType("ambush", "Засада", "🌫", "clear",
                       "Обезвредить засаду", 3),
    "shrine": SiteType("shrine", "Забытое капище", "🕯", "science",
                       "Взять знание", 2),
    "deposit": SiteType("deposit", "Залежь", "💎", "mine",
                        "Добыть", 3),
}

SITE_BUDGET = 24
SITE_EXPIRE_MIN = 48 * 3600
SITE_EXPIRE_MAX = 96 * 3600


def site_type(code: str) -> SiteType:
    return SITE_TYPES.get(code, SITE_TYPES["village"])


def pick_site_type() -> SiteType:
    kinds = list(SITE_TYPES.values())
    return random.choices(kinds, weights=[s.weight for s in kinds])[0]


def site_guards(kind: str, scale: int = 1) -> int:
    """Сила охраны: у капища и залежи её нет."""
    scale = max(1, int(scale))
    if kind == "village":
        return random.randint(60, 120) * scale
    if kind == "ambush":
        return random.randint(90, 160) * scale
    return 0


def site_loot(kind: str, scale: int = 1) -> dict:
    """Что лежит на месте: у капища казна своя — наука и золото."""
    scale = max(1, int(scale))
    if kind == "village":
        return {"grain": random.randint(120, 220) * scale,
                "wood": random.randint(60, 120) * scale}
    if kind == "ambush":
        return {"gold": random.randint(150, 260) * scale,
                "iron": random.randint(30, 70) * scale}
    if kind == "deposit":
        return {"iron": random.randint(120, 220) * scale,
                "gold": random.randint(80, 160) * scale}
    return {}


def site_science(scale: int = 1) -> int:
    return random.randint(15, 30)


def site_gold(scale: int = 1) -> int:
    return random.randint(200, 400) * max(1, int(scale))


def site_expires_at(now: int) -> int:
    return int(now) + random.randint(SITE_EXPIRE_MIN, SITE_EXPIRE_MAX)
