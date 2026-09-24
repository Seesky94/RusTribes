"""Регрессионный тест потолка амбаров при начислении добычи.

Исторический баг: `apply_loot` считал вместимость «голой» формулой без науки
«Житница» (90 000 вместо 108 000) и писал запас как `min(запас + приход, 90 000)`.
У игрока с полными амбарами (108 000) любое начисление — событие, караван, лут
из боя — ОБРЕЗАЛО запас ВНИЗ: находка «золото +495» съедала всё золото сверх
90 000, а весть при этом обещала прибавку.

Проверяем два инварианта:
1. начисление никогда не уменьшает запас;
2. потолок совпадает с тем, что обещает экран и по которому копит тик.

О том, что остаток виден в вести, а не только в журнале — `test_loot_news`.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
from game.buildings import city_storage_cap, storage_cap

VK = 999777


async def _mount(db_path: str) -> None:
    async with aiosqlite.connect(db_path) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (VK,))
        await d.execute("DELETE FROM buildings WHERE vk_id=?", (VK,))
        await d.execute("DELETE FROM sciences WHERE vk_id=?", (VK,))
        await d.execute("DELETE FROM players WHERE vk_id=?", (VK,))
        await d.commit()
    await db.create_player(VK, "Тест", "slovene")
    async with aiosqlite.connect(db_path) as d:
        # Клети 10 ур. + «Житница»: экран обещает 108 000, а не 90 000.
        await d.execute("UPDATE buildings SET level=10 WHERE vk_id=? AND code='kleti'", (VK,))
        await d.execute("INSERT INTO sciences (vk_id, code) VALUES (?, 'zhitnitsa')", (VK,))
        await d.execute("UPDATE players SET gold=?, grain=?, stone=? WHERE vk_id=?",
                        (95000, 108000, 90000, VK))
        await d.commit()


async def main() -> None:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_loot_cap.db")
    await db.init_db()
    await _mount(db.DB_PATH)

    levels = await db.get_levels(VK)
    learned = await db.get_sciences(VK)
    cap = city_storage_cap(levels, learned)
    assert cap == 108000, "потолок города: {}".format(cap)
    assert storage_cap(10) == 90000, "голый потолок без науки — 90 000"
    print("1. потолок: экран и тик видят 108 000 (с «Житницей»): OK")

    # Находка сверх старого «голого» потолка не должна ничего съесть.
    left = await db.apply_loot(VK, {"gold": 495})
    assert not left, left
    p = dict(await db.get_player(VK))
    assert p["gold"] == 95495, "золото: {}".format(p["gold"])
    print("2. «тайник +495 золота» при 95 000: запас вырос, а не обрезался: OK")

    # Полные амбары: прибавка не влезает — уходит в остаток (а не режет запас).
    left = await db.apply_loot(VK, {"grain": 630})
    assert left == {"grain": 630}, "остаток: {}".format(left)
    p = dict(await db.get_player(VK))
    assert p["grain"] == 108000, "еда: {}".format(p["grain"])
    print("3. «охотники +630 еды» на полных амбарах: запас цел (108 000): OK")

    # А вот у Stone место есть: обычная добыча проходит целиком.
    await db.deduct_resources(VK, {"stone": 40000})
    left = await db.apply_loot(VK, {"stone": 2500})
    assert not left, left
    p = dict(await db.get_player(VK))
    assert p["stone"] == 52500, "камень: {}".format(p["stone"])
    print("4. обычная добыча влезает целиком: OK")

    # И переполнение в конце: запас до потолка, остаток — наружу, без потерь.
    left = await db.apply_loot(VK, {"stone": 60000})
    assert left == {"stone": 4500}, "остаток: {}".format(left)
    p = dict(await db.get_player(VK))
    assert p["stone"] == 108000, "камень: {}".format(p["stone"])
    print("5. переполнение: остаток вернулся, запас по потолку: OK")

    print("test_loot_cap: OK")


asyncio.run(main())
