import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aiosqlite
import db

async def main():
    old = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "siege_sweeper.db")
    await db.init_db()
    await db.create_player(1, "Атакующий", "slavs")
    siege_id = await db.create_siege(1, 2, 10, 10, {"melee": 12}, 1, int(time.time()) - 1, 0)
    siege = await db.get_active_sieges()
    assert siege and siege[0]["id"] == siege_id
    await db.update_siege(siege_id, status="ended")
    assert not await db.get_active_sieges()
    db.DB_PATH = old
    print("Состояние осады и истечение срока — OK")

asyncio.run(main())
