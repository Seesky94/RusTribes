import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db


async def main():
    old_path = db.DB_PATH
    with tempfile.TemporaryDirectory() as td:
        db.DB_PATH = str(Path(td) / "game.db")
        async with aiosqlite.connect(db.DB_PATH) as conn:
            await conn.execute("CREATE TABLE estates (id INTEGER PRIMARY KEY, vk_id INTEGER, type TEXT, tier INTEGER, x INTEGER, y INTEGER, expires_at INTEGER)")
            await conn.execute("CREATE TABLE IF NOT EXISTS garrisons (id INTEGER PRIMARY KEY, owner_vk_id INTEGER, x INTEGER, y INTEGER, army_json TEXT)")
            await conn.executemany(
                "INSERT INTO estates (vk_id,type,tier,x,y,expires_at) VALUES (0,'vyrubka',1,?,?,9999999999)",
                [(1, 1), (2, 2), (3, 3), (4, 4)],
            )
            await conn.commit()
        assert await db.cleanup_estate_location_overflow() == 1
        async with aiosqlite.connect(db.DB_PATH) as conn:
            cur = await conn.execute("SELECT x FROM estates ORDER BY id")
            assert [r[0] for r in await cur.fetchall()] == [1, 2, 3]
    db.DB_PATH = old_path
    print("estate cleanup: OK")


async def main_garrison_refund():
    """Гарнизон с удаляемой клетки возвращается владельцу, а не пропадает."""
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "game_garrison.db")
    await db.init_db()
    vk = 999428
    await db.create_player(vk, "ТестВозврат", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as conn:
        for i in range(5):
            await conn.execute(
                "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?,?,?,?,?,?)",
                (vk, "vyrubka", 1, 10 + i, 10, 9999999999))
        await conn.commit()
    await db.add_army(vk, "cavalry", 300)
    for i in range(5):
        await db.add_garrison(vk, 10 + i, 10, {"cavalry": 60})
    removed = await db.cleanup_estate_location_overflow()
    assert removed == 2
    army = await db.get_army(vk)
    assert army.get("cavalry", 0) == 300 + 120, army  # 2 гарнизона по 60 вернулись
    notes = await db.get_notifications(vk, 5)
    assert any("гарнизон вернулся" in n["text"] for n in notes)
    db.DB_PATH = old_path
    print("garrison refund on cleanup: OK")


if __name__ == "__main__":
    asyncio.run(main())
    asyncio.run(main_garrison_refund())
