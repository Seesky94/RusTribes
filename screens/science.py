"""Экран «Исследования» с разделами.

Вынесено из main.py: разделы знаний и изучение в рамках выбранной группы.
"""
import db
from game.sciences import SCIENCES, SCIENCE_BY_CODE, SCIENCE_GROUPS

from game.textfmt import num
from screens.common import kb_numbers
from vkbottle import Keyboard, Text


async def send_science_menu(message, player):
    """Список разделов исследований."""
    done = await db.get_sciences(player["vk_id"])
    p = await db.get_player(player["vk_id"])
    research = await db.get_research(player["vk_id"])
    available = [s for s in SCIENCES if s.code not in done]
    lines = ["📜 Исследования — 🧠 знаний: {}".format(num(p["science_points"] if p else 0)),
             "Выбери раздел:"]
    kb = Keyboard()
    for gcode, gtitle in SCIENCE_GROUPS:
        cnt = sum(1 for s in available if s.group == gcode)
        lines.append("{} (доступно: {})".format(gtitle, cnt))
        kb.row().add(Text(gtitle))
    if research:
        lines.append("\n⏳ Сейчас изучается: {}".format(
            SCIENCE_BY_CODE.get(research["code"], type("Science", (), {"title": research["code"]})()).title))
    # Учёный двор — второй сток очков науки: после последней науки очкам иначе
    # некуда течь (`game/decrees.py`).
    kb.row().add(Text("🏛 Учёный двор"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "research")


async def send_science_group_menu(message, player, group):
    """Список доступных наук внутри раздела."""
    done = await db.get_sciences(player["vk_id"])
    p = await db.get_player(player["vk_id"])
    available = [s for s in SCIENCES if s.code not in done and s.group == group]
    gtitle = next((t for g, t in SCIENCE_GROUPS if g == group), group)
    lines = ["📜 Исследования → {} — 🧠 знаний: {}".format(gtitle, num(p["science_points"] if p else 0)),
             "Доступные науки:"]
    for i, sci in enumerate(available, 1):
        lines.append("{}. {} — {} ({} 🧠)".format(i, sci.title, sci.effect, sci.sp))
    if not available:
        lines.append("В этом разделе всё изучено!")
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(available)))
    await db.set_menu(player["vk_id"], "research:" + group)