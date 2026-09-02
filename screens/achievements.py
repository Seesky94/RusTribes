"""Экран «Достижения».

Вынесено из main.py: список подвигов игрока с отметками выполненных.
"""
import db

from screens.common import kb_menu


async def send_achievements_menu(message, player):
    from game.achievements import ACHIEVEMENTS
    have = await db.get_achievements(player["vk_id"])
    lines = ["🏅 Достижения — {}/{}".format(len(have), len(ACHIEVEMENTS))]
    for a in ACHIEVEMENTS:
        mark = "✅" if a["code"] in have else "▫️"
        lines.append("{} {} — {}".format(mark, a["title"], a["desc"]))
    await message.answer("\n".join(lines), keyboard=kb_menu())
    await db.set_menu(player["vk_id"], "achievements")
