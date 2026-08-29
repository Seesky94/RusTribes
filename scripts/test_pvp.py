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
from game import battle
from game.battle import split_army


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for vk in vks:
            for t in ("players", "buildings", "armies", "marches"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_pvp.db")
    await db.init_db()
    vk_a, vk_b = 999010, 999011
    await reset([vk_a, vk_b])

    army = {"melee": 20, "carrier": 4}
    combat, support = split_army(army)
    assert combat == {"melee": 20} and support == {"carrier": 4}
    print("1. разделение войска: ок")

    await db.create_player(vk_a, "Атакующий", "pechenegs")
    await db.create_player(vk_b, "Защитник", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as _d:
        await _d.execute("DELETE FROM armies WHERE vk_id IN (?, ?)", (vk_a, vk_b))
        await _d.commit()
    await db.set_coords(vk_a, 10, 10)
    await db.set_coords(vk_b, 12, 12)

    for slot, cnt in {"melee": 15, "cavalry": 5, "carrier": 3}.items():
        await db.add_army(vk_a, slot, cnt)
    for slot, cnt in {"melee": 2}.items():
        await db.add_army(vk_b, slot, cnt)

    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET gold=1000, wood=1000, grain=1000, stone=500, iron=500"
            " WHERE vk_id=?", (vk_b,))
        await d.commit()

    marched = {"melee": 15, "cavalry": 5, "carrier": 3}
    await db.apply_losses(vk_a, {s: n for s, n in (await db.get_army(vk_a)).items()})
    for slot, cnt in marched.items():
        await db.add_army(vk_a, slot, cnt)
        await db.start_march(vk_a, 12, 12, marched, int(time.time()))
    marches = await db.finish_marches_due(int(time.time()) + 1)
    assert len(marches) == 1 and marches[0]["vk_id"] == vk_a
    m = marches[0]
    print("2. марш создан и созрел")

    target = await db.get_city_at(m["x"], m["y"])
    assert target["vk_id"] == vk_b

    from game.battle import resolve_pvp
    learned = set()
    random.seed(11)
    report = battle.resolve_pvp(
        {c: n for c, n in m["army"].items() if c in battle.COMBAT_SLOTS},
        {c: n for c, n in m["army"].items() if c not in battle.COMBAT_SLOTS},
        await db.get_army(vk_b),
        0,
        atk_learned=learned,
        def_resources={k: target[k] for k in ("gold", "wood", "grain", "stone", "iron")},
        defender_alive=True,
    )
    assert report["won"], report
    carry = battle.carry_capacity(m["army"])
    total_loot = sum(report["loot"].values())
    assert total_loot <= carry, (total_loot, carry)
    print(f"3. победа: атака {report['power_a']} против обороны {report['power_d']}, "
          f"добыча {total_loot}/{carry}")

    await db.apply_losses(vk_a, report["losses_a"])
    survivors = {s: c - report["losses_a"].get(s, 0) for s, c in m["army"].items()
                 if c - report["losses_a"].get(s, 0) > 0}
    for s, c in survivors.items():
        await db.add_army(vk_a, s, c)
    await db.apply_losses(vk_b, report["losses_d"])
    await db.apply_loot(vk_a, report["loot"])
    await db.deduct_resources(vk_b, report["loot"])

    fa = await db.get_player(vk_a)
    fb = await db.get_player(vk_b)
    def_army_after = await db.get_army(vk_b)
    if report["losses_d"]:
        assert sum(def_army_after.values()) == 2 - sum(report["losses_d"].values())
    else:
        assert sum(def_army_after.values()) == 2
    assert fb["gold"] < 1000, "грабёж не списан у защитника!"
    print(f"4. итоги применены: у защитника золото {fb['gold']} (было 1000), "
          f"войско {sum(def_army_after.values())}/2")

    weak_report = battle.resolve_pvp({"melee": 1}, {}, {"melee": 30}, 5,
                                     def_resources={"gold": 900})
    assert not weak_report["won"] and weak_report["loot"] == {}
    print("5. слабый атакующий терпит поражение без добычи")

    empty = battle.resolve_pvp({"melee": 5}, {}, {}, 0, defender_alive=False)
    assert empty["won"] and empty["power_d"] == 0
    print("6. пустая клетка: победа без боя")

    await reset([vk_a, vk_b])
    print("\nТЕСТЫ PvP ПРОЙДЕНЫ")


asyncio.run(main())

