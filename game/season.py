from datetime import datetime

SEASONS = {
    "winter": {"name": "Зима", "emoji": "❄", "months": (12, 1, 2),
               "mults": {"grain": 0.75, "iron": 1.10}},
    "spring": {"name": "Весна", "emoji": "🌱", "months": (3, 4, 5),
               "mults": {"grain": 1.15}},
    "summer": {"name": "Лето", "emoji": "☀", "months": (6, 7, 8),
               "mults": {"grain": 1.05, "wood": 1.05}},
    "autumn": {"name": "Осень", "emoji": "🍂", "months": (9, 10, 11),
               "mults": {"wood": 1.10, "stone": 1.05}},
}


def current_season_key() -> str:
    month = datetime.now().month
    for key, data in SEASONS.items():
        if month in data["months"]:
            return key
    return "summer"


def season_multipliers() -> dict:
    return SEASONS[current_season_key()]["mults"]


def resource_multiplier(res: str) -> float:
    return season_multipliers().get(res, 1.0)


def march_multiplier() -> float:
    """Зимой походы идут медленнее (+15% ко времени пути)."""
    return 1.15 if current_season_key() == "winter" else 1.0


def describe() -> str:
    s = SEASONS[current_season_key()]
    ru = {"grain": "еда", "wood": "дерево", "stone": "камень",
          "iron": "железо", "gold": "золото", "silver": "серебро"}
    parts = [f"{ru.get(r, r)} ×{m}" for r, m in s["mults"].items()]
    return f"{s['emoji']} {s['name']} ({', '.join(parts)})"
