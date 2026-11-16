# -*- coding: utf-8 -*-
"""Вести о добыче говорят, когда амбары полны и прибавка не влезла.

Игрок должен видеть это в самой вести — в находке, кургане, вести о возвращении
рати или о награбленном караване, — а не разбираться потом по журналу ресурсов.
Проверяем каждую такую весть на игроке с полными амбарами: строка «Амбары полны»
обязана быть там, где сказано про добычу.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from game import sweepers
from game.kurgans import TIERS, format_report, resolve_expedition
from game.messaging import overflow_line

VK = 999778
CAP = 108000  # потолок амбаров с наукой «Житница»


async def _mount() -> None:
    async with aiosqlite.connect(db.DB_PATH) as d:
        for table in ("armies", "buildings", "sciences", "notifications", "marches",
                      "players", "caravan_raids"):
            await d.execute("DELETE FROM {} WHERE vk_id=?".format(table), (VK,))
        await d.execute("DELETE FROM camps")
        await d.commit()
    await db.create_player(VK, "Тест", "slovene")
    await db.set_coords(VK, 50, 50)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=10 WHERE vk_id=? AND code='kleti'",
                        (VK,))
        await d.execute("INSERT INTO sciences (vk_id, code) VALUES (?, 'zhitnitsa')", (VK,))
        await d.commit()
    await _full()


async def _full() -> None:
    """Амбары под завязку: любой приход упирается в потолок."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET gold=?, wood=?, grain=?, stone=?, iron=? WHERE vk_id=?",
            (CAP, CAP, CAP, CAP, CAP, VK))
        await d.commit()


async def _news() -> str:
    """Всё, что игрок прочитал бы в «Вестях»."""
    return "\n".join(r["text"] for r in await db.get_notifications(VK))


async def main() -> None:
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_loot_news.db")
    await db.init_db()
    await _mount()

    # 1. Возвращение рати из похода: «обоз сдал на склад» — и рядом правда
    # о том, что склад не всё принял. Это та самая весть, по которой игрок
    # однажды решил, что у него украли ресурсы.
    march = {"id": None, "vk_id": VK, "x": 60, "y": 60, "kind": "return",
             "army": {"melee": 5}, "loot": {"gold": 400}}
    await sweepers._process_march(march)
    news = await _news()
    assert "Обоз сдал на склад" in news, news
    assert "📦 Амбары полны" in news, news
    assert "Золото +400" in news, news
    print("1. возвращение рати: весть говорит о полных амбарах: OK")

    # 2. Находки патруля.
    class _Roll:
        """Кубик наперекор удаче: каждая локация даёт клад."""

        def random(self):
            return 0.0

        def randint(self, _a, b):
            return b

        def choice(self, seq):
            return seq[0]

    real_random = sweepers.random
    sweepers.random = _Roll()
    try:
        finds, left = await sweepers._patrol_finds(VK, [(0, 0)])
    finally:
        sweepers.random = real_random
    assert finds and left, (finds, left)
    patrol_news = sweepers._patrol_report(0, finds, left)
    assert "Находки патруля" in patrol_news and "📦 Амбары полны" in patrol_news, patrol_news
    print("2. находки патруля: весть говорит о полных амбарах: OK")

    # 3. Случайное событие-находка.
    said = False
    for _ in range(40):
        await sweepers._fire_event(VK, int(time.time()))
        if "📦 Амбары полны" in await _news():
            said = True
            break
    assert said, "ни одно событие не сказало о полных амбарах"
    print("3. событие-находка: весть говорит о полных амбарах: OK")

    # 4. Добыча кургана. Амбары полны снова: события выше могли что-то потратить.
    await _full()
    # Отряд копает и идёт домой с добычей: склад и весть о нём — по возвращении.
    import main as game_main
    await db.add_army(VK, "melee", 10)
    await db.add_army(VK, "carrier", 5)
    await db.start_expedition(VK, 1, int(time.time()) - 1,
                              {"melee": 10, "carrier": 5}, 51, 52)
    await game_main._bg_tick_player(VK)
    back = [m for m in await db.get_marches(VK)
            if m.get("kind") == "return" and (m.get("loot") or {})]
    assert back, await db.get_marches(VK)
    await _full()
    await sweepers._process_march(dict(back[0]))
    kurgan_news = await _news()
    assert "Обоз сдал на склад" in kurgan_news, kurgan_news
    assert "📦 Амбары полны" in kurgan_news, kurgan_news
    print("4. добыча кургана: весть о возвращении говорит о полных амбарах: OK")

    # 5. Набег на купеческий караван.
    await _full()
    await db.set_army(VK, {"cavalry": 400})
    await db.spawn_caravan(VK, int(time.time()) + 600, {"gold": 300}, 1)
    from screens.caravan import handle_caravan_raid

    class _Msg:
        def __init__(self):
            self.answers = []

        async def answer(self, text, **_kwargs):
            self.answers.append(text)

    msg = _Msg()
    await handle_caravan_raid(msg, dict(await db.get_player(VK)))
    assert msg.answers and "Добыча сдана на склад" in msg.answers[0], msg.answers
    assert "📦 Амбары полны" in msg.answers[0], msg.answers
    print("5. набег на караван: весть говорит о полных амбарах: OK")

    # 6. Разорение лагеря ватаги.
    from game.resolve import resolve_camp_destroy
    await _full()
    await db.set_army(VK, {"melee": 600, "archers": 200})
    await db.spawn_camp(50, 52, 300)
    await resolve_camp_destroy({"id": None, "vk_id": VK, "x": 50, "y": 52,
                                "army": {"melee": 600, "archers": 200}})
    news = await _news()
    assert "Лагерь ватаги разорён" in news, news
    assert "📦 Амбары полны" in news, news
    print("6. разорение лагеря: весть говорит о полных амбарах: OK")

    # 7. В дружине амбары полны не у всех: отчёт называет хозяина по имени,
    # иначе безымянное «не уместилось» читалось бы как общая беда.
    line = overflow_line({"gold": 10}, "Игрок")
    assert "у «Игрок»" in line and "📦 Амбары полны" in line, line
    assert overflow_line({}) == "", "пустому остатку нечего сообщать"
    print("7. в общей вести назван хозяин полных амбаров: OK")

    print("test_loot_news: OK")


asyncio.run(main())
