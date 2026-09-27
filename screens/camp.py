"""Карточка лагеря ватаги, выбор состава и поход на лагерь."""

import time

from vkbottle import Keyboard, Text

import config
import db
from game import worldmap
from game.textfmt import headed
from game.units import UNIT_BY_CODE
from game.raids import raid_candidates as _raid_candidates
from screens.common import RES_TITLES, fmt_duration, kb_map_nav
from screens.map import _menu_map_viewport


async def show_camp_card(message, player, x, y):
    """Карточка лагеря ватаги: охрана, добыча и радиус угрозы."""
    from game import raids as raid_mod
    camp = await db.get_camp_at(int(x), int(y))
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    guards = raid_mod.camp_army(camp["power"])
    loot = raid_mod.camp_loot(camp["power"])
    threatened = await _raid_candidates(int(x), int(y))
    density = len(threatened)
    chance = raid_mod.camp_raid_chance(density)
    avg_gap = int(raid_mod.RAID_CHECK_INTERVAL_SEC / max(chance, 0.01))
    guard_txt = ["{} {}".format(
        UNIT_BY_CODE.get(s).title if UNIT_BY_CODE.get(s) else s, n)
        for s, n in guards.items()] or ["пусто"]
    lines = [
        "🔥 Лагерь ватаги ({},{})".format(x, y),
        "Разбойники осели надолго: грабят караваны и города вокруг.",
        headed("🛡 Охрана — около {} воинов:".format(sum(guards.values())), guard_txt),
        "💰 Казна лагеря: {}".format(", ".join("{} {}".format(RES_TITLES[r], v) for r, v in loot.items())),
        "   унесёшь по грузоподъёмности рати",
        "⚠ Радиус угрозы: {} клеток".format(raid_mod.RAID_RADIUS),
        "   городов в зоне: {}".format(density),
        "⚔ Набег в среднем: каждые {}".format(fmt_duration(avg_gap)),
    ]
    kb = Keyboard()
    kb.row().add(Text("⚔ Разорить лагерь {} {}".format(x, y)))
    kb.row().add(Text("⚔ Выбрать войско {} {}".format(x, y)))
    kb.row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "camp:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def show_camp_compose(message, player, x, y):
    camp = await db.get_camp_at(int(x), int(y))
    army = await db.get_army(player["vk_id"])
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    if not army:
        await message.answer("Нет войска для похода.", keyboard=kb_map_nav())
        return
    # Числа про ношу по родам здесь не называют: сколько увозит рать, видно
    # в карточке лагеря («унесёшь по грузоподъёмности рати»), а по родам это
    # механика, а не факт о походе.
    lines = ["⚔ Поход на лагерь ({},{}): выбери состав".format(x, y), "Укажи положительное количество бойцов и обозников:"]
    for slot, count in army.items():
        if count:
            lines.append("• {}: {}".format(UNIT_BY_CODE.get(slot).title if UNIT_BY_CODE.get(slot) else slot, count))
    lines.append("\nКоманда: «лагерь поход {} {} пехота 10 обозники 5»".format(x, y))
    kb = Keyboard().row().add(Text("⚔ Вся армия: лагерь {} {}".format(x, y))).row().add(Text("Назад"))
    await message.answer("\n".join(lines), keyboard=kb.get_json())
    vp = _menu_map_viewport(player)
    await db.set_menu(player["vk_id"], "camp_compose:{}:{}{}".format(x, y, ":map={}:{}".format(*vp) if vp else ""))


async def try_destroy_camp(message, player, x, y, selected=None, full=False):
    """Поход на лагерь ватаги с выбранным составом войска."""
    from game import raids as raid_mod
    camp = await db.get_camp_at(int(x), int(y))
    if not camp:
        await message.answer("Здесь нет лагеря ватаги.")
        return
    army = await db.get_army(player["vk_id"])
    if not army:
        await message.answer("Нет войска для похода.")
        return
    # Походное войско уже списано из армии города при отправке —
    # свободны все, кто лежит в городе.
    free = {s: c for s, c in army.items() if c > 0}
    if not any(free.values()):
        await message.answer("Всё войско уже в походе. Дождись возвращения.")
        return
    if full:
        sent = dict(free)
    else:
        sent = {slot: min(int(count), free.get(slot, 0)) for slot, count in (selected or {}).items() if int(count) > 0}
    if not sent:
        await message.answer("Выбери хотя бы одного бойца положительным числом.")
        return
    # Заявка на войско: два нажатия подряд не должны вывести одну рать дважды.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже ушло — попробуй ещё раз.")
        return
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    from game import march
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
                                 config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK,
                                 speed_mult=await march.speed_mult(player["vk_id"]),
                                 army=sent)
    try:
        await db.start_march(player["vk_id"], int(x), int(y), sent, int(time.time()) + dur, kind="camp_destroy")
    except Exception:
        for slot, cnt in sent.items():
            await db.add_army(player["vk_id"], slot, cnt)
        await message.answer("Не удалось отправить поход: войско сохранено.")
        return
    guards = raid_mod.camp_guards(camp["power"])
    await message.answer("🔥 Войско выступило к лагерю ватаги ({},{}). Охрана лагеря ~{} воинов. Путь {}.".format(
        x, y, guards, fmt_duration(dur)))