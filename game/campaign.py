# -*- coding: utf-8 -*-
"""Общий поход братчины: рати сходятся в крепости, а дружина выходит оттуда.

Крепость братчины — общий город, и поход от неё идёт в два этапа.

1. **Сбор в крепости.** Объявивший называет цель и окно сбора; рати идут к
   крепости настоящими маршами (`kind="campaign"`) — их видно в «Походах» и
   можно перехватить. По прибытии рать входит в дружину (вклад в записи похода),
   а не в гарнизон крепости: это ещё не защита, а сила до срока.
2. **Выступление из крепости.** По сроку (или раньше — «выступить сейчас»)
   каждая доля дружины выходит к цели своим маршем (`kind="campaign_out"`), и
   срок считается по расстоянию **от крепости**, а не от дома каждого — в этом и
   смысл общей базы. У цели доли сливаются в обычный ратный сбор (`rallies`), и
   дальше всё считает готовый движок сбора: потери по вкладу, добыча по доле,
   возвращение домой от цели.

Своего здесь только два этапа: бой, добыча, потери и возврат не дублируются.
Так же устроены и защиты от абузов: дружина никуда не телепортируется (второй
этап — настоящий марш со своего срока), а рать, что не успела к сроку, идёт
домой, а не бьётся в одиночку (см. `game.resolve.handle_rally_arrival`).
"""

import time

import db
from game import march as march_mod
from game.messaging import notify, notify_clan_members, notify_rally_participants
from game.textfmt import warriors
from screens.common import fmt_wait

# Сбор ратей в крепости и выход дружины из неё — два разных вида маршей: по ним
# задачники и разводят, что делать по прибытии (см. `game/sweepers.py`).
GATHER_KIND = "campaign"
OUT_KIND = "campaign_out"

# Витязи дружины держатся за этот счёт: на сбору и в походе их ведёт он, а на
# бою у цели витязей принимает ратный сбор (`game.resolve.resolve_rally`).
HERO_REF = "rally:{clan_id}"

# Запас к сроку сбора у цели: последняя доля должна успеть слиться в дружину,
# прежде чем по ней ударит бой.
MERGE_TAIL = 60


def hero_ref(clan_id: int) -> str:
    return HERO_REF.format(clan_id=int(clan_id))


async def _send_home(vk_id: int, army: dict, text: str) -> None:
    """Рать возвращается домой: в дружину она не попала."""
    for slot, count in (army or {}).items():
        if count:
            await db.add_army(vk_id, slot, count)
    if text:
        await notify(vk_id, text)


async def handle_gather_arrival(march) -> None:
    """Рать дошла до крепости: входит в дружину или идёт домой."""
    clan_id = int(march.get("target_id") or 0)
    campaign = await db.get_campaign(clan_id) if clan_id else None
    if not campaign:
        # Дружина уже выступила (или поход отменён): биться в одиночку рать не
        # станет — возвращается домой обратным маршем.
        from game.resolve import _schedule_returns

        await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
        await notify(march["vk_id"], "🏳 Общий поход уже выступил. Твоя рать повернула домой.")
        return
    if not await db.join_campaign(clan_id, march["vk_id"], march["army"]):
        await _send_home(march["vk_id"], march["army"],
                         "⚔ Ты уже в этой дружине. Рать повернула домой.")
        return
    # Витязи, что пришли с ратью, дальше идут с дружиной.
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    if march_ref:
        codes = await db.release_heroes_by_ref(march["vk_id"], march_ref)
        if codes:
            await db.bind_heroes(march["vk_id"], hero_ref(clan_id), codes)
    fresh = await db.get_campaign(clan_id) or {}
    total = sum(sum(c["army"].values()) for c in fresh.get("contributions", []))
    player = await db.get_player(march["vk_id"])
    await notify_rally_participants(
        clan_id,
        "⚔ {} встал в крепости: {}.\nВсего в дружине: {}.".format(
            player["name"] if player else "Кто-то",
            warriors(sum(march["army"].values())), warriors(total)),
        target_kind=GATHER_KIND)


async def strike(campaign) -> None:
    """Срок вышел: дружина выходит из крепости к цели.

    Каждая доля идёт своим маршем — от крепости и со своим сроком по составу, —
    а у цели они сходятся в ратный сбор, который и бьёт. Если крепости уже нет
    (братчину распустили) или в дружине никого не осталось, рати расходятся по
    домам, а не пропадают.
    """
    clan_id = int(campaign["clan_id"])
    keep = await db.get_keep(clan_id)
    contribs = campaign.get("contributions") or []
    if not keep or not contribs:
        for c in contribs:
            for slot, count in c["army"].items():
                if count:
                    await db.add_army(c["vk"], slot, count)
            await db.release_heroes_by_ref(c["vk"], hero_ref(clan_id))
        await notify_clan_members(
            clan_id, "🏳 Общий поход распущен. Войско возвращается домой.")
        return

    target_x, target_y = int(campaign["x"]), int(campaign["y"])
    latest = int(time.time())
    out = 0
    for c in contribs:
        player = await db.get_player(c["vk"])
        if not player:
            for slot, count in c["army"].items():
                if count:
                    await db.add_army(c["vk"], slot, count)
            continue
        eta = await march_mod.travel_eta(c["vk"], int(keep["x"]), int(keep["y"]),
                                         target_x, target_y, c["army"])
        try:
            row = await db.start_march(c["vk"], target_x, target_y, c["army"], eta,
                                       kind=OUT_KIND, target_kind="rally",
                                       target_id=clan_id)
        except Exception:
            # Доля уже забрана из города в дружину: без возврата она пропала бы.
            await _send_home(c["vk"], c["army"],
                             "⚔ Общий поход не смог выступить. Твоя доля вернулась домой.")
            await db.release_heroes_by_ref(c["vk"], hero_ref(clan_id))
            continue
        codes = await db.release_heroes_by_ref(c["vk"], hero_ref(clan_id))
        if codes and row.get("id"):
            await db.bind_heroes(c["vk"], "march:{}".format(row["id"]), codes)
        latest = max(latest, eta)
        out += 1
    if not out:
        await notify_clan_members(clan_id, "🏳 Общий поход распущен — в дружине никого "
                                           "не осталось.")
        return
    # У цели дружина становится обычным ратным сбором: его движок и бьёт.
    await db.create_rally(clan_id, int(campaign["initiator"]), target_x, target_y,
                          latest + MERGE_TAIL)
    target = await db.get_city_at(target_x, target_y)
    where = "городище «{}»".format(target["city_name"] or "Новое городище") if target \
        else "({}, {})".format(target_x, target_y)
    await notify_clan_members(
        clan_id,
        "⚔ Дружина вышла из крепости «{}» на {} — {} долей.\n"
        "У цели рати сойдутся в одну дружину и ударят: прибудут через {}.".format(
            keep["name"], where, out, fmt_wait(max(0, latest - int(time.time())))))


async def cancel(clan_id: int) -> bool:
    """Отмена похода: рати, что шли к крепости, и дружина в ней идут домой.

    Рати в пути останавливаются там же, где и отмена ратного сбора: войско
    просто возвращается в свой город, без обратного марша.
    """
    campaign = await db.get_campaign(clan_id)
    if not campaign:
        return False
    for m in await db.take_rally_marches(clan_id, GATHER_KIND):
        for slot, count in (m.get("army") or {}).items():
            if count:
                await db.add_army(m["vk_id"], slot, count)
        await db.release_heroes_by_ref(m["vk_id"], "march:{}".format(m["id"]))
    await db.cancel_campaign_refund(clan_id)
    for c in campaign["contributions"]:
        await db.release_heroes_by_ref(c["vk"], hero_ref(clan_id))
    await notify_clan_members(clan_id, "🏳 Общий поход отменён. Войско возвращается домой.")
    return True


async def launch_now(clan_id: int) -> bool:
    """Ударить раньше срока: выступают с теми, кто уже стоит в крепости."""
    if not await db.get_campaign(clan_id):
        return False
    await db.set_campaign_arrive_at(clan_id, int(time.time()))
    await notify_rally_participants(
        clan_id,
        "⚔ Дружина выступает из крепости сейчас, не дожидаясь срока! "
        "Кто не успел — рать вернётся домой.",
        target_kind=GATHER_KIND)
    return True


async def menu_lines(campaign, keep) -> list:
    """Строки об общем походе для меню сбора: кто в дружине и когда выступление."""
    now = int(time.time())
    left = max(0, int(campaign["arrive_at"]) - now)
    target = await db.get_city_at(campaign["x"], campaign["y"])
    lines = [
        "📍 Сбор в крепости «{}» ({}, {})".format(keep["name"], keep["x"], keep["y"]),
    ]
    if target:
        lines.append("🎯 Цель: городище «{}» ({}, {})".format(
            target["city_name"] or "Новое городище", campaign["x"], campaign["y"]))
    else:
        lines.append("🎯 Цель: ({}, {})".format(campaign["x"], campaign["y"]))
    if left <= 0:
        lines.append("⚠ Дружина уже выступает.")
    else:
        lines.append("⏳ До выступления: {}".format(fmt_wait(left)))
    total = 0
    for c in campaign["contributions"]:
        count = sum(c["army"].values())
        total += count
        who = await db.get_player(c["vk"])
        lines.append("• {} — {}".format(who["name"] if who else "Кто-то", warriors(count)))
        lines.append("   в крепости")
    marching = await db.get_rally_marches(campaign["clan_id"], GATHER_KIND)
    moving = 0
    for m in marching:
        count = sum(m["army"].values())
        total += count
        moving += count
        who = await db.get_player(m["vk_id"])
        lines.append("• {} — {}".format(who["name"] if who else "Кто-то", warriors(count)))
        lines.append("   в пути — придёт через {}".format(
            fmt_wait(max(0, int(m["ready_at"]) - now))))
    lines.append("Всего: {} ({} в пути)".format(warriors(total), moving))
    return lines
