"""Карточка события на карте, отправка отряда и разбор прибытия."""

import time

from vkbottle import Keyboard, Text

import db
from game import detach, march
from game.sites import site_type
from game.textfmt import headed, warriors
from game.units import UNIT_BY_CODE
from screens.common import (
    RES_TITLES, army_lines, fmt_army, fmt_duration, fmt_wait,
)


def _one_unit(army: dict) -> dict:
    for slot in ("melee", "ranged", "cavalry", "flying", "healer", "carrier"):
        if int(army.get(slot, 0) or 0) > 0:
            return {slot: 1}
    return {}


def _loot_text(loot: dict) -> str:
    return ", ".join("{} +{}".format(RES_TITLES.get(r, r), v)
                     for r, v in loot.items() if v)


def _loot_total(loot: dict) -> int:
    """Сколько всего везут с места: по этой цифре считается обоз."""
    return sum(int(v or 0) for v in (loot or {}).values())


# Провожатые обоза: десяток бойцов — тот же малый отряд, что у владения.
ESCORT = 10

# Слово места в командах и дело, которое там делают.
SITE_WORDS = {"village": "деревня", "ambush": "засада",
              "shrine": "капище", "deposit": "залежь"}
SITE_ACTIONS = {"village": "raid", "ambush": "clear",
                "shrine": "science", "deposit": "mine"}


def action_for(kind: str) -> str:
    """Дело для места по его виду — для кнопок и команд."""
    return SITE_ACTIONS.get(kind, "mine")


def _escort(free: dict) -> dict:
    """Провожатые: десяток бойцов того рода, какой первым есть в городе."""
    for code in detach.STRIKE_ORDER:
        have = int(free.get(code, 0) or 0)
        if have > 0:
            return {code: min(ESCORT, have)}
    return {}


def _guard_block(site) -> str:
    """Строки об охране места; пусто, если охраны нет."""
    from game.raids import camp_army

    if int(site.get("guards") or 0) <= 0:
        # `camp_army` на нуле всё равно соберёт минимальную ватагу —
        # у капища и залежи охраны нет вовсе, и строки о ней быть не должно.
        return ""
    guards = camp_army(int(site.get("guards") or 0))
    if not guards:
        return ""
    rows = ["{} {}".format(
        UNIT_BY_CODE.get(s).title if UNIT_BY_CODE.get(s) else s, n)
        for s, n in guards.items() if n]
    return headed("🛡 Охрана — около {}:".format(
        warriors(sum(guards.values()))), rows)


def _sortie(free: dict, kind: str, site, learned, escort: bool = False) -> dict:
    """Отряд под место: носильщики за грузом, бойцы против охраны.

    Капище отдаёт дар одному воину, залежь не держит охраны — к ней идут
    носильщики под груз, а деревню и засаду берут бойцы с перевесом над
    охраной, при них обоз за добычей. Вся рать не уходит: город остаётся
    с войском.

    Один расчёт на карточку и на нажатие: что обещано в карточке, то и уйдёт.
    Для охраняемого места пустой ответ значит «сил не хватает»: заведомо
    проигранный бой не отправляется.
    """
    if kind == "shrine":
        return _one_unit(free)
    cargo = _loot_total(site.get("loot"))
    if kind == "deposit":
        # Залежь не держит охраны: либо один обоз, либо обоз с провожатыми.
        floor = _escort(free) if escort else None
        return detach.pick(free, cargo=cargo, learned=learned,
                           floor=floor) or dict(free)
    from game.raids import camp_army

    # Деревню и засаду берёт только тот отряд, который в бою побеждает
    # охрану: проверяет тот же движок, что посчитает бой. Не хватило
    # всего войска — отряд не выходит (пустой ответ).
    guards = camp_army(int(site.get("guards") or 0))
    squad = detach.beat(free, guards, learned=learned,
                        def_resources=site.get("loot"))
    if not squad:
        return {}
    for code, count in detach.haul(detach.left(free, squad), cargo,
                                   learned=learned).items():
        squad[code] = squad.get(code, 0) + count
    return squad


async def show_site_card(message, player, x, y):
    """Карточка события на клетке."""
    from screens.map import _menu_map_viewport
    site = await db.get_site_at(int(x), int(y))
    if not site:
        await message.answer("Здесь уже пусто.")
        return
    typ = site_type(site["kind"])
    lines = ["{} {} ({},{})".format(typ.icon, typ.title, x, y)]
    left = int(site.get("expires_at") or 0) - int(time.time())
    if left > 0:
        lines.append("⏳ Осталось: {}.".format(fmt_wait(left)))
    block = _guard_block(site)
    if block:
        lines.append(block)
    if site.get("loot"):
        lines.append("💰 Добыча: {}".format(_loot_text(site["loot"])))
    if site["kind"] == "shrine":
        lines.append("📜 Знание: +{}".format(site.get("science") or 0))
        lines.append("💰 Золото: +{}".format(site.get("gold") or 0))
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if int(c or 0) > 0}
    learned = await db.get_sciences(player["vk_id"])
    if site["kind"] == "deposit":
        # Два пути до одной залежи — с провожатыми и без.
        for title, escort in (("⚔ Без охраны:", False), ("⚔ С охраной:", True)):
            squad = _sortie(free, "deposit", site, learned, escort=escort)
            if squad:
                lines.append(headed(title, army_lines(squad)))
    else:
        sent = _sortie(free, site["kind"], site, learned)
        if sent:
            lines.append(headed("⚔ Пойдёт отряд:", army_lines(sent)))
        elif site.get("guards"):
            lines.append("🛡 Охрана сильнее всего войска.")

    kb = Keyboard()
    if site["kind"] == "shrine":
        kb.row().add(Text("📜 Взять знание {} {}".format(x, y)))
        kb.row().add(Text("💰 Взять золото {} {}".format(x, y)))
    elif site["kind"] == "deposit":
        kb.row().add(Text("⚔ Отправить отряд без охраны {} {}".format(x, y)))
        kb.row().add(Text("⚔ Отправить отряд с охраной {} {}".format(x, y)))
        kb.row().add(Text("⚔ Другим отрядом {} {}".format(x, y)))
    else:
        kb.row().add(Text("⚔ {} {} {}".format(typ.action_title, x, y)))
        kb.row().add(Text("⚔ Другим отрядом {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "site:{}:{}{}".format(
        x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_site_action(message, player, x, y, action, selected=None,
                          full=False, escort=False):
    """Отправить отряд к событию.

    Без selected уходит рассчитанный отряд (залежь — обоз, с escort — обоз
    с провожатыми; деревня и засада — бойцы, что побеждают охрану).
    selected — состав, названный игроком; full — вся рать города.
    """
    site = await db.get_site_at(int(x), int(y))
    if not site:
        await message.answer("Здесь уже пусто.")
        return
    kind = site["kind"]
    if kind == "shrine" and action not in ("science", "gold"):
        await message.answer("У капища два дара.")
        return
    if kind == "deposit" and action != "mine":
        await message.answer("Залежь берут добычей.")
        return
    if kind == "village" and action != "raid":
        await message.answer("Деревню берут ратью.")
        return
    if kind == "ambush" and action != "clear":
        await message.answer("Засаду берут ратью.")
        return
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if int(c or 0) > 0}
    if not free:
        await message.answer("Нет свободного войска.")
        return
    if full:
        sent = dict(free)
    elif selected is not None:
        from screens.expeditions import select_army

        sent = select_army(free, selected, True)
        if not sent:
            await message.answer("В выбранном составе нет доступных воинов.")
            return
    else:
        sent = _sortie(free, kind, site, await db.get_sciences(player["vk_id"]),
                       escort=escort)
    if not sent:
        await message.answer("Охрана сильнее всего войска." if site.get("guards")
                             else "Нужен хотя бы один воин.")
        return
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже ушло.")
        return
    fx = player["map_x"] if player.get("map_x") is not None else 100
    fy = player["map_y"] if player.get("map_y") is not None else 100
    eta = await march.travel_eta(player["vk_id"], fx, fy, x, y, sent)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, eta,
                             kind="site_{}".format(action),
                             target_kind="site", target_id=site["id"])
    except Exception:
        for slot, count in sent.items():
            await db.add_army(player["vk_id"], slot, count)
        await message.answer("Не удалось отправить отряд. Войско осталось дома.")
        return
    typ = site_type(kind)
    await message.answer("{} Отряд выступил ({},{}): {}.\nПуть {}.".format(
        typ.icon, x, y, fmt_army(sent),
        fmt_duration(max(0, eta - int(time.time())))))


async def show_site_compose(message, player, x, y):
    """Выбор состава для места: свой отряд вместо готового."""
    from screens.map import _menu_map_viewport

    site = await db.get_site_at(int(x), int(y))
    if not site:
        await message.answer("Здесь уже пусто.")
        return
    typ = site_type(site["kind"])
    army = await db.get_army(player["vk_id"])
    free = {s: c for s, c in army.items() if int(c or 0) > 0}
    lines = ["{} {} ({},{}) — состав".format(typ.icon, typ.title, x, y)]
    block = _guard_block(site)
    if block:
        lines.append(block)
    if site.get("loot"):
        lines.append("💰 Добыча: {}".format(_loot_text(site["loot"])))
    if free:
        lines.append(headed("⚔ Доступно войска:", army_lines(free)))
    else:
        lines.append("⚠ Доступного войска нет — всё в походах и гарнизонах.")
    lines.append("\nФормат: «{} {} {} пехота 10 обозники 3»".format(
        SITE_WORDS.get(site["kind"], "место"), int(x), int(y)))
    kb = Keyboard()
    kb.row().add(Text("⚔ Вся рать {} {}".format(x, y)))
    kb.row().add(Text("🏠 Главная")).add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "sitecompose:{}:{}{}".format(
        x, y, ":map={}:{}".format(*vp) if vp else ""))


def _capped_loot(loot: dict, army: dict, learned) -> dict:
    """Потолок добычи залежи по грузоподъёмности отряда."""
    from game.kurgans import carry_capacity
    cap = carry_capacity(army, learned=learned)
    total = sum(int(v) for v in loot.values() if v)
    if total <= cap:
        return dict(loot)
    if cap <= 0:
        return {}
    ratio = cap / total
    out = {r: int(v * ratio) for r, v in loot.items() if int(v * ratio) > 0}
    if not out and loot:
        out[max(loot, key=loot.get)] = 1
    return out


async def resolve_site_action(march_row):
    """Отряд дошёл до события: бой, дар капища или вывоз залежи."""
    from game.battle import battle_card, resolve_pvp, split_army
    from game.raids import camp_army
    from game.outcome import apply_battle_outcome
    from game.resolve import _schedule_returns
    from game.messaging import notify

    vk_id = int(march_row["vk_id"])
    x, y = int(march_row["x"]), int(march_row["y"])
    army = dict(march_row.get("army") or {})
    target_id = int(march_row.get("target_id") or 0)
    site = await db.get_site(target_id) if target_id else await db.get_site_at(x, y)
    if not site:
        for slot, count in army.items():
            if count:
                await db.add_army(vk_id, slot, count)
        await notify(vk_id, "Место уже опустело. Отряд вернулся домой.")
        return
    kind = march_row.get("kind")
    expected = {"site_raid": "village", "site_clear": "ambush",
                "site_science": "shrine", "site_gold": "shrine",
                "site_mine": "deposit"}
    if site["kind"] != expected.get(kind):
        for slot, count in army.items():
            if count:
                await db.add_army(vk_id, slot, count)
        await notify(vk_id, "Здесь уже другое место. Отряд вернулся домой.")
        return
    typ = site_type(site["kind"])

    if site["kind"] in ("village", "ambush"):
        combat, support = split_army(army)
        guards = camp_army(site["guards"])
        learned = await db.get_sciences(vk_id)
        report = resolve_pvp(
            combat, support, guards, 0,
            atk_learned=learned,
            def_resources=site.get("loot") or {},
            loot_share=1.0,
            scale_winner_losses=True,
            field=True,
            march_kind="camp",
            place=(x, y),
        )
        await apply_battle_outcome(report.get("losses_a"), field=army)
        if report.get("won"):
            claimed = await db.take_site(site["id"], int(time.time()))
            if not claimed:
                await _schedule_returns([(vk_id, army)], x, y)
                text = "{}\nМесто уже опустело.".format(battle_card(report, True))
                await db.add_history(vk_id, "site", typ.icon,
                                     "{} ({},{})".format(typ.title, x, y),
                                     "", full=text)
                await notify(vk_id, text, kind="battle")
                return
            loot = report.get("loot") or claimed.get("loot") or {}
            await _schedule_returns([(vk_id, army)], x, y,
                                    loot_by_owner={vk_id: loot} if loot else None)
            done = "Деревня разорена." if site["kind"] == "village" else "Засада обезврежена."
            text = "{}\n{}".format(battle_card(report, True), done)
            await db.add_history(vk_id, "site", typ.icon,
                                 "{} ({},{})".format(typ.title, x, y),
                                 "", full=text)
            await notify(vk_id, text, kind="battle")
        else:
            await _schedule_returns([(vk_id, army)], x, y)
            text = "{}\nОтряд отступил.".format(battle_card(report, True))
            await db.add_history(vk_id, "site", typ.icon,
                                 "{} ({},{})".format(typ.title, x, y),
                                 "", full=text)
            await notify(vk_id, text, kind="battle")
        return

    claimed = await db.take_site(site["id"], int(time.time()))
    if not claimed:
        for slot, count in army.items():
            if count:
                await db.add_army(vk_id, slot, count)
        await notify(vk_id, "Место уже опустело. Отряд вернулся домой.")
        return

    learned = await db.get_sciences(vk_id)
    loot = {}
    if kind == "site_science":
        science = int(claimed.get("science") or 0)
        await db.add_science_points(vk_id, science)
        text = "📜 Знание +{}.".format(science)
    elif kind == "site_gold":
        gold = int(claimed.get("gold") or 0)
        await db.apply_loot(vk_id, {"gold": gold}, kind="site",
                            note="дар капища")
        text = "💰 Золото +{}.".format(gold)
    elif kind == "site_mine":
        loot = _capped_loot(claimed.get("loot") or {}, army, learned)
        text = "💎 Залежь выработана."
        if loot:
            text += "\n📦 В обозе: {}.".format(_loot_text(loot).replace("+", ""))
    else:
        for slot, count in army.items():
            if count:
                await db.add_army(vk_id, slot, count)
        return

    await _schedule_returns([(vk_id, army)], x, y,
                            loot_by_owner={vk_id: loot} if loot else None)
    await db.add_history(vk_id, "site", typ.icon,
                         "{} ({},{})".format(typ.title, x, y),
                         "", full=text)
    await notify(vk_id, text)
