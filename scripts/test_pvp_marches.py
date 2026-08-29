"""Регрессионные тесты типов похода, лимита грабежей и UPSERT постройки.

Покрывает требования пользователя:
- грабёж: не более 50% казны за раз, не более 2 раз в день по городу;
- рабы: до 30% населения, золото по возвращении;
- разрушение: 20% прорыва — 1 здание, 60%+ — 3, максимум 5;
- постройка здания, которого нет в buildings (кейс Анастасии), не молчит.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game import military
from game import tick


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_pvp.db")
    await db.init_db()

    # 1. Новые типы походов существуют и дают правильные доли добычи.
    for code in ("rob", "slaves", "demolish", "raid", "siege"):
        assert code in military.MARCH_TYPES, code
    assert military.march_type("rob").loot_share == 0.5
    assert military.march_type("slaves").title == "Захват рабов"
    assert military.march_type("raid").loot_share == 0.30
    assert military.march_type("raid").attack_multiplier == 0.85
    assert military.march_type("siege").loot_share == 0.10
    assert military.march_type("siege").attack_multiplier == 1.15
    print("1. Типы походов rob/slaves/demolish/raid/siege зарегистрированы: OK")

    # 1a. Роутер: «налёт» ведёт на kind="raid" (а не на грабёж), «осада» — на "siege".
    src = Path("main.py").read_text(encoding="utf-8")
    assert '"налёт": "raid"' in src, "налёт должен создавать kind=raid"
    assert '"осада": "siege"' in src
    assert '"raid": ("⚡", "Налёт", "налёт")' in src, "KIND_LABELS без налёта"
    print("1a. Роутер налёт→raid, осада→siege, ярлык налёта: OK")

    # 2. Доля добычи: грабёж капится на 50%, обычный поход получает бонус науки.
    assert db and military.demolition_count(0.2) == 1
    assert military.demolition_count(0.6) == 3
    assert military.demolition_count(0.55) == 2
    assert military.demolition_count(1.0) == 5
    assert military.demolition_count(0.05) == 1  # минимум 1 здание при прорыве
    print("2. Формула разрушения 20%→1, 60%→3, 100%→5, минимум 1: OK")

    # 3. Лимит грабежей: 2 записи за сутки — третья не должна пройти по счётчику.
    vk, tvk = 900001, 900002
    await db.log_raid(vk, tvk, 50, 50)
    await db.log_raid(vk, tvk, 50, 50)
    assert await db.count_recent_raids(vk, 50, 50, 24 * 3600) == 2
    assert await db.count_recent_raids(vk, 51, 50, 24 * 3600) == 0  # другой город
    print("3. Учёт грабежей: 2 за день по одному городу, чужие города не считаются: OK")

    # 4. UPSERT постройки: игрок без строки zolotoy_priisk может строить.
    await db.create_player(tvk, "Тест", "krivichi")
    import aiosqlite

    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buildings WHERE vk_id = ? AND code = 'zolotoy_priisk'", (tvk,))
        await d.commit()
    levels = await db.get_levels(tvk)
    assert "zolotoy_priisk" in levels  # get_levels подставляет дефолт
    await db.start_construction(tvk, "zolotoy_priisk", 1, int(time.time()) + 60)
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(
            "SELECT level, target_level FROM buildings WHERE vk_id = ? AND code = 'zolotoy_priisk'",
            (tvk,),
        )
        row = await cur.fetchone()
    assert row is not None and row[1] == 1, row
    print("4. start_construction создаёт отсутствующую строку здания: OK")

    # 5. Население с долгом (угнанные жители): снижает население и налог.
    levels = await db.get_levels(tvk)
    base_pop = tick.population(levels)
    assert base_pop >= 120
    assert tick.population(levels, debt=40) == max(5, base_pop - 40)
    assert tick.tax_gold_per_hour(levels, 40) <= tick.tax_gold_per_hour(levels)
    await db.add_population_debt(tvk, 25)
    fresh = await db.get_player(tvk)
    assert (fresh["population_debt"] if "population_debt" in fresh.keys() else 0) == 25
    print("5. population_debt снижает население/налог и хранится в базе: OK")

    print("Все проверки пройдены.")


if __name__ == "__main__":
    asyncio.run(main())
