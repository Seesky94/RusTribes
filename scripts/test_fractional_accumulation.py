"""Регрессионный тест дробного накопления добычи.

Исторический баг: фоновый тик гоняет всех игроков каждые ~5 секунд. При добыче
меньше 1 единицы за тик старый код делал int() на каждой порции и отбрасывал
дробь — у активных игроков (входящих часто) дерево/золото практически не
копились. Тест проверяет инвариант: 1000 коротких тиков по ~5 секунд должны в
сумме дать столько же дерева, сколько один длинный тик на то же время.
"""
import asyncio
import os
import sys
import io
import tempfile
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
from game import tick
from game.buildings import BUILDING_BY_CODE, build_time_sec, cost_for


SHORT_TICKS = 1000
STEP_SEC = 5
TOTAL_SEC = SHORT_TICKS * STEP_SEC


async def _fresh_player(db_path: str, vk: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "slovene")
    # Построить двор дровосека 1 ур — чтобы была измеримая добыча дерева.
    b = BUILDING_BY_CODE["dvor_drovoseka"]
    await db.spend_resources(vk, cost_for(b, 1))
    await db.start_construction(vk, b.code, 1, int(time.time()) + build_time_sec(b, 1))
    await db.finish_constructions(vk, int(time.time()) + build_time_sec(b, 1) + 1)


async def _rewind_last_tick(db_path: str, vk: int, seconds_ago: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        await d.execute(
            "UPDATE players SET last_tick = ? WHERE vk_id = ?",
            (int(time.time()) - seconds_ago, vk),
        )
        await d.commit()


async def _wood_now(db_path: str, vk: int) -> int:
    async with aiosqlite.connect(db_path) as d:
        cur = await d.execute("SELECT wood FROM players WHERE vk_id = ?", (vk,))
        row = await cur.fetchone()
        return row[0]


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_fractional.db")
    await db.init_db()
    vk_a, vk_b = 999101, 999102

    await _fresh_player(db.DB_PATH, vk_a)
    await _fresh_player(db.DB_PATH, vk_b)

    # Сценарий A: 1000 коротких тиков по ~5 секунд.
    base_a = await _wood_now(db.DB_PATH, vk_a)
    for _ in range(SHORT_TICKS):
        await _rewind_last_tick(db.DB_PATH, vk_a, STEP_SEC)
        p = await db.get_player(vk_a)
        assert p is not None
        await tick.collect(p)
    end_a = await _wood_now(db.DB_PATH, vk_a)
    gain_a = end_a - base_a

    # Сценарий B: один длинный тик на то же суммарное время.
    base_b = await _wood_now(db.DB_PATH, vk_b)
    await _rewind_last_tick(db.DB_PATH, vk_b, TOTAL_SEC)
    p = await db.get_player(vk_b)
    assert p is not None
    await tick.collect(p)
    end_b = await _wood_now(db.DB_PATH, vk_b)
    gain_b = end_b - base_b

    print(f"короткие тики ({SHORT_TICKS}×{STEP_SEC}s): дерево +{gain_a}")
    print(f"длинный тик ({TOTAL_SEC}s):              дерево +{gain_b}")

    # Должно быть положительно и сопоставимо по величине.
    assert gain_b > 0, f"длинный тик ничего не дал: +{gain_b}"
    assert gain_a > 0, f"короткие тики потеряли всё: +{gain_a}"

    # Ключевой инвариант: дробь между короткими тиками не должна теряться.
    # Погрешность — накладные расходы каждого collect (5с + ~микросекунды),
    # поэтому берём допуск 10%.
    assert gain_a >= gain_b * 0.9, f"короткие тики ({gain_a}) сильно < длинного ({gain_b})"
    assert gain_a <= gain_b * 1.1, f"короткие тики ({gain_a}) сильно > длинного ({gain_b})"

    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buildings WHERE vk_id IN (?,?)", (vk_a, vk_b))
        await d.execute("DELETE FROM players WHERE vk_id IN (?,?)", (vk_a, vk_b))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())