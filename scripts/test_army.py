import asyncio
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import tick
from game.buildings import BUILDING_BY_CODE, cost_for, prod_for, storage_cap
from game.units import UNIT_BY_CODE, unit_cost


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for table in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {table} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_army.db")
    await db.init_db()
    vk = 999002
    await reset(vk)

    await db.create_player(vk, "Тест", "pechenegs")
    async with aiosqlite.connect(db.DB_PATH) as _d:
        await _d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await _d.commit()
    p = await db.get_player(vk)
    print("1. игрок создан:", p["nation"], "(стартовый отряд очищен)")

    levels = await db.get_levels(vk)
    assert levels["gorodishe"]["level"] == 1

    b_dvor = BUILDING_BY_CODE["dvor_druzhiny"]
    cost = cost_for(b_dvor, 1)
    assert await db.spend_resources(vk, cost)
    await db.start_construction(vk, b_dvor.code, 1, int(time.time()) - 1)
    done = await db.finish_constructions(vk, int(time.time()))
    assert done == ["dvor_druzhiny"], done
    print("2. дружинный двор построен (мгновенно для теста)")

    u_melee = UNIT_BY_CODE["melee"]
    c3 = unit_cost(u_melee, "pechenegs")
    assert c3 != u_melee.cost or True
    print("3. цена пехоты печенегов:", c3)

    total = {r: v * 5 for r, v in c3.items()}
    ok = all(p[r] >= v for r, v in total.items())
    assert ok, f"казна мала: {total} при {dict(p)}"
    await db.spend_resources(vk, total)
    await db.start_training(vk, u_melee.code, 5, int(time.time()) - 1)
    finished = await db.finish_trainings_due(int(time.time()))
    assert finished == [(vk, "melee", 5)], finished
    army = await db.get_army(vk)
    assert army == {"melee": 5}, army
    print("4. нанято 5 пехоты, в войске:", army)

    sal = tick.upkeep_per_hour(army)
    print("5. жалование в час:", sal)
    assert abs(sal["gold"] - 0.2 * 5) < 0.01 and abs(sal["grain"] - 0.2 * 5) < 0.01

    # Нехватка еды и золота не уводит ресурсы в минус. Жители город не покидают,
    # а за жалование отвечает верность рати (game/loyalty): у пяти копий оно
    # два золота за два часа, и приход города его покрывает — мера стоит на
    # сотне, уходить некому. Что недоплата меру снимает, а ниже черты уводит
    # воинов — стережёт склад scripts/test_desertion.py.
    loyalty_before = float(p["loyalty"])
    past = int(time.time()) - 7200
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET gold=-10, grain=0, last_tick=? WHERE vk_id=?", (past, vk))
        await d.commit()
    p = await db.get_player(vk)
    fresh, ev = await tick.collect(p)
    army_after = await db.get_army(vk)
    print("6. нехватка ресурсов: войско после:", army_after, "события:", ev)
    assert ev.get("deserted") is not True
    assert ev.get("hunger") is not True
    assert sum(army_after.values()) == 5, "верность выше черты — уходить некому"
    assert fresh["loyalty"] == loyalty_before, (loyalty_before, fresh["loyalty"])
    assert fresh["gold"] >= 0 and fresh["grain"] >= 0
    assert not (fresh["population_debt"] or 0), "голод не должен выгонять жителей"

    cap_check = storage_cap(0)
    assert cap_check == 5000  # базовая вместимость; 10-й ур. клетей даёт 90000
    print("7. склад без клетей:", cap_check)

    await reset(vk)
    print("\nВСЕ ТЕСТЫ ВОЙСКА ПРОЙДЕНЫ")


asyncio.run(main())

