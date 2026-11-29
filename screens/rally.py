"""Сборы братчины: создание, вступление, выступление и отмена.

Три сбора — ратный на город, против Архикургана и общий поход из крепости —
собираются **настоящими маршами** (kind="rally"/"campaign", target_kind
различает точку): пока рать в пути, её видно в «Походах» и можно перехватить, а
в дружину она входит по прибытии (`game.resolve.handle_rally_arrival`). Удар
наносится в срок выступления; глава или старшина могут ударить раньше — кнопкой
«⚔ Выступить сейчас».

Общий поход от крепости идёт **в два этапа** и живёт в `game.campaign`: рати
сходятся в крепости, а по сроку дружина выходит оттуда на названную цель — в
этом и смысл общей базы, срок считается от неё, а не от дома каждого.

Оба сбора берут всё войско: строй, тыл и обоз. У сбора на Архикурган свой
движок боя (PvE), но и он чтит строй: целители лечат, жрецы воодушевляют,
обоз везёт добычу. Витязей в PvE не берут — у орды своих витяжьих механик нет.
"""

import re
import time

from vkbottle import Keyboard, Text

import db
from game import worldmap
from game.archkurgan import ARCHKURGAN_X, ARCHKURGAN_Y
from game import campaign as campaign_mod
from game.clan_rights import deny_text, may
from game.textfmt import warriors
from game.messaging import notify_clan_members, notify_rally_participants
from screens.common import fmt_duration, fmt_wait
from screens.attacks import _city_shield_left, _clan_relation

# Запас после прихода последней рати к орде: сбор выступает не в тот же миг,
# когда рать входит в дружину, — иначе удар и вход решают разные сторожа, и
# рать может опоздать к своему же штурму. Тот же запас даётся и при
# объявлении сбора, и при продлении срока ради опоздавшего.
ARCH_RALLY_TAIL = 120

# Окно сбора: сколько ждём рати, если срок не задан вручную («сбор X Y 20»).
RALLY_DEFAULT_MINUTES = 10
RALLY_MIN_MINUTES = 1
RALLY_MAX_MINUTES = 60


def _rally_army(army: dict) -> dict:
    """Всё войско, что можно взять в сбор: боевые рода, тыл и обоз."""
    return {code: count for code, count in (army or {}).items() if count > 0}


# Что остаётся дома, когда рать идёт в сбор: десяток пехоты. Город без
# войска открыт любому, кто подойдёт, поэтому «всё в сбор» — не единственный
# путь: вступить можно и оставив десяток у стен.
HOME_GUARD = {"melee": 10}


def _without_home_guard(chosen: dict) -> dict:
    """Рать за вычетом десятка, что остаётся дома."""
    out = {code: int(count) for code, count in chosen.items()}
    for code, count in HOME_GUARD.items():
        keep = min(out.get(code, 0), count)
        if keep:
            out[code] -= keep
    return {code: count for code, count in out.items() if count > 0}


def _minutes(raw) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = RALLY_DEFAULT_MINUTES
    return max(RALLY_MIN_MINUTES, min(RALLY_MAX_MINUTES, value))


async def _rally_eta(player, x, y, chosen) -> int:
    """Когда рать дойдёт до точки сбора, если выступит прямо сейчас."""
    from game import march
    return await march.travel_eta(player["vk_id"], player["map_x"], player["map_y"],
                                  x, y, chosen)


# Отметка отказа создать поход: рать уже вернулась домой (см. ниже).
MARCH_FAILED = object()


async def _start_rally_march(player, clan, x, y, chosen, eta=None,
                             target_kind="rally", with_heroes=True):
    """Отправляет рать к точке сбора маршем. Возвращает срок её прихода.

    target_kind различает сбор на город, на Архикурган и сбор в крепости; в
    сбор против орды витязей не берут — там PvE и своих витяжьих механик нет.
    Вид марша идёт от точки: рати общего похода идут в крепость `kind="campaign"`,
    и по нему задачник знает, что делать по прибытии.
    """
    eta = eta or await _rally_eta(player, x, y, chosen)
    kind = campaign_mod.GATHER_KIND if target_kind == campaign_mod.GATHER_KIND else "rally"
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    # None возвращается наверх — вызывающий не записывает вклад и объясняет отказ.
    if not await db.take_army(player["vk_id"], chosen):
        return None
    try:
        march = await db.start_march(player["vk_id"], x, y, chosen, eta,
                                     kind=kind, target_kind=target_kind,
                                     target_id=int(clan["id"]))
    except Exception:
        # Рать уже списана из города: без возврата она пропала бы насовсем.
        await db.add_army_multi(player["vk_id"], chosen)
        return MARCH_FAILED
    # Витязи идут с этой ратью: в дружину их перепривяжет прибытие.
    if with_heroes:
        from game.heroes import heroes_for_army
        codes = heroes_for_army(await db.get_heroes(player["vk_id"]), chosen)
        if codes and march.get("id"):
            await db.bind_heroes(player["vk_id"], "march:{}".format(march["id"]), codes)
    return eta


async def send_rally_menu(message, player, clan, rally=None):
    rally = rally or await db.get_rally(clan["id"])
    lead = may(clan, "marches")
    lines = ["⚔ Ратный сбор — братчина «{}»".format(clan["name"])]
    kb = Keyboard(inline=True)
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    campaign = keep = None
    if not rally and not arch_rally:
        campaign = await db.get_campaign(clan["id"])
        keep = await db.get_keep(clan["id"])
    if not rally and not arch_rally and not campaign:
        lines.append("Сбора нет.")
        lines.append("🤝 На город союзной братчины сбор объявить нельзя.")
        if lead:
            kb.row().add(Text("⚔ Создать сбор")).add(Text("⚔ Сбор на Архикурган"))
            if keep:
                kb.row().add(Text("⚔ Поход из крепости"))
    elif campaign:
        lines.extend(await campaign_mod.menu_lines(campaign, keep))
        if int(campaign["arrive_at"]) > int(time.time()):
            kb.row().add(Text("⚔ Вступить войском"))
            if lead or int(campaign["initiator"]) == int(player["vk_id"]):
                kb.row().add(Text("⚔ Выступить сейчас"))
        if lead:
            kb.row().add(Text("🚫 Отменить сбор"))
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
            lines.append("• {} — {}".format(
                who["name"] if who else "Кто-то", warriors(cnt)))
            lines.append("   на месте")
        marching = await db.get_rally_marches(clan["id"], "arch_rally")
        for m in marching:
            cnt = sum(m["army"].values())
            total += cnt
            who = await db.get_player(m["vk_id"])
            lines.append("• {} — {}".format(
                who["name"] if who else "Кто-то", warriors(cnt)))
            lines.append("   в пути — придёт через {}".format(
                fmt_duration(max(0, int(m["ready_at"]) - now))))
        lines.append("Всего: {} ({} в пути)".format(
            warriors(total), sum(sum(m["army"].values()) for m in marching)))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила.")
        else:
            kb.row().add(Text("⚔ Вступить в сбор"))
            kb.row().add(Text("⚔ Вступить, оставив десяток"))
            if lead or int(arch_rally["initiator"]) == int(player["vk_id"]):
                kb.row().add(Text("⚔ Выступить сейчас"))
        if lead:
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
            lines.append("• {} — {}".format(
                who["name"] if who else "Кто-то", warriors(cnt)))
            lines.append("   на месте")
        marching = await db.get_rally_marches(clan["id"])
        for m in marching:
            cnt = sum(m["army"].values())
            total += cnt
            who = await db.get_player(m["vk_id"])
            lines.append("• {} — {}".format(
                who["name"] if who else "Кто-то", warriors(cnt)))
            lines.append("   в пути — прибудет через {}".format(
                fmt_duration(max(0, int(m["ready_at"]) - now))))
        lines.append("Всего: {} ({} в пути)".format(
            warriors(total), sum(sum(m["army"].values()) for m in marching)))
        if left <= 0:
            lines.append("⚠ Дружина уже выступила к точке.")
        else:
            kb.row().add(Text("⚔ Вступить войском"))
            kb.row().add(Text("⚔ Вступить, оставив десяток"))
            if lead or int(rally["initiator"]) == int(player["vk_id"]):
                kb.row().add(Text("⚔ Выступить сейчас"))
        if lead:
            kb.row().add(Text("🚫 Отменить сбор"))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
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
        await message.answer("Напиши: «сбор X Y» или «сбор X Y 20» — окно 20 минут.")
        return
    if args[0] in ("крепость", "поход", "кампания"):
        if len(args) >= 3 and args[1].isdigit() and args[2].isdigit():
            minutes = args[3] if len(args) >= 4 else None
            await create_campaign_cmd(message, player, clan, int(args[1]), int(args[2]), minutes)
            return
        await message.answer(
            "Общий поход объявляют так: «сбор крепость X Y» — братчина сходится в крепости, "
            "а по сроку дружина выходит оттуда на (X;Y). Можно «сбор крепость X Y 20» — окно "
            "сбора 20 минут.")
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
    if not may(clan, "marches"):
        await message.answer(deny_text("marches"))
        return
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка вне мира (размер {}×{}).".format(worldmap.SIZE, worldmap.SIZE))
        return
    target = await db.get_city_at(x, y)
    if target:
        rel, cname = await _clan_relation(player, target)
        if rel == "alliance":
            await message.answer("🤝 ({},{}) — город союзной братчины «{}».".format(x, y, cname))
            return
        if rel == "same":
            await message.answer("🛡 ({},{}) — городище твоей братчины.".format(x, y))
            return
        left = _city_shield_left(target)
        if left:
            await message.answer("🛡 «{}» под защитой ещё {}.".format(
                target["city_name"] or "Новое городище", fmt_wait(left)))
            return
    if await db.get_rally(clan["id"]):
        await message.answer("У братчины уже есть активный сбор.")
        return
    if await db.get_campaign(clan["id"]):
        await message.answer("Общий поход из крепости уже идёт.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = _rally_army(army)
    from game.battle import split_army
    combat, _support = split_army(chosen)
    if not combat:
        await message.answer("Собирать нечем: боевых воинов нет.")
        return
    now = int(time.time())
    eta = await _start_rally_march(player, clan, x, y, chosen)
    if eta is MARCH_FAILED:
        await message.answer("Не удалось отправить рать: войско осталось дома.")
        return
    if eta is None:
        await message.answer("Войско уже ушло.")
        return
    # Окно сбора не может захлопнуться раньше, чем дойдёт своя же рать.
    window = now + _minutes(minutes) * 60
    arrive_at = max(window, eta)
    await db.create_rally(clan["id"], player["vk_id"], x, y, arrive_at)
    tail = ""
    if eta > window:
        tail = "\nТвоя рать дойдёт лишь через {}. Окно сбора продлено до её прихода.".format(
            fmt_duration(eta - now))
    await notify_clan_members(clan["id"],
                              "⚔ Ратный сбор объявлен у ({}, {})!\n"
                              "Рать идёт к точке походом.\n"
                              "Дружина выступит через {}.{}".format(
                                  x, y, fmt_duration(max(0, arrive_at - now)), tail))
    await send_rally_menu(message, player, clan)


async def create_campaign_cmd(message, player, clan, x, y, minutes=None):
    """Объявить общий поход: сбор в крепости, удар оттуда по названной цели.

    Цель называется сразу: дружина идёт на неё по сроку. Крепость — точка
    сбора, и дорога до цели считается от неё, а не от дома каждого
    (см. `game.campaign`).
    """
    if not may(clan, "marches"):
        await message.answer(deny_text("marches"))
        return
    keep = await db.get_keep(clan["id"])
    if not keep:
        await message.answer("{} У братчины нет крепости."
                             .format(worldmap.KEEP_MARK))
        return
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка вне мира (размер {}×{}).".format(worldmap.SIZE, worldmap.SIZE))
        return
    target = await db.get_city_at(x, y)
    if not target:
        await message.answer("Общий поход идёт на чужое городище. На ({},{}) его нет.".format(x, y))
        return
    rel, _cname = await _clan_relation(player, target)
    if rel == "same":
        await message.answer("🛡 ({},{}) — городище твоей братчины.".format(x, y))
        return
    if rel == "alliance":
        await message.answer("🤝 ({},{}) — город союзной братчины.".format(x, y))
        return
    left = _city_shield_left(target)
    if left:
        await message.answer("🛡 «{}» под защитой ещё {}.".format(
            target["city_name"] or "Новое городище", fmt_wait(left)))
        return
    # Один сбор на братчину — и ратный, и против орды, и поход из крепости.
    if await db.get_rally(clan["id"]) or await db.get_arch_rally(clan["id"]):
        await message.answer("У братчины уже есть активный сбор.")
        return
    if await db.get_campaign(clan["id"]):
        await message.answer("Общий поход уже объявлен.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = _rally_army(army)
    from game.battle import split_army
    combat, _support = split_army(chosen)
    if not combat:
        await message.answer("Собирать нечем: боевых воинов нет.")
        return
    now = int(time.time())
    # Сперва рать самого объявившего — как и в ратном сборе, она идёт маршем.
    eta = await _start_rally_march(player, clan, int(keep["x"]), int(keep["y"]), chosen,
                                   target_kind=campaign_mod.GATHER_KIND)
    if eta is MARCH_FAILED:
        await message.answer("Не удалось отправить рать: войско осталось дома.")
        return
    if eta is None:
        await message.answer("Войско уже ушло.")
        return
    window = now + _minutes(minutes) * 60
    arrive_at = max(window, eta)
    await db.create_campaign(clan["id"], player["vk_id"], x, y, arrive_at)
    tail = ""
    if eta > window:
        tail = "\nТвоя рать дойдёт до крепости лишь через {}. Окно сбора продлено до её прихода.".format(
            fmt_duration(eta - now))
    await notify_clan_members(
        clan["id"],
        "⚔ Общий поход братчины! Сбор в крепости «{}» ({}, {}).\n"
        "🎯 Цель: городище «{}» ({}, {}).\n"
        "Рати идут к крепости походом.\n"
        "Дружина выступит через {}.{}".format(
            keep["name"], keep["x"], keep["y"],
            target["city_name"] or "Новое городище", x, y,
            fmt_duration(max(0, arrive_at - now)), tail))
    await send_rally_menu(message, player, clan)


async def start_campaign_input(message, player, clan):
    """Кнопка «⚔ Поход из крепости»: цель похода называют чином или главой."""
    if not may(clan, "marches"):
        await message.answer(deny_text("marches"))
        return
    if not await db.get_keep(clan["id"]):
        await message.answer("{} У братчины нет крепости."
                             .format(worldmap.KEEP_MARK))
        return
    await message.answer(
        "📍 Напиши цель общего похода — клетку чужого городища, например «104 103». "
        "Дружина сойдётся в крепости и выйдет оттуда.")
    await db.set_menu(player["vk_id"], "input:campaign_target")


async def handle_campaign_input(message, player, raw):
    """Ответ на вопрос о цели: «X Y» — и поход объявлен (game.campaign)."""
    clan = await db.get_member_clan(player["vk_id"])
    if not clan:
        await db.set_menu(player["vk_id"], "clan")
        return
    match = re.search(r"(\d{1,3})\D+(\d{1,3})", raw or "")
    if not match:
        await message.answer("📍 Напиши клетку так: «104 103».")
        return
    await create_campaign_cmd(message, player, clan,
                              int(match.group(1)), int(match.group(2)))


async def create_arch_rally_cmd(message, player, clan):
    """Объявить сбор братчины против Архикургана: рать идёт к орде походом.

    В дружину берут всё войско, как и в ратный сбор на город: орда бьётся
    толпой без строя, а рать игрока дерётся по правилам — целители лечат,
    жрецы воодушевляют, обоз везёт добычу (см. game.archkurgan).
    """
    from game.archkurgan import state_from_raw

    if not may(clan, "marches"):
        await message.answer(deny_text("marches"))
        return
    raw = await db.get_arch_kurgan_state()
    state = state_from_raw(raw)
    if not state.alive or not state.spawn_time or time.time() < (state.grace_end or 0):
        await message.answer("🛡 Архикурган сейчас не готов к бою.")
        return
    if await db.get_arch_rally(clan["id"]):
        await message.answer("У братчины уже есть ратный сбор против Архикургана.")
        return
    if await db.get_campaign(clan["id"]):
        await message.answer("Общий поход из крепости уже идёт.")
        return
    army = await db.get_army(player["vk_id"])
    chosen = _rally_army(army)
    # Весь состав идёт к орде, но без единого бойца дружина — просто корм:
    # такой сбор собирать нечем (тыл сам за себя не подерётся).
    from game.battle import split_army
    combat, _support = split_army(chosen)
    if not combat:
        await message.answer("Собирать нечем: боевых воинов нет.")
        return
    now = int(time.time())
    eta = await _start_rally_march(player, clan, ARCHKURGAN_X, ARCHKURGAN_Y, chosen,
                                   target_kind="arch_rally", with_heroes=False)
    if eta is MARCH_FAILED:
        await message.answer("Не удалось отправить рать: войско осталось дома.")
        return
    if eta is None:
        await message.answer("Войско уже ушло.")
        return
    # Окно сбора — приход своей рати плюс запас в две минуты (как и раньше,
    # когда рать вливалась в сбор мгновенно): орда никуда не уйдёт, а своим
    # надо успеть подтянуться.
    arrive_at = eta + ARCH_RALLY_TAIL
    await db.create_arch_rally(clan["id"], player["vk_id"], arrive_at)
    await notify_clan_members(
        clan["id"],                              "💀 Сбор братчины на Архикурган объявлен!\n"
        "Рать идёт к орде походом.\n"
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
    campaign = None if city or arch else await db.get_campaign(clan["id"])
    if not city and not arch and not campaign:
        await message.answer("Активного ратного сбора нет.")
        return
    if city:
        await _join_rally_march(message, player, clan, city, "rally",
                                city["x"], city["y"], rest=rest)
    elif arch:
        await _join_rally_march(message, player, clan, arch, "arch_rally",
                                ARCHKURGAN_X, ARCHKURGAN_Y, rest=rest)
    else:
        keep = await db.get_keep(clan["id"])
        if not keep:
            await message.answer("{} Крепости у братчины уже нет. Общий поход распущен.".format(worldmap.KEEP_MARK))
            return
        await _join_rally_march(message, player, clan, campaign,
                                campaign_mod.GATHER_KIND,
                                keep["x"], keep["y"], rest=rest)


async def _join_rally_march(message, player, clan, rally, target_kind, x, y, rest=None):
    """Общий вход в сбор: выбрать рать, проверить срок и отправить маршем.

    Все три сбора берут всё войско — строй, тыл и обоз; разница только в том,
    что к орде витязи не идут (там PvE без витяжьих механик).
    """
    from game.units import resolve_unit
    now = int(time.time())
    if int(rally["arrive_at"]) <= now:
        await message.answer("Сбор уже выступил.")
        return
    if any(int(c["vk"]) == int(player["vk_id"]) for c in rally["contributions"]):
        await message.answer("Ты уже участвуешь в этом сборе.")
        return
    if any(int(m["vk_id"]) == int(player["vk_id"])
           for m in await db.get_rally_marches(clan["id"], target_kind)):
        await message.answer("Твоя рать уже идёт к точке сбора.")
        return
    army = await db.get_army(player["vk_id"])
    # «… оставив десяток» — рать идёт не всем городом: десяток стоит у стен.
    keep_home = any(w in ("оставив", "оставить") for w in (rest or []))
    if keep_home:
        rest = [w for w in rest
                if w not in ("оставив", "оставить", "десяток", "десятка")] or None
    chosen = {}
    if rest:
        for i in range(0, len(rest) - 1, 2):
            unit = resolve_unit(rest[i])
            if unit and rest[i + 1].isdigit():
                chosen[unit.code] = min(army.get(unit.code, 0), int(rest[i + 1]))
    else:
        chosen = {code: count for code, count in army.items() if count > 0}
    chosen = {code: count for code, count in chosen.items() if count > 0}
    if keep_home:
        chosen = _without_home_guard(chosen)
        if not chosen:
            await message.answer("Оставить десяток не из чего: войска и так немного.")
            return
    if not chosen:
        await message.answer("Нет свободного войска для участия.")
        return
    eta = await _rally_eta(player, x, y, chosen)
    # Опоздавших ждём: срок сбора сдвигается вперёд, но не бесконечно — иначе
    # дальний участник тянул бы чужой сбор сколько угодно.
    cap = max(int(rally["arrive_at"]), now) + RALLY_MAX_MINUTES * 60
    if eta > cap:
        await message.answer(
            "🕐 Твоя рать дойдёт до точки только через {}. Сбор выступит раньше.".format(
                fmt_duration(eta - now)))
        return
    started = await _start_rally_march(player, clan, x, y, chosen, eta=eta,
                                       target_kind=target_kind,
                                       with_heroes=(target_kind in ("rally", campaign_mod.GATHER_KIND)))
    if started is MARCH_FAILED:
        await message.answer("Не удалось отправить рать: войско осталось дома.")
        return
    if started is None:
        await message.answer("Войско уже ушло.")
        return
    new_at = None
    if target_kind == "arch_rally":
        # Тот же запас, что и при объявлении сбора: срок встаёт на две минуты
        # позже прихода рати, и она успевает войти в дружину до удара.
        new_at = await db.set_arch_rally_arrive_at(clan["id"], eta + ARCH_RALLY_TAIL,
                                                   only_extend=True)
        head = "💀 {} выступил к Архикургану: {}."
    elif target_kind == campaign_mod.GATHER_KIND:
        await db.set_campaign_arrive_at(clan["id"], eta, only_extend=True)
        head = "⚔ {} идёт в крепость братчины: {}."
    else:
        await db.set_rally_arrive_at(clan["id"], eta, only_extend=True)
        head = "⚔ {} выступил к точке сбора: {}."
    text = (head + "\nПрибудет через {}.").format(
        player.get("name") or "Кто-то", warriors(sum(chosen.values())),
        fmt_duration(max(0, eta - now)))
    # Срок сбора сдвинулся ради опоздавшей рати — новое время говорят всем,
    # кто уже в сборе: иначе у них на экране оставалось бы старое.
    if new_at is not None and int(new_at) > int(rally["arrive_at"]):
        text += "\nСбор ждёт эту рать: выступление через {}.".format(
            fmt_duration(max(0, int(new_at) - now)))
    await notify_rally_participants(clan["id"], text, target_kind=target_kind)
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
    lead = may(clan, "marches")
    rally = await db.get_rally(clan["id"])
    if not rally:
        rally = await db.get_arch_rally(clan["id"])
    campaign = None if rally else await db.get_campaign(clan["id"])
    if not rally and not campaign:
        await message.answer("Активного ратного сбора нет.")
        return
    who = rally or campaign
    if not lead and int(who["initiator"]) != int(player["vk_id"]):
        await message.answer(deny_text("marches"))
        return
    now = int(time.time())
    if int(who["arrive_at"]) <= now:
        await message.answer("Сбор уже выступил.")
        return
    if campaign:
        # Общий поход выступает из крепости: дружина выйдет на цель сейчас.
        await campaign_mod.launch_now(clan["id"])
        await send_rally_menu(message, player, clan)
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
    lead = may(clan, "marches")
    rally = await db.get_rally(clan["id"])
    arch_rally = await db.get_arch_rally(clan["id"]) if not rally else None
    campaign = None
    if not rally and not arch_rally:
        campaign = await db.get_campaign(clan["id"])
    if not rally and not arch_rally and not campaign:
        await message.answer("Активного ратного сбора нет.")
        return
    target = rally or arch_rally or campaign
    if not lead and int(target["initiator"]) != int(player["vk_id"]):
        await message.answer(deny_text("marches"))
        return
    if campaign:
        # Общий поход: дружина в крепости и рати в пути возвращаются домой.
        await campaign_mod.cancel(clan["id"])
        await send_rally_menu(message, player, clan)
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
    await notify_clan_members(clan["id"], "🏳 {} отменён. Войско возвращается домой.".format(title))
    await send_rally_menu(message, player, clan)
