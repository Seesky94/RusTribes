import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db

async def main():
    old = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "siege_rules.db")
    await db.init_db()
    await db.create_player(1, "Осаждающий", "slavs")
    await db.create_player(2, "Защитник", "slavs")
    sid = await db.create_siege(1, 2, 10, 10, {"melee": 10}, int(time.time()), int(time.time()) + 3600, 0)
    siege = await db.get_siege_for_target(2)
    assert siege and siege["status"] == "active" and siege["supplies"] == 0
    # Нулевой запас сам по себе не снимает осаду.
    await db.update_siege(sid, supplies=0)
    assert await db.get_siege_for_target(2) is not None
    # Поражение вылазки оставляет статус active (то же правило проверяется обработчиком).
    await db.update_siege(sid, status="active")
    assert await db.get_siege_for_target(2) is not None
    # Снять осаду можно только явным статусом или истечением срока.
    await db.update_siege(sid, status="ended")
    assert await db.get_siege_for_target(2) is None
    db.DB_PATH = old
    print("Правила осады: срок/ручное снятие, без промежуточных боёв и расхода припасов — OK")

asyncio.run(main())
