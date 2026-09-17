# -*- coding: utf-8 -*-
"""Экран «🗺 Походы»: что видит дозор (караваны и рати в пути) и перехват."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.buildings import patrol_radius
from game.units import UNIT_BY_CODE
from game.scouting import visible_movements, find_target_in_radius
from game.meet import incoming_targets
from screens.common import city_of, fmt_duration

# Сколько ратей, идущих на город, показываем кнопками: остальные видны в тексте
# и в карточке города — клавиатура не должна превращаться в стену кнопок.
MEET_BUTTONS_MAX = 5


async def march_speed_mult(player):
    """Общий множитель скорости марша (свитки, науки) для набега на рать."""
    from game import scrolls as sc_mod
    return await sc_mod.speed_mult(player["vk_id"])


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
    lines.append("Набег: караван — «перехват X Y» (конница); чужая рать — «перехват X Y всей армией» или «перехват X Y пехота 10 обозники 2».")
    lines.append("")
    targets = await visible_movements(vk_id, dict(player), now)
    if not targets:
        lines.append("Сейчас на трактах тихо: ни одного каравана или рати в зоне обзора.")
        lines.append("Разведай округу патрулём или подними Гильдию разведчиков — и следи за дорогами.")
        await message.answer("\n".join(lines))
        return

    # Кто идёт именно на НАШ город: только такие рати можно встретить в поле
    # (см. game/meet.py), поэтому только у них и рисуем кнопку.
    incoming = {int(t["id"]): t for t in await incoming_targets(vk_id, now)}
    # Состав чужой рати дозор считает на глаз (game/intel.py): числа примерные,
    # а насколько — зависит от своей Гильдии разведчиков и от чужой Тайной
    # службы. Точных количеств в «Походах» не бывает ни у кого.
    from game import intel
    viewer = await intel.viewer_intel(vk_id)
    # Груз чужого обоза — тоже на глаз: дозор видит возы, но не накладные,
    # поэтому счёт даёт только свой глаз, без чужой Тайной службы (та прячет
    # рати и города, а не мешки на возу).
    cargo_spread = intel.spread_of(viewer)
    deception = {}
    for i, t in enumerate(targets, 1):
        if t["kind"] == "caravan":
            cargo = intel.approx_cargo(t["res"] or {}, cargo_spread,
                                      rng=intel.report_rng("caravan", t["id"]))
            res_txt = ", ".join(intel.living_cargo(cargo, cargo_spread)) or "пустой обоз"
            lines.append("{}. 🐎 Караван «{}» → ({},{}), сейчас у ({},{})".format(
                i, t["owner_name"], t["tx"], t["ty"], t["cx"], t["cy"]))
            lines.append("   {} · {}".format(intel.intel_phrase(cargo_spread), res_txt))
            lines.append("   прибудет через {} · в зоне ещё {}".format(
                fmt_duration(t["eta"]), fmt_duration(t["in_zone_left"])))
        else:
            owner_id = t.get("owner_vk_id")
            if owner_id is not None and owner_id not in deception:
                deception[owner_id] = await intel.target_deception(owner_id)
            spread = intel.spread_of(viewer, deception.get(owner_id))
            guess, total = intel.approx_army_lines(
                t["army"] or {}, spread, rng=intel.report_rng("march", t["id"]))
            # Донесение — живая оценка: «около тысячи всадников», а не «~1360 (±30%)».
            army_txt = ", ".join(intel.living_units(guess, spread)) or "пустая рать"
            lines.append("{}. ⚔ Рать «{}», сейчас у ({},{})".format(
                i, t["owner_name"], t["cx"], t["cy"]))
            lines.append("   {} · {}\n   в том числе: {}".format(
                intel.intel_phrase(spread), intel.living_total(total, spread), army_txt))
            lines.append("   идёт на ({},{}): прибудет через {} · в зоне ещё {}".format(
                t["tx"], t["ty"], fmt_duration(t["eta"]), fmt_duration(t["in_zone_left"])))
        if t["kind"] == "march" and int(t["id"]) in incoming:
            lines.append("   🏰 Идёт на «{}» — можно выйти навстречу: кнопка «⚔ Встретить {}»".format(
                city_of(player), t["id"]))
        if t["reachable"]:
            if t["kind"] == "caravan":
                # Конный рейд: скорость даёт конница (0.6) через состав отряда.
                dur = worldmap.travel_seconds(player["map_x"], player["map_y"], t["cx"], t["cy"],
                                              config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                              speed_mult=await march_speed_mult(player), army={"cavalry": 1})
            else:
                # Рать бьют походом: скорость по составу своей армии в городе.
                _free = await db.get_army(player["vk_id"])
                dur = worldmap.travel_seconds(player["map_x"], player["map_y"], t["cx"], t["cy"],
                                              config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                              army=_free)
            lines.append("   ⚔ «перехват {} {}» — догнать за {}".format(
                t["cx"], t["cy"], fmt_duration(dur)))
        else:
            lines.append("   🤝 Это караван/рать братчины или союзника — не трогаем.")
    order = list(incoming.values())          # ближайшие по времени подхода — первыми
    if len(order) > MEET_BUTTONS_MAX:
        lines.append("   … и ещё {} ратей на подходе — они видны в списке выше.".format(
            len(order) - MEET_BUTTONS_MAX))
    kb = Keyboard(inline=True)
    for t in order[:MEET_BUTTONS_MAX]:
        kb.row().add(Text("⚔ Встретить {}".format(t["id"])))
    await message.answer("\n".join(lines), keyboard=kb.get_json() if incoming else None)


async def try_intercept(message, player, x, y, count=None, selected=None, full=False):
    """Набег на цель из дозора.

    Караван догоняет ТОЛЬКО конница (пешие не угонятся): «перехват X Y» — вся
    конница, «перехват X Y N» — N всадников. Чужую рать в поле бьют как
    обычным походом: «перехват X Y» — вся армия, «перехват X Y пехота 10 …» —
    выбранный отряд, «перехват X Y всей армией» — явный полный состав.
    """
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
    if target["kind"] == "caravan":
        # Караван: только конница — пехота и обоз не догонят возы.
        free = int(army.get("cavalry", 0) or 0)
        if free <= 0:
            await message.answer("Некого послать: караван догоняет только конница. Найми её в «Конюшне».")
            return
        sent_count = min(free, count) if count else free
        sent = {"cavalry": sent_count}
        # Скорость конницы (0.6) применит travel_seconds через army=sent;
        # старый бонус INTERCEPT_SPEED_MULT убран — он давал двойную скидку.
        speed_mult = await march_speed_mult(player)
    else:
        # Рать в поле: полноценный бой, идём всей армией или выбранным отрядом.
        if full or not selected:
            sent = {s: c for s, c in army.items() if c > 0}
        else:
            from screens.expeditions import select_army as _sel
            sent = _sel(army, selected, True)
        if not sent or not any(sent.values()):
            await message.answer("Всё войско уже в походе. Дождись возвращения.")
            return
        if count and "cavalry" in sent:
            sent["cavalry"] = min(sent["cavalry"], count)
        speed_mult = await march_speed_mult(player)
    await db.add_army_multi(vk_id, {s: -c for s, c in sent.items()})
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                  config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                  speed_mult=speed_mult, army=sent)
    try:
        m = await db.start_march(vk_id, x, y, sent, int(time.time()) + dur,
                                 kind="intercept",
                                 target_kind=target["kind"],
                                 target_id=target["id"])
    except Exception:
        await db.add_army_multi(vk_id, sent)
        await message.answer("Не удалось выйти в набег: войско сохранено.")
        return
    # Рейд — PvP: витязи идут с ратью (кем бы она ни была собрана).
    from game.heroes import heroes_for_army
    codes = heroes_for_army(await db.get_heroes(vk_id), sent)
    if codes:
        await db.bind_heroes(vk_id, "march:{}".format(m["id"]), codes)
    army_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[s].title if UNIT_BY_CODE.get(s) else s, c)
                         for s, c in sent.items())
    what = "караван «{}»".format(target["owner_name"]) if target["kind"] == "caravan" \
        else "рать «{}»".format(target["owner_name"])
    if target["kind"] == "caravan":
        await message.answer(
            "🐎 Конница ×{} вышла на перехват {} к ({},{}). Прибудет через {}.".format(
                sent.get("cavalry", 0), what, x, y, fmt_duration(dur)))
    else:
        await message.answer(
            "⚔ Рать вышла на перехват {} к ({},{}).\nСостав: {}.\nПрибудет через {}.".format(
                what, x, y, army_txt, fmt_duration(dur)))