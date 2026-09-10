"""Знамёна рати: коллекционные стяги с небольшими постоянными бонусами.

Знамёна даются за подвиги и висят в «Знамени рати». Бонусы складываются
и применяются к атаке, обороне, очкам науки и добыче.
"""

BANNERS = [
    {"code": "pervaya", "title": "Первый стяг", "desc": "Победа в первом походе на чужое городище",
     "stat": "wins", "need": 1, "bonus": {"attack": 0.03}},
    {"code": "sotnya", "title": "Сотня", "desc": "50 побед в походах на соседей",
     "stat": "wins", "need": 50, "bonus": {"attack": 0.05}},
    {"code": "kladoiskatel", "title": "Кладоискатель", "desc": "Первая экспедиция к кургану",
     "stat": "expeditions", "need": 1, "bonus": {"production": 0.05}},
    {"code": "letopisec", "title": "Летописец", "desc": "20 экспедиций к курганам",
     "stat": "expeditions", "need": 20, "bonus": {"science": 0.08}},
    {"code": "votchinnik", "title": "Вотчинник", "desc": "Первое внешнее владение",
     "stat": "estates", "need": 1, "bonus": {"production": 0.05}},
    {"code": "barin", "title": "Барин", "desc": "10 внешних владений",
     "stat": "estates", "need": 10, "bonus": {"production": 0.10}},
    {"code": "kupec", "title": "Купец", "desc": "10 операций на рынке",
     "stat": "market_trades", "need": 10, "bonus": {"production": 0.05}},
    {"code": "skupchik", "title": "Скупщик", "desc": "100 операций на рынке",
     "stat": "market_trades", "need": 100, "bonus": {"production": 0.10}},
    {"code": "strazh", "title": "Страж", "desc": "100 воинов в гарнизонах",
     "stat": "garrison_total", "need": 100, "bonus": {"defense": 0.05}},
    {"code": "knyaz", "title": "Княжий стяг", "desc": "Достичь чина Князя",
     "stat": "rating", "need": 9000, "bonus": {"attack": 0.05, "defense": 0.05}},
    {"code": "ordy", "title": "Знамя Орды", "desc": "Сразить Архикурган",
     "bonus": {"attack": 0.10}},
]

BANNER_BY_CODE = {b["code"]: b for b in BANNERS}


def banner_earned(banner: dict, stats: dict, estates_count: int) -> bool:
    """Выполнено ли условие знамени по текущим успехам игрока."""
    if banner.get("stat") == "estates":
        return estates_count >= (banner.get("need") or 1)
    return stats.get(banner.get("stat"), 0) >= (banner.get("need") or 1)


def banner_effects(codes) -> dict:
    """Суммарные множители от всех знамён: {атака, оборона, наука, добыча}."""
    eff = {"attack": 0.0, "defense": 0.0, "science": 0.0, "production": 0.0}
    for c in codes:
        b = BANNER_BY_CODE.get(c)
        if not b:
            continue
        for key, val in b.get("bonus", {}).items():
            eff[key] += val
    return {
        "attack": 1 + eff["attack"],
        "defense": 1 + eff["defense"],
        "science": 1 + eff["science"],
        "production": 1 + eff["production"],
    }