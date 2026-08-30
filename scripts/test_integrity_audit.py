"""Аудит целостности: integrity_audit удаляет ряды, ссылающиеся на
несуществующих игроков, но не трогает дикие владения (vk_id=0) и живые ряды."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_integrity.db")
    await db.init_db()

    vk = 990001
    ghost = 999999  # игрока нет
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)

    async with aiosqlite.connect(db.DB_PATH) as d:
        # Живые ряды: должны остаться.
        await d.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at) VALUES (?, 1, 1, '{}', 0)",
            (vk,))
        await d.execute(
            "INSERT INTO estates (vk_id, type, tier, x, y) VALUES (?, 'vyrubka', 1, 2, 2)",
            (vk,))
        await d.execute(
            "INSERT INTO garrisons (owner_vk_id, x, y, army_json) VALUES (?, 3, 3, '{}')",
            (vk,))
        # Дикое владение (vk_id=0): должно остаться.
        await d.execute(
            "INSERT INTO estates (vk_id, type, tier, x, y) VALUES (0, 'kopi', 1, 4, 4)")
        # Битые ряды: должны удалиться.
        await d.execute(
            "INSERT INTO marches (vk_id, x, y, army_json, ready_at) VALUES (?, 5, 5, '{}', 0)",
            (ghost,))
        await d.execute(
            "INSERT INTO transfers (vk_from, x, y, res_json, ready_at) VALUES (?, 6, 6, '{}', 0)",
            (ghost,))
        await d.execute(
            "INSERT INTO estates (vk_id, type, tier, x, y) VALUES (?, 'kamenolomnya', 1, 7, 7)",
            (ghost,))
        await d.execute(
            "INSERT INTO garrisons (owner_vk_id, x, y, army_json) VALUES (?, 8, 8, '{}')",
            (ghost,))
        await d.commit()

        removed = await db.integrity_audit(d)

    assert removed == 4, removed

    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT COUNT(*) FROM marches WHERE vk_id=?", (ghost,))
        assert (await cur.fetchone())[0] == 0
        cur = await d.execute("SELECT COUNT(*) FROM transfers WHERE vk_from=?", (ghost,))
        assert (await cur.fetchone())[0] == 0
        cur = await d.execute("SELECT COUNT(*) FROM estates WHERE vk_id=?", (ghost,))
        assert (await cur.fetchone())[0] == 0
        cur = await d.execute("SELECT COUNT(*) FROM garrisons WHERE owner_vk_id=?", (ghost,))
        assert (await cur.fetchone())[0] == 0
        # Живое и дикое владения на месте.
        cur = await d.execute("SELECT COUNT(*) FROM estates WHERE vk_id=?", (vk,))
        assert (await cur.fetchone())[0] == 1
        cur = await d.execute("SELECT COUNT(*) FROM estates WHERE vk_id=0")
        assert (await cur.fetchone())[0] == 1
        cur = await d.execute("SELECT COUNT(*) FROM marches WHERE vk_id=?", (vk,))
        assert (await cur.fetchone())[0] == 1

    # init_db сам прогоняет аудит: вставим битый ряд и вызовем init_db снова.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO expeditions (vk_id, tier, ready_at, army_json) VALUES (?, 1, 0, '{}')",
            (ghost,))
        await d.commit()
    await db.init_db()
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT COUNT(*) FROM expeditions WHERE vk_id=?", (ghost,))
        assert (await cur.fetchone())[0] == 0

    print("ТЕСТ ЦЕЛОСТНОСТИ ПРОЙДЕН: битые ссылки удалены, дикие владения и живые ряды целы")


asyncio.run(main())
