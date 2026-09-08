# -*- coding: utf-8 -*-
"""Экран «🗺 Походы»: что видит дозор (караваны и рати в пути) и перехват."""

import time

import config
import db
from game import worldmap
from game.buildings import patrol_radius
from game.units import UNIT_BY_CODE
from game.scouting import visible_movements, find_target_in_radius
from screens.common import fmt_duration
from screens.expeditions import select_army

RES_TITLES_RU = {"gold": "золото", "wood": "дерево", "grain": "еда",
                 "stone": "камень", "iron": "железо", "silver": "серебро"}


async def send_hunts_screen(message, player):
    """«Походы» — караваны и рати в зоне обзора, с остатком пути и таймером."""
    vk_id = player["vk_id"]
    now = int(time.time())
    levels = await db.get_levels(vk_id)
    guild = levels.get("scout_guild", {}).get("level", 0)
    r = patrol_radius(guild)
    scouted = len(await db.scouted_locations(vk_id))
    lines = ["🗺 Походы — что видит дозор", ""]
    if guild > 0:
        lines.append("🔍 Гильдия разведчиков ур.{}: обзор {} клеток вокруг города · локаций разведано: {}".format(
            guild, r, scouted))
    else:
        lines.append("🔍 Гильдия разведчиков не построена: видно только разведанные тракты ({} локаций).".format(scouted))
    lines.append("Набег — только конницей: «перехват X Y» или «перехват X Y число».")
    lines.append("")

    targets = await visible_movements(vk_id, dict(player), now)
    if not targets:
        lines.append("Сейчас на трактах тихо: ни одного каравана или рати в зоне обзора.")
        lines.append("Разведай округу патрулём или подними Гильдию разведчиков — и следи за дорогами.")
        await message.answer("\n".join(lines))
        return

    for i, t in enumerate(targets, 1):
        if t["kind"] == "caravan":
            res_txt = ", ".join("{} ×{}".format(RES_TITLES_RU.get(r_, v), v)
                                for r_, v in (t["res"] or {}).items()) or "пустой обоз"
            lines.append("{}. 🐎 Караван «{}» → ({},{}), сейчас у ({},{})".format(
                i, t["owner_name"], t["tx"], t["ty"], t["cx"], t["cy"]))
            lines.append("   {} · прибудет через {} · в зоне ещё ~{}".format(
                res_txt, fmt_duration(t["eta"]), fmt_duration(t["in_zone_left"])))
        else:
            army_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[s].title if UNIT_BY_CODE.get(s) else s, n)
                                 for s, n in (t["army"] or {}).items()) or "пустая рать"
            lines.append("{}. ⚔ Рать «{}» ({}), сейчас у ({},{})".format(
                i, t["owner_name"], army_txt, t["cx"], t["cy"]))
            lines.append("   идёт на ({},{}): прибудет через {} · в зоне ещё ~{}".format(
                t["tx"], t["ty"], fmt_duration(t["eta"]), fmt_duration(t["in_zone_left"])))
        if t["reachable"]:
            dur = worldmap.travel_seconds(player["map_x"], player["map_y"], t["cx"], t["cy"],
                                          config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                          speed_mult=config.INTERCEPT_SPEED_MULT)
            lines.append("   ⚔ «перехват {} {}» — догон ~{}".format(
                t["cx"], t["cy"], fmt_duration(dur)))
        else:
            lines.append("   🤝 Это караван/рать братчины или союзника — не трогаем.")
    await message.answer("\n".join(lines))


async def try_intercept(message, player, x, y, count=None):
    """«перехват X Y [N]» — вся свободная конница (или N всадников) в набег."""
    vk_id = player["vk_id"]
    x = int(x)
    y = int(y)
    if not (0 <= x < worldmap.SIZE and 0 <= y < worldmap.SIZE):
        await message.answer("Точка за пределами карты (0–{}).".format(worldmap.SIZE - 1))
        return
    if await db.count_recent_intercepts(vk_id) >= config.INTERCEPT_MAX_PER_DAY:
        await message.answer("🐎 Много набегов за сутки (максимум {}). Повтори позже.".format(
            config.INTERCEPT_MAX_PER_DAY))
        return
    targets = await visible_movements(vk_id, dict(player))
    target = await find_target_in_radius(targets, x, y, config.INTERCEPT_RADIUS)
    if target is None:
        await message.answer(
            "🐎 В этой точке нет целей, за которыми ты наблюдаешь.\n"
            "Открой «🗺 Походы»: напасть можно только на то, что видит дозор.")
        return
    army = await db.get_army(vk_id)
    free = int(army.get("cavalry", 0) or 0)
    if free <= 0:
        await message.answer("Некого послать: для набега нужна конница. Найми её в «Конюшне».")
        return
    sent_count = min(free, count) if count else free
    sent = {"cavalry": sent_count}
    await db.add_army(vk_id, "cavalry", -sent_count)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                  config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                  speed_mult=config.INTERCEPT_SPEED_MULT)
    try:
        m = await db.start_march(vk_id, x, y, sent, int(time.time()) + dur,
                                 kind="intercept",
                                 target_kind=target["kind"],
                                 target_id=target["id"])
    except Exception:
        await db.add_army(vk_id, "cavalry", sent_count)
        await message.answer("Не удалось выйти в набег: войско сохранено.")
        return
    # Конный рейд — PvP: витязь конницы идёт с ратью.
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(vk_id), sent)
    if codes:
        await db.bind_heroes(vk_id, "march:{}".format(m["id"]), codes)
    what = "караван" if target["kind"] == "caravan" else "рать"
    await message.answer(
        "🐎 Конница ×{} вышла на перехват {} «{}» к ({},{}). Прибудет через {}.".format(
            sent_count, what, target["owner_name"], x, y, fmt_duration(dur)))