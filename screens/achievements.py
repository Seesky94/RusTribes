"""Экран «Достижения».

Вынесено из main.py: список подвигов игрока. У выполненных — отметка и условие,
у остальных — живой прогресс («38/50 побед над соседями»): раньше экран
показывал только условие словами, и игрок не видел, сколько ему осталось.
"""
import db

from screens.common import kb_menu


async def send_achievements_menu(message, player):
    from game.achievements import ACHIEVEMENTS, gather_stats, progress_text
    vk_id = player["vk_id"]
    have = await db.get_achievements(vk_id)
    levels = await db.get_levels(vk_id)
    army = await db.get_army(vk_id)
    learned = await db.get_sciences(vk_id)
    estates = await db.get_estates(vk_id)
    stats = await gather_stats(player, levels, army, learned, estates)
    lines = ["🏅 Достижения — {}/{}".format(len(have), len(ACHIEVEMENTS))]
    for a in ACHIEVEMENTS:
        if a["code"] in have:
            lines.append("✅ {} — {}".format(a["title"], a["desc"]))
        else:
            lines.append("▫️ {} — {}".format(
                a["title"],
                progress_text(a, stats, player, levels, army, learned, len(estates))))
    await message.answer("\n".join(lines), keyboard=kb_menu())
    await db.set_menu(vk_id, "achievements")
