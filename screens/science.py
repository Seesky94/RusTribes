"""Экран «Исследования».

Вынесено из main.py: список доступных знаний и текущее изучение.
"""
import db
from game.sciences import SCIENCES, SCIENCE_BY_CODE

from screens.common import kb_numbers


async def send_science_menu(message, player, done_codes=None):
    done = await db.get_sciences(player["vk_id"])
    research = await db.get_research(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    p = await db.get_player(player["vk_id"])
    lines = ["📜 Исследования — 🧠 знаний: {}".format(round(p["science_points"] if p else 0, 1)), "Доступные технологии:"]
    available = [s for s in SCIENCES if s.code not in done]
    for i, sci in enumerate(available, 1):
        lines.append("{}. {} — {} ({} 🧠)".format(i, sci.title, sci.effect, sci.sp))
    if research:
        lines.append("\n⏳ Сейчас изучается: {}".format(
            SCIENCE_BY_CODE.get(research["code"], type("Science", (), {"title": research["code"]})()).title))
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(available)))
    await db.set_menu(player["vk_id"], "research")
