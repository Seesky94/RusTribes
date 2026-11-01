import asyncio
import tempfile
import os
import sys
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


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "transfers", "market_orders"):
            col = {"market_orders": "seller_vk_id", "transfers": "vk_from"}.get(t, "vk_id")
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE {col}=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_trade_commands.db")
    await db.init_db()
    vk_a, vk_b = 999031, 999032
    await reset([vk_a, vk_b])
    await db.create_player(vk_a, "Торговец", "polyane")
    await db.create_player(vk_b, "Сосед", "slovene")
    await db.set_coords(vk_a, 20, 20)
    await db.set_coords(vk_b, 22, 22)
    await db.set_city_name(vk_a, "Торговище")
    await db.set_city_name(vk_b, "Сосед")
    await db.save_resources(vk_a, {"gold": 5000, "wood": 500, "grain": 300})
    await db.save_resources(vk_b, {"gold": 100, "wood": 10})
    # Груз несут обозники: короткая «дань» берёт их из города сама. Сколько
    # их в городе — считаем на месте: свой обоз у новичка уже есть.
    carriers_home = int((await db.get_army(vk_a)).get("carrier", 0))
    assert carriers_home > 0, "новичку не выдали обоза"

    # 1. Продажа по бросовой цене: 100 дерева = 40 золота.
    m = Msg(vk_a, "продать 100 дерево")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Продано 100 дерево за 40 золота" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["gold"] >= 5000 + 40 - 1, pa["gold"]
    assert pa["wood"] <= 500 - 100 + 1, pa["wood"]
    print("1. продать 100 дерево -> +40 золота: OK")

    # 2. Короткая дань идёт караваном: обоз команда берёт из города сама.
    m = Msg(vk_a, "дань 22 22 дерево 100")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "📦 Караван в «Сосед» (22,22): Дерево +100" in joined, joined
    assert "Обозники ×1" in joined, joined          # 100 груза — один возчик
    pa = await db.get_player(vk_a)
    assert pa["wood"] <= 400 - 100 + 1, pa["wood"]
    transfers = await db.get_transfers(vk_a)
    assert len(transfers) == 1 and transfers[0]["res"] == {"wood": 100}, transfers
    road = (await db.get_active_transfers())[0]
    assert road["kind"] == "caravan" and road["army"] == {"carrier": 1}, road
    assert (await db.get_army(vk_a)).get("carrier", 0) == carriers_home - 1, "обоз не ушёл"
    print("2. дань 22 22 дерево 100 -> караван с обозом из города: OK")

    # 3. Груза больше, чем поднимет городской обоз: отказ и счёт на пальцах.
    m = Msg(vk_a, "дань 22 22 дерево 5000")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert ("Груз 5000 унесут 42 обозника — в городе {}."
            .format(carriers_home - 1)) in joined, joined
    assert len(await db.get_active_transfers()) == 1, "второй караван всё-таки вышел"
    print("3. обоза не хватает -> отказ без списания: OK")

    # 4. Обоза нет вовсе — груз не поедет, и об этом говорят прямо.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id = ? AND slot = 'carrier'", (vk_b,))
        await d.commit()
    m = Msg(vk_b, "дань 20 20 дерево 5")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Груз несут обозники, а в городе их нет." in joined, joined
    print("4. нет обоза -> отказ без списания: OK")

    # 5. Караван в пустоту — ошибка, ресурсы не списываются.
    m = Msg(vk_a, "дань 5 5 дерево 100")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "ни города, ни крепости" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["wood"] >= 300 - 1, pa["wood"]
    print("5. дань в пустоту -> отказ без списания: OK")

    # 6. Серебро — счёт за заслуги, а не груз: караваном его не возят.
    m = Msg(vk_a, "дань 22 22 серебро 50")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "возят золото, дерево, еду, камень и железо" in joined.lower(), joined
    assert (await db.get_player(vk_a))["silver"] > 0, "серебро ушло караваном"
    assert len(await db.get_active_transfers()) == 1, "караван с серебром всё-таки вышел"
    print("6. серебро караваном не уехало: OK")

    # 7. Недостаточно ресурса — отказ.
    m = Msg(vk_a, "продать 99999 дерево")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Не хватает" in joined, joined
    print("7. продажа сверх запасов -> отказ: OK")

    await reset([vk_a, vk_b])
    print("\nТЕСТЫ ТОРГОВЫХ КОМАНД ПРОЙДЕНЫ")


asyncio.run(main())

