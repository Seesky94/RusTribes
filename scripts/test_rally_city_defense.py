"""Ратный сбор бьёт по городу так же, как обычный поход: подмога в обороне
и потери защитника.

Раньше сбор видел только городскую рать владельца: чужие гарнизоны (подмоги,
что стоят на клетке) в обороне не считались и потерь не несли вовсе, а сам
защитник после проигранного боя оставался целым — сбор уносил казну, не
оставив на стене ни одной царапины. Здесь это и стережётся: числа сбора
сверяются с числами одиночного похода по той же цели и с тем же зерном.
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
from game import resolve as resolve_mod

SEED = 7
HOME = 300
GARRISON = 400
ATTACK = 180


async def setup(name):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()
    leader, mate, owner, ally = 8801, 8802, 8803, 8804
    for vk, pname in ((leader, "Вождь"), (mate, "Дружинник"),
                      (owner, "Осаждённый"), (ally, "Союзник")):
        await db.create_player(vk, pname, "polyane")
        await db.set_coords(vk, 20, 20)
    await db.set_coords(owner, 25, 25)
    clan_id = await db.create_clan(leader, "Дружина")
    await db.join_clan(mate, clan_id)
    await db.set_army(owner, {"melee": HOME})
    if GARRISON:
        await db.add_garrison(ally, 25, 25, {"melee": GARRISON})
    await db.save_resources(owner, {"gold": 5000, "wood": 1000, "grain": 1000,
                                    "stone": 1000, "iron": 1000})
    return leader, mate, owner, ally, clan_id


async def snapshot(owner, ally):
    home = await db.get_army(owner)
    garr = await db.get_garrisons_at(25, 25)
    g_army = dict(garr[0]["army"]) if garr else {}
    return sum(home.values()), sum(g_army.values())


async def run_rally():
    leader, mate, owner, ally, clan_id = await setup("rally_defense.db")
    contrib = {"melee": ATTACK // 2}
    await db.create_rally(clan_id, leader, 25, 25, int(time.time()) - 1, dict(contrib))
    await db.join_rally(clan_id, mate, dict(contrib))
    due = await db.pop_due_rallies(int(time.time()))
    before = await snapshot(owner, ally)
    random.seed(SEED)
    await resolve_mod.resolve_rally(due[0])
    after = await snapshot(owner, ally)
    leader_home = sum((await db.get_army(leader)).values())
    mate_home = sum((await db.get_army(mate)).values())
    return before, after, leader_home + mate_home


async def run_solo():
    leader, mate, owner, ally, clan_id = await setup("solo_defense.db")
    march = await db.start_march(leader, 25, 25, {"melee": ATTACK},
                                 int(time.time()) - 1, kind="attack")
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])
    before = await snapshot(owner, ally)
    random.seed(SEED)
    await resolve_mod.resolve_march(march)
    after = await snapshot(owner, ally)
    attacker = sum((await db.get_army(leader)).values())
    return before, after, attacker


async def run_rally_special():
    """Город пуст, но на клетке стоит подмога: это не бесплатная победа."""
    global GARRISON, HOME, ATTACK
    saved = (GARRISON, HOME, ATTACK)
    GARRISON, HOME, ATTACK = 400, 0, 180
    try:
        leader, mate, owner, ally, clan_id = await setup("rally_garrison_only.db")
        contrib = {"melee": ATTACK // 2}
        await db.create_rally(clan_id, leader, 25, 25, int(time.time()) - 1, dict(contrib))
        await db.join_rally(clan_id, mate, dict(contrib))
        due = await db.pop_due_rallies(int(time.time()))
        before = await snapshot(owner, ally)
        random.seed(SEED)
        await resolve_mod.resolve_rally(due[0])
        after = await snapshot(owner, ally)
        return before, after
    finally:
        GARRISON, HOME, ATTACK = saved


async def main():
    r_before, r_after, r_home = await run_rally()
    s_before, s_after, s_home = await run_solo()

    # 1. Потери защитника применяются: и городская рать, и гарнизон подмоги.
    assert r_after[0] < r_before[0], \
        f"городская рать защитника не понесла потерь: {r_before} → {r_after}"
    assert r_after[1] < r_before[1], \
        f"гарнизон подмоги не понёс потерь: {r_before} → {r_after}"
    print(f"1. сбор: защитник {r_before[0]} → {r_after[0]}, "
          f"подмога {r_before[1]} → {r_after[1]}: OK")

    # 2. Сбор и одиночный поход при равных силах оставляют защитника с тем же
    #    войском: оборона считается по одной мере, потери делятся одинаково.
    assert r_after == s_after, \
        f"сбор и поход считают оборону по-разному: сбор {r_after}, поход {s_after}"
    print(f"2. сбор и одиночный поход по той же цели: защитник {r_after} "
          f"(ратник сбора вышел с {r_home}, походного — с {s_home}): OK")

    # 3. Пустой город с одной подмогой — не бесплатная победа: подмога держит.
    g_before, g_after = await run_rally_special()
    assert g_after[1] < g_before[1], f"подмога не оборонялась: {g_before} → {g_after}"
    assert g_after[1] > 0, f"подмога не должна быть выбита этой ратью: {g_after}"
    print(f"3. город без войска, но с подмогой: оборона держится "
          f"({g_before[1]} → {g_after[1]}): OK")

    print("\nРАТНЫЙ СБОР: ОБОРОНА ГОРОДА И ПОТЕРИ ЗАЩИТНИКА — OK")


asyncio.run(main())
