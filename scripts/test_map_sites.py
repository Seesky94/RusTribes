# -*- coding: utf-8 -*-
"""События на карте: капище, залежь, деревня, гонка за местом и срок."""

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import screens.site as site_screen
from game.sites import SITE_TYPES
from game.worldmap import render_viewport


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_sites.db")
    await db.init_db()
    vk = 999800
    await db.create_player(vk, "Тест", "polyane")
    await db.add_army(vk, "melee", 1000)
    now = int(time.time())

    assert set(SITE_TYPES) == {"village", "ambush", "shrine", "deposit"}
    print("1. четыре вида событий на месте: OK")

    # Капище: выбор науки, место исчезает, отряд идёт домой.
    shrine = await db.spawn_site("shrine", 50, 50, 0, {}, 20, 300, now + 3600)
    assert await db.get_site_at(50, 50)
    before = (await db.get_player(vk))["science_points"]
    m = await db.start_march(vk, 50, 50, {"melee": 1}, now - 1,
                             kind="site_science", target_kind="site",
                             target_id=shrine)
    await site_screen.resolve_site_action(m)
    after = (await db.get_player(vk))["science_points"]
    assert after >= before + 20, (before, after)
    assert await db.get_site(shrine) is None, "капище не исчезло"
    assert any(x["kind"] == "return" for x in await db.get_marches(vk)), "отряд не пошёл домой"
    print("2. капище: наука, исчезновение, возврат: OK")

    # Гонка: одно место достаётся только одному.
    second = await db.spawn_site("shrine", 51, 51, 0, {}, 5, 50, now + 3600)
    first_take = await db.take_site(second, now)
    second_take = await db.take_site(second, now)
    assert first_take and second_take is None, (first_take, second_take)
    print("3. гонка за местом: второй получает пусто: OK")

    # Залежь: добыча ограничена грузоподъёмностью отряда.
    deposit = await db.spawn_site("deposit", 60, 60, 0,
                                  {"iron": 10000}, 0, 0, now + 3600)
    await db.add_army(vk, "melee", 1000)
    m = await db.start_march(vk, 60, 60, {"melee": 100}, now - 1,
                             kind="site_mine", target_kind="site",
                             target_id=deposit)
    await site_screen.resolve_site_action(m)
    returns = [x for x in await db.get_marches(vk) if x["kind"] == "return"]
    assert returns, "обоз не пошёл домой"
    assert returns[-1]["loot"].get("iron", 0) < 10000, returns[-1]["loot"]
    assert await db.get_site(deposit) is None
    print("4. залежь: вывоз по грузоподъёмности: OK")

    # Деревня: бой с охраной, при победе место исчезает.
    await db.add_army(vk, "melee", 2000)
    village = await db.spawn_site("village", 70, 70, 1, {"grain": 100, "wood": 50},
                                  0, 0, now + 3600)
    m = await db.start_march(vk, 70, 70, {"melee": 2000}, now - 1,
                             kind="site_raid", target_kind="site",
                             target_id=village)
    await site_screen.resolve_site_action(m)
    assert await db.get_site(village) is None, "деревня не разорена"
    print("5. деревня: бой и разорение: OK")

    # Срок: просроченное место уходит.
    expired = await db.spawn_site("ambush", 80, 80, 10, {"gold": 10}, 0, 0, now - 1)
    assert await db.get_site(expired) is None
    await db.expire_sites(now)
    print("6. срок события: просроченное не отдаётся: OK")

    # Карта рисует знак события.
    frame = render_viewport(50, 50, {}, sites={(50, 50): "🕯"})
    assert "🕯" in frame, frame
    print("7. карта: знак события виден: OK")

    # Спавн: пустой мир получает событие, занятые клетки не трогаются.
    import game.sweepers as sw
    original = sw.random.random
    sw.random.random = lambda: 0.0
    try:
        await sw._replenish_sites()
    finally:
        sw.random.random = original
    assert await db.count_sites(now) >= 1, "событие не появилось"
    print("8. спавн: новое событие встало на карту: OK")

    print("\nВСЁ: события на карте работают")
    await db.close_sessions()


if __name__ == "__main__":
    asyncio.run(main())
