import asyncio
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
import db
from game import tick
from game.buildings import (
    BUILDING_BY_CODE,
    build_time_sec,
    cost_for,
    prod_for,
    storage_cap,
)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_economy.db")
    await db.init_db()
    vk = 999001

    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()

    await db.create_player(vk, "Тест", "slovene")
    p = await db.get_player(vk)
    print("1. создан:", p["name"], p["nation"], "| wood:", p["wood"])

    levels = await db.get_levels(vk)
    assert levels["gorodishe"]["level"] == 1 and levels["izby"]["level"] == 1
    assert levels["dvor_drovoseka"]["level"] == 0
    print("2. уровни по умолчанию: ок")

    b = BUILDING_BY_CODE["dvor_drovoseka"]
    cost = cost_for(b, 1)
    dur = build_time_sec(b, 1)
    ok = await db.spend_resources(vk, cost)
    assert ok, "не хватило на стройку"
    await db.start_construction(vk, b.code, 1, int(time.time()) + dur)
    p = await db.get_player(vk)
    print(f"3. стройка начата: потрачено {cost}, осталось wood={p['wood']}, время={dur}с")

    early = await db.finish_constructions(vk, int(time.time()) - 1)
    assert early == [], "стройка завершилась раньше срока"
    print("4. досрочного завершения нет: ок")

    done = await db.finish_constructions(vk, int(time.time()) + dur + 1)
    assert done == ["dvor_drovoseka"], done
    levels = await db.get_levels(vk)
    assert levels["dvor_drovoseka"]["level"] == 1
    print("5. стройка завершена:", done)

    past = int(time.time()) - 3600
    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick=? WHERE vk_id=?", (past, vk))
        await d.commit()
    p = await db.get_player(vk)
    before_wood = p["wood"]
    fresh, _ = await tick.collect(p)
    expected = round(prod_for(b, 1, "slovene"))
    gain = fresh["wood"] - before_wood
    print(f"6. тик за час: wood {before_wood} -> {fresh['wood']} (+{gain}), ожидалось ~{expected}")
    # Добыча идёт с бонусами погоды/биома (лето ×1.05 к дереву и т.п.),
    # поэтому проверяем диапазон, а не точное равенство: главное, что ресурс
    # приходит примерно за час и не теряется на округлении.
    assert expected - 2 <= gain <= expected * 1.3 + 2, (expected, gain)

    cap = storage_cap(levels["kleti"]["level"])
    print("7. лимит амбаров:", cap)
    assert cap == 5000 + 8500 * levels["kleti"]["level"]

    # 8. Высокие уровни смягчены: 10-й уровень дровосека не стоит как целый город,
    # но каждый следующий уровень дороже и дольше предыдущего.
    b10 = BUILDING_BY_CODE["dvor_drovoseka"]
    assert b10.max_level == 10, b10.max_level
    cost10 = cost_for(b10, 10)
    time10 = build_time_sec(b10, 10)
    print(f"8. дровосек 10 ур: {cost10}, время {time10}с")
    assert cost10["wood"] < 3500, cost10
    # Верхние уровни — в разы дольше: 10-й уровень — десятки часов, а не минуты.
    assert 12 * 3600 < time10 < 7 * 86400, time10
    for lvl in range(2, 11):
        assert cost_for(b10, lvl - 1)["wood"] <= cost_for(b10, lvl)["wood"]
        assert build_time_sec(b10, lvl - 1) <= build_time_sec(b10, lvl)

    # 9. Население кормит войско: каждый житель растит долю еды, Мельница усиливает.
    levels = await db.get_levels(vk)
    pop = tick.population(levels)
    food = tick.pop_food_per_hour(levels)
    print(f"9. население {pop}, еда от населения {food}/ч")
    assert food > 0, "население должно производить еду"
    assert abs(food - round(pop * config.POP_FOOD_PER_HOUR, 1)) < 0.05

    # 9a. Пашни напрямую повышают еду от населения (множитель поверх Мельницы).
    import aiosqlite as _aio
    async with _aio.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO buildings (vk_id, code, level) VALUES (?, 'pashni', ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET level = excluded.level",
            (vk, 10),
        )
        await d.commit()
    levels10 = await db.get_levels(vk)
    food10 = tick.pop_food_per_hour(levels10)
    expected10 = round(pop * config.POP_FOOD_PER_HOUR
                       * (1 + 10 * config.POP_FOOD_PASHNI_BONUS), 1)
    print(f"9a. Пашни 10 ур: еда от населения {food} -> {food10}/ч")
    assert abs(food10 - expected10) < 0.05, (food10, expected10)
    assert food10 > food * 2, "10 ур Пашен должны заметно поднять урожай"
    async with _aio.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buildings WHERE vk_id=? AND code='pashni'", (vk,))
        await d.commit()
    await db.save_resources(vk, {"gold": 100, "wood": 100, "grain": 0,
                                 "stone": 100, "iron": 100})
    past = int(time.time()) - 3600
    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET grain=0, last_tick=? WHERE vk_id=?", (past, vk))
        await d.commit()
    p = await db.get_player(vk)
    fresh, ev = await tick.collect(p)
    debt = fresh["population_debt"] or 0
    print(f"10. нехватка еды: долг населения {debt}, еда {fresh['grain']}, событие hunger={ev.get('hunger')}")
    assert debt == 0, "голод больше не выгоняет жителей"
    assert fresh["grain"] >= 0, "еда не уходит в минус"
    assert ev.get("hunger") is not True

    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())

