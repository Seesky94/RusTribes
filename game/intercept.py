# -*- coding: utf-8 -*-
"""Разбой на тракте: перехват целей из дозора «Походов».

В набег выходит только конница (пехота и обоз медленные — не догонят).
Она скачет в полтора раза быстрее обычного марша, поэтому может догнать
и караван, и вражескую рать в пути. Добыча — 30% груза, сколько унесут
всадники (25 ед. на коня). Запрещены свои караваны/рати и караваны
братчины и союзников; лимит — несколько набегов в сутки.
"""

import time

import config
import db

RES_TITLES_RU = {"gold": "золото", "wood": "дерево", "grain": "еда",
                 "stone": "камень", "iron": "железо", "silver": "серебро"}


async def _caravan_defense(item: dict) -> dict:
    """Оборона каравана: охрана покупки или возчики у «дани»."""
    army = dict(item.get("army") or {})
    if item.get("kind") == "market":
        return army
    total = sum((item.get("res") or {}).values())
    return {"carrier": max(1, min(500, total // config.INTERCEPT_ESCORT_PER))}


async def _loot_for(res: dict, cavalry: int) -> dict:
    """30% груза, но не больше, чем унесут всадники."""
    cap = cavalry * config.HUNT_CARRY_PER_CAVALRY
    room = cap
    loot = {}
    for r, amount in (res or {}).items():
        if room <= 0:
            break
        taken = min(int(amount * config.INTERCEPT_LOOT_SHARE), room)
        room -= taken
        if taken > 0:
            loot[r] = taken
    return loot


async def resolve_intercept(march) -> None:
    """Прибытие конницы: бой с обозом или с вражеской ратью в поле."""
    from game.messaging import notify, kb_full_report
    from game.resolve import (_schedule_returns, _hero_kwargs, _heroes_outcome_after_battle,
                              _volkhvy_buffs_for, field_report)
    from game.battle import split_army, resolve_pvp, apply_wounds
    from game.artefacts import artefact_bonuses as _art_bonus
    from game.banners import banner_effects as _banner_eff
    from game.scouting import position_of, _enrich

    vk_id = march["vk_id"]
    now = int(time.time())
    x, y = march["x"], march["y"]
    kind = march.get("target_kind") or ""
    tid = march.get("target_id") or 0

    target = None
    if kind == "caravan":
        for tr in await _enrich(await db.get_active_transfers(now)):
            if tr["id"] == tid:
                target = {"type": "caravan", "item": tr, "army": await _caravan_defense(tr),
                          "owner_vk": tr["vk_from"], "res": tr.get("res") or {}}
                break
    elif kind == "march":
        mch = await db.get_march_by_id(tid)
        if mch:
            mch = dict(mch)
            _o = await db.get_player(mch["vk_id"])
            mch["from_x"], mch["from_y"] = (
                (dict(_o)["map_x"] if dict(_o).get("map_x") is not None else 100),
                (dict(_o)["map_y"] if dict(_o).get("map_y") is not None else 100))
            target = {"type": "march", "item": mch,
                      "army": {s: c for s, c in (mch.get("army") or {}).items() if c},
                      "owner_vk": mch["vk_id"], "res": {}}
    if target is not None:
        cx, cy = position_of(target["item"], now)
        if abs(cx - x) + abs(cy - y) > config.INTERCEPT_RADIUS:
            target = None
    if target is None:
        await _schedule_returns([(vk_id, march["army"])], x, y)
        await notify(vk_id, "🐎 Мимо: цель ушла из досягаемости. Конница возвращается домой.")
        return

    _p = await db.get_player(vk_id)
    player = dict(_p) if _p else None
    combat, support = split_army(march["army"])
    cavalry = int(combat.get("cavalry", 0))
    atk_learned = await db.get_sciences(vk_id)
    _a_art = _art_bonus(await db.get_artefacts(vk_id))
    _a_banner = _banner_eff(await db.get_banners(vk_id))
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    # Усиления обеих сторон. Раньше обороняющийся в перехвате входил в бой
    # голым: его науки, реликвии, знамёна и Двор волхвов не учитывались вовсе,
    # хотя у нападающего всё это работало. Теперь обе рати считаются одинаково.
    _owner = target.get("owner_vk")
    _d_art = _art_bonus(await db.get_artefacts(_owner)) if _owner else {"defense": 1.0}
    _d_banner = _banner_eff(await db.get_banners(_owner)) if _owner else {"defense": 1.0}
    atk_hero_kw = await _hero_kwargs(vk_id, march_ref, march["army"], "atk")
    def_hero_kw = {}
    if target["type"] == "march":
        # Витязи вражеской рати привязаны к её маршу — они дерутся в поле.
        def_hero_kw = await _hero_kwargs(target["owner_vk"], "march:{}".format(tid),
                                         target["army"], "def")

    report = resolve_pvp(
        combat, support, target["army"], 0,
        atk_learned=atk_learned,
        def_learned=await db.get_sciences(_owner) if _owner else None,
        def_art_defense=_d_art["defense"], def_detinets=0,
        def_banner_mult=_d_banner["defense"],
        atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
        atk_banner_mult=_a_banner["attack"],
        atk_buffs=await _volkhvy_buffs_for(vk_id),
        def_buffs=await _volkhvy_buffs_for(_owner) if _owner else {},
        march_kind="intercept",
        # Перехват — бой в чистом поле: ни стен, ни ворот, поэтому равенство
        # сил не должно оставлять поле за той или иной стороной по умолчанию.
        field=True,
        # Место стычки — где конница настигла цель.
        place=(x, y),
        **atk_hero_kw,
        **def_hero_kw,
    )
    # Лекари перехвата уже вернули раненых внутри resolve_pvp.
    for slot, loss in report["losses_a"].items():
        march["army"][slot] = max(0, march["army"].get(slot, 0) - loss)

    owner_name = target["item"].get("owner_name", "Игрок")
    # Разбор сечи — каждой стороне свой: перехват идёт в чистом поле, где нет ни
    # города, ни стен, поэтому вердикт у отчёта про поле, а не про городище.
    label = "поле у ({},{})".format(x, y)
    a_id, _a_full = await field_report(
        vk_id, report, label, True, "intercept",
        "Перехват у ({},{}): {}".format(x, y, "удача" if report.get("won") else "отбит"))
    d_id = 0
    if target["type"] == "march":
        d_id, _d_full = await field_report(
            target["owner_vk"], report, label, False, "intercept",
            "Набег на рать у ({},{}): {}".format(
                x, y, "отбит" if report.get("won") else "удача"))
    if report.get("won"):
        # Добыча считается отдельно: только конница, 30%, потолок на всадника.
        loot = await _loot_for(target["res"], cavalry)
        if target["type"] == "caravan":
            await db.remove_transfer(tid)
        else:
            await db.delete_march_by_id(tid)
            # Остатки разбитой рати возвращаются владельцу домой.
            def_army = dict(target["army"])
            for slot, loss in (report.get("losses_d") or {}).items():
                def_army[slot] = max(0, def_army.get(slot, 0) - loss)
            await _schedule_returns([(target["owner_vk"], def_army)],
                                    target["item"].get("x", x), target["item"].get("y", y))
            await _heroes_outcome_after_battle(target["owner_vk"], "march:{}".format(tid),
                                               target["army"], False, release=True)
        await db.add_win(vk_id)
        if march_ref:
            await _heroes_outcome_after_battle(vk_id, march_ref, march["army"], True, release=True)
        if loot:
            await db.apply_loot(vk_id, loot)
        gain_txt = ", ".join("{} +{}".format(RES_TITLES_RU.get(r, r), v)
                             for r, v in loot.items()) or "обоз был пуст"
        losses_txt = ""
        if report["losses_a"]:
            from game.units import UNIT_BY_CODE
            losses_txt = "\nПотери: " + ", ".join(
                "{} -{}".format(UNIT_BY_CODE[c].title if UNIT_BY_CODE.get(c) else c, n)
                for c, n in report["losses_a"].items())
        what = "караван «{}»".format(owner_name) if target["type"] == "caravan" \
            else "рать «{}»".format(owner_name)
        await notify(vk_id, "🐎 Перехват удался: {} разбит у ({},{}). Добыча сдана на склад: {}!{}".format(
            what, x, y, gain_txt, losses_txt), kind="battle",
            keyboard=kb_full_report(a_id))
        if target["type"] == "caravan":
            res_txt = ", ".join("{} ×{}".format(RES_TITLES_RU.get(r, r), v)
                                for r, v in (target["res"] or {}).items()) or "пустой обоз"
            await notify(target["owner_vk"],
                         "🐎 Караван разграблен в пути: потеряно {}. Разбойник: «{}».".format(
                             res_txt, player.get("name", "Игрок") if player else "Игрок"))
        else:
            await notify(target["owner_vk"],
                         "⚔ Рать разбита в поле у ({},{}). Разбойник: «{}». Остатки возвращаются домой.".format(
                             x, y, player.get("name", "Игрок") if player else "Игрок"),
                         kind="battle", keyboard=kb_full_report(d_id))
    else:
        if march_ref:
            await _heroes_outcome_after_battle(vk_id, march_ref, march["army"], False, release=True)
        if target["type"] == "march":
            await db.add_win(target["owner_vk"])
            # Отбитый перехват — победа жертвы: подвиг по родам защитника.
            from game.resolve import _heroes_outcome_home
            victim = await db.get_player(target["owner_vk"])
            if victim:
                await _heroes_outcome_home(target["owner_vk"], target["army"], True)
        await notify(vk_id, "🐎 Цель отбилась у ({},{}): набег не удался. Конница возвращается.".format(x, y),
                     kind="battle", keyboard=kb_full_report(a_id))
        if d_id:
            # Жертва отбилась — об этом она раньше не узнавала вовсе: приходил
            # только разбойник с известием о набеге, а бой он проиграл.
            await notify(target["owner_vk"],
                         "⚔ Набег отбит в поле у ({},{}). Разбойник: «{}». Подробности — в полном отчёте.".format(
                             x, y, player.get("name", "Игрок") if player else "Игрок"),
                         kind="battle", keyboard=kb_full_report(d_id))
    await _schedule_returns([(vk_id, march["army"])], x, y)