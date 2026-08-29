"""Найм войска: «Нанять 50» после выбора юнита нанимает выбранный род."""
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
from game.units import resolve_unit, UNIT_BY_CODE


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_hire.db")
    await db.init_db()
    vk = 999081
    await reset(vk)

    # 1. Пустой запрос не резолвится ни в какого юнита (был баг: «» → обозники).
    assert resolve_unit("") is None, "пустой запрос не должен давать обозников"
    assert resolve_unit("пехота 10") == UNIT_BY_CODE["melee"]
    print("1. resolve_unit: пустой запрос None, «пехота 10» → пехота: OK")

    # 2. Игрок с меню unit:ranged нанимает стрелков по «Нанять 50».
    await db.create_player(vk, "Лучник", "polyane")
    await db.start_construction(vk, "strelkovy_dvor", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    await db.save_resources(vk, {"gold": 10000, "wood": 10000, "grain": 10000,
                                 "stone": 10000, "iron": 10000})
    await db.set_menu(vk, "unit:ranged")
    await game_main.route_message(game_main.ShimMsg(vk, "Нанять 50"))
    training = await db.get_training(vk)
    assert training is not None, "найм должен начаться"
    assert training["slot"] == "ranged", f"нанялся {training['slot']}, а не ranged"
    assert training["count"] == 50, training["count"]
    print(f"2. «Нанять 50» при меню unit:ranged → {training['slot']} ×{training['count']}: OK")

    # 3. Текстовая команда «нанять стрелки 10» работает без меню.
    await reset(vk)
    await db.create_player(vk, "Лучник", "polyane")
    await db.start_construction(vk, "strelkovy_dvor", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    await db.save_resources(vk, {"gold": 10000, "wood": 10000, "grain": 10000,
                                 "stone": 10000, "iron": 10000})
    await db.set_menu(vk, "build")
    await game_main.route_message(game_main.ShimMsg(vk, "нанять стрелки 10"))
    training = await db.get_training(vk)
    assert training and training["slot"] == "ranged" and training["count"] == 10
    print(f"3. «нанять стрелки 10» → {training['slot']} ×{training['count']}: OK")

    await reset(vk)
    print("\nТЕСТ НАЙМА ПРОЙДЕН")


asyncio.run(main())
