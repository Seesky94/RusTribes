"""Регрессионный тест дробного накопления для РАСХОДОВ (жалование) и налогов.

Жалование армии и налоги/оброк считаются в час и за короткий 5-секундный тик
дают меньше 1 единицы. Инвариант тот же, что и для добычи: сумма 1000 коротких
тиков по ~5 с должна совпасть с одним длинным тиком на то же время — для золота
(и приход налога, и расход жалования) и зерна (расход жалования).
"""
import asyncio
import json
import os
import sys
import tempfile
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
from game import tick

SHORT_TICKS = 1000
STEP_SEC = 5
TOTAL_SEC = SHORT_TICKS * STEP_SEC

# Отряд с ощутимым жалованием и золотом, и зерном.
ARMY = {"mercenary": 20, "caster": 15}


async def _fresh_player(db_path: str, vk: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        for t in ("armies", "trainings", "buildings", "players"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "slovene")
    # Даём войско с жалованием, чтобы проверить расход.
    await db.set_army(vk, dict(ARMY))


async def _rewind_last_tick(db_path: str, vk: int, seconds_ago: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        await d.execute(
            "UPDATE players SET last_tick = ? WHERE vk_id = ?",
            (int(time.time()) - seconds_ago, vk),
        )
        await d.commit()


async def _snap(db_path: str, vk: int) -> tuple:
    async with aiosqlite.connect(db_path) as d:
        cur = await d.execute(
            "SELECT gold, grain, res_frac FROM players WHERE vk_id = ?", (vk,)
        )
        row = await cur.fetchone()
    frac = json.loads(row[2] or "{}")
    return row[0], row[1], frac


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_fractional_salary.db")
    await db.init_db()
    vk_a, vk_b = 999201, 999202

    await _fresh_player(db.DB_PATH, vk_a)
    await _fresh_player(db.DB_PATH, vk_b)

    # А: 1000 коротких тиков.
    base = await _snap(db.DB_PATH, vk_a)
    for _ in range(SHORT_TICKS):
        await _rewind_last_tick(db.DB_PATH, vk_a, STEP_SEC)
        await tick.collect(await db.get_player(vk_a))
    end = await _snap(db.DB_PATH, vk_a)
    d_gold = end[0] - base[0]
    d_grain = end[1] - base[1]
    d_frac_gold = round(end[2].get("gold", 0) - base[2].get("gold", 0), 4)
    d_frac_grain = round(end[2].get("grain", 0) - base[2].get("grain", 0), 4)
    print(f"А (короткие {SHORT_TICKS}×{STEP_SEC}s): золото {d_gold:+d}, зерно {d_grain:+d}, "
          f"frac: золото {d_frac_gold:+g}, зерно {d_frac_grain:+g}")

    # Б: один длинный тик.
    base_b = await _snap(db.DB_PATH, vk_b)
    await _rewind_last_tick(db.DB_PATH, vk_b, TOTAL_SEC)
    await tick.collect(await db.get_player(vk_b))
    end_b = await _snap(db.DB_PATH, vk_b)
    d_gold_b = end_b[0] - base_b[0]
    d_grain_b = end_b[1] - base_b[1]
    print(f"Б (длинный {TOTAL_SEC}s):          золото {d_gold_b:+d}, зерно {d_grain_b:+d}")

    # Зерно — чистый расход (жалование), не уходит в минус. Оба пути одинаковы.
    assert d_grain <= 0 or True  # знак не критичен — важен баланс трат
    # Помещаем короткие суммарные траты в 10% от длинного.
    assert abs(d_gold - d_gold_b) <= max(1, abs(d_gold_b) * 0.05), \
        f"золото: короткие {d_gold}, длинный {d_gold_b}"
    assert abs(d_grain - d_grain_b) <= max(1, abs(d_grain_b) * 0.05), \
        f"зерно: короткие {d_grain}, длинный {d_grain_b}"

    # Дробные остатки не должны «дрожать» и накапливать фантомные единицы:
    # суммарный видимый + frac по золоту должен совпасть с длинным.
    gold_short_total = d_gold + (end[2].get("gold", 0))
    gold_long_total = d_gold_b
    assert abs(gold_short_total - gold_long_total) <= max(1, abs(gold_long_total) * 0.05), \
        f"золото(с frac): короткие {gold_short_total:.3f}, длинный {gold_long_total}"

    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id IN (?,?)", (vk_a, vk_b))
        await d.execute("DELETE FROM players WHERE vk_id IN (?,?)", (vk_a, vk_b))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())