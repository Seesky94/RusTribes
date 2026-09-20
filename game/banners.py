"""Знамёна рати: коллекционные стяги с небольшими постоянными бонусами.

Знамёна даются за подвиги и висят в «Знамени рати». Бонусы складываются
и применяются к атаке, обороне, очкам науки и добыче.

У каждого знамени есть `stat` (по какой мере считается), `need` (сколько надо)
и `unit` (как эта мера зовётся игроку) — экран показывает «38/50 побед над
соседями», а не голое «38/50», из которого не понять, чего ждать.
"""

BANNERS = [
    {"code": "pervaya", "title": "Первый стяг", "desc": "первая победа над соседом",
     "stat": "wins", "need": 1, "unit": "победа над соседом",
     "bonus": {"attack": 0.03}},
    # Код остался `sotnya` — в базе он уже выдан кому надо; имя же перестало
    # обещать сотню побед при условии в пятьдесят (19.09).
    {"code": "sotnya", "title": "Стяг воеводы", "desc": "50 побед над соседями",
     "stat": "wins", "need": 50, "unit": "побед над соседями",
     "bonus": {"attack": 0.05}},
    {"code": "kladoiskatel", "title": "Кладоискатель", "desc": "первая экспедиция к кургану",
     "stat": "expeditions", "need": 1, "unit": "экспедиция к кургану",
     "bonus": {"production": 0.05}},
    {"code": "letopisec", "title": "Летописец", "desc": "20 экспедиций к курганам",
     "stat": "expeditions", "need": 20, "unit": "экспедиций к курганам",
     "bonus": {"science": 0.08}},
    {"code": "votchinnik", "title": "Вотчинник", "desc": "первое внешнее владение",
     "stat": "estates", "need": 1, "unit": "внешнее владение",
     "bonus": {"production": 0.05}},
    {"code": "barin", "title": "Барин", "desc": "10 внешних владений",
     "stat": "estates", "need": 10, "unit": "внешних владений",
     "bonus": {"production": 0.10}},
    {"code": "kupec", "title": "Купец", "desc": "10 сделок на рынке",
     "stat": "market_trades", "need": 10, "unit": "сделок на рынке",
     "bonus": {"production": 0.05}},
    {"code": "skupchik", "title": "Скупщик", "desc": "100 сделок на рынке",
     "stat": "market_trades", "need": 100, "unit": "сделок на рынке",
     "bonus": {"production": 0.10}},
    {"code": "strazh", "title": "Страж", "desc": "100 воинов в гарнизонах",
     "stat": "garrison_total", "need": 100, "unit": "воинов в гарнизонах",
     "bonus": {"defense": 0.05}},
    {"code": "knyaz", "title": "Княжий стяг", "desc": "чин Князя",
     "stat": "rating", "need": 9000, "unit": "очков славы",
     "bonus": {"attack": 0.05, "defense": 0.05}},
    {"code": "ordy", "title": "Знамя Орды", "desc": "сразить Архикурган",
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
