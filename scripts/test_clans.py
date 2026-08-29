import asyncio
import tempfile
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import ranks, season
from game.season import SEASONS


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "sciences", "clan_members"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM clans WHERE leader_vk_id IN (%s)" % ",".join("?" * len(vks)), vks)
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clans.db")
    await db.init_db()
    va, vb = 999030, 999031
    await reset([va, vb])
    await db.create_player(va, "Глава", "polyane")
    await db.create_player(vb, "Рядовой", "vyatichi")

    assert await db.get_member_clan(va) is None
    await db.spend_resources(va, {"gold": 0})  # noop check
    clan_id = await db.create_clan(va, "Медведь и Ладья")
    clan = await db.get_clan(clan_id)
    assert clan["name"] == "Медведь и Ладья" and clan["leader_vk_id"] == va
    dup = None
    try:
        await db.create_clan(vb, "Медведь и Ладья")
    except Exception as e:
        dup = type(e).__name__
    assert dup == "IntegrityError", dup
    print("1. создание клана + уникальность имени: ок")

    await db.join_clan(vb, clan_id)
    ids = await db.clan_member_ids(clan_id)
    assert sorted(ids) == sorted([va, vb])
    assert (await db.get_member_clan(vb))["id"] == clan_id
    print("2. вступление и список членов: ок")

    ok = await db.donate_to_clan(vb, clan_id, {"grain": 100})
    assert ok
    clan = await db.get_clan(clan_id)
    assert clan["grain"] == 100
    pb = await db.get_player(vb)
    fail = await db.donate_to_clan(vb, clan_id, {"gold": pb["gold"] + 9999})
    assert not fail
    print("3. вклад в казну и защита от переподатчика: ок")

    left = await db.leave_clan(va)
    assert left == clan_id
    members_after_leader_left = await db.clan_member_ids(clan_id)
    assert members_after_leader_left == [vb]
    print("4. глава вышел — клан жив, рядовой остался")

    await db.leave_clan(vb)
    cid2 = await db.create_clan(vb, "Серый Волк")
    await db.disband_clan(cid2)
    assert await db.get_clan(cid2) is None
    assert await db.get_member_clan(vb) is None
    print("5. роспуск чистит членство: ок")

    mults_winter = SEASONS["winter"]["mults"]
    assert mults_winter["grain"] < 1 and mults_winter["iron"] > 1
    key_now = season.current_season_key()
    m_rye = season.resource_multiplier("grain")
    desc = season.describe()
    print(f"6. сейчас: {desc}; множитель ржи сейчас: ×{m_rye}")
    assert isinstance(m_rye, float)

    await reset([va, vb])
    print("\nТЕСТЫ БРАТЧИН И СЕЗОНОВ ПРОЙДЕНЫ")


asyncio.run(main())

