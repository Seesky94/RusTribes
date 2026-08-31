"""Интеграция осадного марша с текущим разрешателем походов."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db
import main as game_main


async def main():
    old = db.DB_PATH
    with tempfile.TemporaryDirectory() as tmp:
        db.DB_PATH = str(Path(tmp) / "siege_march.db")
        await db.init_db()
        await db.create_player(1, "Осаждающий", "slavs")
        await db.create_player(2, "Защитник", "slavs")
        await db.set_coords(1, 10, 10)
        await db.set_coords(2, 11, 10)
        await db.add_army(1, "melee", 100)
        await db.add_army(2, "melee", 1)
        await game_main.resolve_march({"vk_id": 1, "x": 11, "y": 10,
                                       "army": {"melee": 100}, "kind": "siege"})
        siege = await db.get_siege_for_target(2)
        assert siege and siege["attacker_vk_id"] == 1
        assert siege["status"] == "active"
        print("Осадный марш: первый бой и активное осадное состояние — OK")
    db.DB_PATH = old


asyncio.run(main())
