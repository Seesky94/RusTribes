"""Несколько походов одновременно: второй использует только свободные войска."""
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
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_multiple_marches.db")
    await db.init_db()
    va, vb = 999701, 999702
    await reset(va)
    await reset(vb)

    await db.create_player(va, "Атакующий", "polyane")
    await db.set_coords(va, 40, 40)
    await db.create_player(vb, "Жертва", "polyane")
    await db.set_coords(vb, 60, 60)
    # Щит молодого города проверяется отдельно; здесь нужны обычные походы.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vb,))
        await d.commit()

    # Чистая армия: 100 пехоты, 50 обозников (без стартовой).
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (va,))
        await d.commit()
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 50)
    assert (await db.get_army(va)) == {"melee": 100, "carrier": 50}, await db.get_army(va)

    # 1-й поход: 40 пехоты (часть армии).
    msg = Msg(va)
    await m.try_attack(msg, dict(await db.get_player(va)), 60, 60,
                       requested={"melee": 40}, march_kind="attack")
    assert not msg.answers or "Всё войско уже в походе" not in msg.answers[-1], msg.answers
    marches1 = await db.get_marches(va)
    assert len(marches1) == 1, marches1
    assert marches1[0]["army"] == {"melee": 40}, marches1

    # В городе осталось 60 пехоты и 50 обозников — второй поход возможен.
    msg2 = Msg(va)
    await m.try_attack(msg2, dict(await db.get_player(va)), 60, 60,
                       requested={"melee": 30}, march_kind="attack")
    assert not any("Всё войско уже в походе" in a for a in msg2.answers), msg2.answers
    marches2 = await db.get_marches(va)
    assert len(marches2) == 2, marches2

    # «Всей армией» отправит всё войско из города (30 пехоты, 50 обозников) —
    # ушедшие в походы уже списаны из армии города и не задваиваются.
    msg3 = Msg(va)
    await m.try_attack(msg3, dict(await db.get_player(va)), 60, 60, full=True, march_kind="attack")
    marches3 = await db.get_marches(va)
    total_sent = {}
    for march in marches3:
        for slot, cnt in march["army"].items():
            total_sent[slot] = total_sent.get(slot, 0) + cnt
    assert total_sent.get("melee", 0) <= 100, total_sent
    assert total_sent.get("carrier", 0) <= 50, total_sent

    # Текущие дела показывают все три похода — и видно, что рати идут в атаку.
    msg4 = Msg(va)
    await m.send_tasks_menu(msg4, dict(await db.get_player(va)))
    text = " ".join(msg4.answers)
    assert text.count("рать идёт в атаку") == 3, text
    assert text.count("🚩 Поход") == 3, text
    print("Несколько походов одновременно: OK (3 марша, войско не задваивается)")


asyncio.run(main())
