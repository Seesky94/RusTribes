# -*- coding: utf-8 -*-
"""Рать вне города ест и получает половину — проверка счёта и живого тика.

Дома рать стоит полного жалования (золото и еда), а в походе, гарнизоне,
экспедиции, караване и сборе — половины (`game.tick.outside_upkeep_per_hour`,
число — `game/balance.OUTSIDE_UPKEEP_SHARE`). Тест сверяет счётчик на живых
числах и два тика одного игрока: с ратью дома и с той же ратью вне города —
разница и есть половина. Приход у обоих тиков один и тот же, поэтому он
сокращается, и мерой остаётся только жалование.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
from game import tick

# Конница: 0.4 золота и 0.4 еды за час каждая — на десяток выходит 4.0 и 4.0.
HOME = {"cavalry": 10}
GX, GY = 60, 60          # клетка гарнизона: там рать стоит вне города


async def snap(vk):
    """Ресурсы вместе с дробным остатком — иначе разница тонет в int()."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT gold, grain, res_frac FROM players"
                              " WHERE vk_id=?", (vk,))
        gold, grain, frac = await cur.fetchone()
    frac = json.loads(frac or "{}")
    return {"gold": gold + float(frac.get("gold", 0) or 0),
            "grain": grain + float(frac.get("grain", 0) or 0)}


async def run_hour(vk):
    """Час живого тика: сколько золота и еды ушло за это время."""
    before = await snap(vk)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick=? WHERE vk_id=?",
                        (int(time.time()) - 3600, vk))
        await d.commit()
    await tick.collect(await db.get_player(vk))
    after = await snap(vk)
    return {r: round(after[r] - before[r], 4) for r in ("gold", "grain")}


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_outside_upkeep.db")
    await db.init_db()
    vk = 990301
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 60, 40)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET gold=200, grain=200, res_frac='{}'"
                        " WHERE vk_id=?", (vk,))
        await d.commit()

    # 1. Счётчик: вне города — ровно половина, и «Урочное дело» её не отменяет.
    assert tick.upkeep_per_hour(HOME) == {"gold": 4.0, "grain": 4.0}, \
        tick.upkeep_per_hour(HOME)
    assert tick.outside_upkeep_per_hour(HOME) == {"gold": 2.0, "grain": 2.0}, \
        tick.outside_upkeep_per_hour(HOME)
    learned = {"urochnoe"}
    assert tick.upkeep_per_hour(HOME, learned) == {"gold": 3.4, "grain": 3.4}
    assert tick.outside_upkeep_per_hour(HOME, learned) == {"gold": 1.7, "grain": 1.7}
    assert tick.outside_upkeep_per_hour({}) == {}
    print("1. счёт: дома полное жалование, вне города половина: OK")

    # 2. Живой тик: дома десяток конницы стоит 4 золота и 4 еды в час.
    await db.set_army(vk, dict(HOME))
    home = await run_hour(vk)
    print("2. дома за час: золото {:+.2f}, еда {:+.2f}".format(
        home["gold"], home["grain"]))

    # 3. Та же рать в гарнизоне: расход меньше ровно на половину — вот она.
    await db.set_army(vk, {})
    await db.add_garrison(vk, GX, GY, dict(HOME))
    outside = await run_hour(vk)
    print("3. в гарнизоне за час: золото {:+.2f}, еда {:+.2f}".format(
        outside["gold"], outside["grain"]))
    assert abs((outside["gold"] - home["gold"]) - 2.0) < 0.05, (home, outside)
    assert abs((outside["grain"] - home["grain"]) - 2.0) < 0.05, (home, outside)
    print("4. гарнизон ест половину: OK")

    # 4. Рать в походе считается так же: марш — тоже вне города.
    for g in await db.get_own_garrisons(vk):
        await db.delete_garrison(int(g["id"]))
    await db.set_army(vk, dict(HOME))
    assert await db.take_army(vk, HOME), "войско не ушло в поход"
    await db.start_march(vk, GX, GY, dict(HOME), int(time.time()) + 3600,
                         kind="attack")
    march = await run_hour(vk)
    assert abs((march["gold"] - home["gold"]) - 2.0) < 0.05, (home, march)
    assert abs((march["grain"] - home["grain"]) - 2.0) < 0.05, (home, march)
    print("5. рать в походе ест половину: OK")

    # 5. Рать, дошедшая до сбора, тоже вне города: поход кончился, но в город
    #    рать не вернулась — стоит у точки сбора и ест половину, а не пропадает.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (vk,))
        await d.commit()
    await db.set_army(vk, dict(HOME))
    clan_id = await db.create_clan(vk, "Дружина")
    await db.create_rally(clan_id, vk, GX, GY, int(time.time()) + 3600)
    assert await db.take_army(vk, HOME), "войско не ушло в сбор"
    assert await db.join_rally(clan_id, vk, dict(HOME))
    assert await db.get_army_busy(vk) == HOME, await db.get_army_busy(vk)
    gathered = await run_hour(vk)
    assert abs((gathered["gold"] - home["gold"]) - 2.0) < 0.05, (home, gathered)
    assert abs((gathered["grain"] - home["grain"]) - 2.0) < 0.05, (home, gathered)
    print("6. рать в сборе ест половину: OK")

    # 6. Всё дома — лишнего расхода нет: без рати вне города счёт пуст.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM rallies WHERE clan_id=?", (clan_id,))
        await d.commit()
    assert await db.get_army_busy(vk) == {}, await db.get_army_busy(vk)
    print("7. дома лишнего расхода нет: OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("armies", "players", "marches"):
            await d.execute("DELETE FROM {} WHERE vk_id=?".format(t), (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
