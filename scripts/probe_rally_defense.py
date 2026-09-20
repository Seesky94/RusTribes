"""Проба: ратный сбор бьёт по городу — применяются ли потери защитника
и участвуют ли в обороне чужие гарнизоны (подмоги).

Сравниваем два пути по одной цели: одиночный поход (resolve_march) и
ратный сбор братчины (resolve_rally).
"""
import asyncio
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
from game import battle as battle_mod
from game import resolve as resolve_mod

DATA = {}


def _wrap_resolve_pvp():
    orig = battle_mod.resolve_pvp

    def spy(combat, support, defender, *a, **kw):
        DATA["power_d"] = None
        DATA["defender_arg"] = dict(defender or {})
        DATA["def_contingents"] = [dict(c) for c in (kw.get("defender_contingents") or [])]
        rep = orig(combat, support, defender, *a, **kw)
        DATA["power_d"] = rep.get("power_d")
        DATA["losses_d"] = dict(rep.get("losses_d") or {})
        DATA["won"] = rep.get("won")
        return rep

    battle_mod.resolve_pvp = spy
    return orig


async def setup(path):
    db.DB_PATH = path
    await db.init_db()
    leader, mate, owner, ally = 8801, 8802, 8803, 8804
    for vk, name in ((leader, "Вождь"), (mate, "Дружинник"),
                     (owner, "Осаждённый"), (ally, "Союзник")):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, 20, 20)
    await db.set_coords(owner, 25, 25)
    clan_id = await db.create_clan(leader, "Дружина")
    await db.join_clan(mate, clan_id)
    return leader, mate, owner, ally, clan_id


async def probe_rally():
    leader, mate, owner, ally, clan_id = await setup(
        os.path.join(tempfile.mkdtemp(), "rally_probe.db"))
    await db.set_army(owner, {"melee": 300})
    gid = await db.add_garrison(ally, 25, 25, {"melee": 400})
    await db.save_resources(owner, {"gold": 5000, "wood": 1000, "grain": 1000,
                                    "stone": 1000, "iron": 1000})
    contrib = {"melee": 90}
    await db.create_rally(clan_id, leader, 25, 25, int(time.time()) - 1, dict(contrib))
    await db.join_rally(clan_id, mate, dict(contrib))
    due = await db.pop_due_rallies(int(time.time()))
    random.seed(7)
    await resolve_mod.resolve_rally(due[0])
    after_home = await db.get_army(owner)
    garrisons = await db.get_garrisons_at(25, 25)
    after_g = dict(garrisons[0]["army"]) if garrisons else {}
    print("— РАТНЫЙ СБОР —")
    print("  защитник дома: было 300, стало", sum(after_home.values()), after_home)
    print("  гарнизон союзника:", gid, "было 400, стало", sum(after_g.values()), after_g)
    print("  движок увидел в обороне:", DATA["defender_arg"],
          "· контингентов:", len(DATA["def_contingents"]))
    print("  power_d:", DATA["power_d"], "· losses_d:", DATA["losses_d"])


async def probe_solo():
    DATA.clear()
    leader, mate, owner, ally, clan_id = await setup(
        os.path.join(tempfile.mkdtemp(), "solo_probe.db"))
    await db.set_army(owner, {"melee": 300})
    gid = await db.add_garrison(ally, 25, 25, {"melee": 400})
    await db.save_resources(owner, {"gold": 5000, "wood": 1000, "grain": 1000,
                                    "stone": 1000, "iron": 1000})
    eta = int(time.time()) - 1
    march = await db.start_march(leader, 25, 25, {"melee": 180}, eta, kind="attack")
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])
    random.seed(7)
    await resolve_mod.resolve_march(march)
    after_home = await db.get_army(owner)
    garrisons = await db.get_garrisons_at(25, 25)
    after_g = dict(garrisons[0]["army"]) if garrisons else {}
    print("— ОДИНОЧНЫЙ ПОХОД (те же силы) —")
    print("  защитник дома: было 300, стало", sum(after_home.values()), after_home)
    print("  гарнизон союзника:", gid, "было 400, стало", sum(after_g.values()), after_g)
    print("  движок увидел в обороне:", DATA["defender_arg"],
          "· контингентов:", len(DATA["def_contingents"]))
    print("  power_d:", DATA["power_d"], "· losses_d:", DATA["losses_d"])


async def main():
    _wrap_resolve_pvp()
    await probe_rally()
    await probe_solo()


asyncio.run(main())
