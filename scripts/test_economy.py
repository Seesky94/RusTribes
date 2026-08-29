import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
    assert gain == expected

    cap = storage_cap(levels["kleti"]["level"])
    print("7. лимит амбаров:", cap)
    assert cap == 3000 + 2500 * levels["kleti"]["level"]

    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
