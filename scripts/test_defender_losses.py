"""Атака на город: защитник реально теряет воинов, а лечат по одному разу.

Ловушка, которую стережёт этот тест: потери общей обороны считались, но
затем обнулялись при раздаче по контингентам — защитники выходили из боя
бессмертными, и гарнизон можно было доить бесконечно. Второй сторож —
двойное лечение: resolve_pvp уже вернул раненых, повторный apply_wounds в
вызывающем коде выкашивал ещё четверть потерь.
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
import main as game_main
import game.battle as battle


async def run():
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "defender_losses.db")
    try:
        await db.init_db()
        attacker, target, help_ = 9201, 9202, 9203
        for vk, name, x, y in ((attacker, "Атакующий", 40, 40),
                               (target, "Город", 42, 42),
                               (help_, "Подмога", 44, 44)):
            await db.create_player(vk, name, "polyane")
            await db.set_coords(vk, x, y)
        city_before = {"melee": 40, "healer": 5, "carrier": 10}
        help_before = {"melee": 30}
        march_army = {"melee": 600, "ranged": 200, "healer": 20, "carrier": 100}
        await db.set_army(attacker, dict(march_army))
        await db.set_army(target, dict(city_before))
        await db.add_garrison(help_, 42, 42, dict(help_before))
        await db.start_march(attacker, 42, 42, dict(march_army), int(time.time()) - 1)
        march = await db.get_march(attacker)

        # Следим за лечениями: одно на атакующего и по одному на контингент обороны.
        real_wounds = battle.apply_wounds
        calls = []

        def spy(losses, army, heal_mult=1.0):
            calls.append(dict(losses))
            return real_wounds(losses, army, heal_mult)

        battle.apply_wounds = spy
        try:
            random.seed(23)
            await game_main.resolve_march(march)
        finally:
            battle.apply_wounds = real_wounds

        city_after = await db.get_army(target)
        garrisons = await db.get_garrisons_at(42, 42)
        help_after = garrisons[0]["army"] if garrisons else {}
        lost_city = sum(city_before.values()) - sum(city_after.values())
        lost_help = sum(help_before.values()) - sum(help_after.values())

        # 1. Защитники не бессмертны: и город, и подмога понесли потери.
        assert lost_city > 0, (city_before, city_after)
        assert lost_help > 0, (help_before, help_after)
        # 2. Больше, чем было воинов, потерять нельзя.
        assert lost_city <= sum(city_before.values()), (city_before, city_after)
        assert lost_help <= sum(help_before.values()), (help_before, help_after)
        # 3. Лечение — ровно один раз на атакующего и по разу на каждый
        #    контингент обороны (город + подмога).
        assert len(calls) == 3, calls
        print("Защитник теряет воинов, лечение — один раз на сторону — OK")
    finally:
        db.DB_PATH = old_path


asyncio.run(run())
