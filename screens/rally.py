"""Сборы братчины: создание, вступление, выступление и отмена.

Оба сбора — и ратный на город, и против Архикургана — собираются **настоящими
маршами** (kind="rally", target_kind различает точку): пока рать в пути, её
видно в «Походах» и можно перехватить, а в дружину она входит по прибытии
(`game.resolve.handle_rally_arrival`). Удар наносится в срок выступления; глава
или старшина могут ударить раньше — кнопкой «⚔ Выступить сейчас».

Оба сбора берут всё войско: строй, тыл и обоз. У сбора на Архикурган свой
движок боя (PvE), но и он чтит строй: целители лечат, жрецы воодушевляют,
обоз везёт добычу. Витязей в PvE не берут — у орды своих витяжьих механик нет.
"""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
from game.messaging import notify_clan_members, notify_rally_participants
from screens.common import fmt_duration
from screens.attacks import _clan_relation

# Окно сбора: сколько ждём рати, если срок не задан вручную («сбор X Y 20»).
RALLY_DEFAULT_MINUTES = 10
RALLY_MIN_MINUTES = 1
RALLY_MAX_MINUTES = 60


def _rally_army(army: dict) -> dict:
    """Всё войско, что можно взять в сбор: боевые рода, тыл и обоз."""
    return {code: count for code, count in (army or {}).items() if count > 0}


def _minutes(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = RALLY_DEFAULT_MINUTES
    return max(RALLY_MIN_MINUTES, min(RALLY_MAX_MINUTES, value))


async def _rally_eta(player, x, y, chosen) -> int:
    """Когда рать дойдёт до точки сбора, если выступит прямо сейчас."""
    from game import scrolls as sc_mod
    return int(time.time()) + worldmap.travel_seconds(
        player["map_x"], player["map_y"], x, y,
        config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
        speed_mult=await sc_mod.speed_mult(player["vk_id"]), army=chosen)


async def _start_rally_march(player, clan, x, y, chosen, eta=None,
                             target_kind="rally", with_heroes=True):
    """Отправляет рать к точке сбора маршем. Возвращает срок её прихода.

    target_kind различает сбор на город и на Архикурган; в сбор против орды
    витязей не берут — там PvE и своих витяжьих механик нет.
    """
    eta = eta or await _rally_eta(player, x, y, chosen)
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    # None возвращается наверх — вызывающий не записывает вклад и объясняет отказ.
    if not await db.take_army(player["vk_id"], chosen):
        return None
    march = await db.start_march(player["vk_id"], x, y, chosen, eta,
                                 kind="rally", target_kind=target_kind,
                                 target_id=int(clan["id"]))
    # Витязи идут с этой ратью: в дружину их перепривяжет прибытие.
    if with_heroes:
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), chosen)
        if codes and march.get("id"):
            await db.bind_heroes(player["vk_id"], "march:{}".format(march["id"]), codes)
    return eta


async def send_rally_menu(message, player, clan, rally=None):
    from screens.clan import _clan_role
    rally = rally or await db.get_rally(clan["id"])
    role = _clan_role(clan)
    lines = ["⚔ Ратный сбор — братчина «{}»".format(clan["name"])]
    kb = Keyboard(inline=True)
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    if not rally and not arch_rally:
        lines.append("Сбора нет. Создай дружину на вражеской точке.")
        lines.append("Напиши: «сбор X Y» — объявить сбор у (X;Y); «сбор X Y 20» — окно 20 минут.")
        lines.append("💀 Или «сбор архикурган» — собрать братчину против Архикургана.")
        lines.append("🤝 На город союзной братчины сбор объявить нельзя.")
        if role in ("leader", "officer"):
            kb.row().add(Text("⚔ Создать сбор")).add(Text("⚔ Сбор на Архикурган"))
    elif arch_rally:
        now = int(time.time())
        left = max(0, int(arch_rally["arrive_at"]) - now)
        lines.append("💀 Сбор против Архикургана ({}, {})".format(
            ARCHKURGAN_X, ARCHKURGAN_Y))
        lines.append("⏳ До выступления: {}".format(fmt_duration(left)))
        total = 0
        for c in arch_rally["contributions"]:
            cnt = sum(c["army"].values())
            total += cnt
            who = await db.get_player(c["vk"])
            lines.append("• {} — {} воинов".format(
                who["name"] if who else "Кто-то", cnt))
            lines.append("   на месте")
        marching = await db.get_rally_marches(clan["id"], "arch_rally")
        for m in marching:
            cnt = sum(m["army"].values())
            total += cnt
            who = await db.get_player(m["vk_id"])
            lines.append("• {} — {} воинов".format(
                who["name"] if who else "Кто-то", cnt))
            lines.append("   в пути — придёт через {}".format(
                fmt_duration(max(0, int(m["ready_at"]) - now))))
        lines.append("Всего: {} воинов ({} в пути)".format(
            total, sum(sum(m["army"].values()) for m in marching)))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила — жди исхода.")
        else:
            kb.row().add(Text("⚔ Вступить в сбор"))
            if role in ("leader", "officer") or int(arch_rally["initiator"]) == int(player["vk_id"]):
                kb.row().add(Text("⚔ Выступить сейчас"))
        if role in ("leader", "officer"):
            kb.row().add(Text("🚫 Отменить сбор"))
    else:
        now = int(time.time())
        left = max(0, int(rally["arrive_at"]) - now)
        lines.append("📍 Точка: ({}, {})".format(rally["x"], rally["y"]))
        target = await db.get_city_at(rally["x"], rally["y"])
        if target:
            lines.append("🎯 Цель: городище «{}»".format(target["city_name"] or "Новое городище"))
        lines.append("⏳ До выступления: {}".format(fmt_duration(left)))
        total = 0
        for c in rally["contributions"]:
            cnt = sum(c["army"].values())
            total += cnt
            who = await db.get_player(c["vk"])
            lines.append("• {} — {} воинов".format(
                who["name"] if who else "Кто-то", cnt))
            lines.append("   на месте")
        marching = await db.get_rally_marches(clan["id"])
        for m in marching:
            cnt = sum(m["army"].values())
            total += cnt
            who = await db.get_player(m["vk_id"])
            lines.append("• {} — {} воинов".format(
                who["name"] if who else "Кто-то", cnt))
            lines.append("   в пути — прибудет через {}".format(
                fmt_duration(max(0, int(m["ready_at"]) - now))))
        lines.append("Всего: {} воинов ({} в пути)".format(
            total, sum(sum(m["army"].values()) for m in marching)))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила к точке — жди исхода.")
        else:
            kb.row().add(Text("⚔ Вступить войском"))
            if role in ("leader", "officer") or int(rally["initiator"]) == int(player["vk_id"]):
                kb.row().add(Text("⚔ Выступить сейчас"))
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
    if args[0] in ("выступить", "выступ", "сейчас"):
        await launch_rally_now(message, player, clan)
        return
    if args[0] == "создать":
        await message.answer("Напиши: «сбор X Y» — точка ратного сбора (можно «сбор X Y 20» — окно 20 минут).")
        return
    if args[0].isdigit() and len(args) >= 2 and args[1].isdigit():
        minutes = args[2] if len(args) >= 3 else None
        await create_rally_cmd(message, player, clan, int(args[0]), int(args[1]), minutes)
        return
    if args[0] in ("архикурган", "арх", "архи"):
        await create_arch_rally_cmd(message, player, clan)
        return
    await send_rally_menu(message, player, clan)


async def create_rally_cmd(message, player, clan, x, y, minutes=None):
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
        if rel == "same":
            await message.answer("🛡 ({};{}) — городище твоей братчины. Дружину на своих не собирают.".format(x, y))
            return
    if await db.get_rally(clan["id"]):
        await message.answer("У братчины уже есть активный сбор.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = _rally_army(army)
    from game.battle import split_army
    combat, _support = split_army(chosen)
    if not combat:
        await message.answer("Сначала найми боевых воинов — собирать сбор нечем.")
        return
    now = int(time.time())
    eta = await _start_rally_march(player, clan, x, y, chosen)
    if eta is None:
        await message.answer("Войско уже ушло — попробуй ещё раз.")
        return
    # Окно сбора не может захлопнуться раньше, чем дойдёт своя же рать.
    window = now + _minutes(minutes) * 60
    arrive_at = max(window, eta)
    await db.create_rally(clan["id"], player["vk_id"], x, y, arrive_at)
    tail = ""
    if eta > window:
        tail = "\nТвоя рать дойдёт лишь через {} — окно сбора продлено до её прихода.".format(
            fmt_duration(eta - now))
    await notify_clan_members(clan["id"],
                              "⚔ Ратный сбор объявлен у ({}, {})! Вступи: «сбор в бой» или кнопкой в разделе.\n"
                              "Рать идёт к точке настоящим походом — её видно в «Походах».\n"
                              "Дружина выступит через {}.{}".format(
                                  x, y, fmt_duration(max(0, arrive_at - now)), tail))
    await send_rally_menu(message, player, clan)


async def create_arch_rally_cmd(message, player, clan):
    """Объявить сбор братчины против Архикургана: рать идёт к орде походом.

    В дружину берут всё войско, как и в ратный сбор на город: орда бьётся
    толпой без строя, а рать игрока дерётся по правилам — целители лечат,
    жрецы воодушевляют, обоз везёт добычу (см. game.archkurgan).
    """
    from game.archkurgan import ArchkurganState
    from screens.clan import _clan_role

    role = _clan_role(clan)
    if role not in ("leader", "officer"):
        await message.answer("Только глава и старшины собирают дружину.")
        return
    raw = await db.get_arch_kurgan_state()
    state = ArchkurganState(**raw) if raw else ArchkurganState()
    if not state.alive or not state.spawn_time or time.time() < (state.grace_end or 0):
        await message.answer("🛡 Архикурган сейчас не готов к бою (покой или повержен) — сбор объявить нельзя.")
        return
    if await db.get_arch_rally(clan["id"]):
        await message.answer("У братчины уже есть ратный сбор против Архикургана.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = _rally_army(army)
    # Весь состав идёт к орде, но без единого бойца дружина — просто корм:
    # такой сбор собирать нечем (тыл сам за себя не подерётся).
    from game.battle import split_army
    combat, _support = split_army(chosen)
    if not combat:
        await message.answer("Сначала найми боевых воинов — собирать сбор нечем.")
        return
    now = int(time.time())
    eta = await _start_rally_march(player, clan, ARCHKURGAN_X, ARCHKURGAN_Y, chosen,
                                   target_kind="arch_rally", with_heroes=False)
    # Окно сбора — приход своей рати плюс запас в две минуты (как и раньше,
    # когда рать вливалась в сбор мгновенно): орда никуда не уйдёт, а своим
    # надо успеть подтянуться.
    arrive_at = eta + 120
    await db.create_arch_rally(clan["id"], player["vk_id"], arrive_at)
    await notify_clan_members(
        clan["id"],
        "💀 Сбор братчины на Архикурган объявлен! Вступи: «сбор в бой» или кнопкой в разделе.\n"
        "Рать идёт к орде настоящим походом — её видно в «Походах».\n"
        "Дружина выступит через {}.".format(fmt_duration(max(0, arrive_at - now))))
    await send_rally_menu(message, player, clan)


async def join_rally(message, player, rest=None):
    """Вступить в активный сбор: рать идёт к его точке походом."""
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await message.answer("Ты не состоишь в братчине.")
        return
    city = await db.get_rally(clan["id"])
    arch = None if city else await db.get_arch_rally(clan["id"])
    if not city and not arch:
        await message.answer("Активного ратного сбора нет.")
        return
    if city:
        await _join_rally_march(message, player, clan, city, "rally",
                                city["x"], city["y"], rest=rest)
    else:
        await _join_rally_march(message, player, clan, arch, "arch_rally",
                                ARCHKURGAN_X, ARCHKURGAN_Y, rest=rest)


async def _join_rally_march(message, player, clan, rally, target_kind, x, y, rest=None):
    """Общий вход в сбор: выбрать рать, проверить срок и отправить маршем.

    Оба сбора берут всё войско — строй, тыл и обоз; разница только в том,
    что к орде витязи не идут (там PvE без витяжьих механик).
    """
    from game.units import resolve_unit
    now = int(time.time())
    if int(rally["arrive_at"]) <= now:
        await message.answer("Сбор уже выступил — вступить нельзя.")
        return
    if any(int(c["vk"]) == int(player["vk_id"]) for c in rally["contributions"]):
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    if any(int(m["vk_id"]) == int(player["vk_id"])
           for m in await db.get_rally_marches(clan["id"], target_kind)):
        await message.answer("Твоя рать уже идёт к точке сбора.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = {}
    if rest:
        for i in range(0, len(rest) - 1, 2):
            unit = resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                chosen[unit.code] = min(army.get(unit.code, 0), int(rest[i + 1]))
    else:
        chosen = {code: count for code, count in army.items() if count > 0}
    chosen = {code: count for code, count in chosen.items() if count > 0}
    if not chosen:
        await message.answer("Нет свободного войска для участия.")
        return
    eta = await _rally_eta(player, x, y, chosen)
    # Опоздавших ждём: срок сбора сдвигается вперёд, но не бесконечно — иначе
    # дальний участник тянул бы чужой сбор сколько угодно.
    cap = max(int(rally["arrive_at"]), now) + RALLY_MAX_MINUTES * 60
    if eta > cap:
        await message.answer(
            "🕐 Твоя рать дойдёт до точки только через {} — сбор выступит раньше.".format(
                fmt_duration(eta - now)))
        return
    started = await _start_rally_march(player, clan, x, y, chosen, eta=eta,
                                       target_kind=target_kind,
                                       with_heroes=(target_kind == "rally"))
    if started is None:
        await message.answer("Войско уже ушло — попробуй ещё раз.")
        return
    if target_kind == "arch_rally":
        await db.set_arch_rally_arrive_at(clan["id"], eta, only_extend=True)
        head = "💀 {} выступил к Архикургану: {} воинов."
    else:
        await db.set_rally_arrive_at(clan["id"], eta, only_extend=True)
        head = "⚔ {} выступил к точке сбора: {} воинов."
    await notify_rally_participants(
        clan["id"],
        (head + "\nПрибудет через {} — дружина ждёт его до этого срока.").format(
            player.get("name") or "Кто-то", sum(chosen.values()),
            fmt_duration(max(0, eta - now))),
        target_kind=target_kind)
    await send_rally_menu(message, player, clan)


def _rally_kinds(rally) -> tuple:
    """(target_kind, знак, название) для сбора в руках.

    Ратный сбор на город лежит в `rallies` с координатами, сбор против
    Архикургана — в `arch_rallies`: у него место постоянное, координат нет.
    """
    if rally.get("x") is None:
        return "arch_rally", "💀", "Сбор на Архикурган"
    return "rally", "⚔", "Ратный сбор"


async def launch_rally_now(message, player, clan):
    """Ударить раньше срока: выступают с тем, кто уже дошёл."""
    from screens.clan import _clan_role
    role = _clan_role(clan)
    rally = await db.get_rally(clan["id"])
    if not rally:
        rally = await db.get_arch_rally(clan["id"])
    if not rally:
        await message.answer("Активного ратного сбора нет.")
        return
    if role not in ("leader", "officer") and int(rally["initiator"]) != int(player["vk_id"]):
        await message.answer("Выступить раньше срока может глава, старшина или тот, кто объявил сбор.")
        return
    now = int(time.time())
    if int(rally["arrive_at"]) <= now:
        await message.answer("Сбор уже выступил.")
        return
    target_kind, mark, title = _rally_kinds(rally)
    if target_kind == "arch_rally":
        await db.set_arch_rally_arrive_at(clan["id"], now)
    else:
        await db.set_rally_arrive_at(clan["id"], now)
    await notify_rally_participants(
        clan["id"],
        "{} {} выступает сейчас, не дожидаясь срока! Кто не успел — рать вернётся домой.".format(
            mark, title),
        target_kind=target_kind)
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
        await message.answer("Сбор отменяют глава, старшина или тот, кто его объявил.")
        return
    target_kind, _mark, title = _rally_kinds(target)
    # Рати в пути тоже возвращаются домой — иначе сбора нет, а войско идёт.
    for march in await db.take_rally_marches(clan["id"], target_kind):
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        await db.release_heroes_by_ref(march["vk_id"], "march:{}".format(march["id"]))
    if rally:
        await db.cancel_rally_refund(clan["id"])
        # Витязи, ушедшие со сбором, освобождаются вместе с войском.
        for c in rally.get("contributions", []):
            await db.release_heroes_by_ref(c["vk"], "rally:{}".format(clan["id"]))
    else:
        await db.cancel_arch_rally_refund(clan["id"])
    await notify_clan_members(clan["id"], "🏳 {} отменён — войско возвращается домой.".format(title))
    await send_rally_menu(message, player, clan)
