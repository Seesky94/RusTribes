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
    # Исследование занимается заявкой ДО оплаты: два нажатия разом не оплатят
    # две науки за одну и не перепишут уже идущее изучение.
    outcome = await db.begin_research(player["vk_id"], code, sci.sp, sci.cost,
                                      int(time.time()) + sci.sec)
    if outcome == "busy":
        cur = await db.get_research(player["vk_id"])
        other = SCIENCE_BY_CODE.get((cur or {}).get("code") or "")
        title = (other.title if other else (cur or {}).get("code")) or sci.title
        await message.answer("📜 Уже изучается «{}».".format(title))
        return
    if outcome == "learned":
        await message.answer("«{}» уже изучено.".format(sci.title))
        return
    if outcome == "poor_points":
        await message.answer("Не хватает очков науки.")
        return
    if outcome == "poor_resources":
        fresh = dict(await db.get_player(player["vk_id"]) or {})
        lack = {res: need - int(fresh.get(res, 0) or 0)
                for res, need in sci.cost.items()
                if int(fresh.get(res, 0) or 0) < need}
        await message.answer("Не хватает ресурсов: {}.".format(fmt_cost(lack)))
        return
    await message.answer("📜 Начато исследование «{}». Завершится через {}.".format(
        sci.title, fmt_duration(sci.sec)))

