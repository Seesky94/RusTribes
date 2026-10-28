"""Лавка свитков и покупка усилений.

Свиток можно брать впрок: каждый срок ложится к действующему, пока запас не
дошёл до недели (`game.scrolls.MAX_STOCK_HOURS`). Так игрок закупается под
походы и разведку заранее, а не караулит минуту, когда баф истечёт.
"""

import time

import db
from game.scrolls import MAX_STOCK_HOURS, stock_text, time_left
from game.textfmt import silver as silver_text
from screens.common import kb_numbers


async def send_scrolls_menu(message, player):
    from game.scrolls import SCROLLS
    active = await db.get_active_buffs(player["vk_id"])
    now = int(time.time())
    lines = ["📜 Лавка свитков — серебра: {}".format(player.get("silver", 0))]
    for i, scroll in enumerate(SCROLLS, 1):
        until = active.get(scroll.code) if isinstance(active, dict) else None
        lines.append("{}. {} — {}. Держится {} ч, стоит {}.".format(
            i, scroll.title, scroll.desc, scroll.hours, silver_text(scroll.cost)))
        if until:
            # Запас впрок считаем целыми сроками свитка: обещаем ровно то, что
            # покупка и исполнит (см. `game.scrolls.stock_text`).
            lines.append("   ⏳ запас до конца: {} · впрок {}".format(
                time_left(until), stock_text(until, scroll.hours, now)))
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(SCROLLS)))
    await db.set_menu(player["vk_id"], "scrolls")


async def try_buy_scroll(message, player, s):
    # Покупка — заявка: два нажатия разом не оплатят один срок дважды и не
    # уведут запас сверх недели.
    res = await db.buy_buff(player["vk_id"], s.code, s.cost, s.hours,
                            int(time.time()), max_hours=MAX_STOCK_HOURS)
    if res == "full":
        # Запас впрок уже на пределе: говорим только то, что есть, — свиток
        # лежит до конца срока, и серебро не тронуто. «Это предел — больше
        # свиток не берут» было уточнением на ровном месте (снято 11.10).
        until = await db.get_buff_until(player["vk_id"], s.code)
        await message.answer("📜 Запас «{}» впрок полон — до конца {}.".format(
            s.title, time_left(until)))
        return
    if res == "poor":
        await message.answer("Нужно {} серебра.".format(s.cost))
        return
    if res != "ok":
        await message.answer("Не удалось списать серебро.")
        return
    until = await db.get_buff_until(player["vk_id"], s.code)
    await message.answer("📜 Активирован «{}»: {}. Запас до конца: {}.".format(
        s.title, s.desc, time_left(until)))
