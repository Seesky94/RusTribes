"""Летопись: бои, походы и экспедиции записываются и видны в «Вестях»."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches", "battle_history", "notifications"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_battle_history.db")
    await db.init_db()
    va, vb = 999801, 999802
    await reset(va)
    await reset(vb)

    await db.create_player(va, "Атакующий", "polyane")
    await db.set_coords(va, 40, 40)
    await db.create_player(vb, "Жертва", "polyane")
    await db.set_coords(vb, 60, 60)
    # Щит молодого города проверяется отдельно; здесь нужен обычный бой.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vb,))
        await d.commit()
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (va,))
        await d.commit()
    await db.add_army(va, "melee", 100)

    # 1. Бой города: обе стороны получают запись в летопись.
    msg = Msg(va)
    await m.try_attack(msg, dict(await db.get_player(va)), 60, 60,
                       requested={"melee": 100}, march_kind="attack")
    marches = await db.get_marches(va)
    assert len(marches) == 1, marches
    await m.resolve_march(marches[0])
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (va,))
        await d.commit()
    hist_a = await db.get_history(va)
    hist_d = await db.get_history(vb)
    assert hist_a and hist_a[0]["icon"] == "⚔" and "победа" in hist_a[0]["title"], hist_a
    assert hist_d and hist_d[0]["icon"] == "🛡" and "поражение" in hist_d[0]["title"], hist_d
    print("1. бой города записан обеим сторонам: OK")

    # 2. Разорение лагеря.
    await db.spawn_camp(50, 52, 100)
    await db.add_army(va, "melee", 100)
    msg = Msg(va)
    await m.try_destroy_camp(msg, dict(await db.get_player(va)), 50, 52, full=True)
    marches = await db.get_marches(va)
    assert marches, "поход на лагерь не создан"
    await m.resolve_camp_destroy(marches[0])
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (va,))
        await d.commit()
    hist = await db.get_history(va)
    assert any(h["title"].startswith("Лагерь ватаги") for h in hist), hist
    print("2. разорение лагеря записано: OK")

    # 3. Захват владения.
    eid = await db.create_wild_estate(70, 70, "pastbische", 1, int(__import__("time").time()) + 86400 * 30)
    assert eid, "владение не создано"
    await db.add_army(va, "melee", 100)
    msg = Msg(va)
    await m.handle_estate_capture(msg, dict(await db.get_player(va)), 70, 70,
                                  selected={"melee": 50})
    marches = [x for x in await db.get_marches(va) if x["kind"] == "estate_capture"]
    assert marches, "поход на захват не создан"
    await m.handle_estate_capture_arrival(marches[0])
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=?", (va,))
        await d.commit()
    hist = await db.get_history(va)
    assert any(h["title"].startswith("Владение") for h in hist), hist
    print("3. захват владения записан: OK")

    # 4. Вести показывают летопись.
    msg = Msg(va)
    await m.send_notifications_menu(msg, dict(await db.get_player(va)))
    text = " ".join(msg.answers)
    assert "🏛 Летопись" in text, text
    assert "⚔" in text or "🔥" in text or "🏞" in text, text
    print("4. «Вести» показывают летопись: OK")

    await reset(va)
    await reset(vb)
    print("\nТЕСТ ЛЕТОПИСИ ПРОЙДЕН")


asyncio.run(main())
