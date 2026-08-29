import asyncio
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
    await db.init_db()
    vk_a, vk_b = 999031, 999032
    await reset([vk_a, vk_b])
    await db.create_player(vk_a, "Торговец", "polyane")
    await db.create_player(vk_b, "Сосед", "slovene")
    await db.set_coords(vk_a, 20, 20)
    await db.set_coords(vk_b, 22, 22)
    await db.save_resources(vk_a, {"gold": 5000, "wood": 500, "grain": 300, "iron": 100})
    await db.save_resources(vk_b, {"gold": 100, "wood": 10})

    # 1. Продажа по бросовой цене: 100 дерева = 40 золота.
    m = Msg(vk_a, "продать 100 дерево")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Продано 100 дерево за 40 золота" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["gold"] >= 5000 + 40 - 1, pa["gold"]
    assert pa["wood"] <= 500 - 100 + 1, pa["wood"]
    print("1. продать 100 дерево -> +40 золота: OK")

    # 2. Покупка по фиксированной цене: 10 железа = 45 золота.
    m = Msg(vk_a, "купить 10 железо")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Куплено 10 железо за 45 золота" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["iron"] >= 100 + 10 - 1, pa["iron"]
    print("2. купить 10 железо -> -45 золота: OK")

    # 3. Караван-дань соседу.
    m = Msg(vk_a, "дань 22 22 дерево 100")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Караван отправлен" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["wood"] <= 400 - 100 + 1, pa["wood"]
    transfers = await db.get_transfers(vk_a)
    assert len(transfers) == 1 and transfers[0]["res"] == {"wood": 100}, transfers
    print("3. дань 22 22 дерево 100 -> караван создан: OK")

    # 4. Караван в пустоту — ошибка, ресурсы не списываются.
    m = Msg(vk_a, "дань 5 5 дерево 100")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "нет города" in joined, joined
    pa = await db.get_player(vk_a)
    assert pa["wood"] >= 300 - 1, pa["wood"]
    print("4. дань в пустоту -> отказ без списания: OK")

    # 5. Недостаточно ресурса — отказ.
    m = Msg(vk_a, "продать 99999 дерево")
    await game_main.route_message(m)
    joined = " ".join(m.answers)
    assert "Не хватает" in joined, joined
    print("5. продажа сверх запасов -> отказ: OK")

    await reset([vk_a, vk_b])
    print("\nТЕСТЫ ТОРГОВЫХ КОМАНД ПРОЙДЕНЫ")


asyncio.run(main())
