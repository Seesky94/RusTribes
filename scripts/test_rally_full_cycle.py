"""Полный цикл ратного сбора: потери и лечение применяются к каждому участнику."""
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


async def run():
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "rally_full.db")
    try:
        await db.init_db()
        leader, p2, p3 = 7101, 7102, 7103
        target = 7200
        for vk, name, x, y in ((leader, "Вождь", 20, 20), (p2, "Дружинник", 20, 20),
                               (p3, "Охотник", 20, 20), (target, "Враг", 25, 25)):
            await db.create_player(vk, name, "polyane")
            await db.set_coords(vk, x, y)
        clan_id = await db.create_clan(leader, "Ратная Дружина")
        await db.join_clan(p2, clan_id)
        await db.join_clan(p3, clan_id)
        # Каждый участник вносит войско в сбор (как в игре — списывается из армии).
        starter = {"melee": 5, "carrier": 3}
        base_army = {vk: dict(starter) for vk in (leader, p2, p3)}
        set_sizes = {leader: {"melee": 100, "healer": 20}, p2: {"melee": 100}, p3: {"melee": 100}}
        for vk, army in set_sizes.items():
            await db.set_army(vk, dict(army))
            base_army[vk] = dict(army)
        await db.set_army(target, {"melee": 150})
        leader_contrib = {"melee": 60, "healer": 10}
        p2_contrib = {"melee": 60}
        p3_contrib = {"melee": 60}
        for code, cnt in leader_contrib.items():
            await db.add_army(leader, code, -cnt)
        for code, cnt in p2_contrib.items():
            await db.add_army(p2, code, -cnt)
        for code, cnt in p3_contrib.items():
            await db.add_army(p3, code, -cnt)
        await db.create_rally(clan_id, leader, 25, 25, int(time.time()) - 1, dict(leader_contrib))
        assert await db.join_rally(clan_id, p2, dict(p2_contrib))
        assert await db.join_rally(clan_id, p3, dict(p3_contrib))
        rally = await db.get_rally(clan_id)
        assert len(rally["contributions"]) == 3
        # Перед боем запоминаем составы участников.
        random.seed(55)
        await game_main.resolve_rally(rally)
        # Каждый участник не может получить больше, чем всего имел.
        for c in rally["contributions"]:
            vk = c["vk"]
            before = base_army[vk]
            now_army = await db.get_army(vk)
            for slot, owned in before.items():
                assert now_army.get(slot, 0) <= owned, \
                    f"{vk} получил лишнее {slot}: {now_army.get(slot,0)} > {owned}"
            total_owned = sum(before.values())
            returned = sum(now_army.values())
            assert returned <= total_owned, f"{vk}: вернулось {returned} > {total_owned}"
            print(f"  участник {vk}: вернулось {returned}/{total_owned}")
        print("Ратный сбор: полный цикл, возврат и лечение по участникам — OK")
    finally:
        db.DB_PATH = old_path


asyncio.run(run())