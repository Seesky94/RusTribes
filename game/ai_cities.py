# -*- coding: utf-8 -*-
"""AI-города: живые соседи, у которых нет человека.

Отдельная таблица (``ai_cities``), поэтому:
- в клетке AI-города нет города игрока — атака в неё резолвится, как
  по пустой клетке (ничего не лутается, жители не уходят в полон);
- AI-город не получает уведомлений (нет vk_id) — он просто растёт:
  доход по часам и постепенный подъём уровня за добро.

Это фон карты, а не противник: у AI нет армии и походов, но его
клетки на карте — настоящие города, и их видно всем.
"""

import random
import time

import db

from game.worldmap import SIZE

AI_CITY_COUNT = 6
AI_MAX_LEVEL = 10

# Сколько AI-городов в мире: мало, чтобы не мешать картам, но достаточно,
# чтобы мир читался заселённым.
NAMES = (
    "Светлогор", "Растенск", "Острожск", "Дубовск", "Боровинск",
    "Верхнереченск", "Ряборск", "Землянск", "Вышегородск", "Тихий Мост",
    "Каменогорск", "Клинецк", "Славск", "Перемышь", "Ольшанск",
    "Велереченск", "Селище", "Дикий Луг", "Витолдск", "Лукьяновецк",
    "Малеевка", "Сидориха", "Козлицкий Брод", "Новый Торжок",
)
NATIONS = ("Вятичи", "Древляне", "Радимичи", "Кривичи", "Северяне", "Дулибы")


def level_income(level: int) -> dict:
    """Доход AI-города за час на своём уровне."""
    mul = 1.0 + 0.35 * (int(level) - 1)
    return {
        "wood": int(round(80 * mul)),
        "grain": int(round(120 * mul)),
        "stone": int(round(50 * mul)),
        "iron": int(round(30 * mul)),
        "gold": int(round(80 * mul)),
    }


def level_cost(level: int) -> dict:
    """Добро, нужное для подъёма с уровня ``level`` на следующий."""
    n = int(level) ** 2
    return {"wood": 4000 * n, "grain": 6000 * n, "stone": 2500 * n,
            "iron": 1500 * n, "gold": 2500 * n}


def candidate_cell(rng: random.Random, occupied: set,
                   players: list, need_dist: int, edge: int = None):
    """Случайная клетка на краях мира, подальше от городов игроков.

    AI-города держатся друг от друга на 30 клеток (их влияние не
    пересекается), а от живых городов — на ``need_dist`` (в живых
    миралах стартовые дистанции недостижимы: игроки разошлись по
    всему миру, поэтому порог снижен до 30/20/10). ``edge`` задаёт
    сторону, чтобы шесть городов не встали кучей на одном краю.
    """
    for _ in range(400):
        if edge is None:
            edge = rng.randrange(4)
        y = rng.randrange(SIZE)
        if edge == 0:
            x = rng.randrange(10, 41)
        elif edge == 1:
            x = rng.randrange(SIZE - 41, SIZE - 10)
        elif edge == 2:
            x = rng.randrange(10, SIZE - 10)
            y = rng.randrange(6, 29)
        else:
            x = rng.randrange(10, SIZE - 10)
            y = rng.randrange(SIZE - 28, SIZE - 6)
        if (x, y) in occupied:
            continue
        ok = all(((x - ox) ** 2 + (y - oy) ** 2) ** 0.5 >= need_dist
                 for ox, oy in players)
        if ok:
            return x, y
    return None


async def seed_cities(cities: list, occupied: set, now: int,
                      rng: random.Random | None = None) -> int:
    rng = rng or random.Random(int(time.time()))
    players = list((await db.get_all_city_coords()).values())
    created = 0
    while len(cities) + created < AI_CITY_COUNT:
        idx = len(cities) + created
        placed = False
        edge = idx % 4
        for need_dist in (30, 20, 10):
            cell = candidate_cell(rng, occupied, players, need_dist, edge=edge)
            if cell:
                name = NAMES[idx % len(NAMES)]
                nation = NATIONS[idx % len(NATIONS)]
                city_id = await db.create_ai_city(name, nation, cell[0], cell[1], now)
                occupied.add((cell[0], cell[1]))
                cities.append({"id": city_id, "map_x": cell[0], "map_y": cell[1]})
                placed = True
                break
        if not placed:
            break
    return created


async def age_cities(cities: list, now: int) -> None:
    for city in cities:
        last = int(city.get("income_at") or now)
        delta_h = max(0.0, (now - last) / 3600.0)
        if delta_h <= 0:
            continue
        level = int(city.get("level") or 1)
        amounts = {k: int(city.get(k) or 0) for k in
                   ("gold", "wood", "grain", "stone", "iron")}
        inc = level_income(level)
        for key in amounts:
            amounts[key] += int(inc[key] * delta_h)
        # Подъём уровня — постфактум, от остатка сразу после притока.
        while level < AI_MAX_LEVEL:
            cost = level_cost(level)
            if all(amounts[k] >= cost[k] for k in cost):
                for k in cost:
                    amounts[k] -= cost[k]
                level += 1
            else:
                break
        await db.bump_ai_city(city["id"], level, amounts, now)


async def sweep_ai(now: int) -> None:
    """Один проход ИИ: посеять недостающие города и прорастить имеющиеся."""
    cities = await db.get_all_ai_cities()
    occupied = await db.get_occupied_world_cells()
    await seed_cities(cities, occupied, now)
    cities = await db.get_all_ai_cities()
    await age_cities(cities, now)
