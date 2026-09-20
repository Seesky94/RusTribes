"""Лавка свитков и покупка усилений."""

import time

import db
from screens.common import kb_numbers


async def send_scrolls_menu(message, player):
    from game.scrolls import SCROLLS, time_left
    active = await db.get_active_buffs(player["vk_id"])
    lines = ["📜 Лавка свитков — серебра: {}".format(player.get("silver", 0))]
    for i, scroll in enumerate(SCROLLS, 1):
        status = ""
        until = active.get(scroll.code) if isinstance(active, dict) else None
        if until:
            status = " — ⏳ действует ещё {}".format(time_left(until))
        lines.append("{}. {} — {}; действует {} ч; цена: {} серебра{}".format(
            i, scroll.title, scroll.desc, scroll.hours, scroll.cost, status))
    await message.answer("\n".join(lines), keyboard=kb_numbers(len(SCROLLS)))
    await db.set_menu(player["vk_id"], "scrolls")


async def try_buy_scroll(message, player, s):
    # Покупка — заявка: два нажатия разом не оплатят свиток дважды за один срок.
    res = await db.buy_buff(player["vk_id"], s.code, s.cost, s.hours, int(time.time()))
    if res == "active":
        until = await db.get_buff_until(player["vk_id"], s.code)
        await message.answer("«{}» уже действует ({}).".format(
            s.title, __import__("game.scrolls", fromlist=["time_left"]).time_left(until)))
        return
    if res == "poor":
        await message.answer("Нужно {} серебра.".format(s.cost))
        return
    if res != "ok":
        await message.answer("Не удалось списать серебро.")
        return
    await message.answer("📜 Активирован «{}»: {}".format(s.title, s.desc))