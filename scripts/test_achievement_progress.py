# -*- coding: utf-8 -*-
"""Стяг за победы понятен игроку: видно, чего не хватает, и что именно считается.

Проверки, по шагам:

1. прогресс читается словами — «38/50 побед над соседями», а не «38/50»;
2. 50 побед выдают и знамя, и достижение — проверка у них общая с тиком;
3. экраны «Достижения» и «Знамёна» показывают этот прогресс игроку;
4. отбитый набег ватаги (PvE) в счёт побед над соседями не идёт, а подвиги
   витязей и родов в обороне города считаются по-прежнему.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aiosqlite

import db
from game.achievements import (ACHIEVEMENTS, achievement_earned, gather_stats,
                               progress_text)
from game.banners import BANNERS, banner_earned


class Msg:
    def __init__(self, vk_id):
        self.from_id = str(vk_id)
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


def _by_code(items, code):
    return next(i for i in items if i["code"] == code)


async def set_wins(vk, value):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wins = ? WHERE vk_id = ?", (value, vk))
        await d.commit()


async def stats_for(vk):
    player = await db.get_player(vk)
    levels = await db.get_levels(vk)
    army = await db.get_army(vk)
    learned = await db.get_sciences(vk)
    estates = await db.get_estates(vk)
    return player, levels, army, learned, estates, \
        await gather_stats(player, levels, army, learned, estates)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "achievement_progress.db")
    await db.init_db()
    vk = 999401
    await db.create_player(vk, "Сотник", "polyane")
    await db.set_coords(vk, 30, 30)
    await db.add_army(vk, "melee", 60)

    sotnik = _by_code(ACHIEVEMENTS, "sotnik")
    # Код знамени остался прежним, а имя больше не обещает сотню побед.
    sotnya = _by_code(BANNERS, "sotnya")
    assert sotnya["title"] == "Стяг воеводы", sotnya["title"]
    assert str(sotnya["need"]) in sotnya["desc"], sotnya

    # 1. Прогресс словами: игроку видно, чего ждёт «Сотня».
    await set_wins(vk, 38)
    player, levels, army, learned, estates, stats = await stats_for(vk)
    text = progress_text(sotnik, stats, player, levels, army, learned, len(estates))
    assert text == "38/50 побед над соседями", text
    assert not achievement_earned(sotnik, stats, player, levels, army, learned, len(estates))
    assert not banner_earned(sotnya, stats, len(estates))
    print("1. прогресс за победы: {}: OK".format(text))

    # 2. Пятьдесят побед — и знамя, и достижение.
    await set_wins(vk, 50)
    player, levels, army, learned, estates, stats = await stats_for(vk)
    assert achievement_earned(sotnik, stats, player, levels, army, learned, len(estates))
    assert banner_earned(sotnya, stats, len(estates))
    print("2. 50 побед над соседями выдают «Стяг воеводы» и «Сотника»: OK")

    # 3. Экраны показывают то же число игроку.
    await set_wins(vk, 38)
    player, levels, army, learned, estates, stats = await stats_for(vk)
    from screens.achievements import send_achievements_menu
    from screens.banners import send_banners_screen
    msg = Msg(vk)
    await send_achievements_menu(msg, dict(player))
    ach_text = msg.answers[-1]
    assert "▫️ Сотник — 38/50 побед над соседями" in ach_text, ach_text
    assert "🏅 Достижения — 0/" in ach_text, ach_text
    # Знамя — не достижение: два списка не путаются.
    assert "Стяг воеводы" not in ach_text, ach_text
    msg = Msg(vk)
    await send_banners_screen(msg, dict(player))
    ban_text = msg.answers[-1]
    assert "🔒 Стяг воеводы — 38/50 побед над соседями" in ban_text, ban_text
    print("3. «Достижения» и «Знамёна» показывают один и тот же прогресс: OK")

    # 4. Ватага — не сосед: её набег подвиги даёт, а в счёт побед не идёт.
    from game.sweepers import _raid_tick
    await set_wins(vk, 7)
    await db.schedule_raid(vk, 1, int(time.time()) - 5)
    await _raid_tick()
    fresh = await db.get_player(vk)
    assert (fresh["wins"] or 0) == 7, fresh["wins"]
    win_battles = await db.get_win_battles(vk)
    assert win_battles.get("melee") == 1, win_battles
    print("4. отбитый набег ватаги: побед над соседями {0}, подвиг рода меча {1}: OK"
          .format(fresh["wins"], win_battles.get("melee")))

    print("\nПонятность знамени за победы проверена.")
    db.DB_PATH = None


asyncio.run(main())
