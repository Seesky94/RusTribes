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


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def boost_storage(vk):
    """Клети ур.10: чтобы амбарный лимит (5000 на 0 ур.) не срезал золото на тике."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level = 10 WHERE vk_id = ? AND code = 'kleti'", (vk,))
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
    await db.set_coords(vk, 50, 50)
    await boost_storage(vk)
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
    await db.set_coords(vk, 50, 50)
    await boost_storage(vk)
    await db.start_construction(vk, "strelkovy_dvor", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    await db.save_resources(vk, {"gold": 10000, "wood": 10000, "grain": 10000,
                                 "stone": 10000, "iron": 10000})
    await db.set_menu(vk, "build")
    await game_main.route_message(game_main.ShimMsg(vk, "нанять стрелки 10"))
    training = await db.get_training(vk)
    assert training and training["slot"] == "ranged" and training["count"] == 10
    print(f"3. «нанять стрелки 10» → {training['slot']} ×{training['count']}: OK")

    # 4. Карточка юнита показывает, сколько потянет казна.
    await reset(vk)
    await db.create_player(vk, "Богач", "polyane")
    await db.set_coords(vk, 50, 50)
    await boost_storage(vk)
    await db.start_construction(vk, "strelkovy_dvor", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    await db.save_resources(vk, {"gold": 5000, "wood": 10000, "grain": 10000,
                                 "stone": 10000, "iron": 10000})
    await db.set_menu(vk, "unit:ranged")
    p = await db.get_player(vk)
    m = Msg(vk)
    await game_main.send_unit_card(m, dict(p), "ranged")
    text = " ".join(m.answers)
    # стрелок: 130 золота → 5000//130 = 38
    assert "Казна позволяет нанять ещё: 38" in text, text
    await db.save_resources(vk, {"gold": 50, "wood": 0, "grain": 0, "stone": 0, "iron": 0})
    p = await db.get_player(vk)
    m = Msg(vk)
    await game_main.send_unit_card(m, dict(p), "ranged")
    text = " ".join(m.answers)
    assert "не хватает даже на одного" in text, text
    print("4. карточка юнита показывает доступное число найма: OK")

    # 5. Карточка рода говорит, сколько ресурсов увозит один воин:
    # без этого нельзя ни понять, зачем обоз, ни счесть, сколько их брать.
    from game.balance import CARRY_PER_CARRIER, CARRY_PER_MELEE
    await db.save_resources(vk, {"gold": 5000, "wood": 5000, "grain": 5000})
    p = await db.get_player(vk)
    m = Msg(vk)
    await game_main.send_unit_card(m, dict(p), "carrier")
    text = " ".join(m.answers)
    assert "Грузоподъёмность: {}".format(CARRY_PER_CARRIER) in text, text
    # И у бойцов она своя, а не ноль: добычу везёт вся рать.
    m = Msg(vk)
    await game_main.send_unit_card(m, dict(p), "melee")
    text = " ".join(m.answers)
    assert "Грузоподъёмность: {}".format(CARRY_PER_MELEE) in text, text
    # Число в данных рода — то же, что считает движок, а не выдумка карточки.
    from game.battle import carry_capacity
    assert UNIT_BY_CODE["carrier"].capacity == CARRY_PER_CARRIER
    assert UNIT_BY_CODE["melee"].capacity == CARRY_PER_MELEE
    assert carry_capacity({"carrier": 2, "melee": 3}) == 2 * CARRY_PER_CARRIER + 3 * CARRY_PER_MELEE
    assert carry_capacity({"caster": 10, "healer": 5, "mercenary": 3}) == 0
    print("5. карточка рода показывает грузоподъёмность: OK")

    await reset(vk)
    print("\nТЕСТ НАЙМА ПРОЙДЕН")


asyncio.run(main())
