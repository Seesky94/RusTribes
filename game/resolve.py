"""Разрешение исходов походов, осад, сборов и захватов.

Вынесено из main.py: фоновый march_sweeper/resolve_* не должны тащить
весь диспетчер команд. Здесь нет Message — только данные похода (march/rally).
"""

import time

import config
import db
from game import tick
from game.units import UNIT_BY_CODE
from game.messaging import (notify, notify_battle, notify_clan_members,
                            notify_rally_participants)
from screens.common import RES_TITLES, RES_ORDER


async def _note_battle_deeds(vk_id: int, army: dict, won: bool) -> None:
    """Подвиги по итогам боя: победы по родам и удары наёмников.

    Победы считаются только за победу, а удары наёмников — при любом исходе:
    наёмников водят отдельным ударом, и Торвальд открывается за то, что
    игрок их тратит в бою, а не за победы с ними в рати (отдельной атакой
    они почти всегда гибнут целиком).
    """
    from game import heroes as hero_mod
    if won:
        await db.add_win_battles(vk_id, hero_mod.win_slots(army))
    if hero_mod.mercenaries_struck(army):
        await db.add_hero_deeds(vk_id, [hero_mod.MERC_STRIKE_KEY])


async def _heroes_outcome_after_battle(vk_id: int, busy_ref: str, army: dict, won: bool,
                                        release: bool = True, count_win: bool = True) -> list:
    """Исход PvP-боя для привязанных витязей.

    Победа: победы по родам рати + лечение вдвое. Поражение: ранение на
    8 часов (раненый повторно — пал). По умолчанию витязей освобождаем;
    release=False оставляет их привязанными (осада — рать остаётся в поле).
    Возвращает коды участвовавших витязей.

    ВАЖНО: счётчик побед по родам растёт у ВСЕХ победителей, даже ещё не
    открывших ни одного витязя. Раньше ранний return при пустом списке
    витязей замыкал круг: счётчик не наполнялся → витязь не открывался →
    счётчик не наполнялся.
    """
    from game import heroes as hero_mod
    if count_win:
        await _note_battle_deeds(vk_id, army, won)
    heroes = await db.get_heroes_by_ref(vk_id, busy_ref)
    if not heroes:
        return []
    codes = [h["code"] for h in heroes]
    if won:
        await db.heal_heroes_by_win(vk_id, codes)
    else:
        fallen = await db.wound_heroes(vk_id, codes)
        if fallen:
            for code in fallen:
                cfg = hero_mod.HERO_BY_CODE.get(code)
                if cfg:
                    await notify(vk_id, "💀 Витязь {} пал в бою! Выкупить: «витязь выкупить {}» — 12 серебра сразу или 5 и 24 часа.".format(cfg["title"], code))
    if release:
        await db.release_heroes_by_ref(vk_id, busy_ref)
    return codes


async def _heroes_outcome_home(vk_id: int, army: dict, won: bool) -> None:
    """Исход обороны города для витязей дома (они не привязаны)."""
    from game import heroes as hero_mod
    # Подвиги по родам и удары наёмников идут в счёт даже без витязей дома.
    await _note_battle_deeds(vk_id, army, won)
    heroes = [h for h in await db.get_heroes(vk_id)
              if h["state"] == "home" and not h["dead"]
              and not ((h.get("wounded_until") or 0) > int(time.time()))]
    if not heroes:
        return
    codes = hero_mod.heroes_participating(heroes, army)
    if not codes:
        return
    if won:
        await db.heal_heroes_by_win(vk_id, codes)
    else:
        fallen = await db.wound_heroes(vk_id, codes)
        for code in fallen:
            cfg = hero_mod.HERO_BY_CODE.get(code)
            if cfg:
                await notify(vk_id, "💀 Витязь {} пал, обороняя город! Выкупить: «витязь выкупить {}».".format(cfg["title"], code))


async def _hero_kwargs(vk_id: int, busy_ref: str | None, army: dict | None, side: str) -> dict:
    """Параметры витязей для resolve_pvp: атака (по привязке) или оборона (дома)."""
    from game import heroes as hero_mod
    if side == "atk":
        heroes = await db.get_heroes_by_ref(vk_id, busy_ref) if busy_ref else []
        return hero_mod.pvp_kwargs(heroes)
    heroes = [h for h in await db.get_heroes(vk_id)
              if h["state"] == "home" and not h["dead"]
              and not ((h.get("wounded_until") or 0) > int(time.time()))]
    return hero_mod.def_kwargs(heroes)


async def _schedule_returns(owner_armies, x: int, y: int, loot_by_owner: dict | None = None) -> None:
    """Войско возвращается из (x,y) домой через время пути.

    owner_armies — список (vk_id, army). Вместо мгновенного возврата
    назначается обратный марш, чтобы рать была в поле всё время пути.
    loot_by_owner — {vk_id: {ресурс: кол-во}}: добыча едет в обозе участника
    и сдаётся на склад только по возвращении (см. kind='return' в задачнике).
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
        loot = (loot_by_owner or {}).get(vk_id)
        await db.schedule_return(vk_id, x, y, clean, int(time.time()) + dur, loot=loot)


async def station_garrison(march):
    city = await db.get_city_at(march["x"], march["y"])
    if city:
        gid = await db.add_garrison(march["vk_id"], march["x"], march["y"], march["army"])
        await notify(march["vk_id"], "🛡 Подмога прибыла в город.")
        # Витязи, ушедшие с подмогой, переезжают на гарнизон (не телепортятся
        # домой, пока рать стоит в чужом городе).
        march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
        if march_ref:
            codes = await db.release_heroes_by_ref(march["vk_id"], march_ref)
            if codes:
                await db.bind_heroes(march["vk_id"], "garrison:{}".format(gid), codes)
    else:
        for slot, count in march["army"].items():
            await db.add_army(march["vk_id"], slot, count)
        await notify(march["vk_id"], "🛡 Город исчез; войско вернулось домой.")


async def resolve_camp_destroy(march):
    """Прибытие к лагерю: бой с охраной, при победе лагерь исчезает."""
    from game.battle import battle_card as _battle_card, split_army, resolve_pvp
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
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    report = resolve_pvp(
        combat, support, guards, 0,
        atk_learned=learned,
        def_resources=camp_loot(camp["power"]),
        loot_share=1.0,
        atk_art_attack=_a_art["attack"],
        atk_art_carry=_a_art["carry"],
        atk_buffs=_a_vol,
        # Знамя рати — боевое усиление на любой бой, не только на PvP: лагерь
        # ватаги раньше его не видел.
        atk_banner_mult=_a_banner["attack"],
        scale_winner_losses=True,
        # Лагерь стоит в чистом поле: свои валы он не защищает. Отсюда же и
        # голос отчёта — «лагерь ватаги», а не город и не безымянное поле.
        field=True,
        march_kind="camp",
        # Место боя — клетка лагеря: зачин берёт отсюда рельеф и погоду.
        place=(march["x"], march["y"]),
    )
    # Подвиги витязей по родам рати (PvE-бой): победа над лагерем и удары
    # наёмников — наёмники здесь бьют так же, как в любом другом бою.
    await _note_battle_deeds(march["vk_id"], march["army"], bool(report.get("won")))
    # Лекари уже вернули раненых внутри resolve_pvp: повторное лечение здесь
    # выкашивало ещё четверть потерь и врало в отчёте о числе спасённых.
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
        # Свой экран и у лагеря: карточка боя — тот же язык, что у осады и
        # полевой сечи, а в ней нет только одного — что сталось с самим лагерем.
        # Об этом говорим строкой ниже. Потери, лекарей и добычу повторять
        # незачем: они уже в карточке.
        lines = [_battle_card(report, True),
                 "🔥 Лагерь ватаги разорён — охрана перебита."]
        if tithe:
            lines.append("💰 Десятина в казну братчины: {}.".format(", ".join(
                "{} ×{}".format(RES_TITLES.get(r, r), v) for r, v in tithe.items())))
        camp_full = "\n".join(lines)
        camp_id = await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                                       "Лагерь ватаги ({},{}) разорён".format(march["x"], march["y"]),
                                       res, full=camp_full)
        # В весть идёт тот же текст: карточка боя плюс строка о лагере (и
        # десятина, если братчина её берёт). Отдельный дайджест тут ничего не
        # добавит — сообщение и так короткое.
        await notify_battle(march["vk_id"], camp_full, camp_id, card=camp_full)
    else:
        camp_lose = "\n".join([
            _battle_card(report, True),
            "🔥 Лагерь ватаги устоял: охрана отбилась, войско уходит домой."])
        await db.add_history(march["vk_id"], "camp_destroy", "🔥",
                             "Лагерь ватаги ({},{}) устоял".format(march["x"], march["y"]),
                             res, full=camp_lose)
        await notify_battle(march["vk_id"], camp_lose, card=camp_lose)


def _history_battle_result(report: dict, attacker: bool = True) -> str:
    """Краткое резюме боя для летописи.

    `attacker` говорит, с чьей колокольни читать потери: в полевом бою летопись
    ведётся каждой стороне своя, и «потери: стрелки -80» у второй стороны — это
    потери её противника, а не её собственные.
    """
    parts = []
    if report.get("loot"):
        loot = ", ".join("{} +{}".format(RES_TITLES.get(r, r), v) for r, v in report["loot"].items())
        parts.append("добыча: {}".format(loot) if attacker else "добыча врага: {}".format(loot))
    if report.get("slaves") and attacker:
        parts.append("полон: {} ({} золота)".format(report["slaves"], report.get("slave_gold", 0)))
    losses = report.get("losses_a") if attacker else report.get("losses_d")
    if losses:
        lost = ", ".join("{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                          for c, n in losses.items())
        parts.append("потери: {}".format(lost))
    return "; ".join(parts) if parts else ""


async def field_report(vk_id: int, report: dict, label: str, i_am_attacker: bool,
                       kind: str, title: str) -> tuple:
    """Отчёт полевого боя для одной стороны: (id записи, полный текст, карточка).

    В поле нет города: обе стороны читают один и тот же бой со своей колокольни —
    своя рать, свой перевес, свои потери. Собирается он тем же движком, что
    осадный отчёт, но вердикт у него про поле («Вылазка: мы удержали поле»),
    а не про городище, которого рядом нет.

    Возвращаются две вещи: подробный разбор (его читают в «Вестях» за кнопкой)
    и карточка боя — её видит игрок в самом уведомлении.
    """
    from game.battle import battle_card, format_for_attacker, format_for_defender
    text = (format_for_attacker(report, label, "неприятель") if i_am_attacker
            else format_for_defender(report, label))
    card = battle_card(report, i_am_attacker, label, "неприятель")
    entry = await db.add_history(vk_id, kind, "⚔" if i_am_attacker else "🛡", title,
                                 _history_battle_result(report, i_am_attacker),
                                 full=text)
    return entry, text, card


async def resolve_sortie(march):
    city = await db.get_city_at(march["x"], march["y"])
    siege = await db.get_siege_for_target(city["vk_id"]) if city else None
    if not city or not siege:
        for slot, count in march["army"].items():
            if count:
                await db.add_army(march["vk_id"], slot, count)
        return
    from game.battle import split_army, resolve_pvp
    sortie_army = dict(march["army"])
    attackers, support = split_army(sortie_army)
    besiegers, besieger_support = split_army(siege["army"])
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _d_art = _art_bonus(await db.get_artefacts(siege["attacker_vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    _d_vol = await _volkhvy_buffs_for(siege["attacker_vk_id"])
    # Науки и знамёна обеих ратей: раньше вылазка считалась без них, и решал
    # один atk_power_mult=1.05 — усиления вылазки засчитывались, а обороны нет.
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    _d_banner = _banner_eff(await db.get_banners(siege["attacker_vk_id"]))
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    atk_hero_kw = await _hero_kwargs(march["vk_id"], march_ref, march["army"], "atk")
    def_hero_kw = await _hero_kwargs(siege["attacker_vk_id"], "siege:{}".format(siege["id"]), siege["army"], "def")
    report = resolve_pvp(attackers, support, besiegers, 0, march_kind="sortie", atk_power_mult=1.05,
                         field=True, place=(march["x"], march["y"]),
                         atk_learned=await db.get_sciences(march["vk_id"]),
                         def_learned=await db.get_sciences(siege["attacker_vk_id"]),
                         atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
                         def_art_defense=_d_art["defense"],
                         atk_buffs=_a_vol, def_buffs=_d_vol,
                         atk_banner_mult=_a_banner["attack"], def_banner_mult=_d_banner["defense"],
                         **atk_hero_kw, **def_hero_kw)
    # Лекари вылазки уже отработали в resolve_pvp — второй раз не лечим.
    # Исход витязей: вылазка победила → витязи осаждающего (оборонялись) ранены
    # и освобождаются вместе с ратью; вылазка отбита → витязи вылазки ранены.
    hero_won = bool(report.get("won"))
    if march_ref:
        await _heroes_outcome_after_battle(march["vk_id"], march_ref, march["army"], hero_won)
    await _heroes_outcome_after_battle(siege["attacker_vk_id"], "siege:{}".format(siege["id"]),
                                       siege["army"], not hero_won)
    await db.add_win(march["vk_id"] if hero_won else siege["attacker_vk_id"])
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
    # В отчёте вылазка — атакующая сторона, осаждающие — обороняющаяся: было
    # наоборот, и осаждающий читал разбор боя со стен своего противника
    # («Городище взято приступом» — про то же городище, которое он осаждает).
    sortie_kw = dict(report=report, label=city["city_name"], kind="sortie")
    s_id, s_text, s_card = await field_report(
        city["vk_id"], i_am_attacker=True,
        title="Вылазка из «{}» — {}".format(city["city_name"],
                                            "победа" if report.get("won") else "поражение"),
        **sortie_kw)
    b_id, b_text, b_card = await field_report(
        siege["attacker_vk_id"], i_am_attacker=False,
        title="Вылазка на «{}» — {}".format(city["city_name"],
                                            "поражение" if report.get("won") else "победа"),
        **sortie_kw)
    await notify_battle(city["vk_id"], s_text, s_id, card=s_card)
    await notify_battle(siege["attacker_vk_id"], b_text, b_id, card=b_card)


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
    # Науки и знамёна должны работать и в деблокаде — у обеих ратей, как и в поле.
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    _d_banner = _banner_eff(await db.get_banners(siege["attacker_vk_id"]))
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    atk_hero_kw = await _hero_kwargs(march["vk_id"], march_ref, march["army"], "atk")
    def_hero_kw = await _hero_kwargs(siege["attacker_vk_id"], "siege:{}".format(siege["id"]), siege["army"], "def")
    report = resolve_pvp(relief, support, besiegers, 0, march_kind="relief",
                         field=True, place=(march["x"], march["y"]),
                         atk_learned=await db.get_sciences(march["vk_id"]),
                         def_learned=await db.get_sciences(siege["attacker_vk_id"]),
                         atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
                         def_art_defense=_d_art["defense"],
                         atk_buffs=_a_vol, def_buffs=_d_vol,
                         atk_banner_mult=_a_banner["attack"], def_banner_mult=_d_banner["defense"],
                         **atk_hero_kw, **def_hero_kw)
    hero_won = bool(report.get("won"))
    if march_ref:
        await _heroes_outcome_after_battle(march["vk_id"], march_ref, march["army"], hero_won)
    await _heroes_outcome_after_battle(siege["attacker_vk_id"], "siege:{}".format(siege["id"]),
                                       siege["army"], not hero_won)
    await db.add_win(march["vk_id"] if hero_won else siege["attacker_vk_id"])
    if report["won"]:
        await db.update_siege(siege["id"], status="broken")
        for slot, count in siege["army"].items():
            if count:
                await db.add_army(siege["attacker_vk_id"], slot, count)
        await notify(city["vk_id"], "🕊 Деблокада удалась — осада снята.")
    else:
        await notify(city["vk_id"], "🔥 Деблокада не удалась — осада продолжается.")
    # Деблокада — бой в поле у самых стен: и помогавшей рати, и осаждающему
    # достаётся свой разбор сечи, а не одна строка «осада снята/продолжается».
    relief_kw = dict(report=report, label="поле у ({},{})".format(march["x"], march["y"]),
                     kind="relief")
    r_id, r_text, r_card = await field_report(
        march["vk_id"], i_am_attacker=True,
        title="Деблокада «{}» — {}".format(city["city_name"],
                                            "победа" if report.get("won") else "поражение"),
        **relief_kw)
    b_id, b_text, b_card = await field_report(
        siege["attacker_vk_id"], i_am_attacker=False,
        title="Деблокада «{}» — {}".format(city["city_name"],
                                            "поражение" if report.get("won") else "победа"),
        **relief_kw)
    await notify_battle(march["vk_id"], r_text, r_id, card=r_card)
    await notify_battle(siege["attacker_vk_id"], b_text, b_id, card=b_card)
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
    if march.get("kind") == "intercept":
        # Разбой на тракте: перехват каравана игрока.
        from game.intercept import resolve_intercept
        await resolve_intercept(march)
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
    # Страховка на случай смены дипломатии в пути: если цель стала своей или
    # союзной братчиной — бой не состоится, рать возвращается домой.
    if kind in ("attack", "rob", "slaves", "siege"):
        from screens.attacks import _clan_relation as _rel_check
        _rel, _rname = await _rel_check({"vk_id": march["vk_id"]}, target)
        if _rel in ("same", "alliance"):
            for slot, count in march["army"].items():
                if count:
                    await db.add_army(march["vk_id"], slot, count)
            await notify(march["vk_id"], "🤝 Пока рать шла, с «{}» заключён мир: братчина теперь своя или союзная. Войско вернулось домой без меча.".format(target["city_name"]))
            return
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
    # Осадная гильдия атакующего: таран идёт с осадным обозом этого похода.
    atk_levels = await db.get_levels(march["vk_id"])
    atk_ram = int((atk_levels.get("siege_guild") or {}).get("level", 0) or 0)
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
    # Именные витязи: атакующий — те, что ушли с маршем; защитник — дома.
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    atk_hero_kw = await _hero_kwargs(march["vk_id"], march_ref, march["army"], "atk")
    def_hero_kw = await _hero_kwargs(target["vk_id"], None, defender, "def")
    report = resolve_pvp(
        combat, support, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=atk_learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_learned=def_learned,
        loot_share=share,
        # Осадный обоз идёт только с осадным маршем: остальные виды похода
        # бьют стену одними топорами.
        siege_train=(kind == "siege"),
        siege_ram=atk_ram,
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
        # Бой идёт у стен городища — место берём по клетке цели.
        place=(march["x"], march["y"]),
        **atk_hero_kw,
        **def_hero_kw,
    )
    # Исход для витязей атакующего (поражение → ранение) и защитника (оборона).
    # При победе осадного марша рать остаётся в осаде — витязей не освобождаем,
    # а перепривязываем на "siege:<id>" ниже.
    hero_won = bool(report.get("won"))
    # Победа в PvP-бою: атакующему при взятии, защитнику при отбитии.
    # (Счётчик wins оживляет «Первый стяг» и «Сотню» — раньше он
    # нигде не начислялся.)
    if hero_won:
        await db.add_win(march["vk_id"])
    else:
        await db.add_win(target["vk_id"])
    keep_siege = kind == "siege" and hero_won
    hero_codes = []
    if march_ref:
        hero_codes = await _heroes_outcome_after_battle(
            march["vk_id"], march_ref, march["army"], hero_won, release=not keep_siege)
    await _heroes_outcome_home(target["vk_id"], defender, not hero_won)
    # Лекари обеих сторон уже вернули раненых внутри resolve_pvp (по каждому
    # контингенту отдельно) — повторных лечений здесь быть не должно.
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)
    # Добыча: у побеждённого она забирается сразу, а победителю едет домой
    # вместе с обозом — на склад попадёт по возвращении рати. Исключение —
    # взятие города в осаду: рать остаётся в поле и добычу сдаёт сразу.
    loot = report.get("loot") or {}
    tithe = {}
    loot_pending = False
    if loot:
        await db.deduct_resources(target["vk_id"], loot)
        if kind == "siege" and report.get("won"):
            tithe = await db.apply_robbery_loot(march["vk_id"], loot)
        else:
            loot_pending = True
    # Лучшая рать не возвращается домой: она обкладывает городище осадой.
    if not (kind == "siege" and report.get("won")):
        await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"],
                                loot_by_owner={int(march["vk_id"]): loot} if loot_pending else None)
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
    from game.battle import battle_card as _battle_card
    a_text = format_for_attacker(report, target["city_name"], target["name"],
                                loot_pending=loot_pending) + tithe_txt
    d_text = format_for_defender(report, target["city_name"])
    # Карточка — то, что игрок видит в вести: разбор остаётся за кнопкой.
    a_card = _battle_card(report, True, target["city_name"], target["name"],
                          loot_pending=loot_pending) + tithe_txt
    d_card = _battle_card(report, False, target["city_name"], "неприятель")
    city_label = target["city_name"] or "Новое городище"
    # Летопись хранит полный отчёт; уведомление несёт только его начало.
    _mt_t2 = mt.title
    a_id = await db.add_history(march["vk_id"], kind, "⚔", "{} на «{}» — {}".format(_mt_t2, city_label, "победа" if report.get("won") else "поражение"),
                                _history_battle_result(report), full=a_text)
    # Защитник видит свой бой со своей стороны: не «Поход на его же город»,
    # а защиту городища.
    d_id = await db.add_history(target["vk_id"], kind, "🛡", "Защита городища «{}» — {}".format(city_label, "поражение" if report.get("won") else "победа"),
                                _history_battle_result(report), full=d_text)
    await notify_battle(march["vk_id"], a_text, a_id, card=a_card)
    await notify_battle(target["vk_id"], d_text, d_id, card=d_card)
    if kind == "siege" and report.get("won"):
        now = int(time.time())
        siege_id = await db.create_siege(march["vk_id"], target["vk_id"], march["x"], march["y"], march["army"], now, now + 6 * 3600, 100)
        report["siege_started"] = True
        # Витязи остались с осадной ратью: перепривязываем на осаду.
        if hero_codes:
            await db.bind_heroes(march["vk_id"], "siege:{}".format(siege_id), hero_codes)
        await notify(march["vk_id"], "⚔ Городище «{}» взято в кольцо. Началась осада на срок до 6 часов.".format(city_label))
        await notify(target["vk_id"], "🔥 Вокруг городища «{}» сомкнулось осадное кольцо.".format(city_label))


async def _rally_march_home(march, text: str) -> None:
    """Рать сбора не попала в дружину: идёт домой обратным маршем."""
    await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
    await notify(march["vk_id"], text)


async def handle_rally_arrival(march) -> None:
    """Рать дошла до точки сбора: входит в дружину или идёт домой.

    Оба сбора собираются настоящими маршами (kind="rally", target_kind
    различает точку: 'rally' — город, 'arch_rally' — Архикурган), поэтому
    всякий, кто шёл к точке, приходит сюда. Если сбора уже нет — выступил
    или отменён, — рать идёт домой: биться в одиночку она не станет.
    """
    clan_id = int(march.get("target_id") or 0)
    if (march.get("target_kind") or "rally") == "arch_rally":
        await _handle_arch_rally_arrival(march, clan_id)
        return
    rally = await db.get_rally(clan_id) if clan_id else None
    same_point = bool(rally) and (int(rally["x"]), int(rally["y"])) == (int(march["x"]), int(march["y"]))
    if not same_point:
        # Сбор уже выступил (или отменён): рать идёт домой обратным маршем,
        # а не появляется в городе мгновенно.
        await _rally_march_home(
            march, "🏳 Ратный сбор у ({},{}) уже выступил — твоя рать повернула домой.".format(
                march["x"], march["y"]))
        return
    if not await db.join_rally(clan_id, march["vk_id"], march["army"]):
        await _rally_march_home(march, "⚔ Ты уже в этом сборе — рать повернула домой.")
        return
    # Витязи, ушедшие с этой ратью, дальше дерутся со сбором.
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    if march_ref:
        codes = await db.release_heroes_by_ref(march["vk_id"], march_ref)
        if codes:
            await db.bind_heroes(march["vk_id"], "rally:{}".format(clan_id), codes)
    fresh = await db.get_rally(clan_id) or {}
    total = sum(sum(c["army"].values()) for c in fresh.get("contributions", []))
    player = await db.get_player(march["vk_id"])
    await notify_rally_participants(clan_id, "⚔ {} прибыл в ратный сбор: {} воинов.\nВсего в дружине: {} воинов.".format(
        player["name"] if player else "Кто-то", sum(march["army"].values()), total))


async def _handle_arch_rally_arrival(march, clan_id: int) -> None:
    """Рать дошла до Архикургана: входит в дружину или идёт домой.

    Сбор против орды — PvE, витязей в него не берут (их никто не привязывает),
    а бьёт дружина по срокам сбора (см. `_resolve_arch_rally`).
    """
    rally = await db.get_arch_rally(clan_id) if clan_id else None
    if not rally:
        await _rally_march_home(
            march, "🏳 Сбор на Архикурган (100;100) уже выступил — твоя рать повернула домой.")
        return
    if not await db.join_arch_rally(clan_id, march["vk_id"], march["army"]):
        await _rally_march_home(march, "⚔ Ты уже в этом сборе — рать повернула домой.")
        return
    fresh = await db.get_arch_rally(clan_id) or {}
    total = sum(sum(c["army"].values()) for c in fresh.get("contributions", []))
    player = await db.get_player(march["vk_id"])
    await notify_rally_participants(clan_id, "💀 {} подошёл к Архикургану: {} воинов.\nВсего в дружине: {} воинов.".format(
        player["name"] if player else "Кто-то", sum(march["army"].values()), total),
        target_kind="arch_rally")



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
    # Смена дипломатии в пути: цель стала своей/союзной братчиной — сбор мирно
    # распускается, дружина возвращается без боя.
    if target and int(target["vk_id"]) != int(rally["initiator"]):
        from screens.attacks import _clan_relation as _rel_check
        initiator = await db.get_player(rally["initiator"])
        if initiator:
            _rel, _rname = await _rel_check(initiator, target)
            if _rel in ("same", "alliance"):
                await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                                        rally["x"], rally["y"])
                await notify_clan_members(rally["clan_id"], "🤝 Пока дружина шла, с «{}» заключён мир: братчина теперь своя или союзная. Сбор распущен, войско возвращается.".format(target["city_name"]))
                return
    combat, support = split_army(combined)
    if not combat:
        await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                                rally["x"], rally["y"])
        await notify_clan_members(rally["clan_id"], "🏳 Ратный сбор у ({},{}) распущен — некому драться. Войско возвращается домой.".format(
            rally["x"], rally["y"]))
        return
    learned = set()
    # Сбор свозит в осаду лучшее, что есть у братчины: и науки, и таран
    # Осадной гильдии — чей бы он ни был.
    ram_level = 0
    for c in rally["contributions"]:
        learned |= await db.get_sciences(c["vk"])
        c_levels = await db.get_levels(c["vk"])
        ram_level = max(ram_level, int((c_levels.get("siege_guild") or {}).get("level", 0) or 0))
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
    # Именные витязи: у каждого участника сбора свои (привязаны к сбору).
    rally_ref = "rally:{}".format(rally["clan_id"])
    atk_hero_kw = {}
    atk_hero_codes: dict = {}
    for c in rally["contributions"]:
        heroes = await db.get_heroes_by_ref(c["vk"], rally_ref)
        if not heroes:
            continue
        from game import heroes as hero_mod
        for k, v in hero_mod.pvp_kwargs(heroes).items():
            if k == "atk_hero_mult":
                merged = dict(atk_hero_kw.get(k) or {})
                for slot, mult in (v or {}).items():
                    merged[slot] = merged.get(slot, 1.0) * mult
                atk_hero_kw[k] = merged
            elif k == "atk_hero_flags":
                atk_hero_kw[k] = (atk_hero_kw.get(k) or set()) | v
            elif k in ("atk_heal_mult", "atk_carry_mult", "atk_caster_mult"):
                atk_hero_kw[k] = atk_hero_kw.get(k, 1.0) * v
        atk_hero_codes[int(c["vk"])] = [h["code"] for h in heroes]
    def_hero_kw = await _hero_kwargs(target["vk_id"], None, defender, "def")
    report = resolve_pvp(
        combat, support, defender,
        tlevels.get("chastokol", {}).get("level", 0),
        atk_learned=learned,
        def_resources={k: tgt_dict[k] for k in RES_ORDER if k in tgt_dict},
        def_learned=await db.get_sciences(target["vk_id"]),
        march_kind="rally",
        # Ратный сбор братчины идёт на город со всем осадным снарядом.
        siege_train=True,
        siege_ram=ram_level,
        attacker_contingents=attacker_contingents,
        defender_contingents=defender_contingents,
        atk_art_attack=_a_art["attack"],
        atk_art_carry=_a_art["carry"],
        def_art_defense=_d_art["defense"],
        atk_buffs=_a_vol,
        def_buffs=_d_vol,
        atk_banner_mult=_a_banner["attack"],
        def_banner_mult=_d_banner["defense"],
        # Ратный сбор бьёт по городищу: место — клетка сбора.
        place=(rally["x"], rally["y"]),
        **atk_hero_kw,
        **def_hero_kw,
    )
    # Исход для витязей каждого участника и защитника.
    rally_won = bool(report.get("won"))
    for c in rally["contributions"]:
        if rally_won:
            await db.add_win(c["vk"])
    if not rally_won:
        await db.add_win(target["vk_id"])
    for c in rally["contributions"]:
        # Подвиги по родам и удары наёмников идут в счёт у каждого участника,
        # даже если его витязей ещё нет — иначе у новичков прогресс не капает.
        await _note_battle_deeds(c["vk"], c["army"], rally_won)
        codes = atk_hero_codes.get(int(c["vk"]), [])
        if not codes:
            continue
        from game import heroes as hero_mod
        if rally_won:
            await db.heal_heroes_by_win(c["vk"], codes)
        else:
            fallen = await db.wound_heroes(c["vk"], codes)
            for code in fallen:
                cfg = hero_mod.HERO_BY_CODE.get(code)
                if cfg:
                    await notify(c["vk"], "💀 Витязь {} пал в ратном сборе! Выкупить: «витязь выкупить {}».".format(cfg["title"], code))
    for c in rally["contributions"]:
        await db.release_heroes_by_ref(c["vk"], rally_ref)
    await _heroes_outcome_home(target["vk_id"], defender, not rally_won)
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
    # Добыча делится по доле войска и едет домой с обозом каждого участника:
    # на склад она попадёт по возвращении, там же уйдёт и десятина братчине.
    loot_by_owner: dict = {}
    if report.get("loot"):
        for res, amount in report["loot"].items():
            remaining = amount
            for i, (vk, share) in enumerate(shares):
                part = remaining if i == len(shares) - 1 else int(amount * share / total_units)
                remaining -= part
                if part > 0:
                    part_map = loot_by_owner.setdefault(vk, {})
                    part_map[res] = part_map.get(res, 0) + part
        await db.deduct_resources(target["vk_id"], report["loot"])
    await _schedule_returns([(c["vk"], c["army"]) for c in rally["contributions"]],
                            rally["x"], rally["y"], loot_by_owner=loot_by_owner or None)
    from game.battle import battle_card as _battle_card
    r_a_text = format_for_attacker(report, target["city_name"], target["name"],
                                   loot_pending=bool(loot_by_owner))
    r_d_text = format_for_defender(report, target["city_name"])
    r_a_card = _battle_card(report, True, target["city_name"], target["name"],
                            loot_pending=bool(loot_by_owner))
    r_d_card = _battle_card(report, False, target["city_name"], "неприятель")
    r_title = "Ратный сбор на «{}»".format(target["city_name"] or "Новое городище")
    r_a_id = await db.add_history(rally["initiator"], "rally", "⚔", r_title + " — {}".format(
        "победа" if report.get("won") else "поражение"), _history_battle_result(report), full=r_a_text)
    r_d_title = "Защита городища «{}» от ратного сбора".format(
        target["city_name"] or "Новое городище")
    r_d_id = await db.add_history(target["vk_id"], "rally", "🛡", r_d_title + " — {}".format(
        "поражение" if report.get("won") else "победа"), _history_battle_result(report), full=r_d_text)
    await notify_clan_members(rally["clan_id"], "⚔ Ратный сбор ударил по «{}»!\n{}".format(
        target["city_name"], r_a_card))
    await notify_battle(target["vk_id"], r_d_text, r_d_id, card=r_d_card)
    await notify_battle(rally["initiator"], r_a_text, r_a_id, card=r_a_card)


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
    # Страховка: пока рать шла, владение могло сменить хозяина — новый владелец
    # может оказаться своей или союзной братчиной. Тогда боя не будет.
    if owner and int(owner) != int(march["vk_id"]):
        from screens.attacks import _clan_relation as _rel_check
        _rel, _rname = await _rel_check({"vk_id": march["vk_id"]}, {"vk_id": owner})
        if _rel in ("same", "alliance"):
            await _schedule_returns([(march["vk_id"], march["army"])], march["x"], march["y"])
            await notify(march["vk_id"], "🤝 Владение ({},{}) теперь принадлежит своей или союзной братчине — хватать его не станем. Рать возвращается домой.".format(march["x"], march["y"]))
            return
    # Владение защищает ТОЛЬКО гарнизон. Армия владельца в городе не
    # участвует в обороне его владений: иначе одна большая армия держала бы
    # все владения разом и захват чужих земель был бы невозможен.
    from game.artefacts import artefact_bonuses as _art_bonus
    _a_art = _art_bonus(await db.get_artefacts(march["vk_id"]))
    _a_vol = await _volkhvy_buffs_for(march["vk_id"])
    # Бафы волхвов владельца — городская защита, на владения не действуют.
    _d_vol = {"attack": 0, "health": 0, "armor": 0}
    from game.banners import banner_effects as _banner_eff
    _a_banner = _banner_eff(await db.get_banners(march["vk_id"]))
    # Именные витязи: атакующий — те, что ушли с маршем; защитник — дома
    # у владельца (гарнизон — это его же витязи, привязанные к гарнизону).
    from game import heroes as hero_mod
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    atk_heroes = await db.get_heroes_by_ref(march["vk_id"], march_ref) if march_ref else []
    def_heroes = []
    if owner:
        # Домашние витязи владельца владение не защищают (армия дома не
        # участвует в обороне) — только витязи, привязанные к гарнизону.
        for g in await db.get_garrisons_at(march["x"], march["y"]):
            if int(g.get("owner_vk_id")) == int(owner):
                def_heroes += await db.get_heroes_by_ref(owner, "garrison:{}".format(g["id"]))
    # Усиления владельца тоже идут в расчёт: его науки, кольчуги и оборонное
    # знамя защищают гарнизон так же, как наши таранят. Бафы волхвов владельца
    # остаются городской защитой и на владения не действуют — это отдельное
    # решение, не пропуск.
    _d_art = _art_bonus(await db.get_artefacts(owner)) if owner else {"defense": 1.0}
    _d_banner = _banner_eff(await db.get_banners(owner)) if owner else {"defense": 1.0}
    report = resolve_player_capture(
        tier, march["army"], defender, artefact_attack=_a_art["attack"],
        buff_mult=(1 + _a_vol["attack"]) * (1 + _a_vol["health"]) * _a_banner["attack"],
        def_learned=await db.get_sciences(owner) if owner else None,
        def_art_defense=_d_art["defense"],
        def_banner_mult=_d_banner["defense"],
        def_health_mult=1 + _d_vol["health"],
        def_armor=_d_vol["armor"],
        hero_attack=hero_mod.attack_mult(atk_heroes),
        hero_defense=hero_mod.defense_mult(def_heroes),
    )
    # Исход для витязей: атакующий по маршу; защитник-владелец по обороне
    # (домашние — через _heroes_outcome_home, гарнизонные — отдельно, их
    # строки удаляются ниже вместе с гарнизоном).
    hero_won = bool(report.get("won"))
    if march_ref:
        await _heroes_outcome_after_battle(march["vk_id"], march_ref, march["army"], hero_won)
    if owner:
        await db.add_win(march["vk_id"] if hero_won else owner)
        # Оборона владения — только гарнизон, но подвиги защитнику начисляем
        # даже без гарнизонных витязей (иначе прогресс не капал бы вовсе).
        await _note_battle_deeds(owner, defender, not hero_won)
        # Домашние витязи владельца в обороне владения не участвуют (армия
        # дома не защищает владения) — только гарнизонные, ниже.
        garrison_heroes = [h for g in await db.get_garrisons_at(march["x"], march["y"])
                           if int(g.get("owner_vk_id")) == int(owner)
                           for h in await db.get_heroes_by_ref(owner, "garrison:{}".format(g["id"]))]
        if garrison_heroes:
            g_codes = [h["code"] for h in garrison_heroes]
            if not hero_won:
                await db.heal_heroes_by_win(owner, g_codes)
            else:
                fallen = await db.wound_heroes(owner, g_codes)
                for code in fallen:
                    cfg = hero_mod.HERO_BY_CODE.get(code)
                    if cfg:
                        await notify(owner, "💀 Витязь {} пал, защищая владение! Выкупить: «витязь выкупить {}».".format(cfg["title"], code))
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
    if claimed and owner and int(owner) != int(march["vk_id"]):
        await notify(owner, "🏞 Твоё владение «{}» ({},{}) захвачено ратью из «{}» ({},{})!".format(
            TYPE_BY_CODE.get(estate.get("type"), type("T", (), {"title": "владение"})()).title,
            march["x"], march["y"], player["city_name"] or "Новое городище",
            player["map_x"], player["map_y"]))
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