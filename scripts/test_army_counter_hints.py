"""Экран армии показывает эффективность юнита против контр-типов:
пехота контрит конницу, конница — стрелков, стрелки — пехоту,
птицы — стрелков (+25%)."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_army_hints.db")
    await db.init_db()
    vk = 999901
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 40, 40)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(vk, "melee", 10)
    await db.add_army(vk, "carrier", 5)

    out = await send(vk, "Армия")
    assert "1. Обозники — в наличии: 5. ✅\n" in out, out
    assert "2. Пехота — в наличии: 10. ✅ — контрит конницу (+20% атаки)" in out, out
    assert "3. Конница — в наличии: 0. ✅ — контрит стрелков (+20% атаки)" in out, out
    assert "4. Стрелки — в наличии: 0. ✅ — контрит пехоту (+20% атаки)" in out, out
    assert "5. Ловчие птицы — в наличии: 0. ✅ — контрит стрелков (+25% атаки)" in out, out
    # Юниты без контр-типов остаются без суффикса.
    assert "6. Целители — в наличии: 0. ✅\n" in out, out
    print("Контр-эффективность в экране армии: OK")


asyncio.run(main())
