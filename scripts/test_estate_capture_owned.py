"""Захват занятого владения передаёт его новому владельцу."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_estate_capture_owned.db")
    await db.init_db()
    va, vb = 999501, 999502
    for vk in (va, vb):
        async with aiosqlite.connect(db.DB_PATH) as d:
            for t in ("players", "buildings", "armies", "estates", "marches"):
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
            await d.commit()
    await db.create_player(va, "Владелец", "polyane")
    await db.set_coords(va, 40, 40)
    await db.create_player(vb, "Захватчик", "polyane")
    await db.set_coords(vb, 45, 45)

    # Владение принадлежит va (x=50, y=50).
    import time
    estate_id = await db.create_wild_estate(50, 50, "pastbische", 2, int(time.time()) + 86400 * 30)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE estates SET vk_id=? WHERE id=?", (va, estate_id))
        await d.commit()
    # У va нет гарнизона/войск — захватчик легко побеждает.
    await db.add_army(vb, "melee", 50)

    march = {
        "vk_id": vb,
        "x": 50,
        "y": 50,
        "kind": "estate_capture",
        "army": {"melee": 50},
    }
    await game_main.handle_estate_capture_arrival(march)

    estate = await db.get_estate_at(50, 50)
    assert estate is not None, "владение исчезло"
    assert int(estate["vk_id"]) == vb, f"владелец не сменился: {estate['vk_id']}"

    owned = await db.get_estates(vb)
    assert any(int(e["x"]) == 50 and int(e["y"]) == 50 for e in owned), "владения нет в списке захватчика"
    # Армия после боя не должна исчезнуть полностью (потери малы).
    army = await db.get_army(vb)
    assert army.get("melee", 0) > 0, f"вся армия пропала: {army}"
    print("Захват занятого владения: OK (владелец сменён, армия на месте)")


asyncio.run(main())
