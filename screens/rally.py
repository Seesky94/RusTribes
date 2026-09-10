"""Ратный сбор братчины: создание, вступление, отмена."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.messaging import notify_clan_members
from screens.common import fmt_duration, split_army_local
from screens.attacks import _clan_relation


async def send_rally_menu(message, player, clan, rally=None):
    from screens.clan import _clan_role
    rally = rally or await db.get_rally(clan["id"])
    role = _clan_role(clan)
    lines = ["⚔ Ратный сбор — братчина «{}»".format(clan["name"])]
    kb = Keyboard(inline=True)
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    if not rally and not arch_rally:
        lines.append("Сбора нет. Создай дружину на вражеской точке.")
        lines.append("Напиши: «сбор X Y» — объявить сбор у (X;Y).")
        lines.append("💀 Или «сбор архикурган» — собрать братчину против Архикургана.")
        lines.append("🤝 На город союзной братчины сбор объявить нельзя.")
        if role in ("leader", "officer"):
            kb.row().add(Text("⚔ Создать сбор")).add(Text("⚔ Сбор на Архикурган"))
    elif arch_rally:
        left = max(0, int(arch_rally["arrive_at"]) - int(time.time()))
        lines.append("💀 Сбор против Архикургана (100;100)")
        lines.append("⏳ До выступления: {}".format(fmt_duration(left)))
        total = 0
        for c in arch_rally["contributions"]:
            cnt = sum(c["army"].values())
            total += cnt
            who = await db.get_player(c["vk"])
            lines.append("• {} — {} воинов".format(who["name"] if who else "Кто-то", cnt))
        lines.append("Всего: {} воинов".format(total))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила — жди исхода.")
        else:
            kb.row().add(Text("⚔ Вступить в сбор"))
        if role in ("leader", "officer"):
            kb.row().add(Text("🚫 Отменить сбор"))
    else:
        left = max(0, int(rally["arrive_at"]) - int(time.time()))
        lines.append("📍 Точка: ({}, {})".format(rally["x"], rally["y"]))
        lines.append("⏳ До выступления: {}".format(fmt_duration(left)))
        total = 0
        for c in rally["contributions"]:
            cnt = sum(c["army"].values())
            total += cnt
            who = await db.get_player(c["vk"])
            lines.append("• {} — {} воинов".format(who["name"] if who else "Кто-то", cnt))
        lines.append("Всего: {} воинов".format(total))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила к точке — жди исхода.")
        else:
            kb.row().add(Text("⚔ Вступить войском"))
        if role in ("leader", "officer"):
            kb.row().add(Text("🚫 Отменить сбор"))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    await db.set_menu(player["vk_id"], "clan:rally")


async def handle_rally(message, player, command):
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("🤝 Для ратного сбора нужно состоять в братчине.")
        return
    cmd = command
    if cmd.startswith("братчина"):
        cmd = cmd[len("братчина"):].strip()
    if cmd.startswith("сбор"):
        cmd = cmd[4:].strip()
    args = cmd.split()
    if not args or args[0] == "меню":
        await send_rally_menu(message, player, clan)
        return
    if args[0] in ("вступить", "войском", "в", "бой"):
        rest = args[1:]
        if rest and rest[0] in ("бой", "войском"):
            rest = rest[1:]
        await join_rally(message, player, rest)
        return
    if args[0] in ("отменить", "отмена", "отмен"):
        await cancel_rally(message, player, clan)
        return
    if args[0] == "создать":
        await message.answer("Напиши: «сбор X Y» — точка ратного сбора.")
        return
    if args[0].isdigit() and len(args) >= 2 and args[1].isdigit():
        await create_rally_cmd(message, player, clan, int(args[0]), int(args[1]))
        return
    if args[0] in ("архикурган", "арх", "архи"):
        await create_arch_rally_cmd(message, player, clan)
        return
    await send_rally_menu(message, player, clan)


async def create_rally_cmd(message, player, clan, x, y):
    from screens.clan import _clan_role
    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины собирают дружину.")
        return
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка вне мира (размер {}×{}).".format(worldmap.SIZE, worldmap.SIZE))
        return
    target = await db.get_city_at(x, y)
    if target:
        rel, cname = await _clan_relation(player, target)
        if rel == "alliance":
            await message.answer("🤝 ({};{}) — город союзной братчины «{}». Нельзя собирать дружину на союзников.".format(x, y, cname))
            return
    if await db.get_rally(clan["id"]):
        await message.answer("У братчины уже есть активный сбор.")
        return
    army = await db.get_army(player["vk_id"])
    combat, _ = split_army_local(army)
    chosen = {code: count for code, count in combat.items() if count > 0}
    if not chosen:
        await message.answer("Сначала найми боевых воинов — собирать сбор нечем.")
        return
    from game import scrolls as sc_mod
    dur = 120 + worldmap.travel_seconds(
        player["map_x"], player["map_y"], x, y,
        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
        speed_mult=await sc_mod.speed_mult(player["vk_id"]), army=chosen)
    for code, count in chosen.items():
        await db.add_army(player["vk_id"], code, -count)
    await db.create_rally(clan["id"], player["vk_id"], x, y, int(time.time()) + dur, chosen)
    # Инициатор тоже отдаёт войско: его витязи уходят со сбором.
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(player["vk_id"]), chosen)
    if codes:
        await db.bind_heroes(player["vk_id"], "rally:{}".format(clan["id"]), codes)
    await notify_clan_members(clan["id"], "⚔ Ратный сбор объявлен у ({}, {})! Вступи: «сбор в бой» или кнопкой в разделе.".format(x, y))
    await send_rally_menu(message, player, clan)


async def create_arch_rally_cmd(message, player, clan):
    """Объявить ратный сбор братчины против Архикургана."""
    import time
    import config
    from game import worldmap
    from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
    from screens.clan import _clan_role

    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины собирают дружину.")
        return
    raw = await db.get_arch_kurgan_state()
    from game.archkurgan import ArchkurganState
    state = ArchkurganState(**raw) if raw else ArchkurganState()
    if not state.alive or not state.spawn_time or time.time() < (state.grace_end or 0):
        await message.answer("🛡 Архикурган сейчас не готов к бою (покой или повержен) — сбор объявить нельзя.")
        return
    if await db.get_arch_rally(clan["id"]):
        await message.answer("У братчины уже есть ратный сбор против Архикургана.")
        return
    army = await db.get_army(player["vk_id"])
    combat, _ = split_army_local(army)
    chosen = {code: count for code, count in combat.items() if count > 0}
    if not chosen:
        await message.answer("Сначала найми боевых воинов — собирать сбор нечем.")
        return
    dur = 120 + worldmap.travel_seconds(
        player["map_x"], player["map_y"], ARCHKURGAN_X, ARCHKURGAN_Y,
        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK, army=chosen)
    for code, count in chosen.items():
        await db.add_army(player["vk_id"], code, -count)
    await db.create_arch_rally(clan["id"], player["vk_id"], int(time.time()) + dur, chosen)
    from game.messaging import notify_clan_members
    await notify_clan_members(clan["id"], "⚔ Ратный сбор против Архикургана объявлен! Вступи: «сбор в бой».")
    await send_rally_menu(message, player, clan)


async def join_rally(message, player, rest=None):
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("Ты не состоишь в братчине.")
        return
    rally = await db.get_rally(clan["id"])
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    if not rally and not arch_rally:
        await message.answer("Активного ратного сбора нет.")
        return
    target = rally if rally else arch_rally
    if int(target["arrive_at"]) <= int(time.time()):
        await message.answer("Сбор уже выступил — вступить нельзя.")
        return
    if any(int(c["vk"]) == int(player["vk_id"]) for c in target["contributions"]):
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    army = await db.get_army(player["vk_id"])
    combat, _ = split_army_local(army)
    chosen = {}
    if rest:
        for i in range(0, len(rest) - 1, 2):
            unit = __import__("game.units", fromlist=["resolve_unit"]).resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                chosen[unit.code] = min(combat.get(unit.code, 0), int(rest[i + 1]))
    else:
        chosen = {code: count for code, count in combat.items() if count > 0}
    if not chosen:
        await message.answer("Нет боевых воинов для участия.")
        return
    for code, count in chosen.items():
        await db.add_army(player["vk_id"], code, -count)
    joined = (await db.join_rally(clan["id"], player["vk_id"], chosen)
              if rally else await db.join_arch_rally(clan["id"], player["vk_id"], chosen))
    if not joined:
        for code, count in chosen.items():
            await db.add_army(player["vk_id"], code, count)
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    # Обычный ратный сбор — PvP: витязи идут с ратью. На Архикурган (PvE) — нет.
    if rally:
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), chosen)
        if codes:
            await db.bind_heroes(player["vk_id"], "rally:{}".format(clan["id"]), codes)
    await notify_clan_members(clan["id"], "⚔ {} вступил в ратный сбор: {} воинов.".format(
        player.get("name", "Кто-то"), sum(chosen.values())))
    await send_rally_menu(message, player, clan)


async def cancel_rally(message, player, clan):
    from screens.clan import _clan_role
    role = _clan_role(clan)
    rally = await db.get_rally(clan["id"])
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    if not rally and not arch_rally:
        await message.answer("Активного ратного сбора нет.")
        return
    target = rally if rally else arch_rally
    if role not in ("leader", "officer") and int(target["initiator"]) != int(player["vk_id"]):
        await message.answer("Ты не можешь отменить сбор — это может глава, старшина или тот, кто его объявил.")
        return
    if rally:
        await db.cancel_rally_refund(clan["id"])
        # Витязи, ушедшие со сбором, освобождаются вместе с войском.
        for c in rally.get("contributions", []):
            await db.release_heroes_by_ref(c["vk"], "rally:{}".format(clan["id"]))
    else:
        await db.cancel_arch_rally_refund(clan["id"])
    await notify_clan_members(clan["id"], "🏳 Ратный сбор отменён — войско возвращается домой.")
    await send_rally_menu(message, player, clan)