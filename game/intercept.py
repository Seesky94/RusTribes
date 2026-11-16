# -*- coding: utf-8 -*-
"""Разбой на тракте: перехват целей из дозора «Походов».

В набег выходит только конница (пехота и обоз медленные — не догонят).
Она скачет в полтора раза быстрее обычного марша, поэтому может догнать
и караван, и вражескую рать в пути. Добыча — 30% груза, сколько унесут
всадники (25 ед. на коня). Запрещены свои караваны/рати и караваны
братчины и союзников; лимит — несколько набегов в сутки.
"""

import time
from contextlib import asynccontextmanager

import config
import db
from game import claim, outcome

RES_TITLES_RU = {"gold": "золото", "wood": "дерево", "grain": "еда",
                 "stone": "камень", "iron": "железо", "silver": "серебро"}


async def _caravan_defense(item: dict) -> dict:
    """Оборона каравана: своя охрана, если она идёт, иначе возчики.

    У каравана игроку и у покупки с рынка в дороге идёт настоящий отряд
    (обозники и охрана) — он и дерётся. «Дань» без войска охраны не имеет,
    и её место держат возчики: один обозник на `INTERCEPT_ESCORT_PER` единиц
    груза.
    """
    army = {s: c for s, c in (item.get("army") or {}).items() if c}
    if army:
        return army
    total = sum((item.get("res") or {}).values())
    return {"carrier": max(1, min(500, total // config.INTERCEPT_ESCORT_PER))}


async def _caravan_holds(target: dict, report: dict) -> None:
    """Караван отбился: охрана поредела, но обоз идёт своим путём.

    Проигранный конницей бой цель не разоряет — она живёт дальше, и потери
    её охраны записываются в саму дорогу, а не пропадают вместе с неудачей
    нападавшего. Возчики, которых бой придумал для «дани» без войска, в дорогу
    не записываются: их в отряде нет, и домой они бы вернулись чудом.
    """
    army = {s: c for s, c in (target.get("escort") or {}).items() if c}
    if not army:
        return
    await outcome.apply_battle_outcome(report.get("losses_d"), field=army)
    await db.set_transfer_army(int(target["item"]["id"]), army)


async def _caravan_retreat(target: dict, report: dict, loot: dict,
                           x: int, y: int) -> None:
    """Разграбленный караван: уцелевшие везут домой то, что не взяла конница.

    Конница уносит свою долю, а остаток груза не пропадает в дороге: обоз
    разворачивается и идёт домой тем же порядком, что и рать из похода.
    """
    army = {s: c for s, c in (target.get("escort") or {}).items() if c}
    if not army:
        return
    from game.resolve import _schedule_returns
    await outcome.apply_battle_outcome(report.get("losses_d"), field=army)
    left = {r: max(0, int(v) - int((loot or {}).get(r, 0)))
            for r, v in (target["res"] or {}).items()}
    left = {r: v for r, v in left.items() if v > 0}
    await _schedule_returns([(target["owner_vk"], army)], x, y,
                            loot_by_owner={target["owner_vk"]: left} if left else None,
                            kind="caravan_return")


@asynccontextmanager
async def _party_guard(exp_id: int, ready_at: int):
    """Бой под отложенным сроком отряда к кургану (своя таблица, не марш)."""
    try:
        yield
    except Exception:
        await db.release_expedition(exp_id, ready_at)
        raise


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
    from game.messaging import notify, kb_battle_detail, overflow_line
    from game.resolve import (_schedule_returns, _hero_kwargs, _heroes_outcome_after_battle,
                              _volkhvy_buffs_for, field_report)
    from game.battle import split_army, resolve_pvp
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
                # army — то, что дерётся (у «дани» без войска это возчики),
                # escort — настоящий отряд в дороге: только он теряет людей и
                # возвращается домой.
                target = {"type": "caravan", "item": tr, "army": await _caravan_defense(tr),
                          "escort": {s: c for s, c in (tr.get("army") or {}).items() if c},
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
                      "owner_vk": mch["vk_id"],
                      # Груз в обозе: у возвращающейся из похода рати он есть,
                      # и конница берёт с него свою долю.
                      "res": {r: v for r, v in (mch.get("loot") or {}).items() if v}}
    elif kind == "expedition":
        # Отряд, идущий к кургану: в поле это такая же рать, только живёт
        # в своей таблице. Добычи с него взять нечего — насыпь ещё не копана.
        exp = await db.expedition_by_id(tid)
        if exp:
            _o = await db.get_player(exp["vk_id"])
            o = dict(_o) if _o else {}
            exp["from_x"] = o.get("map_x") if o.get("map_x") is not None else 100
            exp["from_y"] = o.get("map_y") if o.get("map_y") is not None else 100
            target = {"type": "expedition", "item": exp,
                      "army": {s: c for s, c in (exp.get("army") or {}).items() if c},
                      "owner_vk": exp["vk_id"], "res": {}}
    if target is not None:
        cx, cy = position_of(target["item"], now)
        if abs(cx - x) + abs(cy - y) > config.INTERCEPT_RADIUS:
            target = None
    if target is None:
        await _schedule_returns([(vk_id, march["army"])], x, y)
        await notify(vk_id, "🐎 Мимо: цель ушла из досягаемости. Конница возвращается домой.")
        return

    # Заявка на цель: бой идёт десятки `await`, и за это время обоз мог доехать,
    # а рать — дойти до места. Взятую строку задачник под боем не заберёт, а
    # вторую заявку на ту же цель получит ровно один.
    if target["type"] == "expedition":
        # Срок отряда отодвигается на время сечи: иначе задачник разрешил бы
        # его прямо под боем, и мы дрались бы с призраком.
        enemy = await db.hold_expedition(int(tid), now + config.CLAIM_HOLD_SEC)
    else:
        enemy = await claim.take(
            "transfer" if target["type"] == "caravan" else "march",
            int(tid), int(target["item"].get("ready_at") or 0),
            vk_id=target["owner_vk"], now=now)
    if enemy is None:
        # Цель разрешилась своим ходом (задачник забрал строку раньше нас):
        # бой против призрака не ведём, и добычи тут взять нечего.
        await _schedule_returns([(vk_id, march["army"])], x, y)
        await notify(vk_id, "🐎 Цель ушла из-под удара.\n"
                            "Конница возвращается домой.")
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

    # Бой идёт под заявкой: сбой отпустит цель — она пойдёт своим путём.
    guard_cm = (claim.guard(enemy) if target["type"] != "expedition"
                else _party_guard(int(tid), int(enemy["ready_at"])))
    async with guard_cm:
        report = resolve_pvp(
            combat, support, target["army"], 0,
            atk_learned=atk_learned,
            def_learned=await db.get_sciences(_owner) if _owner else None,
            def_art_defense=_d_art["defense"],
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
        # Лекари перехвата уже вернули раненых внутри resolve_pvp: помощник
        # снимает с конницы ровно то, что посчитал движок.
        await outcome.apply_battle_outcome(report["losses_a"], field=march["army"])

    owner_name = target["item"].get("owner_name", "Игрок")
    # Исход записывает заявка, и только она даёт право на добычу и остатки:
    # обоз разграблен или вражеская рать разбита — наша строка. Проигранный бой
    # цель отпускает, и она идёт своим путём. False значит, что строку забрал
    # кто-то другой: тогда ни добычи, ни остатков — иначе и то и другое выпало
    # бы дважды.
    if report.get("won"):
        # Разбитый отряд забирается из очереди целиком: насыпь остаётся целой
        # для других, а его люди идут домой.
        claimed = (bool(await db.take_expedition(int(tid)))
                   if target["type"] == "expedition" else await claim.settle(enemy))
    else:
        claimed = False
        if target["type"] == "expedition":
            await db.release_expedition(int(tid), int(enemy["ready_at"]))
        else:
            await claim.release(enemy)
    # Разбор сечи — каждой стороне свой: перехват идёт в чистом поле, где нет ни
    # города, ни стен, поэтому вердикт у отчёта про поле, а не про городище.
    label = "поле у ({},{})".format(x, y)
    a_id, _a_full, a_card = await field_report(
        vk_id, report, label, True, "intercept",
        "Перехват у ({},{}): {}".format(x, y, "удача" if report.get("won") else "отбит"))
    # Карточка жертве: бой был настоящий, и она о нём должна знать. Молчит она
    # только в одном случае — бой мы выиграли, а строку у нас уже забрал кто-то
    # другой: тогда весть была бы про бой, которого в базе нет.
    d_id, d_card = 0, ""
    # Жертва узнаёт о бое, что её касался: рать в поле и караван с охраной.
    if (target["type"] in ("march", "expedition") or target.get("escort")) \
            and (claimed or not report.get("won")):
        d_id, _d_full, d_card = await field_report(
            target["owner_vk"], report, label, False, "intercept",
            ("Набег на рать у ({},{}): {}" if target["type"] == "march"
             else "Набег на караван у ({},{}): {}").format(
                x, y, "отбит" if report.get("won") else "удача"))
    if report.get("won"):
        # Добыча считается отдельно: только конница, 30%, потолок на всадника.
        loot = await _loot_for(target["res"], cavalry) if claimed else {}
        if claimed and target["type"] in ("march", "expedition"):
            # Остатки разбитой рати возвращаются владельцу домой, а груз,
            # который не взяла конница, едет вместе с ними.
            def_army = dict(target["army"])
            await outcome.apply_battle_outcome(report.get("losses_d"), field=def_army)
            left_cargo = {r: max(0, int(v) - int(loot.get(r, 0)))
                          for r, v in (target["res"] or {}).items()}
            left_cargo = {r: v for r, v in left_cargo.items() if v > 0}
            await _schedule_returns([(target["owner_vk"], def_army)],
                                    target["item"].get("x", x), target["item"].get("y", y),
                                    loot_by_owner={target["owner_vk"]: left_cargo}
                                    if left_cargo else None)
            if target["type"] == "march":
                await _heroes_outcome_after_battle(target["owner_vk"],
                                                   "march:{}".format(tid),
                                                   target["army"], False, release=True)
        elif claimed and target["type"] == "caravan":
            await _caravan_retreat(target, report, loot, x, y)
        await db.add_win(vk_id)
        if march_ref:
            await _heroes_outcome_after_battle(vk_id, march_ref, march["army"], True, release=True)
        # Остаток — то, что не влезло в амбары: о нём говорит весть ниже.
        left = await db.apply_loot(vk_id, loot) if loot else {}
        if not claimed:
            # Строку у нас забрал кто-то другой: ни добычи, ни остатков — иначе
            # и то и другое выпало бы дважды, а жертва получила бы весть о бое,
            # которого в базе нет.
            await notify(vk_id, "🐎 Цель ушла из-под удара.\n{}"
                                .format(a_card),
                         kind="battle", keyboard=kb_battle_detail(a_id))
        else:
            gain_txt = ", ".join("{} +{}".format(RES_TITLES_RU.get(r, r), v)
                                 for r, v in loot.items()) or "обоз был пуст"
            # «Рать» — женского рода, «караван» — мужского: причастие идёт
            # за целью, иначе весть говорит «рать разбит».
            if target["type"] == "caravan":
                what, beaten = "караван «{}»".format(owner_name), "разбит"
            else:
                what, beaten = "рать «{}»".format(owner_name), "разбита"
            # Кто кого — одной строкой, а рядом карточка боя: потери и строй
            # в ней, добыча — отдельно (её считает конница, а не движок).
            words = ("🐎 Перехват удался: {} {} у ({},{}).\n{}\n"
                     "🐎 Добыча сдана на склад: {}!".format(
                         what, beaten, x, y, a_card, gain_txt))
            over = overflow_line(left)
            if over:
                words += "\n" + over
            await notify(vk_id, words, kind="battle", keyboard=kb_battle_detail(a_id))
            if target["type"] == "caravan":
                who_did = player.get("name", "Игрок") if player else "Игрок"
                if target["item"].get("army"):
                    # Уцелевший обоз с остатком груза идёт домой: терять ему
                    # нечего, кроме потерь в бою — о них говорит карточка боя.
                    taken = ", ".join("{} ×{}".format(RES_TITLES_RU.get(r, r), v)
                                      for r, v in (loot or {}).items()) or "ничего"
                    victim = ("🐎 Караван разграблен в пути: конница взяла {}. "
                              "Разбойник: «{}».\n📦 Уцелевший обоз повернул домой."
                              .format(taken, who_did))
                else:
                    res_txt = ", ".join("{} ×{}".format(RES_TITLES_RU.get(r, r), v)
                                        for r, v in (target["res"] or {}).items()) or "пустой обоз"
                    victim = ("🐎 Караван разграблен в пути: потеряно {}. "
                              "Разбойник: «{}».".format(res_txt, who_did))
                await notify(target["owner_vk"], victim)
            elif target["type"] == "expedition":
                await notify(target["owner_vk"],
                             "⛏ Отряд к кургану разбит в поле у ({},{}). Разбойник: «{}». "
                             "Насыпь не раскопана, остатки идут домой.\n{}".format(
                                 x, y, player.get("name", "Игрок") if player else "Игрок", d_card),
                             kind="battle", keyboard=kb_battle_detail(d_id))
            else:
                await notify(target["owner_vk"],
                             "⚔ Рать разбита в поле у ({},{}). Разбойник: «{}». "
                             "Остатки возвращаются домой.\n{}".format(
                                 x, y, player.get("name", "Игрок") if player else "Игрок", d_card),
                             kind="battle", keyboard=kb_battle_detail(d_id))
    else:
        if march_ref:
            await _heroes_outcome_after_battle(vk_id, march_ref, march["army"], False, release=True)
        if target["type"] in ("march", "expedition"):
            await db.add_win(target["owner_vk"])
            # Отбитый перехват — победа жертвы: подвиг по родам защитника.
            from game.resolve import _heroes_outcome_home
            victim = await db.get_player(target["owner_vk"])
            if victim:
                await _heroes_outcome_home(target["owner_vk"], target["army"], True)
        elif target["type"] == "caravan":
            await _caravan_holds(target, report)
        await notify(vk_id, "🐎 Цель отбилась у ({},{}): набег не удался. Конница возвращается.\n{}"
                            .format(x, y, a_card),
                     kind="battle", keyboard=kb_battle_detail(a_id))
        if d_id:
            # Жертва отбилась — об этом она раньше не узнавала вовсе: приходил
            # только разбойник с известием о набеге, а бой он проиграл.
            words = ("⚔ Набег отбит в поле у ({},{}). Разбойник: «{}».\n{}"
                     if target["type"] == "march" else
                     "🐎 Набег на твой караван отбит у ({},{}): охрана отстояла "
                     "груз. Разбойник: «{}».\n{}")
            await notify(target["owner_vk"],
                         words.format(x, y, player.get("name", "Игрок") if player else "Игрок",
                                      d_card),
                         kind="battle", keyboard=kb_battle_detail(d_id))
    await _schedule_returns([(vk_id, march["army"])], x, y)