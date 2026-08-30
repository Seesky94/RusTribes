"""Рынок: снятие своего лота и срок жизни лота (48 часов).

- Продавец может снять только свой лот; остаток возвращается.
- Чужой лот чужим продавцом снять нельзя.
- Просроченные лоты (старше MARKET_ORDER_TTL_SEC) снимаются автоматически,
  остаток возвращается продавцу, и они пропадают из листинга.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import market


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_market.db")
    await db.init_db()
    a, b = 999701, 999702
    for vk in (a, b):
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("DELETE FROM market_orders")
            await d.commit()
        await db.create_player(vk, "Торговец", "polyane")

    # Продавец A выставляет лот.
    oid = await db.create_market_order(a, "wood", 100, 3)
    assert oid, "лот должен создаться"
    orders = await db.get_market_orders()
    assert len(orders) == 1 and orders[0]["remaining"] == 100, orders
    print(f"1. лот #{oid} создан, в листинге: {orders[0]['remaining']} дерева")

    # A снимает свой лот — остаток возвращается.
    before = dict(await db.get_player(a))
    await db.cancel_market_order(a, oid)
    after = dict(await db.get_player(a))
    assert after["wood"] == before["wood"] + 100, (before["wood"], after["wood"])
    assert (await db.get_market_order(oid))["remaining"] == 0
    assert len(await db.get_market_orders()) == 0
    print("2. снятие своего лота вернуло остаток и скрыло лот")

    # B не может снять чужой лот.
    oid2 = await db.create_market_order(a, "iron", 50, 5)
    await db.cancel_market_order(b, oid2)  # чужой — должно быть no-op
    assert (await db.get_market_order(oid2))["remaining"] == 50, "чужой лот нельзя снять"
    print("3. чужой лот чужой снять не может")

    # Просроченный лот снимается автоматически и возвращает остаток.
    past = int(time.time()) - (market.MARKET_ORDER_TTL_SEC + 60)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE market_orders SET created_at = ?, amount = ?, remaining = ? WHERE id = ?",
            (past, 80, 80, oid2),
        )
        await d.commit()
    # До свипа старый лот скрыт из листинга.
    assert len(await db.get_market_orders()) == 0, "просроченный лот скрыт"
    await db.expire_market_orders(int(time.time()))
    row = await db.get_market_order(oid2)
    assert row["remaining"] == 0, row
    iron_after = (await db.get_player(a))["iron"]
    assert iron_after >= 80, iron_after
    print("4. просроченный лот снят, остаток возвращён продавцу")

    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM market_orders")
        await d.execute("DELETE FROM players")
        await d.commit()
    print("\nТЕСТЫ РЫНКА ПРОЙДЕНЫ")


asyncio.run(main())