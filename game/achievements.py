# -*- coding: utf-8 -*-
"""Достижения игрока: условие, живой прогресс и общий сбор успехов.

Каждое достижение — одно число, к которому игрок идёт (`value` и `need`), и
фраза, которой это число зовётся (`unit`). Так экран может сказать не только
«выполнено/нет», но и «38/50 побед над соседями» — а это и есть ответ на
вопрос «как оно работает». Немногие достижения не про число (членство в
братчине) держат свой `check`.

Проверка одна на всех: `achievement_earned` зовёт и тик (выдача), и экраны
(прогресс), поэтому показанное и выданное не расходятся.
"""
import db


def _a(code, title, desc, unit, need, value=None, check=None):
    """Строка таблицы: код, имя, описание, мера, порог, счётчик или своя проверка."""
    return {"code": code, "title": title, "desc": desc, "unit": unit,
            "need": need, "value": value, "check": check}


# Победы считаются только над соседями — живыми городами и их ратями в поле
# (поход, оборона, сбор, встреча, перехват). Набег ватаги и курганы — не
# соседи: у них свои счётчики (expeditions).
WINS = lambda s, p, lv, ar, sc, es: s.get("wins", 0)  # noqa: E731
CASH = lambda s, p, lv, ar, sc, es: (  # noqa: E731
    (p["gold"] or 0) + (p["wood"] or 0) + (p["grain"] or 0)
    + (p["stone"] or 0) + (p["iron"] or 0))
HOST = lambda s, p, lv, ar, sc, es: sum(ar.values())  # noqa: E731
BUILD_LEVELS = lambda s, p, lv, ar, sc, es: sum(d["level"] for d in lv.values())  # noqa: E731

ACHIEVEMENTS = [
    _a("pervaya_krov", "Первая кровь", "первая победа над соседом",
       "победа над соседом", 1, WINS),
    _a("kladoiskatel", "Кладоискатель", "10 экспедиций к курганам",
       "экспедиций к курганам", 10, lambda s, p, lv, ar, sc, es: s.get("expeditions", 0)),
    _a("bogach", "Богач", "10 000 добра в казне",
       "добра в казне", 10000, CASH),
    _a("voevoda", "Воевода", "50 воинов в войске", "воинов в войске", 50, HOST),
    _a("uchenyi", "Учёный", "10 изученных знаний",
       "изученных знаний", 10, lambda s, p, lv, ar, sc, es: len(sc)),
    _a("zemlevladelec", "Землевладелец", "3 внешних владения",
       "внешних владений", 3, lambda s, p, lv, ar, sc, es: es),
    _a("stroitel", "Строитель", "40 уровней зданий",
       "уровней зданий", 40, BUILD_LEVELS),
    _a("kollekcionar", "Коллекционер", "10 артефактов",
       "артефактов", 10, lambda s, p, lv, ar, sc, es: sum((s.get("artefacts") or {}).values())),
    _a("bratchinnik", "Братчинник", "членство в братчине", None, None,
       check=lambda s, p, lv, ar, sc, es: s.get("clan_id") is not None),
    _a("boyarin", "Боярская печать", "18 000 очков славы",
       "очков славы", 18000, lambda s, p, lv, ar, sc, es: s.get("rating", 0)),
    # --- Новые достижения ---
    _a("ohotnik", "Охотник", "5 экспедиций к курганам",
       "экспедиций к курганам", 5, lambda s, p, lv, ar, sc, es: s.get("expeditions", 0)),
    _a("bogatey", "Богатей", "50 000 добра в казне",
       "добра в казне", 50000, CASH),
    _a("komandir", "Командир", "200 воинов в войске", "воинов в войске", 200, HOST),
    _a("mudrec", "Мудрец", "500 очков науки",
       "очков науки", 500, lambda s, p, lv, ar, sc, es: p["science_points"] or 0),
    _a("perviy_zahvat", "Первый захват", "первое внешнее владение",
       "внешнее владение", 1, lambda s, p, lv, ar, sc, es: es),
    _a("zashitnik", "Защитник", "100 воинов в гарнизонах",
       "воинов в гарнизонах", 100, lambda s, p, lv, ar, sc, es: s.get("garrison_total", 0)),
    _a("torgovets", "Торговец", "10 сделок на рынке",
       "сделок на рынке", 10, lambda s, p, lv, ar, sc, es: s.get("market_trades", 0)),
    _a("voin", "Воин", "10 побед над соседями", "побед над соседями", 10, WINS),
    _a("iskatel", "Искатель", "20 экспедиций к курганам",
       "экспедиций к курганам", 20, lambda s, p, lv, ar, sc, es: s.get("expeditions", 0)),
    _a("velikiy_knyaz", "Великий князь", "45 000 очков славы",
       "очков славы", 45000, lambda s, p, lv, ar, sc, es: s.get("rating", 0)),
    # --- Дальние рубежи ---
    _a("sotnik", "Сотник", "50 побед над соседями", "побед над соседями", 50, WINS),
    _a("geroy", "Герой", "100 побед над соседями", "побед над соседями", 100, WINS),
    _a("bolshaya_rat", "Большая рать", "500 воинов в войске",
       "воинов в войске", 500, HOST),
    _a("nesmetnaya_rat", "Несметная рать", "1000 воинов в войске",
       "воинов в войске", 1000, HOST),
    _a("knizhnik", "Книжник", "1000 очков науки",
       "очков науки", 1000, lambda s, p, lv, ar, sc, es: p["science_points"] or 0),
    _a("krez", "Крез", "150 000 добра в казне", "добра в казне", 150000, CASH),
    _a("votchinnik", "Вотчинник", "10 внешних владений",
       "внешних владений", 10, lambda s, p, lv, ar, sc, es: es),
    _a("letopisec_kurganov", "Летописец курганов", "50 экспедиций к курганам",
       "экспедиций к курганам", 50, lambda s, p, lv, ar, sc, es: s.get("expeditions", 0)),
    _a("kupec", "Купец", "100 сделок на рынке",
       "сделок на рынке", 100, lambda s, p, lv, ar, sc, es: s.get("market_trades", 0)),
    _a("nepristupny", "Неприступный", "500 воинов в гарнизонах",
       "воинов в гарнизонах", 500, lambda s, p, lv, ar, sc, es: s.get("garrison_total", 0)),
]


def achievement_value(a: dict, stats, player, levels, army, sciences, estates):
    """Сколько набрано по этому достижению (None — достижение не про число)."""
    value = a.get("value")
    if value is None:
        return None
    return int(value(stats, player, levels, army, sciences, estates) or 0)


def achievement_earned(a: dict, stats, player, levels, army, sciences, estates) -> bool:
    """Выполнено ли достижение — одним порядком и в тике, и на экране."""
    check = a.get("check")
    if check is not None:
        return bool(check(stats, player, levels, army, sciences, estates))
    current = achievement_value(a, stats, player, levels, army, sciences, estates)
    return current is not None and current >= int(a["need"])


def progress_text(a: dict, stats, player, levels, army, sciences, estates) -> str:
    """Строка прогресса для невыполненного достижения: «38/50 побед над соседями».

    Не про число — отдаём само описание: игроку всё равно надо знать условие.
    """
    current = achievement_value(a, stats, player, levels, army, sciences, estates)
    if current is None:
        return a["desc"]
    need = int(a["need"])
    unit = a.get("unit") or ""
    return "{}/{} {}".format(min(current, need), need, unit).strip()


async def gather_stats(player, levels, army, sciences, estates) -> dict:
    """Успехи игрока для достижений и знамён — один сбор на тик и оба экрана.

    Раньше экран знамён собирал свою урезанную копию (без артефактов и ранга
    владений), а экран достижений не собирал вовсе: игрок видел то «3/10», то
    пустое условие. Теперь источник один.
    """
    from game.ranks import compute_rating
    estates = estates or []
    # Игрок приходит и словарём, и строкой базы (aiosqlite.Row) — приводим сразу.
    row = dict(player) if player is not None and hasattr(player, "keys") else dict(player or {})
    member = await db.get_member_clan(row["vk_id"])
    garrisons = await db.get_own_garrisons(row["vk_id"])
    return {
        "wins": row.get("wins", 0) or 0,
        "expeditions": row.get("expeditions_done", 0) or 0,
        "artefacts": await db.get_artefacts(row["vk_id"]),
        "clan_id": member["id"] if member else None,
        "rating": compute_rating(row, levels, sciences, estates),
        "garrison_total": sum(sum((g.get("army") or {}).values()) for g in garrisons),
        "market_trades": row.get("market_trades", 0) or 0,
    }
