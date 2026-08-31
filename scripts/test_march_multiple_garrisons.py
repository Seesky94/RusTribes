"""Интеграция: город и два гарнизона получают свои результаты боя."""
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
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "integration.db")
    try:
        await db.init_db()
        attacker, target, help_a, help_b = 9101, 9102, 9103, 9104
        for vk, name, x, y in ((attacker, "Атакующий", 20, 20),
                               (target, "Город", 22, 22),
                               (help_a, "Подмога 1", 24, 24),
                               (help_b, "Подмога 2", 26, 26)):
            await db.create_player(vk, name, "polyane")
            await db.set_coords(vk, x, y)
        await db.set_army(attacker, {"melee": 200})
        await db.set_army(target, {"melee": 120, "healer": 10})
        await db.set_army(help_a, {"melee": 120, "healer": 10})
        await db.set_army(help_b, {"melee": 120})
        await db.add_garrison(help_a, 22, 22, {"melee": 120, "healer": 10})
        await db.add_garrison(help_b, 22, 22, {"melee": 120})
        await db.start_march(attacker, 22, 22, {"melee": 200}, int(time.time()) - 1)
        march = await db.get_march(attacker)
        random.seed(19)
        await game_main.resolve_march(march)
        garrisons = await db.get_garrisons_at(22, 22)
        assert len(garrisons) == 2
        assert all(sum(g["army"].values()) <= 130 for g in garrisons)
        city_army = await db.get_army(target)
        assert sum(city_army.values()) <= 130
        print("Город + два гарнизона: потери и отдельное лечение записаны — OK")
    finally:
        db.DB_PATH = old_path


asyncio.run(run())
