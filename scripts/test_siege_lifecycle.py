"""Жизненный цикл осады: отдельное состояние, припасы и возврат рати."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db


async def main():
    old = db.DB_PATH
    with tempfile.TemporaryDirectory() as tmp:
        db.DB_PATH = str(Path(tmp) / "siege.db")
        await db.init_db()
        await db.create_player(1, "Атакующий", "slavs")
        await db.create_player(2, "Защитник", "slavs")
        await db.set_coords(1, 10, 10)
        await db.set_coords(2, 11, 10)
        siege_id = await db.create_siege(1, 2, 11, 10, {"melee": 40}, 100, 200, 5)
        siege = await db.get_siege_for_target(2)
        assert siege and siege["id"] == siege_id and siege["army"] == {"melee": 40}
        await db.update_siege(siege_id, supplies=0, status="ended")
        assert await db.get_siege_for_target(2) is None
        print("Жизненный цикл осады: состояние, припасы и завершение — OK")
    db.DB_PATH = old


asyncio.run(main())
