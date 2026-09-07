"""Разрешение исходов походов, осад, сборов и захватов.

Вынесено из main.py: фоновый march_sweeper/resolve_* не должны тащить
весь диспетчер команд. Здесь нет Message — только данные похода (march/rally).
"""

import time

import config
import db
from runtime import log
from game import tick
from game.units import UNIT_BY_CODE
from game.messaging import notify, notify_battle, notify_clan_members, _short_report
from screens.common import RES_TITLES, RES_ORDER


async def _schedule_returns(owner_armies, x: int, y: int) -> None:
    """Войско возвращается из (x,y) домой через время пути.

    owner_armies — список (vk_id, army). Вместо мгновенного возврата
    назначается обратный марш, чтобы рать была в поле всё время пути.
    """
    from game import worldmap as _wm
    for vk_id, army in owner_armies:
        clean = {s: c for s, c in army.items() if c}
        if not clean:
            continue
        p = await db.get_player(vk_id)
        if not p:
            continue
        px = p["map_x"] if p["map_x"] is not None else 100
        py = p["map_y"] if p["map_y"] is not None else 100
        dur = _wm.travel_seconds(x, y, px, py,
                                 config.MARCH_BASE_ATTACK, config.MARCH_PER_DIST_ATTACK)
        await db.schedule_return(vk_id, x, y, clean, int(time.time()) + dur)


async def station_garrison(march):
    city = await db.get_city_at(march["x"], march["y"])
    if city:
        await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
        await notify(march["vk_id"], "🛡 Подмога прибыла в город.")
    else:
        for slot, count in march["army"].items():
            await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "🛡 Город исчез; войско вернулось домой.")


async def resolve_camp_destroy(march):
    """Прибытие к лагерю: бой с охраной, при победе лагерь исчезает."""
    from game.battle import split_army, resolve_pvp
    from game.raids import camp_loot
    camp = await db.get_camp_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not player:
        return
    if not camp:
        for slot, count in march["army"].items():
            await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "🔥 Лагерь ({},{}) уже разорён — войско вернулось домой.".format(march["x"], march["y"]))
        return
    combat, support = split_army(march["army"])
    from game.raids import camp_army
    guards = camp_army(camp["power"])
    learned = await db.get_sciences(march["vk_id"])
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    report = resolve_pvp(
        combat, support, guards, 0,
        atk_learned=learned,
        def_resources=camp_loot(camp["power"]),
        loot_share=1.0,
        atk_art_attack=_a_art["attack"],
        atk_art_carry=_a_art["carry"],
        atk_buffs=_a_vol,
    )
    # Лекари вытаскивают раненых из потерь — остальное гибнет насовсем.
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], march["army"])
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    for slot, count in march["army"].items():
        if count:
            await db.add_army(march["vk_id"], slot, count)
    res = ""
    if report.get("losses_a"):
        res = "; потери: " + ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                       for c, n in report["losses_a"].items())
    if report["won"]:
        await db.remove_camp(camp["id"])
        # Добычу увозит обоз: движок уже ограничил её грузоподъёмностью
        # отряда (как у курганов и городов) — берём готовую, не полную казну.
        loot = report.get("loot") or {}
        tithe = await db.apply_robbery_loot(march["vk_id"], loot)
        lines = ["🔥 Лагерь ватаги ({},{}) разорён!".format(march["x"], march["y"]),
                 "  Наши: {} против охраны {}.".format(
                     round(report["power_a"]), round(report["power_d"]))]
        if report["losses_a"]:
            lines.append("  ⚰ Потери: {}.".format(", ".join(
                "{} -{}".format(UNIT_BY_CODE[c].title, n) for c, n in report["losses_a"].items())))
        if report.get("saved_a"):
            lines.append("  💚 Лекари выходили раненых: {}.".format(", ".join(
                "{} +{}".format(UNIT_BY_CODE[c].title, n) for c, n in report["saved_a"].items())))
        lines.append("  📦 Добыча: {}.".format(", ".join(
            "{} +{}".format(RES_TITLES.get(r, r), v) for r, v in loot.items())))
        if tithe:
            lines.append("  💰 Десятина в казну братчины: {}.".format(", ".join(
                "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in tithe.items())))
        camp_full = "\n".join(lines)
        camp_id = await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                                       "Лагерь ватаги ({},{}) разорён".format(march["x"], march["y"]),
                                       res, full=camp_full)
        await notify_battle(march["vk_id"], camp_full, camp_id)
    else:
        camp_lose = "🔥 Лагерь ватаги ({},{}) устоял: охрана {} против наших {}. Войско отступило с потерями.".format(
            march["x"], march["y"], round(report["power_d"]), round(report["power_a"]))
        await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                             "Лагерь ватаги ({},{}) устоял".format(march["x"], march["y"]),
                             res, full=camp_lose)
        await notify_battle(march["vk_id"], camp_lose)


def _history_battle_result(report: dict) -> str:
    """Краткое резюме боя для летописи."""
    parts = []
    if report.get("loot"):
        loot = ", ".join("{} +{}".format(RES_TITLES.get(r, r), v) for r, v in report["loot"].items())
        parts.append("добыча: {}".format(loot))
    if report.get("slaves"):
        parts.append("полон: {} ({} золота)".format(report["slaves"], report.get("slave_gold", 0)))
    if report.get("losses_a"):
        lost = ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                          for c, n in report["losses_a"].items())
        parts.append("потери: {}".format(lost))
    return "; ".join(parts) if parts else ""


async def resolve_sortie(march):
    city = await db.get_city_at(march["x"], march["y"])
    siege = await db.get_siege_for_target(city["vk_id"]) if city else None
    if not city or not siege:
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp, format_for_attacker
    sortie_army = dict(march["army"])
    attackers, support = split_army(sortie_army)
    besiegers, besieger_support = split_army(siege["army"])
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _d_art = _art_bonus(await db.get_artefacts(siege["attacker_vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    _d_vol = await _volkhvy_buffs_for(siege["attacker_vk_id"])
    report = resolve_pvp(attackers, support, besiegers, 0, march_kind="sortie", atk_power_mult=1.05,
                         atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
                         def_art_defense=_d_art["defense"],
                         atk_buffs=_a_vol, def_buffs=_d_vol)
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], sortie_army)
    for slot, loss in report["losses_a"].items():
        sortie_army[slot] = max(0, sortie_army.get(slot, 0) - loss)
    for slot, count in sortie_army.items():
        if count:
            await db.add_army(city["vk_id"], slot, count)
    if report["won"]:
        await db.update_siege(siege["id"], status="broken")
        for slot, count in siege["army"].items():
            if count:
                await db.add_army(siege["attacker_vk_id"], slot, count)
        await notify(city["vk_id"], "🏹 Вылазка удалась — осада снята.")
    else:
        await notify(city["vk_id"], "🛡 Вылазка отбита — осада продолжается.")
    s_text = format_for_attacker(report, city["city_name"], city["name"])
    s_id = await db.add_history(siege["attacker_vk_id"], "sortie", "⚔",
                                "Вылазка на «{}» — {}".format(city["city_name"], "поражение" if report.get("won") else "победа"),
                                _history_battle_result(report), full=s_text)
    await notify_battle(siege["attacker_vk_id"], s_text, s_id)


async def resolve_relief(march):
    city = await db.get_city_at(march["x"], march["y"])
    siege = await db.get_siege_for_target(city["vk_id"]) if city else None
    if not city or not siege:
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp
    relief, support = split_army(march["army"])
    besiegers, _ = split_army(siege["army"])
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _d_art = _art_bonus(await db.get_artefacts(siege["attacker_vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    _d_vol = await _volkhvy_buffs_for(siege["attacker_vk_id"])
    report = resolve_pvp(relief, support, besiegers, 0, march_kind="relief",
                         atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
                         def_art_defense=_d_art["defense"],
                         atk_buffs=_a_vol, def_buffs=_d_vol)
    if report["won"]:
        await db.update_siege(siege["id"], status="broken")
        for slot, count in siege["army"].items():
            if count:
                await db.add_army(siege["attacker_vk_id"], slot, count)
        await notify(city["vk_id"], "🕊 Деблокада удалась — осада снята.")
    else:
        await notify(city["vk_id"], "🔥 Деблокада не удалась — осада продолжается.")
    for slot, count in march["army"].items():
        if count:
            await db.add_army(march["vk_id"], slot, count)


async def start_siege_from_march(march):
    target = await db.get_city_at(march["x"], march["y"])
    if not target or int(target["vk_id"]) == int(march["vk_id"]):
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        return
    existing = await db.get_siege_for_target(target["vk_id"])
    if existing:
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "⚔ Город уже осаждён. Твоя рать вернулась домой.")
        return
    now = int(time.time())
    ends_at = now + 6 * 3600
    await db.create_siege(march["vk_id"], target["vk_id"], march["x"], march["y"], march["army"], now, ends_at, 100)
    await notify(march["vk_id"], "⚔ Осада городища «{}» началась. Запас припасов рассчитан на 6 часов.".format(target["city_name"]))
    await notify(target["vk_id"], "🔥 Твоё городище «{}» осаждено войском с ({},{}).".format(target["city_name"], march["x"], march["y"]))


async def _volkhvy_buffs_for(vk_id: int) -> dict:
    """Усиление рати от «Двора волхвов» (атака/здоровье/броня) по уровню здания."""
    from game.buildings import volkhvy_buffs
    levels = await db.get_levels(vk_id)
    return volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))


async def resolve_march(march):
    if march.get("kind") == "camp_destroy":
        await resolve_camp_destroy(march)
        return
    if march.get("kind") == "sortie":
        await resolve_sortie(march)
        return
    if march.get("kind") == "relief":
        await resolve_relief(march)
        return
    target = await db.get_city_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not player:
        return
    if not target or int(target["vk_id"]) == int(march["vk_id"]):
        for slot, count in march["army"].items():
            await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp, format_for_attacker, format_for_defender
    from game.military import march_type
    kind = march.get("kind") or "attack"
    mt = march_type(kind)
    if kind == "siege":
        existing = await db.get_siege_for_target(target["vk_id"])
        if existing:
            for slot, count in march["army"].items():
                if count:
                    await db.add_army(march["vk_id"], slot, count)
            await notify(march["vk_id"], "⚔ Город уже осаждён. Рать вернулась домой.")
            return
    combat, support = split_army(march["army"])
    # Оборона города: своё войско + гарнизоны подмоги.
    defender = await db.get_army(target["vk_id"])
    garrisons = await db.get_garrisons_at(march["x"], march["y"])
    defender_contingents = [{"owner_vk_id": target["vk_id"], "army": dict(defender)}]
    for g in garrisons:
        g_army = dict(g.get("army", {}))
        defender_contingents.append({"owner_vk_id": g["owner_vk_id"], "garrison_id": g["id"], "army": g_army})
        for slot, count in g_army.items():
            defender[slot] = defender.get(slot, 0) + count
    tlevels = await db.get_levels(target["vk_id"])
    atk_learned = await db.get_sciences(march["vk_id"])
    def_learned = await db.get_sciences(target["vk_id"])
    # Война братчин: атака против воюющей братчины усилена.
    war_bonus = 1.0
    pclan = await db.get_member_clan(march["vk_id"])
    tclan = await db.get_member_clan(target["vk_id"])
    if pclan and tclan and int(pclan["id"]) != int(tclan["id"]):
        rel = await db.get_diplomacy(pclan["id"], tclan["id"])
        if rel and rel["kind"] == "war":
            war_bonus = config.WAR_ATTACK_BONUS
    share = min(0.5, mt.loot_share + (0.10 if "osadnoe" in atk_learned else 0.0))
    tgt_dict = dict(target)
    # Артефакты: мечи, кольчуги и обереги усиливают атаку/оборону/обоз.
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _d_art = _art_bonus(await db.get_artefacts(target["vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    _d_vol = await _volkhvy_buffs_for(target["vk_id"])
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    _d_banner = _banner_eff(await db.get_banners(target["vk_id"]))
    report = resolve_pvp(
        combat, support, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=atk_learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_detinets=tlevels.get("detinets", {}).get("level", 0),
        def_learned=def_learned,
        loot_share=share,
        atk_power_mult=mt.attack_multiplier * war_bonus,
        atk_banner_mult=_a_banner["attack"],
        def_banner_mult=_d_banner["defense"],
        march_kind=kind,
        defender_contingents=defender_contingents,
        atk_art_attack=_a_art["attack"],
        atk_art_carry=_a_art["carry"],
        def_art_defense=_d_art["defense"],
        atk_buffs=_a_vol,
        def_buffs=_d_vol,
    )
    # Лекари возвращают раненых; оборонительные контингенты уже обработаны отдельно.
    from game.battle import apply_wounds
    report["losses_a"], report["saved_a"] = apply_wounds(report["losses_a"], march["army"])
    if not defender_contingents:
        report["losses_d"], report["saved_d"] = apply_wounds(report["losses_d"], defender)
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    # Лучшая рать не возвращается домой: она обкладывает городище осадой.
    if not (kind == "siege" and report.get("won")):
        await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
    # Потери и лечение общей обороны уже равномерно разделены движком.
    for contingent in defender_contingents:
        owner = contingent["owner_vk_id"]
        losses = contingent.get("losses", {})
        if "garrison_id" in contingent:
            garrison = next(g for g in garrisons if g["id"] == contingent["garrison_id"])
            garrison_army = garrison.get("army", {})
            for slot, lost in losses.items():
                garrison_army[slot] = max(0, garrison_army.get(slot, 0) - lost)
                if not garrison_army[slot]:
                    garrison_army.pop(slot, None)
            await db.update_garrison_army(garrison["id"], garrison_army)
        else:
            await db.apply_losses(owner, losses)
    tithe = {}
    if report.get("loot"):
        tithe = await db.apply_robbery_loot(march["vk_id"], report["loot"])
        await db.deduct_resources(target["vk_id"], report["loot"])
    # Особые виды похода.
    if report.get("won"):
        if kind == "slaves":
            pop = tick.population(tlevels, target["population_debt"] or 0)
            slaves = min(pop, max(1, int(pop * config.SLAVE_SHARE)))
            if slaves > 0:
                await db.add_population_debt(target["vk_id"], slaves)
                await db.add_gold(march["vk_id"], slaves * config.SLAVE_GOLD_PER)
                report["slaves"] = slaves
                report["slave_gold"] = slaves * config.SLAVE_GOLD_PER
    tithe_txt = ""
    if tithe:
        tithe_txt = "\n💰 В казну братчины ушло: {}".format(
            ", ".join("{} ×{}".format(RES_TITLES[r], v) for r, v in tithe.items()))
    a_text = format_for_attacker(report, target["city_name"], target["name"]) + tithe_txt
    d_text = format_for_defender(report, target["city_name"])
    city_label = target["city_name"] or "Новое городище"
    # Летопись хранит полный отчёт; уведомление несёт только его начало.
    _mt_t2 = mt.title
    a_id = await db.add_history(march["vk_id"], kind, "⚔", "{} на «{}» — {}".format(_mt_t2, city_label, "победа" if report.get("won") else "поражение"),
                                _history_battle_result(report), full=a_text)
    d_id = await db.add_history(target["vk_id"], kind, "🛡", "{} на «{}» — {}".format(_mt_t2, city_label, "поражение" if report.get("won") else "победа"),
                                _history_battle_result(report), full=d_text)
    await notify_battle(march["vk_id"], a_text, a_id)
    await notify_battle(target["vk_id"], d_text, d_id)
    if kind == "siege" and report.get("won"):
        now = int(time.time())
        await db.create_siege(march["vk_id"], target["vk_id"], march["x"], march["y"], march["army"], now, now + 6 * 3600, 100)
        report["siege_started"] = True
        await notify(march["vk_id"], "⚔ Городище «{}» взято в кольцо. Началась осада на срок до 6 часов.".format(city_label))
        await notify(target["vk_id"], "🔥 Вокруг городища «{}» сомкнулось осадное кольцо.".format(city_label))


async def resolve_rally(rally):
    """Дружина дошла до точки: бьёт по городу там или возвращается."""
    from game.battle import split_army, resolve_pvp, format_for_attacker, format_for_defender

    target = await db.get_city_at(rally["x"], rally["y"])
    combined = {}
    for c in rally["contributions"]:
        for slot, cnt in c["army"].items():
            combined[slot] = combined.get(slot, 0) + cnt
    if not target or int(target["vk_id"]) == int(rally["initiator"]):
        await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                                rally["x"], rally["y"])
        await notify_clan_members(rally["clan_id"], "🏳 Ратный сбор у ({},{}) распущен — там некому дать бой. Войско возвращается домой.".format(
            rally["x"], rally["y"]))
        return
    combat, _ = split_army(combined)
    if not combat:
        await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                                rally["x"], rally["y"])
        await notify_clan_members(rally["clan_id"], "🏳 Ратный сбор у ({},{}) распущен — некому драться. Войско возвращается домой.".format(
            rally["x"], rally["y"]))
        return
    learned = set()
    for c in rally["contributions"]:
        learned |= await db.get_sciences(c["vk"])
    defender = await db.get_army(target["vk_id"])
    tlevels = await db.get_levels(target["vk_id"])
    tgt_dict = dict(target)
    attacker_contingents = [{"owner_vk_id": c["vk"], "army": dict(c["army"])} for c in rally["contributions"]]
    defender_contingents = [{"owner_vk_id": target["vk_id"], "army": dict(defender)}]
    # Артефакты: атаку сборного войска усиливают реликвии инициатора.
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(rally["initiator"]))
    _d_art = _art_bonus(await db.get_artefacts(target["vk_id"]))
    _a_vol = await _volkhvy_buffs_for(rally["initiator"])
    _d_vol = await _volkhvy_buffs_for(target["vk_id"])
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(rally["initiator"]))
    _d_banner = _banner_eff(await db.get_banners(target["vk_id"]))
    report = resolve_pvp(
        combat, {}, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_detinets=tlevels.get("detinets", {}).get("level", 0),
        def_learned=await db.get_sciences(target["vk_id"]),
        march_kind="rally",
        attacker_contingents=attacker_contingents,
        defender_contingents=defender_contingents,
        atk_art_attack=_a_art["attack"],
        atk_art_carry=_a_art["carry"],
        def_art_defense=_d_art["defense"],
        atk_buffs=_a_vol,
        def_buffs=_d_vol,
        atk_banner_mult=_a_banner["attack"],
        def_banner_mult=_d_banner["defense"],
    )
    shares = [(c["vk"], sum(c["army"].values())) for c in rally["contributions"]]
    total_units = sum(s for _, s in shares) or 1
    # Потери уже разделены движком поровну между контингентами.
    contingent_losses = report.get("contingent_losses_a") or []
    # Применяем результат к сохранённому составу каждого участника.
    for contingent in contingent_losses:
        owner = next((c for c in rally["contributions"] if int(c["vk"]) == int(contingent["owner_vk_id"])), None)
        if not owner:
            continue
        for slot, lost in contingent.get("losses", {}).items():
            owner["army"][slot] = max(0, owner["army"].get(slot, 0) - lost)
            if owner["army"].get(slot, 0) == 0:
                owner["army"].pop(slot, None)
    await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                            rally["x"], rally["y"])
    # Добыча: каждому по доле войска; 10% с каждой доли — в казну братчины.
    total_tithe = {}
    if report.get("loot"):
        for res, amount in report["loot"].items():
            remaining = amount
            for i, (vk, share) in enumerate(shares):
                part = remaining if i == len(shares) - 1 else int(amount * share / total_units)
                remaining -= part
                if part > 0:
                    t = await db.apply_robbery_loot(vk, {res: part})
                    for r, v in t.items():
                        total_tithe[r] = total_tithe.get(r, 0) + v
        await db.deduct_resources(target["vk_id"], report["loot"])
    tithe_txt = ""
    if total_tithe:
        tithe_txt = "\n💰 В казну братчины ушло: {}".format(
            ", ".join("{} ×{}".format(RES_TITLES[r], v) for r, v in total_tithe.items()))
    r_a_text = format_for_attacker(report, target["city_name"], target["name"]) + tithe_txt
    r_d_text = format_for_defender(report, target["city_name"])
    r_title = "Ратный сбор на «{}»".format(target["city_name"] or "Новое городище")
    r_a_id = await db.add_history(rally["initiator"], "rally", "⚔", r_title + " — {}".format(
        "победа" if report.get("won") else "поражение"), _history_battle_result(report), full=r_a_text)
    r_d_id = await db.add_history(target["vk_id"], "rally", "🛡", r_title + " — {}".format(
        "поражение" if report.get("won") else "победа"), _history_battle_result(report), full=r_d_text)
    await notify_clan_members(rally["clan_id"], "⚔ Ратный сбор ударил по «{}»!\n{}".format(
        target["city_name"], _short_report(r_a_text)))
    await notify_battle(target["vk_id"], r_d_text, r_d_id)
    await notify_battle(rally["initiator"], r_a_text, r_a_id)


async def handle_estate_capture_arrival(march):
    estate = await db.get_estate_at(march["x"], march["y"])
    player = await db.get_player(march["vk_id"])
    if not estate or not player:
        await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
        return
    from game.estates import CAPTURE_TIERS, resolve_player_capture, TYPE_BY_CODE, format_capture
    tier = CAPTURE_TIERS[min(2, max(0, estate.get("tier", 1) - 1))]
    defender = {}
    for g in await db.get_garrisons_at(march["x"], march["y"]):
        for slot, count in g.get("army", {}).items():
            defender[slot] = defender.get(slot, 0) + count
    owner = estate.get("vk_id")
    if owner:
        defender_player = await db.get_player(owner)
        defender.update(await db.get_army(owner))
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    _d_vol = await _volkhvy_buffs_for(owner) if owner else {"attack": 0, "health": 0, "armor": 0}
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    report = resolve_player_capture(
        tier, march["army"], defender, artefact_attack=_a_art["attack"],
        buff_mult=(1 + _a_vol["attack"]) * (1 + _a_vol["health"]) * _a_banner["attack"],
        def_health_mult=1 + _d_vol["health"],
        def_armor=_d_vol["armor"],
    )
    for slot, loss in report.get("losses", {}).items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    claimed = False
    if report.get("won"):
        if owner:
            claimed = await db.transfer_estate(estate["id"], owner, march["vk_id"])
        else:
            claimed = await db.claim_estate(estate["id"], march["vk_id"])
        if claimed:
            # Существующий гарнизон здесь — защитники, проигравшие бой. Их
            # выжившие возвращаются домой, а не исчезают вместе с гарнизоном
            # (движок считает только потери атакующих, у защитников они
            # не распределены — считаем весь старый гарнизон выжившим).
            for g in await db.get_garrisons_at(march["x"], march["y"]):
                alive = {s: c for s, c in (g.get("army") or {}).items() if c}
                if g.get("owner_vk_id") and int(g["owner_vk_id"]) != int(march["vk_id"]):
                    if alive:
                        for slot, cnt in alive.items():
                            await db.add_army(g["owner_vk_id"], slot, cnt)
                        await notify(g["owner_vk_id"], "🏞 Твоё владение отбито — уцелевший гарнизон вернулся домой: "
                                     + ", ".join("{} ×{}".format(s, n) for s, n in alive.items()))
                    # Строка старого гарнизона удаляется, иначе «Вернуть гарнизон»
                    # вернул бы эти же воины домой ВТОРОЙ раз.
                    await db.delete_garrison(g["id"])
                else:
                    await db.add_garrison(march["vk_id"], march["x"], march["y"], alive)
                    await db.delete_garrison(g["id"])
        else:
            report["won"] = False
            report["guard"] = max(report.get("guard", 0), 1)
    surviving = {s: c for s, c in march["army"].items() if c}
    if report.get("won") and claimed and surviving:
        # Победившая рать занимает владение и остаётся в нём гарнизоном;
        # вернуть её домой можно кнопкой «🏠 Вернуть гарнизон».
        await db.add_garrison(march["vk_id"], march["x"], march["y"], surviving)
    else:
        await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
    capture_txt = format_capture(report, TYPE_BY_CODE.get(estate.get("type"), type("T", (), {"title": "владение"})()).title, is_wild=(not owner))
    if report.get("won") and claimed and sum(surviving.values()):
        capture_txt += "\n🛡 Рать осталась в гарнизоне владения ({} воинов).".format(sum(surviving.values()))
    await notify(march["vk_id"], capture_txt)
    _title = TYPE_BY_CODE.get(estate.get("type"), type("T", (), {"title": "владение"})()).title
    _verdict = "захвачено" if report.get("won") else "не захвачено"
    _res = ""
    if report.get("losses"):
        _res = "; потери: " + ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                                        for c, n in report["losses"].items())
    await db.add_history(march["vk_id"], "estate_capture", "🏞",
                         "Владение «{}» ({},{}) {}".format(_title, march["x"], march["y"], _verdict), _res)