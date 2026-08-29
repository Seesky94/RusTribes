import asyncio
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import market, ranks
from game.buildings import BUILDING_BY_CODE


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        for vk in vks:
            await d.execute("DELETE FROM transfers WHERE vk_from=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_ranks_market.db")
    await db.init_db()
    vk = 999020
    await reset([vk])
    await db.create_player(vk, "Тест", "polyane")

    levels = await db.get_levels(vk)
    army = await db.get_army(vk)
    learned = await db.get_sciences(vk)
    p = await db.get_player(vk)
    rating = ranks.compute_rating(p, levels, learned)
    assert 200 <= rating < ranks.TITLES[1][1], f"стартовый рейтинг {rating}"
    assert ranks.title_for(rating) == "Дружинник"
    print(f"1. стартовый рейтинг {rating}, чин: {ranks.title_for(rating)}")

    await db.start_construction(vk, "dvor_drovoseka", 5, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    levels = await db.get_levels(vk)
    b = BUILDING_BY_CODE["dvor_drovoseka"]
    expected_gain = int(sum(b.base_cost.values()) * 0.5 * 5)
    rating2 = ranks.compute_rating(await db.get_player(vk), levels, learned)
    assert rating2 >= expected_gain
    print(f"2. двор дровосека ур.5 дал рейтинг: {rating2} (+{expected_gain} ожидаемо)")

    assert ranks.title_for(1600) == "Воевода"
    assert ranks.title_for(4500) == "Княжич"
    assert ranks.title_for(9500) == "Князь"
    assert ranks.title_for(20000) == "Великий князь"
    line = ranks.progress_line(2000)
    print(f"3. звания ок; прогресс при 2000: {line}")

    await db.start_construction(vk, "torgovye_ryady", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    gain = market.sell_gain("wood", 100)
    assert gain == 40, gain
    print(f"4. рынок: продать 100 дерева = +{gain}з")

    ok = await db.spend_resources(vk, {"wood": 100})
    assert ok
    await db.apply_loot(vk, {"gold": gain})
    p2 = await db.get_player(vk)
    print(f"5. продажа применена: золото {p2['gold']}")
    assert p2["gold"] >= 340

    vk_b = 999021
    await reset([vk_b])
    await db.create_player(vk_b, "Сосед", "slovene")
    await db.set_coords(vk, 20, 20)
    await db.set_coords(vk_b, 22, 22)
    await db.add_army(vk, "carrier", 2)

    res_send = {"grain": 150}
    dur = 60
    await db.spend_resources(vk, res_send)
    await db.schedule_transfer(vk, 22, 22, res_send, int(time.time()))
    done = await db.finish_transfers_due(int(time.time()) + 1)
    assert len(done) == 1 and done[0]["res"] == res_send
    tgt = await db.get_city_at(22, 22)
    assert tgt["vk_id"] == vk_b
    await db.apply_loot(vk_b, done[0]["res"])
    pb = await db.get_player(vk_b)
    assert pb["grain"] >= 350 + 150 - 1
    print(f"6. караван доставлен: у соседа ржи {pb['grain']}")

    rows_ok = True
    await reset([vk, vk_b])
    print("\nТЕСТЫ РЕЙТИНГА/РЫНКА/КАРАВАНОВ ПРОЙДЕНЫ")


asyncio.run(main())

