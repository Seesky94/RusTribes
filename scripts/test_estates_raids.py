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
from game import tick
from game.estates import (
    CAPTURE_TIERS,
    ESTATE_TYPES,
    attack_power,
    estate_income,
    max_estates,
    resolve_player_capture,
    wild_guard_power,
)
from game.raids import defense_power, resolve_raid, roll_raid_power


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings", "sciences",
                  "researches", "expeditions", "artefacts", "estates", "raids"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_estates_raids.db")
    await db.init_db()
    vk = 999005
    await reset(vk)
    await db.create_player(vk, "Тест", "slovene")

    army = {"melee": 10, "ranged": 5, "carrier": 3}
    for slot, cnt in army.items():
        await db.add_army(vk, slot, cnt)

    power = attack_power(army)
    print(f"1. атака войска: {power}")
    assert power > 30

    # Дикая ватага на ничейном владении — тот же бой, что и с гарнизоном,
    # только сила её приходит жребием тира (`extra_guard`).
    t1 = CAPTURE_TIERS[0]
    squad = {"melee": 10}
    random.seed(7)
    wins = sum(
        resolve_player_capture(t1, squad, {}, extra_guard=wild_guard_power(t1))["won"]
        for _ in range(300))
    rate = wins / 300
    print(f"2. десяток пехоты против ватаги тира 1: побед {rate:.0%}")
    assert rate == 1.0

    weak = {"melee": 1}
    fails = sum(
        not resolve_player_capture(CAPTURE_TIERS[2], weak, {},
                                   extra_guard=wild_guard_power(CAPTURE_TIERS[2]))["won"]
        for _ in range(100))
    assert fails == 100
    print("3. слабое войско против гнезда: 0% побед")

    levels = await db.get_levels(vk)
    assert max_estates(levels["gorodishe"]["level"]) == 0
    await db.start_construction(vk, "gorodishe", 2, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    assert max_estates(2) == 1
    print("4. лимит владений от городища: ур.2 -> 1")

    await db.add_estate(vk, "solyanaya_varnitsa", 1, 60, 60)
    estates = await db.get_estates(vk)
    income = estate_income(estates)
    print(f"5. доход с варницы: {income}")
    assert income.get("silver") == 0.8
    # Серебряный промысел без своего гарнизона даёт половину: добычу стерегут.
    assert estate_income(estates, garrison_cells=set()).get("silver") == 0.4
    await db.add_garrison(vk, 60, 60, {"melee": 5})
    own = {(g.get("x"), g.get("y")) for g in await db.get_own_garrisons(vk)}
    assert estate_income(estates, garrison_cells=own).get("silver") == 0.8
    print("5b. варница без гарнизона 0.4/ч, со своим гарнизоном 0.8/ч: OK")

    past = int(time.time()) - 7200
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET gold=500, wood=500, grain=500, stone=500, iron=500,"
            " silver=3, last_tick=? WHERE vk_id=?",
            (past, vk),
        )
        await d.commit()
    p = await db.get_player(vk)
    fresh, ev = await tick.collect(p)
    # Серебро хранится целым в БД, дробь — в res_frac: сумма не теряется.
    import json as _json
    frac = _json.loads(fresh["res_frac"] or "{}")
    silver_gain = (fresh["silver"] - 3) + frac.get("silver", 0)
    print(f"6. серебро с варницы за 2ч: {silver_gain:.2f} (видимое {fresh['silver'] - 3}, frac {frac.get('silver', 0):.2f})")
    assert silver_gain >= 0.8

    lvl_total = sum(d["level"] for d in (await db.get_levels(vk)).values())
    pw = roll_raid_power(lvl_total)
    big_def = defense_power({"melee": 50}, 5)
    no_def = defense_power({}, 0)
    r_win = resolve_raid(pw, big_def)
    r_lose = resolve_raid(pw, no_def)
    print(f"7. набег: сила {pw}, оборона 50-войска+частокол={big_def} -> {'отбит' if r_win['won'] else 'прорван'}; пустой город -> {'отбит' if r_lose['won'] else 'прорван'}")
    assert r_win["won"] and not r_lose["won"]

    report = {
        "raid_power": pw,
        "defense": 0,
        "won": False,
        "loot_share": 0.15,
        "troop_share": 0.15,
    }
    before_gold = (await db.get_player(vk))["gold"]
    fresh = await db.apply_raid_result(vk, report)
    print(f"8. после разгрома: золото {fresh['gold']} (было {before_gold}), владений {len(await db.get_estates(vk))}")
    assert fresh["gold"] <= int(before_gold * 0.85) + 10

    ids = await db.get_players_ids(min_created_hours=0)
    assert vk in ids
    await db.schedule_raid(vk, 50, int(time.time()))
    due = await db.pop_due_raids(int(time.time()) + 1)
    assert any(r[1] == vk for r in due)
    print("9. планирование и завершение набегов: ок")

    await reset(vk)
    print("\nТЕСТЫ ВЛАДЕНИЙ И НАБЕГОВ ПРОЙДЕНЫ")


asyncio.run(main())

