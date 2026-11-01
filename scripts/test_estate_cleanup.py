import asyncio
import os
import sys
import tempfile
import time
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
        # Две дачи хозяина и пять диких в одной локации. Чистка обязана
        # оставить обе дачи и только одно самое старое дикое владение.
        for i in range(2):
            await conn.execute(
                "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?,?,?,?,?,?)",
                (vk, "vyrubka", 1, 10 + i, 10, 9999999999))
        for i in range(5):
            await conn.execute(
                "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?,?,?,?,?,?)",
                (0, "vyrubka", 1, 12 + i, 10, 9999999999))
        await conn.commit()
    await db.add_army(vk, "cavalry", 300)
    for x in (13, 14, 15, 16):
        await db.add_garrison(vk, x, 10, {"cavalry": 60})
    removed = await db.cleanup_estate_location_overflow()
    assert removed == 4, removed
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute("SELECT x, vk_id FROM estates ORDER BY id")
        left = [(r[0], r[1]) for r in await cur.fetchall()]
    assert left == [(10, vk), (11, vk), (12, 0)], left
    army = await db.get_army(vk)
    assert army.get("cavalry", 0) == 300 + 240, army  # 4 гарнизона по 60 вернулись
    notes = await db.get_notifications(vk, 5)
    assert any("Гарнизон вернулся" in n["text"] for n in notes)
    db.DB_PATH = old_path
    print("garrison refund on cleanup: OK")


async def main_raid_loss():
    """Разорённая дача отдаёт гарнизон домой и называется в вести по имени."""
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "game_raid_loss.db")
    await db.init_db()
    vk = 999430
    await db.create_player(vk, "ТестРазор", "slovene")
    await db.add_estate(vk, "vyrubka", 1, x=30, y=30,
                        expires_at=int(time.time()) + 86400)
    await db.add_garrison(vk, 30, 30, {"cavalry": 40})
    before = (await db.get_army(vk)).get("cavalry", 0)
    lost = await db.remove_random_estate(vk)
    assert lost and lost["type"] == "vyrubka", lost
    assert lost["returned_army"] == {"cavalry": 40}, lost
    assert await db.get_estate_at(30, 30) is None
    assert await db.get_garrisons_at(30, 30) == []
    assert (await db.get_army(vk)).get("cavalry", 0) == before + 40
    from game.raids import format_estate_loss
    text = format_estate_loss(lost)
    assert "Вырубка" in text and "(30, 30)" in text, text
    assert "конница ×40" in text, text
    db.DB_PATH = old_path
    print("raid loss returns garrison and names estate: OK")


async def main_area_keeps_owned():
    """Чистка кадра карты не трогает дачи игрока, даже если локация полна."""
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "game_area_cleanup.db")
    await db.init_db()
    vk = 999429
    await db.create_player(vk, "ТестКарта", "slovene")
    async with aiosqlite.connect(db.DB_PATH) as conn:
        for i in range(2):
            await conn.execute(
                "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?,?,?,?,?,?)",
                (vk, "varnitsa", 1, 20 + i, 20, 9999999999))
        for i in range(4):
            await conn.execute(
                "INSERT INTO estates (vk_id, type, tier, x, y, expires_at) VALUES (?,?,?,?,?,?)",
                (0, "vyrubka", 1, 22 + i, 20, 9999999999))
        await conn.commit()
    removed = await db.cleanup_estates_in_area(20, 20, 29, 29)
    assert removed == 3, removed
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute("SELECT x, vk_id, type FROM estates ORDER BY id")
        left = [(r[0], r[1], r[2]) for r in await cur.fetchall()]
    assert [(x, owner) for x, owner, _ in left] == [(20, vk), (21, vk), (22, 0)], left
    assert left[0][2] == "varnitsa" and left[1][2] == "varnitsa", left
    db.DB_PATH = old_path
    print("map-area cleanup keeps owned estates: OK")


if __name__ == "__main__":
    asyncio.run(main())
    asyncio.run(main_garrison_refund())
    asyncio.run(main_raid_loss())
    asyncio.run(main_area_keeps_owned())
