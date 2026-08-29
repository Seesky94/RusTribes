import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import worldmap


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "scouts"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    # Изоляция: тест работает в своей временной базе, а не в боевой.
    import os
    import tempfile
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_map.db")
    await db.init_db()

    t1 = worldmap.terrain_at(10, 10)
    assert all(t1 == worldmap.terrain_at(10, 10) for _ in range(5))
    print(f"1. терран детерминирован: (10;10) = {t1}")

    kinds = {worldmap.terrain_at(x, y) for x in range(0, 200, 3) for y in range(0, 200, 7)}
    print(f"2. разнообразие мира: {len(kinds)} типов на выборке: {''.join(sorted(kinds))}")
    assert len(kinds) >= 4

    out = worldmap.render_viewport(100, 100, {(103, 98): True}, home_xy=(97, 102), marker_xy=(104, 104))
    lines = out.split("\n")
    assert len(lines) == 12, len(lines)
    assert "┌" in lines[0] and "└" in lines[-1]
    rows = [ln for ln in lines[1:-1]]
    assert all(len(ln) == 2 + 10 for ln in rows), [len(ln) for ln in rows]
    assert worldmap.HOME_MARK in out
    assert worldmap.CITY_MARK in out
    assert worldmap.TARGET_MARK in out
    print("3. вьюпорт 10x10 в рамке с домом/чужим городом/целью отрисован")

    occupied = [(50, 50)]
    x, y = worldmap.random_free_coords(occupied)
    assert worldmap.distance(x, y, 50, 50) >= 6
    print(f"4. свободные координаты: ({x};{y}), дистанция от (50;50) = {worldmap.distance(x, y, 50, 50)}")

    vk1, vk2 = 999006, 999007
    await reset([vk1, vk2])
    await db.create_player(vk1, "А", "polyane")
    await db.create_player(vk2, "Б", "pechenegs")
    c1 = await db.get_all_city_coords()
    await db.set_coords(vk1, 30, 40)
    await db.set_coords(vk2, 33, 43)
    rows = await db.get_cities_in_area(25, 35, 35, 48)
    assert len(rows) == 2, rows
    city = await db.get_city_at(33, 43)
    assert city["name"] == "Б"
    print("5. поиск городов по области: ок")

    army = {"flying": 2}
    for slot, cnt in army.items():
        await db.add_army(vk1, slot, cnt)
    dist = worldmap.distance(30, 40, 60, 80)
    dur = worldmap.scout_duration(dist)
    await db.start_scout(vk1, 60, 80, int(time.time()) + dur)
    early = await db.finish_scouts_due(int(time.time()))
    assert early == []
    done = await db.finish_scouts_due(int(time.time()) + dur + 1)
    assert done == [(vk1, 60, 80)], done
    print(f"6. разведка: дистанция {dist}, время {dur}с, миссия завершена")

    await reset([vk1, vk2])
    print("\nТЕСТЫ КАРТЫ ПРОЙДЕНЫ")


asyncio.run(main())
