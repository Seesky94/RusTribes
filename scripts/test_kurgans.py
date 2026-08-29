import asyncio
import tempfile
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.kurgans import TIERS, carry_capacity, format_report, resolve_expedition


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings", "sciences",
                  "researches", "expeditions", "artefacts"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_kurgans.db")
    await db.init_db()
    vk = 999004
    await reset(vk)
    await db.create_player(vk, "Тест", "vyatichi")

    army = {"melee": 5, "carrier": 2}
    for slot, cnt in army.items():
        await db.add_army(vk, slot, cnt)

    cap = carry_capacity(army)
    assert cap == 350 + 2 * 120, cap
    print("1. вместимость обоза с обозниками:", cap)

    t1 = TIERS[0]
    await db.start_expedition(vk, 1, int(time.time()) + 5, army=army)
    active = await db.get_expedition(vk)
    assert active["tier"] == 1
    print("2. экспедиция стартовала")

    early = await db.finish_expeditions_due(int(time.time()), vk)
    assert early == []
    print("3. раньше срока не завершается")

    done = await db.finish_expeditions_due(int(time.time()) + 10, vk)
    # Новый контракт: список словарей с составом армии и координатами.
    assert len(done) == 1, done
    assert done[0]["vk_id"] == vk and done[0]["tier"] == 1, done
    assert done[0]["army"] == army, done
    assert await db.get_expedition(vk) is None
    print("4. экспедиция завершена")

    random.seed(42)
    reports = [resolve_expedition(t1, army, 0) for _ in range(200)]
    silvers = {r["silver"] for r in reports}
    assert silvers <= {0, 1}, silvers
    loots = [sum(r["resources"].values()) for r in reports if r["resources"]]
    assert all(v <= cap for v in loots), max(loots)
    artefact_rate = sum(1 for r in reports if r["artefact"]) / len(reports)
    print(f"5. 200 раскопок: серебро {sorted(silvers)}, макс добыча {max(loots)}, артефакты {artefact_rate:.0%}")

    big = TIERS[2]
    small_army = {"melee": 1}
    risky = [resolve_expedition(big, small_army, 0) for _ in range(300)]
    loss_rate = sum(1 for r in risky if r["losses"]) / len(risky)
    assert loss_rate > 0.3, loss_rate
    print(f"6. малое войско у царского кургана: потери в {loss_rate:.0%} случаев")

    report = next(r for r in reports if r["silver"] > 0 and r["resources"])
    await db.apply_expedition_rewards(vk, report)
    p = await db.get_player(vk)
    assert p["silver"] >= report["silver"]
    for res_name, amount in report["resources"].items():
        assert p[res_name] >= amount - 400
    print(f"7. награда применена: серебро={p['silver']}, отчёт:\n{format_report(report)}")

    lucky = next((r for r in reports if r["artefact"]), None)
    if lucky:
        await db.apply_expedition_rewards(vk, lucky)
        arts = await db.get_artefacts(vk)
        print(f"8. артефакты после находки: {arts}")
    else:
        arts = await db.get_artefacts(vk)
        print(f"8. артефактов в этой серии не выпало, артефакты: {arts}")

    await reset(vk)
    print("\nТЕСТЫ КУРГАНОВ ПРОЙДЕНЫ")


asyncio.run(main())

