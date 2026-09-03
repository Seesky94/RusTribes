"""Атомарность finish_transfers_due и pop_due_raids: два конкурентных вызова
забирают каждую строку ровно один раз (DELETE…RETURNING)."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_atomic.db")


async def _clean():
    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM transfers")
        await d.execute("DELETE FROM raids")
        await d.commit()


async def main():
    await db.init_db()
    await _clean()

    # Караваны: 3 строки, два конкурентных вызова.
    now = int(time.time())
    for i in range(3):
        await db.schedule_transfer(1, 10 + i, 20 + i, {"gold": 5 + i}, now - 1)
    a, b = await asyncio.gather(db.finish_transfers_due(now), db.finish_transfers_due(now))
    total = len(a) + len(b)
    assert total == 3, (total, a, b)          # каждая строка взята ровно один раз
    assert not a or not b, (a, b)             # без частичного дубля: всё у одного вызова
    got = (a or b)
    assert got[0]["res"] == {"gold": 5} and got[2]["res"] == {"gold": 7}, got
    # Повторный вызов после дедлайна — пусто, данные не resurrect.
    assert not await db.finish_transfers_due(now + 10)
    print("1. караваны: 3 строки / 2 вызова = 3 доставки, дублей нет")

    # Набеги: 2 строки, два конкурентных вызова.
    for i in range(2):
        await db.schedule_raid(2, 100 + i, now - 1, x=5 + i, y=6 + i)
    a, b = await asyncio.gather(db.pop_due_raids(now), db.pop_due_raids(now))
    total = len(a) + len(b)
    assert total == 2, (total, a, b)
    assert not a or not b, (a, b)
    assert {p for _, _, p in (a or b)} == {100, 101}, (a, b)
    assert not await db.pop_due_raids(now + 10)
    print("2. набеги: 2 строки / 2 вызова = 2 набега, дублей нет")

    # Незрелые строки не забираются.
    await db.schedule_transfer(1, 1, 1, {"wood": 1}, now + 999)
    await db.schedule_raid(2, 50, now + 999)
    assert not await db.finish_transfers_due(now) and not await db.pop_due_raids(now)
    print("3. незрелые строки остаются в базе")

    await _clean()
    print("Атомарность караванов и набегов: OK")


asyncio.run(main())
