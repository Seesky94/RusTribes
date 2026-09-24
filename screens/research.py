"""Команда начала исследования."""

import time

import db
from game.sciences import SCIENCE_BY_CODE
from screens.common import fmt_cost, fmt_duration


async def try_research(message, player, code):
    sci = SCIENCE_BY_CODE.get(code)
    if not sci:
        await message.answer("Нет такого исследования.")
        return
    done = await db.get_sciences(player["vk_id"])
    if code in done:
        await message.answer("«{}» уже изучено.".format(sci.title))
        return
    levels = await db.get_levels(player["vk_id"])
    if levels.get("kapishche", {}).get("level", 0) < 1:
        await message.answer("Сначала построй Капище.")
        return
    if await db.get_research(player["vk_id"]):
        await message.answer("Исследование уже идёт.")
        return
    if not await db.spend_science_points(player["vk_id"], sci.sp):
        await message.answer("Не хватает очков науки.")
        return
    if sci.cost and not await db.spend_resources(player["vk_id"], sci.cost, kind="science",
                                                note="изучение «{}»".format(sci.title)):
        await db.add_science_points(player["vk_id"], sci.sp)
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(sci.cost)))
        return
    await db.start_research(player["vk_id"], code, int(time.time()) + sci.sec)
    await message.answer("📜 Начато исследование «{}». Завершится через {}.".format(sci.title, fmt_duration(sci.sec)))