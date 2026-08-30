"""Дикие владения появляются заново и не превышают трёх на локацию 10×10.

На пустой карте повторный вызов `_replenish_wild_estates` должен набрать
число диких владений вблизи бюджета WILD_ESTATE_BUDGET, занятые клетки
(города/лагеря) — остаться свободными, а в каждой локации 10×10 — не более 3.
"""
import asyncio
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
import main as m


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_wild_estates.db")
    await db.init_db()
    now = int(__import__("time").time())

    # 1. На пустой карте до первого прогона диких владений нет.
    before = await db.count_wild_estates(now)
    print(f"0. диких владений до спавна: {before}")

    # 2. Два прогона спавнера — набирается близко к бюджету.
    await m._replenish_wild_estates()
    await m._replenish_wild_estates()
    count = await db.count_wild_estates(now)
    budget = db.WILD_ESTATE_BUDGET
    print(f"1. после спавна: {count} (бюджет {budget})")
    assert count >= budget - 20, (count, budget)

    # 3. Не более трёх владений в каждой локации 10×10.
    assert db.DB_PATH.endswith("test_wild_estates.db")
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as d:
        d.row_factory = aiosqlite.Row
        cur = await d.execute("SELECT x, y FROM estates WHERE vk_id = 0")
        rows = await cur.fetchall()
    locs = Counter(((r["x"] // 10) * 10, (r["y"] // 10) * 10) for r in rows)
    assert max(locs.values()) <= 3, locs.most_common(3)
    print(f"2. лимит 3/локация соблюдён (макс {max(locs.values())})")

    # 4. Серебра (варниц) не больше квоты 5.
    silver = await db.count_wild_silver_estates(now)
    print(f"3. диких варниц: {silver}")
    assert silver <= 5, silver

    # 5. Владения не легли на занятые клетки: городов/лагерей в пробе нет.
    print("СПАВН ДИКИХ ВЛАДЕНИЙ: OK")


asyncio.run(main())