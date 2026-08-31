"""Регрессионный тест дробного накопления серебра и науки.

Ресурсы уже проверены (test_fractional_accumulation). Здесь те же инварианты
для двух оставшихся «ленивых» значений:
  * серебро с варниц — добыча < 1/ч, раньше round(..., 2) обнулял доли
    на коротких 5-секундных тиках;
  * очки науки — раньше round(..., 1) в add_science_points обнулял доли.

Сумма 1000 коротких тиков по ~5 с должна совпасть с одним длинным тиком
на то же суммарное время.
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


async def _fresh_player(db_path: str, vk: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        for t in ("armies", "trainings", "buildings", "estates", "players"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "slovene")
    # Варница 3 ур даёт 0.8*3 = 2.4 серебра/ч — меньше 1 за 5-секундный тик.
    await db.add_estate(vk, "varnitsa", 3, 1, 1, int(time.time()) + 86400 * 30)


async def _rewind_last_tick(db_path: str, vk: int, seconds_ago: int) -> None:
    async with aiosqlite.connect(db_path) as d:
        await d.execute(
            "UPDATE players SET last_tick=? WHERE vk_id=?",
            (int(time.time()) - seconds_ago, vk),
        )
        await d.commit()


async def _snap(db_path: str, vk: int) -> tuple:
    async with aiosqlite.connect(db_path) as d:
        cur = await d.execute(
            "SELECT silver, science_points, res_frac FROM players WHERE vk_id=?", (vk,)
        )
        row = await cur.fetchone()
    frac = json.loads(row[2] or "{}")
    return row[0], row[1], frac


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_fractional_silver.db")
    await db.init_db()
    vk_a, vk_b = 999301, 999302

    await _fresh_player(db.DB_PATH, vk_a)
    await _fresh_player(db.DB_PATH, vk_b)

    # А: 1000 коротких тиков.
    base = await _snap(db.DB_PATH, vk_a)
    for _ in range(SHORT_TICKS):
        await _rewind_last_tick(db.DB_PATH, vk_a, STEP_SEC)
        await tick.collect(await db.get_player(vk_a))
    end = await _snap(db.DB_PATH, vk_a)
    d_silver = end[0] - base[0]
    d_sci = round(end[1] - base[1], 4)
    d_frac_silver = round(end[2].get("silver", 0) - base[2].get("silver", 0), 4)
    silver_total = d_silver + d_frac_silver
    print(f"А (короткие {SHORT_TICKS}×{STEP_SEC}s): серебро видимое +{d_silver}, "
          f"frac +{d_frac_silver}, всего {silver_total:.4f}; наука +{d_sci}")

    # Б: один длинный тик на то же время.
    base_b = await _snap(db.DB_PATH, vk_b)
    await _rewind_last_tick(db.DB_PATH, vk_b, TOTAL_SEC)
    await tick.collect(await db.get_player(vk_b))
    end_b = await _snap(db.DB_PATH, vk_b)
    d_silver_b = end_b[0] - base_b[0]
    d_frac_silver_b = end_b[2].get("silver", 0) - base_b[2].get("silver", 0)
    silver_total_b = d_silver_b + d_frac_silver_b
    d_sci_b = round(end_b[1] - base_b[1], 4)
    print(f"Б (длинный {TOTAL_SEC}s):          серебро видимое +{d_silver_b}, "
          f"frac +{d_frac_silver_b}, всего {silver_total_b:.4f}; наука +{d_sci_b}")

    # Серебро: короткие тики не должны терять доли (допуск 10%).
    assert silver_total_b > 0, f"длинный тик не дал серебра: {silver_total_b}"
    assert silver_total >= silver_total_b * 0.9, \
        f"серебро на коротких тиках потеряно: {silver_total} vs {silver_total_b}"
    assert silver_total <= silver_total_b * 1.1, \
        f"серебро на коротких тиках раздулось: {silver_total} vs {silver_total_b}"

    # Наука: короткие тики копят так же, как длинный.
    assert d_sci_b > 0, f"длинный тик не дал науки: +{d_sci_b}"
    assert abs(d_sci - d_sci_b) <= max(0.001, abs(d_sci_b) * 0.1), \
        f"наука: короткие {d_sci}, длинный {d_sci_b}"

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("armies", "trainings", "buildings", "estates", "players"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id IN (?,?)", (vk_a, vk_b))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
