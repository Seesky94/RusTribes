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
    # Стартовый капитал (5 серебра) — подарок, а не добыча: славы он не даёт,
    # а стартовые Городище и Избы дают.
    assert 0 < rating < ranks.TITLES[1][1], f"стартовый рейтинг {rating}"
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

    # Славу даёт ДОБЫТОЕ серебро, а не остаток: трата её не роняет.
    await db.apply_loot(vk, {"silver": 40})
    p_earned = await db.get_player(vk)
    rating3 = ranks.compute_rating(p_earned, levels, learned)
    assert rating3 == rating2 + 40, f"добыча 40 серебра дала {rating3 - rating2} очков"
    # Трата — через настоящий сток: выкуп требует павшего витязя, а здесь
    # проверяется только то, что потраченное серебро славу не срезает.
    assert await db.spend_resources(vk, {"silver": 30}, kind="hero", note="выкуп витязя")
    p_spent = await db.get_player(vk)
    rating4 = ranks.compute_rating(p_spent, levels, learned)
    assert p_spent["silver"] == 15 and rating4 == rating3, "трата серебра срезала славу"
    print(f"2b. добыто 40 → {rating3}; потрачено 25, слава та же: {rating4}")

    # Владения дают славу по тиру, серебряный промысел — втрое.
    await db.add_estate(vk, "pastbische", 2, 40, 40)
    await db.add_estate(vk, "varnitsa", 1, 41, 41)
    rating5 = ranks.compute_rating(p_spent, levels, learned, await db.get_estates(vk))
    expect_estates = ranks.ESTATE_RATING_BY_TIER[2] + ranks.ESTATE_RATING_BY_TIER[1] * ranks.SILVER_ESTATE_MULT
    assert rating5 == rating4 + expect_estates, f"владения дали {rating5 - rating4}, ждали {expect_estates}"
    print(f"2c. владения (пастбище II + варница I) добавили славы: {rating5 - rating4}")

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

