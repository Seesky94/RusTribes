"""Разведка города: примерный состав войск, укрепления и подмога."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM garrisons WHERE owner_vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_scout_report.db")
    await db.init_db()
    va, vb = 999601, 999602
    await reset(va)
    await reset(vb)

    # Цель с армией и частоколом.
    await db.create_player(va, "Цель", "polyane")
    await db.set_coords(va, 55, 55)
    await db.add_army(va, "melee", 100)
    await db.add_army(va, "carrier", 50)
    await db.start_construction(va, "chastokol", 3, 1)
    await db.finish_constructions(va, 2)

    # Чужая подмога на клетке города.
    await db.create_player(vb, "Помощник", "polyane")
    await db.set_coords(vb, 60, 60)
    await db.add_garrison(vb, 55, 55, {"melee": 30})

    report = await m.build_scout_report(999603, 55, 55)
    assert "🏛 Городище: ур." in report, report
    # Стена показывается заранее: уровень, прочность и что она даёт обороне,
    # плюс как её ломать — иначе игрок узнавал о стене уже под ней.
    assert "🏰 Стена ур. 3" in report, report
    assert "прочность 300" in report, report
    assert "оборона +9%" in report, report
    assert "залп со стены +15%" in report, report
    assert "Пролом делают осадным обозом" in report, report
    assert "⚔ Войско (примерно):" in report, report
    assert "Пехота: ~" in report or "Обозники: ~" in report, report
    # Отклонение ±30%: 100 → 70..130, 50 → 35..65; «Всего» — их сумма.
    import re
    nums = [int(x) for x in re.findall(r"~(\d+)", report)]
    assert nums, report
    assert max(nums) <= 200, (nums, report)
    assert "🛡 Подмога: ~" in report, report
    assert "Амбары:" in report, report
    print("Разведка города: OK\n" + "\n".join("  " + ln for ln in report.splitlines()[:8]))

    # Без войска — честная строка.
    await reset(va)
    await db.create_player(va, "Цель", "polyane")
    await db.set_coords(va, 55, 55)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (va,))
        await d.commit()
    report = await m.build_scout_report(999603, 55, 55)
    assert "город почти беззащитен" in report, report
    # Стена снесена вместе с городом: разведка честно говорит, что пролома
    # не потребуется, и не обещает осадной работы.
    assert "🏰 Стены нет" in report, report
    print("Разведка беззащитного города: OK")

    await reset(va)
    await reset(vb)
    print("\nТЕСТ РАЗВЕДКИ ПРОЙДЕН")


asyncio.run(main())
