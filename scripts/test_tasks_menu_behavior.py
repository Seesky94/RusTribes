import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_tasks_menu.db")
    await db.init_db()
    vk = 999041
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "transfers",
                  "scouts", "patrols", "spies", "trainings", "researches",
                  "expeditions", "marches", "market_orders"):
            col = {"market_orders": "seller_vk_id", "transfers": "vk_from"}.get(t, "vk_id")
            await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Дела", "polyane")
    await db.set_coords(vk, 30, 30)

    now = int(time.time()) + 60
    await db.start_scout(vk, 31, 31, now)
    await db.start_patrol(vk, 32, 32, now)
    await db.start_spy_mission(vk, 33, 33, now)
    await db.start_training(vk, "melee", 5, now)
    await db.start_research(vk, "zhelezo", now)

    m = Msg(vk, "текущие дела")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Патруль (32,32)" in joined, joined
    assert "Разведка (31,31)" in joined, joined
    assert "Шпионаж (33,33)" in joined, joined
    assert "Найм: Пехота ×5" in joined or "Найм:" in joined, joined
    assert "Исследование" in joined, joined
    print("Текущие дела со всеми активными миссиями: OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("scouts", "patrols", "spies", "trainings", "researches"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nТЕСТ МЕНЮ ТЕКУЩИХ ДЕЛ ПРОЙДЕН")


asyncio.run(main())
