"""Ответы на интерактивные события: обмен со странником, дань ватаге."""

import json
import random
import time

import db
from screens.common import fmt_cost, RES_TITLES


async def handle_strannik(message, player, accept: bool):
    ev = await db.get_pending_event(player["vk_id"])
    if not ev or ev["kind"] != "strannik":
        await message.answer("Странник уже ушёл своей дорогой.")
        return
    if int(ev["expires_at"]) < int(time.time()):
        await db.remove_pending_event(player["vk_id"])
        await message.answer("Странник не дождался ответа и ушёл.")
        return
    data = json.loads(ev["data_json"])
    await db.remove_pending_event(player["vk_id"])
    give, get = data["give"], data["get"]
    if accept:
        if not await db.spend_resources(player["vk_id"], give):
            await message.answer("Не хватает ресурсов для обмена: {}.".format(fmt_cost(give)))
            return
        await db.apply_loot(player["vk_id"], get)
        got = ", ".join("{} +{}".format(RES_TITLES.get(r, r), v) for r, v in get.items())
        await message.answer("🤝 Обмен состоялся! Странник оставил тебе: {}.".format(got))
    else:
        await message.answer("🚶 Странник пожал плечами и пошёл дальше.")


async def handle_dan(message, player, pay: bool):
    ev = await db.get_pending_event(player["vk_id"])
    if not ev or ev["kind"] != "dan":
        await message.answer("Ватага уже ушла.")
        return
    if int(ev["expires_at"]) < int(time.time()):
        await db.remove_pending_event(player["vk_id"])
        await message.answer("Ватага не дождалась ответа и ушла.")
        return
    data = json.loads(ev["data_json"])
    await db.remove_pending_event(player["vk_id"])
    if pay and await db.spend_resources(player["vk_id"], {"gold": data["gold"]}):
        await message.answer("💰 Ватага взяла дань и ушла: золото -{}.".format(data["gold"]))
        return
    roll = random.random()
    if roll < 0.5:
        await message.answer("🚫 Ватага полезла на стены, но стража отогнала её ни с чем.")
    else:
        lost = random.randint(100, 200)
        await db.deduct_resources(player["vk_id"], {"grain": lost})
        await message.answer("🚫 Ватага прорвалась к амбарам, пока её гнали: еда -{}.".format(lost))