import asyncio
import tempfile
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import battle
from game.raids import defense_power


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        tables = {
            "players": "vk_id", "buildings": "vk_id", "armies": "vk_id",
            "marches": "vk_id", "spies": "vk_id", "clan_members": "vk_id",
            "garrisons": "owner_vk_id",
        }
        for t, col in tables.items():
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        for vk in vks:
            await d.execute("DELETE FROM clans WHERE leader_vk_id=?", (vk,))
        await d.execute(
            "DELETE FROM clan_members WHERE clan_id IN"
            " (SELECT id FROM clans WHERE name IN ('Клин и Щит','Медведь и Ладья','Серый Волк'))"
        )
        await d.execute(
            "DELETE FROM clans WHERE name IN ('Клин и Щит','Медведь и Ладья','Серый Волк')"
        )
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_social.db")
    await db.init_db()
    va, vb = 999060, 999061
    await reset([va, vb])
    await db.create_player(va, "Помощник", "polyane")
    await db.create_player(vb, "Хозяин", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as _d:
        await _d.execute("DELETE FROM armies WHERE vk_id IN (?, ?)", (va, vb))
        await _d.commit()
    await db.set_coords(va, 10, 10)
    await db.set_coords(vb, 12, 12)

    for slot, cnt in {"melee": 6}.items():
        await db.add_army(va, slot, cnt)

    army = await db.get_army(va)
    combat, _ = battle.split_army(army)
    for slot, cnt in army.items():
        await db.add_army(va, slot, -cnt)
    await db.start_march(va, 12, 12, combat, int(time.time()), kind="reinforce")
    marches = await db.finish_marches_due(int(time.time()) + 1)
    assert marches[0]["kind"] == "reinforce"
    m = marches[0]
    await db.add_garrison(m["vk_id"], m["x"], m["y"], m["army"])
    gs = await db.get_garrisons_at(12, 12)
    assert len(gs) == 1 and sum(gs[0]["army"].values()) == 6
    print("1. подмога: марш → гарнизон встал (6 воинов)")

    base_def = defense_power(await db.get_army(vb), 0)
    garrison_def = defense_power(gs[0]["army"], 0) + base_def
    assert garrison_def > base_def
    print(f"2. оборона хозяина с подмогой: {base_def} → {garrison_def}")

    recall = await db.get_own_garrisons(va)
    for g in recall:
        for slot, cnt in g["army"].items():
            await db.add_army(va, slot, cnt)
        await db.delete_garrison(g["id"])
    assert await db.get_own_garrisons(va) == []
    assert sum((await db.get_army(va)).values()) == 6
    print("3. отзыв гарнизона домой: ок")

    await db.start_construction(vb, "antispy_guild", 2, int(time.time()) - 1)
    await db.finish_constructions(vb, int(time.time()))
    await db.start_spy_mission(va, 12, 12, int(time.time()))
    missions = await db.finish_spy_missions_due(int(time.time()) + 1)
    assert missions == [(va, 12, 12)]
    lv_s = await db.get_levels(va)
    sg = lv_s.get("spy_guild", {}).get("level", 0)
    lv_d = await db.get_levels(vb)
    asg = lv_d.get("antispy_guild", {}).get("level", 0)
    chance = max(0.25, min(0.95, sg * 2 / max(1, sg * 2 + asg * 3)))
    print(f"4. шпионаж без гильдии против сторожи ур.2: шанс успеха {chance:.0%}")
    assert chance <= 0.25 + 0.001

    cid = await db.create_clan(va, "Клин и Щит")
    await db.join_clan(vb, cid)
    for slot, cnt in {"melee": 8}.items():
        await db.add_army(vb, slot, cnt)
    vb_army = await db.get_army(vb)
    for slot, cnt in vb_army.items():
        await db.add_army(vb, slot, -cnt)
    await db.create_rally(cid, va, 30, 30, int(time.time()), {"melee": 4})
    ok = await db.join_rally(cid, vb, {"melee": 8})
    assert ok
    rally = await db.get_rally(cid)
    total_units = sum(sum(c["army"].values()) for c in rally["contributions"])
    assert total_units == 12
    dup = await db.join_rally(cid, va, {"melee": 1})
    assert not dup
    print(f"5. ратный сбор: {len(rally['contributions'])} дружины, {total_units} воинов; дубль не пускают")

    due = await db.pop_due_rallies(int(time.time()) + 1)
    assert len(due) == 1
    powers = []
    from game.estates import attack_power
    for c in due[0]["contributions"]:
        powers.append(attack_power(c["army"]))
    print(f"6. сбор созрел, силы участников: {powers}")
    await reset([va, vb])
    print("\nТЕСТЫ ПОДМОГИ/ШПИОНАЖА/СБОРА ПРОЙДЕНЫ")


asyncio.run(main())

