import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import tick
from game.buildings import cost_for
from game.sciences import SCIENCES, SCIENCE_BY_CODE, prod_multiplier

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_science.db")


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings", "sciences", "researches"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    await db.init_db()
    vk = 999003
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")

    levels = await db.get_levels(vk)
    kap = cost_for(levels and __import__("game.buildings", fromlist=["BUILDING_BY_CODE"]).BUILDING_BY_CODE["kapishche"], 1)

    assert await db.spend_resources(vk, kap)
    from game.buildings import BUILDING_BY_CODE
    await db.start_construction(vk, "kapishche", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    print("1. капище построено")

    sci = SCIENCES[0]
    p = await db.get_player(vk)
    await db.add_science_points(vk, sci.sp)
    p = await db.get_player(vk)
    assert await db.spend_science_points(vk, sci.sp)
    assert await db.spend_resources(vk, sci.cost)
    await db.start_research(vk, sci.code, int(time.time()) - 1)
    done = await db.finish_researches_due(int(time.time()), vk)
    assert done == [(vk, sci.code)], done
    learned = await db.get_sciences(vk)
    assert learned == {sci.code}, learned
    print(f"2. наука «{sci.title}» изучена за {sci.sp} очков и {sci.sec}с:", learned)

    assert abs(prod_multiplier("grain", learned) - 1.15) < 0.001
    assert abs(prod_multiplier("wood", learned) - 1.0) < 0.001

    past = int(time.time()) - 3600
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET last_tick=? WHERE vk_id=?", (past, vk))
        await d.commit()
    p = await db.get_player(vk)
    fresh, ev = await tick.collect(p)
    print(f"3. тик: рожь +{fresh['grain'] - p['grain']} (мельниц нет — прирост от города)")
    assert ev["research"] == []

    await db.set_city_name(vk, "Изборск")
    p2 = await db.get_player(vk)
    print("4. город переименован:", p2["city_name"], "| menu:", p2["menu"])
    assert p2["city_name"] == "Изборск"

    await db.set_menu(vk, "unit:melee")
    p3 = await db.get_player(vk)
    assert p3["menu"] == "unit:melee"
    print("5. состояние меню сохраняется")

    # 6. Экран начала исследования: отказ называет дело и не глотает оплату.
    import screens.research as research

    class _Msg:
        def __init__(self):
            self.answers = []

        async def answer(self, text, keyboard=None):
            self.answers.append(text)

    async def say(vk_id, code):
        m = _Msg()
        await research.try_research(m, dict(await db.get_player(vk_id)), code)
        return " ".join(m.answers)

    first = SCIENCE_BY_CODE["voysko1"]
    other = SCIENCE_BY_CODE["voysko2"]
    await db.execute_update(
        "UPDATE players SET science_points = 1000, gold = 3000 WHERE vk_id = ?", (vk,))
    text = await say(vk, first.code)
    assert "Начато исследование «{}»".format(first.title) in text, text
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 1000 - first.sp, p["science_points"]
    assert p["gold"] == 3000 - first.cost["gold"], p["gold"]
    assert (await db.get_research(vk))["code"] == first.code

    # Второе нажатие — ответ называет идущее изучение, а не запрошенное.
    text = await say(vk, other.code)
    assert text == "📜 Уже изучается «{}».".format(first.title), text
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 1000 - first.sp, p["science_points"]
    assert p["gold"] == 3000 - first.cost["gold"], p["gold"]

    await db.finish_researches_due(int(time.time()) + first.sec + 1, vk)
    # Очков не хватает — очередь не занимается и ничего не списывается.
    await db.execute_update(
        "UPDATE players SET science_points = 0 WHERE vk_id = ?", (vk,))
    text = await say(vk, other.code)
    assert text == "Не хватает очков науки.", text
    assert await db.get_research(vk) is None, "заявка осталась в очереди"
    # Добра не хватает — ответ говорит сколько, а очки возвращаются.
    await db.execute_update(
        "UPDATE players SET science_points = 1000, gold = 100 WHERE vk_id = ?", (vk,))
    text = await say(vk, other.code)
    assert text == "Не хватает ресурсов: 1400 золото.", text
    p = await db.get_player(vk)
    assert round(p["science_points"], 1) == 1000, p["science_points"]
    assert p["gold"] == 100, p["gold"]
    assert await db.get_research(vk) is None, "заявка осталась в очереди"
    # Изученную науку заново не берут — тот же ответ, что и раньше.
    text = await say(vk, SCIENCES[0].code)
    assert text == "«{}» уже изучено.".format(SCIENCES[0].title), text
    print("6. экран исследования: занятая очередь, нехватка очков и добра: OK")

    await reset(vk)
    print("\nТЕСТЫ НАУК И НАСТРОЕК ПРОЙДЕНЫ")


asyncio.run(main())
