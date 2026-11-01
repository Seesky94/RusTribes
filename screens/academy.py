"""🏛 «Учёный двор»: временные указы за очки науки.

Экран только переводит исход заявки в слова: платит и занимает срок
`db.buy_decree`, правила и числа — в `game/decrees.py`. Список указов тот же,
что потом будет держать братчина на весь состав (`docs/CLAN_SCIENCE_IDEA.md`).
"""

import time

import db
from game import decrees as decree_mod
from game.scrolls import time_left
from game.textfmt import num
from screens.common import kb_numbers


def _hours(hours: int) -> str:
    return "{} ч".format(int(hours))


async def send_academy(message, player):
    """Список указов: цена, срок, что даёт, и что держится сейчас."""
    p = await db.get_player(player["vk_id"]) or player
    active = await decree_mod.active(player["vk_id"])
    points = num(p["science_points"] or 0)
    lines = ["🏛 Учёный двор — 🧠 знаний: {}".format(points),
             "Указ живёт часами, и держится он один. Тот же можно продлить на сутки вперёд."]
    for i, d in enumerate(decree_mod.DECREES, 1):
        lines.append("{}. {} — {}.".format(i, d.title, d.desc))
        lines.append("   {} · {} 🧠".format(_hours(d.hours), d.sp))
        until = active.get(d.code)
        if until:
            lines.append("   ⏳ держится ещё {}".format(time_left(until)))
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(decree_mod.DECREES)))
    await db.set_menu(player["vk_id"], "academy")


async def try_buy_decree(message, player, d):
    """Взять указ. Принимает и код, и сам указ: роутер зовёт и так, и так."""
    if isinstance(d, str):
        d = decree_mod.DECREE_BY_CODE.get(d)
    if not d:
        await message.answer("Нет такого указа. Указы: {}.".format(
            ", ".join(x.title for x in decree_mod.DECREES)))
        return
    res = await db.buy_decree(player["vk_id"], d.code, d.sp, d.hours,
                              int(time.time()), max_hours=decree_mod.DECREE_MAX_HOURS)
    if res == "busy":
        # Факт без совета: имя указа и его остаток сами говорят, почему второй
        # не взяли.
        held = await decree_mod.active(player["vk_id"])
        other = next((code for code in held if code != d.code), None)
        if other:
            await message.answer("🏛 Уже держится указ «{}» — ещё {}.".format(
                decree_mod.DECREE_BY_CODE[other].title, time_left(held[other])))
            return
        await message.answer("🏛 Уже держится другой указ.")
        return
    if res == "full":
        until = await decree_mod.until_of(player["vk_id"], d.code)
        await message.answer("🏛 «{}» взят впрок до конца {}.".format(
            d.title, time_left(until)))
        return
    if res == "poor":
        # Игрок приходит строкой из базы — берём одно и то же поле обоими путями.
        p = await db.get_player(player["vk_id"])
        have = round(float(p["science_points"] or 0), 1) if p else 0.0
        # Целое число не читается как «10.0»: очки — не деньги, дробная часть
        # нужна только там, где она есть.
        await message.answer("Не хватает очков науки: {} (у тебя {:g}).".format(d.sp, have))
        return
    until = await decree_mod.until_of(player["vk_id"], d.code)
    await message.answer("🏛 Указ «{}»: {}. Держится ещё {}.".format(
        d.title, d.desc, time_left(until)))
