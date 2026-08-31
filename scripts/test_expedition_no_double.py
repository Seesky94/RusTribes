"""Регрессия: экспедиция не может выдать двойную награду.

finish_expeditions_due вызывается и живым тиком игрока, и фоновым задачником.
Если обе ветки одновременно заберут одну созревшую миссию, награду раздали бы
дважды (добыча, счётчик expeditions_done). Одиночный DELETE…RETURNING должен
отдать миссию ровно одному вызову.
"""
import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game.units import UNIT_BY_CODE


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile_for_db(), "test_exped_no_double.db")
    await db.init_db()
    vk = 9_999_011

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "expeditions", "armies"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()

    # Одна созревшая экспедиция с отрядом.
    await db.start_expedition(vk, 1, int(time.time()) - 1,
                              {UNIT_BY_CODE["melee"].code: 5}, 12, 12)

    now = int(time.time())
    # Два конкурирующих вызова: живой тик и фоновый задачник одновременно.
    r1, r2 = await asyncio.gather(
        db.finish_expeditions_due(now, vk),
        db.finish_expeditions_due(now, vk),
    )
    total = len(r1) + len(r2)
    assert total == 1, f"экспедицию забрали оба вызова: r1={r1}, r2={r2}"
    got = r1 or r2
    assert got[0]["vk_id"] == vk and got[0]["tier"] == 1

    player = await db.get_player(vk)
    assert (player["expeditions_done"] or 0) == 1, "счётчик экспедиций посчитан дважды"
    remaining = await db.get_expeditions(vk)
    assert not remaining, "миссия должна остаться только у одного вызова"

    # Повторный вызов ничего не возвращает (уже обработана).
    again = await db.finish_expeditions_due(now, vk)
    assert not again

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "expeditions", "armies"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("OK: две гонящиеся ветки — миссию забрал ровно один вызов, награда не удвоилась")
    print("ВСЕ ТЕСТЫ ЭКСПЕДИЦИИ БЕЗ УДВОЕНИЯ ПРОЙДЕНЫ")


def tempfile_for_db():
    import tempfile
    return tempfile.mkdtemp()


asyncio.run(main())