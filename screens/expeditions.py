"""Разведка, патруль, экспедиции и сборка отряда.

Нужен и диспетчеру команд (main/router), и фоновому патрульному задачник —
поэтому вынесен в отдельный модуль без зависимостей от main.
"""

import time

import config
import db
from game import worldmap
from game.kurgans import TIERS, carry_capacity, recommend_expedition_army
from game.buildings import city_storage_cap
from game.textfmt import cells, warriors
from game.units import UNIT_BY_CODE
from screens.common import _as_dict, fmt_duration


async def try_scout(message, player, x, y):
    # Свои и союзные города из внимания птиц исключаем — чужой казны не считаем.
    target = await db.get_city_at(int(x), int(y))
    if target:
        from screens.attacks import _clan_relation
        rel, _ = await _clan_relation(player, target)
        if rel in ("same", "alliance"):
            await message.answer("🤝 Это городище своей или союзной братчины.")
            return
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    guild = levels.get("scout_guild", {}).get("level", 0)
    if army.get("flying", 0) < 1 and guild < 1:
        await message.answer("Некого послать. Нужна Гильдия разведчиков.")
        return
    if await db.get_scout(player["vk_id"]):
        await message.answer("Птицы уже в небе.")
        return
    from game import march
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y,
        base=config.SCOUT_BASE_TIME, per_dist=config.SCOUT_PER_DIST,
        speed_mult=await march.speed_mult(player["vk_id"]) * await march_science_mult(player))
    await db.start_scout(player["vk_id"], x, y, int(time.time()) + dur)
    await message.answer("👁 Птицы взлетели к ({};{}). Расстояние: {}, вернутся через {}.".format(
        x, y, cells(dist), fmt_duration(dur)))


async def build_scout_report(vk_id, x, y):
    from game.nations import NATIONS
    from game.units import UNIT_BY_CODE
    terrain = worldmap.terrain_at(x, y)
    lines = ["👁 Птицы вернулись с ({};{}):".format(x, y),
             "Местность: {} — {}".format(terrain, worldmap.terrain_name(terrain))]
    camp = await db.get_camp_at(x, y)
    if camp:
        from game.raids import camp_army
        army = camp_army(camp["power"])
        guard_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[s].title if UNIT_BY_CODE.get(s) else s, n)
                              for s, n in army.items()) or "пусто"
        lines.append("🔥 Лагерь ватаги! Охрана — около {}: {}".format(
            warriors(sum(army.values())), guard_txt))
        lines.append("Разорить: «разорить лагерь {} {}».".format(x, y))
        return "\n".join(lines)
    city = await db.get_city_at(x, y)
    if city is None:
        # На клетке может стоять крепость братчины: птицы видят у неё то же,
        # что и лазутчики, — ступень, стену и подмогу (game/keep_war).
        keep = await db.get_keep_at(x, y)
        if keep:
            from game.keep_war import scout_lines
            lines += await scout_lines(vk_id, keep)
            return "\n".join(lines)
        estate = await db.get_estate_at(x, y)
        if estate:
            lines += await _estate_scout_lines(vk_id, estate, x, y)
            return "\n".join(lines)
        lines.append("Жилья не видно.")
        return "\n".join(lines)
    city = _as_dict(city)
    nation = NATIONS.get(city["nation"], {})
    lines.append("🏰 Городище «{}»".format(city["city_name"]))
    lines.append("Хозяин: {}, племя {}{}".format(city["name"], nation.get("emoji", ""), nation.get("title", "")))
    tlevels = await db.get_levels(city["vk_id"])
    town_level = tlevels.get("gorodishe", {}).get("level", 0)
    lines.append("🏛 Городище: ур. {}".format(town_level))
    # Стена — одной строкой: уровень, название и живая оценка её прочности
    # («🏰 Стена ур. 3 «Бойницы» — на вид невысокая»). Перки уровня дозор не
    # пересказывает: пусть игрок учится читать город сам. Числа не называет
    # никто — стену дозор видит издали и сказывает словом, как и чужую рать.
    from game.wall import scout_line
    stockade = tlevels.get("chastokol", {}).get("level", 0)
    lines.append(scout_line(stockade, await db.get_sciences(city["vk_id"])))
    army = await db.get_army(city["vk_id"])
    # Доклад всегда примерный — точных чисел не бывает ни у кого
    # (см. game/intel.py): точность даёт своя Гильдия разведчиков и
    # «Ясновидение», смущает — чужая Тайная служба.
    from game import intel
    spread = intel.spread_of(await intel.viewer_intel(vk_id),
                             await intel.target_deception(city["vk_id"]))
    # Донесение перебрасывается раз в час, а не на каждом открытии экрана:
    # иначе оценку можно было бы усреднить до точного счёта.
    seen_rng = intel.report_rng("scout", city["vk_id"])
    guess, total_approx = intel.approx_army_lines(army, spread, rng=seen_rng)
    if guess:
        # Донесение — живой оценкой: «около 400 пехотинцев», «около тысячи всадников».
        lines.append("⚔ Войско — {}:".format(intel.living_total(total_approx, spread)))
        lines.extend("  • {}".format(line) for line in intel.living_units(guess, spread))
        lines.append("  {}".format(intel.intel_phrase(spread).capitalize()))
    else:
        lines.append("⚔ Войска не видно.")
    # Подкрепление: чужие гарнизоны на клетке города.
    garrisons = await db.get_garrisons_at(city["map_x"], city["map_y"])
    help_units = 0
    for g in garrisons:
        if int(g.get("owner_vk_id")) != int(city["vk_id"]):
            help_units += sum(g.get("army", {}).values())
    if help_units:
        lines.append("🛡 Подмога: {} извне".format(
            intel.living_total(intel.approx_total(help_units, spread, rng=seen_rng),
                               spread)))
    wealth = sum(city.get(k, 0) for k in ("gold", "wood", "grain", "stone", "iron"))
    tier = "богато" if wealth >= 6000 else ("средне" if wealth >= 1500 else "бедно")
    lines.append("Амбары: {}".format(tier))
    return "\n".join(lines)


async def _estate_scout_lines(vk_id, estate, x, y) -> list:
    """Что птицы видят на владении: чьё оно и что в нём стоит.

    Владение защищает только гарнизон, поэтому дозор и говорит о гарнизоне:
    сколько воинов и каких родов — живой оценкой (`game/intel`), потому что
    точных чисел о чужом войске в игре не даёт никто. У ничейного владения
    гарнизона нет вовсе — его держит дикая ватага, и она зовётся словом.
    """
    from game.estates import TYPE_BY_CODE, wild_guard_word

    typ = TYPE_BY_CODE.get(estate.get("type"))
    lines = ["🏞 Владение «{}»".format(typ.title if typ else "без имени")]
    owner = estate.get("vk_id")
    if not owner:
        lines.append("Хозяина нет: дикая ватага ({})".format(
            wild_guard_word(estate.get("tier", 1))))
        return lines
    if int(owner) == int(vk_id):
        owner_line = "ты"
    else:
        owner_line = "другой игрок"
        _p = await db.get_player(owner)
        if _p:
            p = dict(_p)
            owner_line = "«{}» из «{}»".format(
                p.get("name", "Игрок"), p.get("city_name") or "Новое городище")
    lines.append("Хозяин: {}".format(owner_line))
    # Доклад помнится: карточка владения потом называет хозяина словами
    # дозора, а не безликим «другой игрок».
    await db.save_intel_note(vk_id, x, y, owner, owner_line)
    army = {}
    for g in await db.get_garrisons_at(x, y):
        for slot, count in (g.get("army") or {}).items():
            if count:
                army[slot] = army.get(slot, 0) + int(count)
    if not army:
        lines.append("🛡 Гарнизона не видно.")
        return lines
    from game import intel
    spread = intel.spread_of(await intel.viewer_intel(vk_id),
                             await intel.target_deception(owner))
    # Донесение перебрасывается раз в час, а не на каждом открытии: иначе
    # оценку можно усреднить до точного счёта (см. game/intel.report_rng).
    seen_rng = intel.report_rng("estate", estate.get("id"))
    guess, total = intel.approx_army_lines(army, spread, rng=seen_rng)
    lines.append("🛡 Гарнизон — {}:".format(intel.living_total(total, spread)))
    lines.extend("  • {}".format(unit) for unit in intel.living_units(guess, spread))
    lines.append("  {}".format(intel.intel_phrase(spread).capitalize()))
    return lines


async def try_patrol(message, player, cx, cy):
    levels = await db.get_levels(player["vk_id"])
    from game.buildings import patrol_radius
    guild = levels.get("scout_guild", {}).get("level", 0)
    if guild < 1:
        await message.answer("Патрулировать некому: Гильдии разведчиков нет.")
        return
    if await db.get_patrol(player["vk_id"]):
        await message.answer("Разведчики уже в поле.")
        return
    radius = patrol_radius(guild)
    cx = max(0, min(worldmap.SIZE - 1, int(cx)))
    cy = max(0, min(worldmap.SIZE - 1, int(cy)))
    dist = worldmap.distance(player["map_x"], player["map_y"], cx, cy)
    # Охват — количество непересекающихся локаций 10×10 в радиусе:
    # ровно столько же локаций дают курганы при завершении патруля.
    x0 = max(0, cx - radius)
    y0 = max(0, cy - radius)
    x1 = min(worldmap.SIZE - 1, cx + radius)
    y1 = min(worldmap.SIZE - 1, cy + radius)
    locs = len({(lx, ly) for lx in range(x0, x1 + 1, worldmap.LOCATION_SIZE)
                for ly in range(y0, y1 + 1, worldmap.LOCATION_SIZE)})
    from game import march
    speed = await march.speed_mult(player["vk_id"]) * await march_science_mult(player)
    secs = max(config.PATROL_BASE_TIME, int((config.PATROL_BASE_TIME + config.PATROL_PER_DIST * dist
                                             + config.PATROL_PER_LOCATION * locs) * speed))
    secs = min(secs, config.PATROL_MAX_TIME)
    ready = int(time.time()) + secs
    await db.start_patrol(player["vk_id"], cx, cy, ready)
    await message.answer("👁 Патруль вышел к ({},{}), радиус {} клеток. Вернётся через {}.".format(
        cx, cy, radius, fmt_duration(secs)))


def select_army(army, requested, include_support=True):
    allowed = {"carrier", "healer", "caster"} if include_support else set()
    allowed |= set(__import__("game.battle", fromlist=["COMBAT_SLOTS"]).COMBAT_SLOTS)
    return {code: min(max(0, int(count)), max(0, int(army.get(code, 0)))) for code, count in requested.items() if code in allowed and min(max(0, int(count)), max(0, int(army.get(code, 0)))) > 0}


async def try_expedition(message, player, tier, dx=None, dy=None, discovery_id=None, selected=None):
    # Контракт: отправленный состав хранится отдельно и возвращается sweeper-ом.
    sent_army = selected or {}
    army = await db.get_army(player["vk_id"])
    levels = await db.get_levels(player["vk_id"])
    # Потолок выноса — настоящие амбары города, со «Житницей».
    storage = city_storage_cap(levels, await db.get_sciences(player["vk_id"]))
    tier_cfg = tier if hasattr(tier, "min_army") else next((t for t in TIERS if t.tier == int(tier)), TIERS[0])
    sent = select_army(army, selected, True) if selected else recommend_expedition_army(army, tier_cfg, storage)
    if selected and not sent:
        await message.answer("В выбранном составе нет доступных воинов.")
        return
    combat = sum(v for k, v in sent.items() if k != "carrier")
    if combat < tier_cfg.min_army:
        await message.answer("Для такого похода нужно хотя бы {}.".format(
            warriors(tier_cfg.min_army)))
        return
    if sum(sent.values()) > sum(army.values()):
        await message.answer("Не удалось сформировать отряд: в городе недостаточно войска.")
        return
    # Без обозников курган разгребать бессмысленно: клад не унести — груз
    # несут только бойцы (по десятку на пешего), этого хватает лишь на малое.
    # Предупреждаем, но не блокируем: игрок мог сознательно послать рать за
    # серебром/артефактом, а не за ресурсами.
    warn_no_carriers = not sent.get("carrier")
    remaining = {code: army.get(code, 0) - sent.get(code, 0) for code in army}
    remain_txt = ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in remaining.items() if v > 0) if any(remaining.values()) else "ничего"
    x = int(dx if dx is not None else player["map_x"])
    y = int(dy if dy is not None else player["map_y"])
    dist = worldmap.distance(player["map_x"], player["map_y"], x, y)
    from game import march
    speed = await march.speed_mult(player["vk_id"]) * await march_science_mult(player)
    dur = worldmap.travel_seconds(player["map_x"], player["map_y"], x, y, config.MARCH_BASE_EXPEDITION, config.MARCH_PER_DIST_EXPEDITION, speed, army=sent)
    # Войско уходит заявкой (`take_army`), а не списанием по памяти: два
    # нажатия подряд не выведут одну рать дважды. Не пустил курган — заявка
    # возвращает войско домой.
    if not await db.take_army(player["vk_id"], sent):
        await message.answer("Войско уже вышло.")
        return
    try:
        claimed = await db.start_expedition(player["vk_id"], tier_cfg.tier, int(time.time()) + dur,
                                            army=sent, x=x, y=y)
        if not claimed:
            # Курган общий для всех: туда уже вышла рать — чужая или своя вторая.
            await db.add_army_multi(player["vk_id"], sent)
            if discovery_id:
                try:
                    await db.delete_discovery(discovery_id)
                except Exception as exc:
                    logging.getLogger("game").warning("discovery cleanup failed: %s", exc)
            await message.answer("⛏ К этому кургану уже вышла рать.")
            return
        # Свою карточку кургана прячем сразу: отправил отряд — насыпь для тебя
        # больше не цель, во второй раз на неё не выйти.
        if discovery_id:
            try:
                await db.delete_discovery(discovery_id)
            except Exception as exc:
                logging.getLogger("game").warning("discovery cleanup failed: %s", exc)
    except Exception as exc:
        import logging
        logging.getLogger("game").exception("expedition start failed: %s", exc)
        await db.add_army_multi(player["vk_id"], sent)
        await message.answer("Не удалось отправить экспедицию: войско осталось дома.")
        return
    # Курган исчезает у всех игроков только после реального разграбления —
    # когда экспедиция дойдёт и будет разрешена (game/tick.py). До этого второй
    # игрок успевает собрать и отправить свой отряд и тоже побороться за насыпь.
    await message.answer("🚩 Отряд выступил к кургану ({},{}): {}.\n🏠 В городе осталось: {}.\nПуть займёт {}.{}".format(
        x, y, ", ".join("{} ×{}".format(UNIT_BY_CODE[k].title, v) for k, v in sent.items()), remain_txt, fmt_duration(dur),
        "\n⚠ Обозников нет: отряд унесёт не больше {} добычи.".format(
            carry_capacity(sent, learned=await db.get_sciences(player["vk_id"]))) if warn_no_carriers else ""))
    # Автоматический возврат туда, откуда открыта карточка кургана:
    # из «Курганов» — на список доступных курганов, с карты — на тот же кадр.
    menu = player.get("menu") or ""
    if menu.startswith("kurgan:"):
        from screens.map import send_kurgans_menu, _back_to_map
        if ":kurgans" in menu:
            await send_kurgans_menu(message, player)
        elif ":map" in menu:
            await _back_to_map(message, player, menu, prefix="kurgan:")


async def march_science_mult(player):
    learned = await db.get_sciences(player["vk_id"])
    return __import__("game.sciences", fromlist=["march_multiplier"]).march_multiplier(learned)