"""Экран «Текущие дела»: активные стройки, наймы, походы, угрозы."""

import time

import db
from game.buildings import BUILDING_BY_CODE
from game.sciences import SCIENCE_BY_CODE
from game.units import ru_name
from screens.common import (
    RES_TITLES, city_of, fmt_duration, kb_main,
)


async def send_tasks_menu(message, player):
    now = int(time.time())
    lines = ["⏳ Текущие дела — {}".format(city_of(player))]

    # Стройки: все здания с назначенным уровнем (target_level не пуст).
    levels = await db.get_levels(player["vk_id"])
    building_rows = [
        (code, data) for code, data in levels.items()
        if data.get("target_level") and data.get("ready_at")
    ]
    for code, data in sorted(building_rows, key=lambda item: item[1]["ready_at"]):
        b = BUILDING_BY_CODE.get(code)
        lines.append("🔨 {} → ур. {} — {}".format(
            b.title if b else code, data["target_level"],
            fmt_duration(max(0, data["ready_at"] - now))))

    research = await db.get_research(player["vk_id"])
    if research:
        sci = SCIENCE_BY_CODE.get(research["code"])
        lines.append("📚 Исследование: {} — {}".format(
            sci.title if sci else research["code"],
            fmt_duration(max(0, research["ready_at"] - now))))

    for training in await db.get_trainings(player["vk_id"]):
        lines.append("⚔ Найм: {} ×{} — {}".format(
            ru_name(training["slot"]), training["count"],
            fmt_duration(max(0, training["ready_at"] - now))))

    # Экспедиции на курганы: показываем каждую.
    from game.kurgans import TIERS as _TIERS
    for exp in await db.get_expeditions(player["vk_id"]):
        tier = next((t for t in _TIERS if t.tier == exp.get("tier", 1)), _TIERS[0])
        lines.append("⛏ Экспедиция: {} ({},{}) — {}".format(
            tier.title, exp.get("x", "?"), exp.get("y", "?"),
            fmt_duration(max(0, exp.get("ready_at", now) - now))))

    from game.military import march_type as _mt
    # Что рать делает: идёт в атаку или уже возвращается. Без этого игрок
    # видел «Поход на (X,Y)» и не понимал, туда рать идёт или уже домой.
    _MARCH_VERBS = {
        "attack": "рать идёт в атаку", "raid": "рать идёт в налёт",
        "rob": "рать идёт на грабёж",
        "slaves": "рать идёт за полоном", "siege": "рать идёт на приступ",
        "estate_capture": "рать идёт на захват владения",
        "reinforce": "идёт подмога", "estate_garrison": "идёт гарнизон",
        "sortie": "рать идёт в вылазку", "relief": "рать идёт на деблокаду",
        "camp_destroy": "рать идёт на лагерь ватаги", "intercept": "конница идёт на перехват",
        "rally": "рать идёт к точке сбора",
    }
    for march in await db.get_marches(player["vk_id"]):
        kind = march.get("kind", "attack")
        x, y = march.get("x", "?"), march.get("y", "?")
        left = fmt_duration(max(0, march.get("ready_at", now) - now))
        if kind == "return":
            loot = march.get("loot") or {}
            tail = ""
            if loot:
                tail = " · в обозе: " + ", ".join(
                    "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in loot.items())
            lines.append("🏠 Возвращение из похода ({},{}): рать идёт домой — {}{}".format(
                x, y, left, tail))
        else:
            lines.append("🚩 {} ({},{}): {} — {}".format(
                _mt(kind).title, x, y, _MARCH_VERBS.get(kind, "рать идёт в поход"), left))

    scout = await db.get_scout(player["vk_id"])
    if scout:
        lines.append("👁 Разведка ({},{}) — {}".format(
            scout.get("x", "?"), scout.get("y", "?"),
            fmt_duration(max(0, scout.get("ready_at", now) - now))))

    patrol = await db.get_patrol(player["vk_id"])
    if patrol:
        lines.append("🛡 Патруль ({},{}) — {}".format(
            patrol.get("x", "?"), patrol.get("y", "?"),
            fmt_duration(max(0, patrol.get("ready_at", now) - now))))

    spy = await db.get_spy_mission(player["vk_id"])
    if spy:
        lines.append("🕵 Шпионаж ({},{}) — {}".format(
            spy.get("x", "?"), spy.get("y", "?"),
            fmt_duration(max(0, spy.get("ready_at", now) - now))))

    # Активные лагеря рядом с городом: показываем реальную зону угрозы.
    from game import worldmap
    from game.raids import RAID_RADIUS, raid_candidates
    nearby_camps = []
    for camp in await db.get_camps():
        distance = worldmap.distance(
            int(player.get("map_x") or 0), int(player.get("map_y") or 0),
            int(camp["x"]), int(camp["y"]),
        )
        if distance <= RAID_RADIUS:
            nearby_camps.append((distance, camp))
    for distance, camp in sorted(nearby_camps, key=lambda item: (item[0], item[1]["id"])):
        lines.append("🔥 Лагерь ватаги ({}, {}) — {} клеток от города; угроза в радиусе {}".format(
            camp["x"], camp["y"], distance, RAID_RADIUS))

    # Предупреждаем только о живом лагере, который реально может выбрать этот город.
    threat_camps = []
    for distance, camp in nearby_camps:
        candidates = await raid_candidates(int(camp["x"]), int(camp["y"]))
        if any(candidate[0] == int(player["vk_id"]) for candidate in candidates):
            threat_camps.append((distance, camp))
    for distance, camp in threat_camps:
        lines.append("⚠ Город в зоне угрозы лагеря ({}, {}) — {} клеток; радиус угрозы {}".format(
            camp["x"], camp["y"], distance, RAID_RADIUS))

    # Активные осады: таймер и остаток припасов видны обеим сторонам.
    for siege in await db.get_sieges_for_player(player["vk_id"]):
        role = "осаждаешь" if int(siege["attacker_vk_id"]) == int(player["vk_id"]) else "город осаждён"
        lines.append("⚔ Осада: {} ({}, {}) — {} · припасы {}%".format(
            role, siege["x"], siege["y"],
            fmt_duration(max(0, siege["ends_at"] - now)), siege["supplies"]))

    # Ватаги на подходе: лагерь в точке, таймер до прибытия.
    for raid in await db.get_pending_raids(player["vk_id"]):
        origin = ""
        if raid.get("x") is not None and raid.get("y") is not None:
            origin = " из ({},{})".format(raid["x"], raid["y"])
        lines.append("🔥 Ватага{} движется к городу — прибудет через {}".format(
            origin, fmt_duration(max(0, int(raid["arrive_at"]) - now))))

    for caravan in await db.get_transfers(player["vk_id"]):
        res_txt = ", ".join("{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in caravan.get("res", {}).items())
        lines.append("🐎 Караван: {} → ({},{}) — {}".format(
            res_txt, caravan.get("x", "?"), caravan.get("y", "?"),
            fmt_duration(max(0, caravan.get("ready_at", now) - now))))
    # Разбой на тракте: чужие караваны видны по команде «караваны».
    if await db.get_active_transfers(int(time.time())):
        lines.append("🐎 По трактам идут чужие караваны — «караваны»: выследи и перехвати.")

    if len(lines) == 1:
        lines.append("Свободно: долгих дел нет.")
    await message.answer("\n".join(lines), keyboard=kb_main())
    await db.set_menu(player["vk_id"], "tasks")
