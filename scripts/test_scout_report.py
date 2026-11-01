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
    # Стена показывается заранее — одной строкой: уровень, название и живая
    # оценка прочности («на вид невысокая»), без чисел. Перки уровня и команду
    # штурма дозор не пересказывает: игроку не разжёвывают механику.
    wall_line = [line for line in report.splitlines() if line.startswith("🏰 Стена")]
    assert len(wall_line) == 1, report
    assert wall_line[0] == "🏰 Стена ур. 3 «Бойницы» — на вид невысокая.", wall_line[0]
    assert "прочность стены" not in report, report
    assert "оборона города" not in report, report
    assert "Приступ" not in report, report
    # Доклад всегда примерный, но говорит живой оценкой: «около 90 пехотинцев»,
    # а не числом до воина и не процентами (см. scripts/test_intel.py).
    войско = report.split("⚔ Войско")[1].split("🛡")[0]
    assert войско.startswith(" — "), войско
    assert "дозор: счёт" in войско.lower(), войско
    assert "пехотинцев" in войско, "род в донесении зовут по-своему: «пехотинцев»"
    assert "%" not in войско and "~" not in войско, войско
    # Отклонение ±30%: 100 → 70..130, 50 → 35..65 — и всё это круглыми числами.
    import re
    nums = [int(x) for x in re.findall(r"около (\d+)", войско)]
    assert nums, войско
    assert max(nums) <= 200, (nums, войско)
    assert all(n % 5 == 0 for n in nums if n >= 25), (nums, войско)
    assert "🛡 Подмога: около" in report, report
    assert "~" not in report.split("🛡 Подмога")[1], report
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
    assert "Войска не видно" in report, report
    assert "почти беззащитен" not in report, report
    # Стена снесена вместе с городом: разведка честно говорит, что стены нет.
    assert "🏰 Стены нет" in report, report
    print("Разведка беззащитного города: OK")

    await reset(va)
    await reset(vb)
    print("\nТЕСТ РАЗВЕДКИ ПРОЙДЕН")


asyncio.run(main())
