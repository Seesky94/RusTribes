# -*- coding: utf-8 -*-
"""Отряд к кургану — рать в поле, а добыча едет домой обозом.

Проверяем то, чего не было: отряд, идущий к насыпи, виден в «Походах» чужому
и его можно перехватить; добро не падает на склад по приходе к кургану, а
едет обратным маршем и сдаётся (с десятиной) только дома; о самом выходе
отряда чужим игрокам не пишут — вести только о бое.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game import sweepers
from game.intercept import resolve_intercept
from game.scouting import visible_movements

DIGGER, ROBBER = 990901, 990902


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_kurgan_party_route.db")
    await db.init_db()
    await db.create_player(DIGGER, "Копатель", "polyane")
    await db.set_coords(DIGGER, 50, 50)
    await db.create_player(ROBBER, "Разбойник", "polyane")
    await db.set_coords(ROBBER, 54, 50)
    # Дозор разбойника: тракт 10×10, по которому пойдёт отряд.
    await db.add_scouted_locations(ROBBER, [(50, 50)])

    await db.add_army(DIGGER, "melee", 40)
    await db.add_army(DIGGER, "carrier", 20)
    await db.add_discovery(DIGGER, 58, 54, 1)

    # 1. Отряд к кургану виден чужому, как любая рать в поле.
    party = {"melee": 20, "carrier": 10}
    assert await db.take_army(DIGGER, party)
    assert await db.start_expedition(DIGGER, 1, int(time.time()) + 600, party, 58, 54)
    seen = [t for t in await visible_movements(ROBBER) if t["kind"] == "expedition"]
    assert seen, await visible_movements(ROBBER)
    assert seen[0]["army"] == party, seen[0]
    assert int(seen[0]["tx"]) == 58 and int(seen[0]["ty"]) == 54, seen[0]
    # И ни одной вести чужому о том, что кто-то пошёл к кургану.
    assert not await db.get_notifications(ROBBER), await db.get_notifications(ROBBER)
    print("1. отряд к кургану виден в дозоре, о выходе никому не пишут: OK")

    # 2. Перехват: конница бьёт отряд в пути, насыпь остаётся целой.
    await db.add_army(ROBBER, "cavalry", 600)
    raider = await db.start_march(ROBBER, 50, 50, {"cavalry": 600},
                                  int(time.time()) - 1, kind="intercept",
                                  target_kind="expedition", target_id=seen[0]["id"])
    await resolve_intercept(dict(raider))
    assert not await db.get_expeditions(DIGGER), "разбитый отряд остался в очереди"
    told = [n["text"] for n in await db.get_notifications(DIGGER)]
    assert any("Отряд к кургану разбит" in t for t in told), told
    assert await db.get_discoveries(DIGGER), "насыпь должна остаться целой"
    assert [m for m in await db.get_marches(DIGGER) if m.get("kind") == "return"], \
        "уцелевшие должны идти домой маршем"
    print("2. перехват отряда: отряд снят, насыпь цела, остатки идут домой: OK")

    # 3. Раскопка: добро не падает на склад, а едет домой обозом.
    party2 = {"melee": 20, "carrier": 10}
    assert await db.take_army(DIGGER, party2)
    assert await db.start_expedition(DIGGER, 1, int(time.time()) - 1, party2, 58, 54)
    import main as game_main
    before = dict(await db.get_player(DIGGER))
    await game_main._bg_tick_player(DIGGER)
    home = [m for m in await db.get_marches(DIGGER)
            if m.get("kind") == "return" and (m.get("loot") or {})]
    assert home, await db.get_marches(DIGGER)
    loot = dict(home[0]["loot"])
    assert sum(loot.values()) > 0, loot
    after = dict(await db.get_player(DIGGER))
    # Построек у копателя нет: всё, что даёт город в час, — жалование, а оно
    # берётся золотом и едой. Дерево, камень и железо могли прийти только из
    # добычи — а её на складе ещё нет.
    for res_name in ("wood", "stone", "iron"):
        if res_name in loot:
            assert int(after[res_name] or 0) == int(before[res_name] or 0), \
                (res_name, before[res_name], after[res_name], loot)
    news = [n["text"] for n in await db.get_notifications(DIGGER)]
    # Раскопка идёт вестью дня (`game/digest`), а находка — своей вестью.
    assert any(t.startswith("⛏ Курганы за день")
               or t.startswith("⛏ Отряд раскопал") for t in news), news
    assert not any("сдана на склад" in t for t in news), news
    print("3. раскопка: добыча в обозе, склад и десятина — по возвращении: OK")

    # 4. Возвращение: склад принимает добро, десятина уходит в казну братчины.
    await db.create_clan(DIGGER, "Дружина")
    clan = await db.get_member_clan(DIGGER)
    clan_before = dict(await db.get_clan(clan["id"]))
    before = dict(await db.get_player(DIGGER))
    now = int(time.time()) + 10 ** 6
    for march in await db.finish_marches_due(now):
        await sweepers._process_march(march)
    after = dict(await db.get_player(DIGGER))
    clan_after = dict(await db.get_clan(clan["id"]))
    for res_name, amount in loot.items():
        assert int(after[res_name] or 0) >= int(before[res_name] or 0) + amount // 2, \
            (res_name, before[res_name], after[res_name], amount)
    share = {r: int(v) // 10 for r, v in loot.items() if int(v) // 10 > 0}
    for res_name, amount in share.items():
        assert int(clan_after[res_name] or 0) == int(clan_before[res_name] or 0) + amount, \
            (res_name, clan_before[res_name], clan_after[res_name], amount)
    news = [n["text"] for n in await db.get_notifications(DIGGER)]
    assert any("Обоз сдал на склад" in t for t in news), news
    print("4. возвращение: склад принял добро, десятина ушла в казну братчины: OK")

    # 5. Разбойнику по-прежнему не пишут о курганах: только о бое.
    told = [n["text"] for n in await db.get_notifications(ROBBER)]
    assert told and not any("курган" in t.lower() for t in told), told
    print("5. вести разбойнику — только о бое, без курганных сводок: OK")

    print("ТЕСТ «ОТРЯД К КУРГАНУ — РАТЬ В ПОЛЕ, ДОБЫЧА ЕДЕТ ДОМОЙ» ПРОЙДЕН")


asyncio.run(main())
