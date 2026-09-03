"""Фоновые задачи («sweeper'ы»): стройки, найм, исследования, экспедиции,
разведка, патрули, набеги, осады, сборы, караваны, бэкапы, рынок.

Вынесено из main.py, чтобы диспетчер команд не тащил бесконечные циклы.
"""

import asyncio
import random
import time
from pathlib import Path

import config
import db
from runtime import log
from game import tick
from game import quests
from game import worldmap
from game.buildings import BUILDING_BY_CODE, storage_cap, patrol_radius, antispy_catch_chance
from game.sciences import SCIENCE_BY_CODE
from game.units import UNIT_BY_CODE
from game.messaging import notify
from game.resolve import (
    resolve_march, resolve_rally,
    station_garrison, handle_estate_capture_arrival,
)
from screens.common import RES_TITLES, ru_name, _as_dict, fmt_duration
from vkbottle import Keyboard, Text


async def build_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            done = await db.finish_buildings_due(int(time.time()))
            for vk_id, codes in done.items():
                await notify(vk_id, "🏗 Стройка завершена: {}".format(
                    ", ".join(BUILDING_BY_CODE.get(code, type("Building", (), {"title": code})()).title for code in codes)))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("build_sweeper: %s", exc)


async def training_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            # finish_trainings_due сам зачисляет войско в armies —
            # повторный add_army здесь УДВАИВАЛ найм (нанял 2 → прибавилось 4).
            for vk_id, slot, count in await db.finish_trainings_due(int(time.time())):
                await notify(vk_id, "⚔ Найм завершён: {} ×{}".format(ru_name(slot), count))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("training_sweeper: %s", exc)


async def research_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, code in await db.finish_researches_due(int(time.time())):
                await db.learn_science(vk_id, code)
                await notify(vk_id, "📜 Исследование завершено: {}".format(
                    SCIENCE_BY_CODE.get(code, type("S", (), {"title": code})()).title))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("research_sweeper: %s", exc)


async def _bg_tick_player(vk_id: int) -> None:
    """Фоновый тик одного игрока (вызывается expedition_sweeper).

    Единый путь для всех пассивных игроков: награды поручений, выполненных
    в фоне (стройка/найм/исследование), доходят до игрока в известия «Вестей»
    даже без нового сообщения; завершённые экспедиции попадают в летопись.
    Вынесен в отдельную функцию, чтобы тесты гоняли ровно тот же код, что и
    фоновый задачник.
    """
    player = await db.get_player(vk_id)
    if not player:
        return
    fresh, ev = await tick.collect(_as_dict(player))
    if ev.get("quests"):
        nxt = quests.current_task(dict(fresh).get("quest_step") or 0)
        for q in ev["quests"]:
            reward_str = ", ".join("{} +{}".format(
                RES_TITLES.get(k, k), v) for k, v in q["reward"].items())
            text = "📜 Поручение выполнено: {}!\n🎁 Награда: {}".format(
                q["title"], reward_str)
            if nxt:
                text += "\n📋 Следующее: {}".format(nxt["title"])
            await db.add_notification(vk_id, text)
    if ev.get("expedition"):
        _exp = ev["expedition"]
        await notify(vk_id, __import__("game.kurgans", fromlist=["format_report"]).format_report(_exp), kind="expedition")
        _res = []
        if _exp.get("resources"):
            _res.append("добыча: " + ", ".join("{} +{}".format(
                {"wood": "дерево", "grain": "еда", "stone": "камень", "iron": "железо", "gold": "золото", "silver": "серебро"}.get(r, r), v)
                for r, v in _exp["resources"].items()))
        if _exp.get("silver"):
            _res.append("серебро +{}".format(_exp["silver"]))
        if _exp.get("artefact"):
            _res.append("артефакт")
        if _exp.get("losses"):
            _res.append("потери: " + ", ".join("{} -{}".format(
                UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                for c, n in _exp["losses"].items()))
        await db.add_history(vk_id, "expedition", "⛏",
                             "Экспедиция «{}»".format(_exp.get("title", "курган")),
                             "; ".join(_res) if _res else "курган пуст")


async def expedition_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            # Только игроки с чем-то незавершённым в фоне: так фоновый тик не
            # перебирает всю базу каждые 5 секунд при росте аудитории.
            for vk_id in await db.get_players_with_pending(int(time.time())):
                await _bg_tick_player(vk_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("expedition_sweeper: %s", exc)


async def scout_sweeper():
    from screens.expeditions import build_scout_report
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_scouts_due(int(time.time())):
                report = await build_scout_report(vk_id, x, y)
                await notify(vk_id, report, kind="scout")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("scout_sweeper: %s", exc)


async def _patrol_kurgans(vk_id, locations, cx, cy) -> int:
    """Сколько курганов принесёт патруль: доля локаций 10×10 (0.13–0.25),
    потолок KURGAN_PATROL_MAX. Для 30×30 (49 локаций) это 6–12 курганов,
    а не 2–4 с каждой локации."""
    existing = await db.get_discoveries(vk_id)
    occupied = {(int(d["x"]), int(d["y"])) for d in existing}
    target = max(1, min(config.KURGAN_PATROL_MAX,
                        int(len(locations) * random.uniform(config.KURGAN_PATROL_MIN_RATE,
                                                            config.KURGAN_PATROL_MAX_RATE))))
    # Лимит активных курганов: генерируем только свободные слоты и
    # срезаем переполнение старых находок (на случай уже накопленного хвоста).
    slots = max(0, config.MAX_ACTIVE_KURGANS - len(existing))
    target = min(target, slots)
    found = 0
    loc_list = list(locations)
    for _ in range(target):
        lx, ly = random.choice(loc_list)
        for _attempt in range(20):
            nx = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
            ny = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
            if (nx, ny) not in occupied and (nx, ny) != (cx, cy):
                break
        else:
            continue
        await db.add_discovery(vk_id, nx, ny, random.choices([1, 2, 3], weights=[6, 3, 1])[0])
        occupied.add((nx, ny))
        found += 1
    await db.trim_discoveries(vk_id, config.MAX_ACTIVE_KURGANS)
    return found


async def _patrol_finds(vk_id, locations) -> list:
    """Случайные находки патруля: клад, припасы или серебро (максимум 3).

    Каждая локация 10×10 в охвате даёт шанс на находку — активная игра
    вознаграждается, даже если новых курганов не попалось.
    """
    finds = []
    for _lx, _ly in locations:
        if random.random() >= 0.30:
            continue
        roll = random.random()
        if roll < 0.45:
            gold = random.randint(80, 220)
            await db.apply_loot(vk_id, {"gold": gold})
            finds.append("🗺 Клад разбойников: золото +{}".format(gold))
        elif roll < 0.80:
            res = random.choice(["wood", "stone", "iron"])
            amt = random.randint(60, 160)
            await db.apply_loot(vk_id, {res: amt})
            finds.append("⛏ {}: {} +{}".format(
                {"wood": "Заросли кедра", "stone": "Каменная осыпь", "iron": "Железная жила"}[res],
                RES_TITLES[res], amt))
        else:
            silver = random.randint(2, 8)
            await db.apply_loot(vk_id, {"silver": silver})
            finds.append("🏺 Древняя ладья: серебро +{}".format(silver))
        if len(finds) >= 3:
            break
    return finds


async def patrol_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_patrols_due(int(time.time())):
                levels = await db.get_levels(vk_id)
                radius = patrol_radius(levels.get("scout_guild", {}).get("level", 1))
                # Охват разбит на непересекающиеся локации 10×10:
                # каждая полностью исследованная локация даёт 2–4 кургана.
                x0 = max(0, x - radius)
                y0 = max(0, y - radius)
                x1 = min(worldmap.SIZE - 1, x + radius)
                y1 = min(worldmap.SIZE - 1, y + radius)
                locations = {
                    (lx, ly)
                    for lx in range(x0, x1 + 1, worldmap.LOCATION_SIZE)
                    for ly in range(y0, y1 + 1, worldmap.LOCATION_SIZE)
                }
                found = await _patrol_kurgans(vk_id, locations, x, y)
                finds = await _patrol_finds(vk_id, locations)
                msg = "🔍 Разведка завершена: найдено новых курганов: {}. Новые точки нанесены на карту.".format(found)
                if finds:
                    msg += "\n🎁 Находки патруля:\n" + "\n".join("• " + f for f in finds)
                await notify(vk_id, msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("patrol_sweeper: %s", exc)


async def spy_sweeper():
    """Лазутчики возвращаются: доклад о цели или гибель от Тайной службы."""
    while True:
        try:
            await asyncio.sleep(5)
            for vk_id, x, y in await db.finish_spy_missions_due(int(time.time())):
                camp = await db.get_camp_at(x, y)
                if camp:
                    # Шпионаж за лагерем ватаги: составная рать разбойников.
                    from game.raids import camp_army, camp_guards, camp_loot
                    guards = camp_army(camp["power"])
                    guard_lines = ["  • {}: {}".format(
                        UNIT_BY_CODE.get(s).title if UNIT_BY_CODE.get(s) else s, n)
                        for s, n in guards.items() if n]
                    lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y),
                             "🔥 Лагерь ватаги! Охрана (~{} воинов):".format(camp_guards(camp["power"]))] \
                        + guard_lines
                    lines.append("Добыча при разорении: {} золота.".format(
                        camp_loot(camp["power"])["gold"]))
                    await notify(vk_id, "\n".join(lines))
                    continue
                target = await db.get_city_at(x, y)
                if not target:
                    await notify(vk_id, "🕵 Лазутчики вернулись с ({},{}): там глушь — жилья нет.".format(x, y))
                    continue
                tlevels = await db.get_levels(target["vk_id"])
                learned = await db.get_sciences(target["vk_id"])
                from game.sciences import antispy_multiplier, spy_resistance, storage_multiplier
                spy_learned = await db.get_sciences(vk_id)
                anti = tlevels.get("antispy_guild", {}).get("level", 0)
                catch_chance = antispy_catch_chance(anti) * antispy_multiplier(learned) * spy_resistance(spy_learned)
                if anti and random.random() < catch_chance:
                    await notify(vk_id, "🕵 Лазутчики не вернулись с ({},{}): их перехватила Тайная служба противника.".format(x, y))
                    await notify(target["vk_id"], "🗝 Твоя Тайная служба поймала чужих лазутчиков у ({},{}).".format(x, y))
                    continue
                army = await db.get_army(target["vk_id"])
                from game.estates import attack_power
                from game.raids import defense_power
                from game.sciences import spy_spread
                atk = attack_power(army, learned)
                defense = defense_power(army, tlevels.get("chastokol", {}).get("level", 0), learned=learned)
                # Если Тайная служба настороже — доклад примерный (реальный разброс).
                if anti:
                    spread = spy_spread(anti, spy_learned)
                    spy_army = {s: max(1, round(c * random.uniform(1 - spread, 1 + spread)))
                                for s, c in army.items() if c}
                    atk = attack_power(spy_army, learned)
                    defense = defense_power(spy_army, tlevels.get("chastokol", {}).get("level", 0), learned=learned)
                else:
                    spy_army = {s: c for s, c in army.items() if c}
                unit_lines = ["  • {}: {}{}".format(
                    UNIT_BY_CODE.get(slot).title if UNIT_BY_CODE.get(slot) else slot,
                    "~" if anti else "", count)
                    for slot, count in spy_army.items()]
                granaries = int(storage_cap(tlevels.get("kleti", {}).get("level", 0)) * storage_multiplier(learned))
                town_level = tlevels.get("gorodishe", {}).get("level", 0)
                lines = ["🕵 Лазутчики вернулись с ({},{}):".format(x, y),
                         "🏰 «{}» — {}: {}".format(target["city_name"] or "Городище",
                                                    target["name"], target["nation"]),
                         "🏛 Городище: ур. {}".format(town_level),
                         "⚔ Войско по родам:", *unit_lines,
                         "⚔ Всего: {} (атака ~{}, оборона ~{})".format(sum(spy_army.values()), atk, round(defense)),
                         "🌾 Амбары: {}".format(granaries)]
                if anti:
                    lines.append("🗝 Тайная служба противника настороже (ур. {}) — отчёт примерный.".format(anti))
                await notify(vk_id, "\n".join(lines))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("spy_sweeper: %s", exc)


async def wild_estate_sweeper():
    """Дикие владения — общие объекты карты, как курганы и лагеря.

    Держит численность у бюджета: когда старые владения истекают или их
    захватывают, на карте появляются новые.
    """
    while True:
        try:
            await asyncio.sleep(300)
            await _replenish_wild_estates()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("wild_estate_sweeper: %s", exc)


async def _replenish_wild_estates():
    """Добирает дикие владения до бюджета: не более трёх в локации 10×10,
    не на занятые клетки (города, лагеря, владения), варницы — редко (≤ 5)."""
    from game.estates import ESTATE_TYPES

    budget = getattr(db, "WILD_ESTATE_BUDGET", 100) or 100
    now = int(time.time())
    await db.cleanup_estate_location_overflow()
    missing = budget - await db.count_wild_estates(now)
    if missing <= 0:
        return
    occupied = set()
    occupied.update(tuple(v) for v in (await db.get_all_city_coords()).values())
    occupied.update((c["x"], c["y"]) for c in await db.get_camps())
    common = [e for e in ESTATE_TYPES if e.resource != "silver"]
    silver_types = [e for e in ESTATE_TYPES if e.resource == "silver"]
    silver_now = await db.count_wild_silver_estates(now)
    silver_cap = 5
    silver_here = 0
    spawned = 0
    attempts = 0
    while spawned < missing and attempts < 200:
        attempts += 1
        lx = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        ly = random.randrange(0, worldmap.SIZE, worldmap.LOCATION_SIZE)
        x = random.randint(lx, min(worldmap.SIZE - 1, lx + worldmap.LOCATION_SIZE - 1))
        y = random.randint(ly, min(worldmap.SIZE - 1, ly + worldmap.LOCATION_SIZE - 1))
        if (x, y) in occupied:
            continue
        is_silver = (silver_now + silver_here < silver_cap) and random.random() < 0.04
        estate_type = random.choice(silver_types) if is_silver else random.choice(common)
        tier = random.choices([1, 2, 3], weights=[5, 3, 1])[0]
        expires_at = now + random.randint(7, 30) * 86400
        eid = await db.create_wild_estate(x, y, estate_type.code, tier, expires_at)
        if eid:
            occupied.add((x, y))
            if is_silver:
                silver_here += 1
            spawned += 1
    if spawned:
        log.info("wild estates replenished: +%d, active: %d", spawned, await db.count_wild_estates(now))


async def estate_expiry_sweeper():
    while True:
        try:
            await asyncio.sleep(30)
            expired = await db.expire_estates(int(time.time()))
            for item in expired:
                for slot, count in item["army"].items():
                    await db.add_army(item["vk_id"], slot, count)
                await notify(item["vk_id"], "🏞 Владение ({}, {}) истекло; гарнизон вернулся домой.".format(item["x"], item["y"]))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("estate_expiry_sweeper: %s", exc)


async def march_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for march in await db.finish_marches_due(int(time.time())):
                if march.get("kind") == "reinforce":
                    await station_garrison(march)
                elif march.get("kind") == "estate_garrison":
                    estate = await db.get_estate_at(march["x"], march["y"])
                    if estate and estate.get("vk_id") == march["vk_id"]:
                        await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
                    else:
                        for slot, count in march["army"].items():
                            await db.add_army(march["vk_id"], slot, count)
                elif march.get("kind") == "estate_capture":
                    await handle_estate_capture_arrival(march)
                elif march.get("kind") == "return":
                    for slot, count in march["army"].items():
                        if count:
                            await db.add_army(march["vk_id"], slot, count)
                    await notify(march["vk_id"],
                                 "🏠 Рать вернулась из похода ({};{}): ".format(march["x"], march["y"]) +
                                 ", ".join("{} ×{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                           for c, n in march["army"].items() if n) or "войска не было")
                else:
                    await resolve_march(march)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("march_sweeper: %s", exc)


async def siege_sweeper():
    """Поддерживает активные осады и завершает их по сроку или припасам."""
    while True:
        try:
            await asyncio.sleep(60)
            now = int(time.time())
            for siege in await db.get_active_sieges():
                if siege["ends_at"] <= now:
                    await db.update_siege(siege["id"], status="ended")
                    for slot, count in siege["army"].items():
                        if count:
                            await db.add_army(siege["attacker_vk_id"], slot, count)
                    await notify(siege["attacker_vk_id"], "🏳 Осада у ({},{}) завершена: припасы иссякли или истёк срок. Рать возвращается домой.".format(siege["x"], siege["y"]))
                    await notify(siege["target_vk_id"], "🛡 Осада городища снята: неприятель отступил.")
                    continue
                # Внутри осады нет автоматических боёв и расхода припасов.
                # Осада продолжается до срока или ручного снятия.
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("siege_sweeper: %s", exc)


async def rally_sweeper():
    while True:
        try:
            await asyncio.sleep(5)
            for rally in await db.pop_due_rallies(int(time.time())):
                try:
                    await resolve_rally(rally)
                except Exception as exc:
                    log.exception("resolve_rally: %s", exc)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("rally_sweeper: %s", exc)


async def transfer_sweeper():
    while True:
        try:
            await asyncio.sleep(10)
            for item in await db.finish_transfers_due(int(time.time())):
                if item.get("kind") == "market":
                    # Доставка покупки с рынка: товар и обоз с охраной вернулись.
                    await db.apply_loot(item["vk_from"], item["res"])
                    for slot, count in (item.get("army") or {}).items():
                        if count:
                            await db.add_army(item["vk_from"], slot, count)
                    got = ", ".join("{} +{}".format(
                        {"wood": "дерево", "grain": "еда", "stone": "камень",
                         "iron": "железо", "gold": "золото", "silver": "серебро"}.get(r, r), v)
                        for r, v in item["res"].items())
                    await notify(item["vk_from"], "🛒 Обоз с покупкой прибыл: {}.".format(got))
                else:
                    target = await db.get_city_at(item["x"], item["y"])
                    if target:
                        await db.apply_loot(target["vk_id"], item["res"])
                        await notify(item["vk_from"], "🐎 Караван доставлен.")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("transfer_sweeper: %s", exc)


async def _camp_raid(ox: int, oy: int, now: int):
    """Ватага из лагеря (ox,oy): выбирает случайный город в радиусе
    и возвращает параметры похода (vk_id, power, arrive_at, ox, oy)
    или None, если в радиусе никого нет."""
    from game import raids as raid_mod
    from game.raids import raid_candidates as _raid_candidates
    candidates = await _raid_candidates(ox, oy)
    if not candidates:
        return None
    vk_id, player = random.choice(candidates)
    levels = await db.get_levels(vk_id)
    total = sum(d.get("level", 0) for d in levels.values())
    power = raid_mod.roll_raid_power(total)
    arrive_at = now + worldmap.travel_seconds(
        ox, oy, player["map_x"], player["map_y"],
        raid_mod.TRAVEL_BASE, raid_mod.TRAVEL_PER_DIST)
    return (vk_id, power, arrive_at, ox, oy)


async def _raid_tick():
    """Один проход набегов: лагеря ватаг (спавн и набеги) + созревшие."""
    from game import raids as raid_mod
    from game.raids import raid_candidates as _raid_candidates
    # Новые лагеря: не больше MAX_CAMPS и только там, где есть города в радиусе.
    if (await db.camps_count()) < raid_mod.MAX_CAMPS and random.random() < raid_mod.RAID_SPAWN_CHANCE_PER_CHECK:
        ox, oy = random.randint(0, worldmap.SIZE - 1), random.randint(0, worldmap.SIZE - 1)
        candidates = await _raid_candidates(ox, oy)
        if candidates:
            totals = [sum(d.get("level", 0) for d in (await db.get_levels(vk)).values())
                      for vk, _ in candidates]
            await db.spawn_camp(ox, oy, raid_mod.roll_raid_power(max(totals)))
    # Набеги из живых лагерей: гуще население вокруг лагеря — тем чаще он грабит.
    # Дневной лимит: не больше WATAGA_RAID_MAX_PER_DAY набегов на одного игрока.
    for camp in await db.get_camps():
        density = len(await _raid_candidates(camp["x"], camp["y"]))
        if random.random() < raid_mod.camp_raid_chance(density):
            raid = await _camp_raid(camp["x"], camp["y"], int(time.time()))
            if raid:
                vk_id = raid[0]
                if await db.count_recent_wataga_raids(vk_id, 24 * 3600) >= config.WATAGA_RAID_MAX_PER_DAY:
                    continue
                await db.log_raid(vk_id, 0, camp["x"], camp["y"])
                await db.schedule_raid(*raid)
                target_p = await db.get_player(vk_id)
                eta = fmt_duration(max(0, raid[2] - int(time.time())))
                await notify(
                    vk_id,
                    "🔥 Ватага из лагеря ({},{}) выступила на «{}»! "
                    "Сила ~{}. Прибудет через {}. Успей усилить оборону или разори лагерь: «разорить лагерь {} {}».".format(
                        camp["x"], camp["y"], target_p["city_name"] if target_p else "город",
                        raid[1], eta, camp["x"], camp["y"]),
                    kind="raid",
                )
    # Созревшие набеги: оборона города против ватаги.
    for _rid, vk_id, power in await db.pop_due_raids(int(time.time())):
        player = await db.get_player(vk_id)
        if not player:
            continue
        levels = await db.get_levels(vk_id)
        army = await db.get_army(vk_id)
        learned = await db.get_sciences(vk_id)
        from game.artefacts import artefact_bonuses as _art_bonus
        _d_art = _art_bonus(await db.get_artefacts(vk_id))
        from game.buildings import volkhvy_buffs as _volkhvy
        _lv = await db.get_levels(vk_id)
        _v = _volkhvy(_lv.get("dvor_volkhvov", {}).get("level", 0))
        defense = raid_mod.defense_power(
            army,
            levels.get("chastokol", {}).get("level", 0),
            detinets_level=levels.get("detinets", {}).get("level", 0),
            learned=learned,
            artefact_defense=_d_art["defense"],
        )
        defense = (defense + _v["armor"] * max(0, sum(army.values()))) * (1 + _v["health"])
        report = raid_mod.resolve_raid(power, defense)
        fresh = await db.apply_raid_result(vk_id, report)
        await notify(vk_id, raid_mod.format_raid(report, player["city_name"]))
        _v = "отбит" if report["won"] else "разграблен"
        await db.add_history(vk_id, "raid", "🔥",
                             "Набег ватаги на «{}» — {}".format(player["city_name"], _v),
                             "ватага {} против обороны {}".format(report["raid_power"], report["defense"]))
        if fresh.get("lost_estate"):
            await notify(vk_id, "🏞 Ватага разорила одно из твоих внешних владений.")


async def raid_sweeper():
    from game import raids as raid_mod
    while True:
        try:
            await asyncio.sleep(raid_mod.RAID_CHECK_INTERVAL_SEC)
            await _raid_tick()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("raid_sweeper: %s", exc)


async def backup_sweeper():
    while True:
        try:
            await asyncio.sleep(1800)
            path = Path("data/backups")
            path.mkdir(parents=True, exist_ok=True)
            await db.backup_to(str(path / ("game_" + time.strftime("%Y%m%d_%H%M") + ".db")))
            backups = sorted(path.glob("game_*.db"))
            for old in backups[:-10]:
                old.unlink(missing_ok=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("backup_sweeper: %s", exc)


async def market_sweeper():
    """Лоты рынка живут максимум 48 часов, потом снимаются (остаток возвращается)."""
    while True:
        try:
            await asyncio.sleep(3600)
            expired = await db.expire_market_orders()
            if expired:
                log.info("market_sweeper: %s лотов истекло и снято", expired)
            await db.cleanup_old_pending(int(time.time()))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("market_sweeper: %s", exc)


async def _fire_event(vk_id, now):
    """Одно случайное событие игроку: ресурсы/серебро/наука или караван."""
    player = await db.get_player(vk_id)
    if not player:
        await db.reschedule_event(vk_id, now + random.randint(config.EVENT_MIN_GAP_SEC, config.EVENT_MAX_GAP_SEC))
        return
    levels = await db.get_levels(vk_id)
    kleti = levels.get("kleti", {}).get("level", 0)
    from game.events import pick_event, apply_event
    ev = pick_event()
    if ev.code == "caravan":
        guards = random.randint(200, 700)
        loot = {"gold": random.randint(400, 900),
                random.choice(["wood", "grain", "stone", "iron"]): random.randint(120, 300)}
        await db.spawn_caravan(vk_id, now + config.CARAVAN_WINDOW_SEC, loot, guards)
        kb = Keyboard(inline=True)
        kb.row().add(Text("🛡 Разграбить караван"))
        await notify(vk_id,
                     "🐎 Мимо твоих земель идёт купеческий караван с добром. "
                     "Охрана — примерно {} воинов.\n"
                     "Пока он не ушёл, можешь отправить конницу: «караван разграбить».".format(guards),
                     keyboard=kb.get_json())
    elif ev.code == "strannik":
        give_res = random.choice(["wood", "stone"])
        get_res = random.choice(["iron", "grain"])
        give_amt = random.randint(80, 160)
        get_amt = random.randint(60, 130)
        data = {"give": {give_res: give_amt}, "get": {get_res: get_amt}}
        await db.set_pending_event(vk_id, "strannik", now + config.EVENT_CHOICE_WINDOW_SEC, data)
        kb = Keyboard(inline=True)
        kb.row().add(Text("🤝 Принять обмен")).row().add(Text("🚶 Отказаться"))
        await notify(vk_id,
                     "🧑‍🦯 Странник у костра предлагает обмен: отдай {} {}, получишь {} {}.\n"
                     "«обмен принять» или «обмен отказаться».".format(
                         give_amt, RES_TITLES[give_res], get_amt, RES_TITLES[get_res]),
                     keyboard=kb.get_json())
    elif ev.code == "dan":
        gold = random.randint(120, 300)
        await db.set_pending_event(vk_id, "dan", now + config.EVENT_CHOICE_WINDOW_SEC, {"gold": gold})
        kb = Keyboard(inline=True)
        kb.row().add(Text("💰 Дать дань")).row().add(Text("🚫 Прогнать ватагу"))
        await notify(vk_id,
                     "⚔ Ватага разбойников встала у ворот и требует дань — {} золота.\n"
                     "«дать дань» или «прогнать ватагу».".format(gold),
                     keyboard=kb.get_json())
    else:
        text, changes, silver, sp = apply_event(ev.code, player, kleti)
        if text:
            if changes:
                neg = {r: -v for r, v in changes.items() if v < 0}
                pos = {r: v for r, v in changes.items() if v > 0}
                if neg:
                    await db.deduct_resources(vk_id, {r: v for r, v in neg.items()})
                if pos:
                    await db.apply_loot(vk_id, pos)
            if silver:
                await db.apply_loot(vk_id, {"silver": silver})
            if sp:
                await db.add_science_points(vk_id, sp)
            await notify(vk_id, text)
    await db.reschedule_event(vk_id, now + random.randint(config.EVENT_MIN_GAP_SEC, config.EVENT_MAX_GAP_SEC))


async def event_sweeper():
    """Случайные события каждые ~1.5–2 часа на игрока + караваны."""
    while True:
        try:
            await asyncio.sleep(config.EVENT_CHECK_SEC)
            now = int(time.time())
            for vk_id in await db.get_event_candidates(now):
                try:
                    await _fire_event(vk_id, now)
                except Exception:
                    log.exception("event_sweeper: игрок %s", vk_id)
            expired = await db.cleanup_expired_caravans(now)
            if expired:
                log.info("event_sweeper: %s караванов ушли неразграбленными", expired)
            expired_choices = await db.cleanup_expired_pending_events(now)
            if expired_choices:
                log.info("event_sweeper: %s событий с выбором истекли", expired_choices)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("event_sweeper: %s", exc)