ACHIEVEMENTS = [
    {
        "code": "pervaya_krov", "title": "Первая кровь", "desc": "Победа в первом походе на чужое городище",
        "check": lambda s, p, lv, ar, sc, es: s["wins"] >= 1,
    },
    {
        "code": "kladoiskatel", "title": "Кладоискатель", "desc": "10 экспедиций к курганам",
        "check": lambda s, p, lv, ar, sc, es: s["expeditions"] >= 10,
    },
    {
        "code": "bogach", "title": "Богач", "desc": "Сумма казны 10000",
        "check": lambda s, p, lv, ar, sc, es: (
            p["gold"] + p["wood"] + p["grain"] + p["stone"] + p["iron"] >= 10000
        ),
    },
    {
        "code": "voevoda", "title": "Воевода", "desc": "50 воинов в войске",
        "check": lambda s, p, lv, ar, sc, es: sum(ar.values()) >= 50,
    },
    {
        "code": "uchenyi", "title": "Учёный", "desc": "Изучить 10 знаний",
        "check": lambda s, p, lv, ar, sc, es: len(sc) >= 10,
    },
    {
        "code": "zemlevladelec", "title": "Землевладелец", "desc": "3 внешних владения",
        "check": lambda s, p, lv, ar, sc, es: es >= 3,
    },
    {
        "code": "stroitel", "title": "Строитель", "desc": "40 суммарных уровней зданий",
        "check": lambda s, p, lv, ar, sc, es: sum(d["level"] for d in lv.values()) >= 40,
    },
    {
        "code": "kollekcionar", "title": "Коллекционер", "desc": "10 артефактов",
        "check": lambda s, p, lv, ar, sc, es: sum(s["artefacts"].values()) >= 10,
    },
    {
        "code": "bratchinnik", "title": "Братчинник", "desc": "Членство в братчине",
        "check": lambda s, p, lv, ar, sc, es: s["clan_id"] is not None,
    },
    {
        "code": "boyarin", "title": "Боярская печать", "desc": "Собрать 18000 очков славы (чин Великого князя)",
        "check": lambda s, p, lv, ar, sc, es: s["rating"] >= 18000,
    },
    # --- Новые достижения ---
    {
        "code": "ohotnik", "title": "Охотник", "desc": "5 экспедиций к курганам",
        "check": lambda s, p, lv, ar, sc, es: s["expeditions"] >= 5,
    },
    {
        "code": "bogatey", "title": "Богатей", "desc": "Сумма казны 50000",
        "check": lambda s, p, lv, ar, sc, es: (
            p["gold"] + p["wood"] + p["grain"] + p["stone"] + p["iron"] >= 50000
        ),
    },
    {
        "code": "komandir", "title": "Командир", "desc": "200 воинов в войске",
        "check": lambda s, p, lv, ar, sc, es: sum(ar.values()) >= 200,
    },
    {
        "code": "mudrec", "title": "Мудрец", "desc": "500 очков науки",
        "check": lambda s, p, lv, ar, sc, es: p["science_points"] >= 500,
    },
    {
        "code": "perviy_zahvat", "title": "Первый захват", "desc": "Захватить первое владение",
        "check": lambda s, p, lv, ar, sc, es: es >= 1,
    },
    {
        "code": "zashitnik", "title": "Защитник", "desc": "100 воинов в гарнизонах",
        "check": lambda s, p, lv, ar, sc, es: s.get("garrison_total", 0) >= 100,
    },
    {
        "code": "torgovets", "title": "Торговец", "desc": "10 операций на рынке",
        "check": lambda s, p, lv, ar, sc, es: s.get("market_trades", 0) >= 10,
    },
    {
        "code": "voin", "title": "Воин", "desc": "10 побед в походах на соседей",
        "check": lambda s, p, lv, ar, sc, es: s["wins"] >= 10,
    },
    {
        "code": "iskatel", "title": "Искатель", "desc": "20 экспедиций к курганам",
        "check": lambda s, p, lv, ar, sc, es: s["expeditions"] >= 20,
    },
    {
        "code": "velikiy_knyaz", "title": "Великий князь", "desc": "Собрать 45000 очков славы",
        "check": lambda s, p, lv, ar, sc, es: s["rating"] >= 45000,
    },
    # --- Дальние рубежи ---
    {
        "code": "sotnik", "title": "Сотник", "desc": "50 побед в походах на соседей",
        "check": lambda s, p, lv, ar, sc, es: s["wins"] >= 50,
    },
    {
        "code": "geroy", "title": "Герой", "desc": "100 побед в походах на соседей",
        "check": lambda s, p, lv, ar, sc, es: s["wins"] >= 100,
    },
    {
        "code": "bolshaya_rat", "title": "Большая рать", "desc": "500 воинов в войске",
        "check": lambda s, p, lv, ar, sc, es: sum(ar.values()) >= 500,
    },
    {
        "code": "nesmetnaya_rat", "title": "Несметная рать", "desc": "1000 воинов в войске",
        "check": lambda s, p, lv, ar, sc, es: sum(ar.values()) >= 1000,
    },
    {
        "code": "knizhnik", "title": "Книжник", "desc": "1000 очков науки",
        "check": lambda s, p, lv, ar, sc, es: p["science_points"] >= 1000,
    },
    {
        "code": "krez", "title": "Крез", "desc": "Сумма казны 150000",
        "check": lambda s, p, lv, ar, sc, es: (
            p["gold"] + p["wood"] + p["grain"] + p["stone"] + p["iron"] >= 150000
        ),
    },
    {
        "code": "votchinnik", "title": "Вотчинник", "desc": "10 внешних владений",
        "check": lambda s, p, lv, ar, sc, es: es >= 10,
    },
    {
        "code": "letopisec_kurganov", "title": "Летописец курганов", "desc": "50 экспедиций к курганам",
        "check": lambda s, p, lv, ar, sc, es: s["expeditions"] >= 50,
    },
    {
        "code": "kupec", "title": "Купец", "desc": "100 операций на рынке",
        "check": lambda s, p, lv, ar, sc, es: s.get("market_trades", 0) >= 100,
    },
    {
        "code": "nepristupny", "title": "Неприступный", "desc": "500 воинов в гарнизонах",
        "check": lambda s, p, lv, ar, sc, es: s.get("garrison_total", 0) >= 500,
    },
]
