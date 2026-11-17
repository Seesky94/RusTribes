# -*- coding: utf-8 -*-
"""Война у крепости братчины: штурм, весть о рати, дозор и дары караваном.

Крепость — не город: у неё нет хозяина-игрока, она живёт на всю братчину, и бой
у неё устроен по-своему.

* Держат крепость рати участников, что стоят в ней **подмогой**, — обычные
  гарнизоны на клетке крепости (`station_garrison`), бой идёт с ними.
* Стена — та же, что у города (`game.wall`): прочность и перки уровня, и пока
  защитники стоят, стена работает ровно так же, как под городом. Пустая
  крепость — открытые ворота, как и город без рати.
* Кладовая братчины — то, что увозит победитель: доля `KEEP_LOOT_SHARE`, но не
  больше, чем унесут обозы рати (грузоподъёмность считает движок боя).

О том, что к крепости идёт чужая рать, братчина узнаёт заранее — как город
узнаёт о рати из `game/meet.py`. Точных чисел не называет и этот дозор: рать
идёт живой оценкой (`game/intel.py`), потому что «около сотни всадников» —
это то, что видно с вала.

Что здесь есть:

* `resolve_keep_assault` — бой за крепость;
* `warn_assault` — весть братчине, что к крепости идёт чужая рать;
* `scout_lines` — дозор о чужой крепости (и птицами, и лазутчиками);
* `deliver_gift` — приём каравана с даром в казну братчины.
"""

import time

import db
from game import outcome
from game.keep import (KEEP_LOOT_SHARE, keep_facts, level_short, treasury_glance,
                       zaseka_defense, zaseka_intel)
from game.messaging import notify, notify_battle, notify_clan_members, res_text
from screens.common import RES_ORDER, fmt_wait

# Караван с даром братчине — свой вид перевозки: по нему доставка знает, что
# делать по прибытии (см. `sweepers._deliver_transfer`).
KEEP_GIFT = "keep_gift"


async def _send_home(march, text: str) -> None:
    """Рать возвращается домой: штурма не вышло."""
    for slot, count in (march.get("army") or {}).items():
        if count:
            await db.add_army(march["vk_id"], slot, count)
    if text:
        await notify(march["vk_id"], text)


async def warn_assault(march, keep, army) -> None:
    """Весть братчине: к крепости идёт чужая рать.

    Дозором братчины считается глаз её главы — своей Гильдии разведчиков у
    крепости нет. Числа — живой оценкой, как во всяком донесении; засека
    считает чужую рать с вала, и с ней счёт вернее (`zaseka_intel`).
    """
    from game import intel

    keep = dict(keep)
    clan = await db.get_clan(int(keep["clan_id"]))
    clan = dict(clan) if clan else {}
    leader = await db.get_player(clan.get("leader_vk_id")) if clan.get("leader_vk_id") else None
    viewer = await intel.viewer_intel(dict(leader)["vk_id"]) if leader else {}
    spread = intel.spread_of(viewer)
    built = await db.get_keep_built(int(keep["clan_id"]))
    spread = max(intel.INTEL_SPREAD_MIN, round(spread * zaseka_intel(built), 4))
    owner = await db.get_player(march["vk_id"])
    seen = intel.approx_army(army or {}, spread, rng=intel.report_rng("incoming", march.get("id")))
    total = intel.approx_total(sum((army or {}).values()), spread,
                               rng=intel.report_rng("incoming_total", march.get("id")))
    left = max(0, int(march.get("ready_at") or 0) - int(time.time()))
    lines = [
        "🚨 На крепость «{}» идёт рать!".format(keep["name"]),
        "⚔ Ведёт «{}» — {} ({}).".format(
            (dict(owner).get("name") if owner else "Неизвестный"),
            intel.living_total(total, spread), intel.intel_phrase(spread)),
    ]
    lines += ["  • {}".format(line) for line in intel.living_units(seen, spread)]
    lines.append("Прибудет через {}.".format(fmt_wait(left) if left else "вот-вот"))
    await notify_clan_members(int(keep["clan_id"]), "\n".join(lines))


async def resolve_keep_assault(march) -> None:
    """Штурм крепости: рать бьётся с её подмогой, добыча — из казны братчины."""
    from game.artefacts import artefact_bonuses as _art_bonus
    from game.banners import banner_effects as _banner_eff
    from game.battle import (battle_card, format_for_attacker, format_for_defender,
                             resolve_pvp, split_army)
    from game.military import march_type
    from game.resolve import (_hero_kwargs, _heroes_outcome_after_battle,
                              _history_battle_result, _schedule_returns,
                              _volkhvy_buffs_for)

    x, y = int(march["x"]), int(march["y"])
    vk_id = int(march["vk_id"])
    keep = await db.get_keep_at(x, y)
    if not keep:
        await _send_home(march, "⚔ Крепость на ({},{}) снята с карты. Рать вернулась домой."
                         .format(x, y))
        return
    keep = dict(keep)
    clan = await db.get_clan(int(keep["clan_id"]))
    clan = dict(clan) if clan else {}
    clan_name = clan.get("name") or "братчина"
    # Страховка на случай смены дипломатии в пути: своя крепость или союзная —
    # боя не будет, рать идёт домой.
    pclan = await db.get_member_clan(vk_id)
    if pclan and int(pclan["id"]) == int(keep["clan_id"]):
        await _send_home(march, "🛡 Пока рать шла, братчина поставила крепость на этой "
                                "клетке. Войско вернулось домой.")
        return
    if pclan:
        rel = await db.get_diplomacy(int(pclan["id"]), int(keep["clan_id"]))
        if rel and rel["kind"] == "alliance":
            await _send_home(march, "🤝 Пока рать шла, с братчиной «{}» заключён мир. "
                                    "Войско вернулось домой."
                             .format(clan_name))
            return

    # Подмога братчины: гарнизоны, что стоят в крепости. Как и у города, стена
    # без защитников не держит — её перки работают, пока есть кому стоять.
    contingents, defender = [], {}
    for garrison in await db.get_garrisons_at(x, y):
        army = dict(garrison.get("army") or {})
        if not any(army.values()):
            continue
        contingents.append({"owner_vk_id": garrison["owner_vk_id"],
                            "garrison_id": garrison["id"], "army": army})
        for slot, count in army.items():
            defender[slot] = defender.get(slot, 0) + count

    built = await db.get_keep_built(int(keep["clan_id"]))
    facts = keep_facts(keep, built)
    mt = march_type("attack")
    atk_levels = await db.get_levels(vk_id)
    atk_learned = await db.get_sciences(vk_id)
    atk_ram = int((atk_levels.get("siege_guild") or {}).get("level", 0) or 0)
    _a_art = _art_bonus(await db.get_artefacts(vk_id))
    _a_banner = _banner_eff(await db.get_banners(vk_id))
    march_ref = "march:{}".format(march.get("id")) if march.get("id") else None
    atk_hero_kw = await _hero_kwargs(vk_id, march_ref, march["army"], "atk")
    combat, support = split_army(march["army"])
    report = resolve_pvp(
        combat, support, defender,
        facts["wall"],
        atk_learned=atk_learned,
        # Засека держит подступы: пока гарнизон стоит, оборона у него выше.
        def_power_mult=1 + zaseka_defense(built),
        # Добыча берётся из казны братчины — тем же счётом, что из чужого города.
        def_resources={r: int(clan.get(r) or 0) for r in RES_ORDER},
        loot_share=KEEP_LOOT_SHARE,
        siege_train=bool(mt.siege_train),
        siege_ram=atk_ram,
        atk_power_mult=mt.attack_multiplier,
        atk_banner_mult=_a_banner["attack"],
        atk_art_attack=_a_art["attack"], atk_art_carry=_a_art["carry"],
        atk_buffs=await _volkhvy_buffs_for(vk_id),
        march_kind="attack",
        defender_contingents=contingents or None,
        # Замысел боя: с ним рать вышла из города и с ним же бьётся здесь.
        plan=march.get("plan") or "",
        # Бой идёт у стен крепости — рельеф берём по её клетке.
        place=(x, y),
        **atk_hero_kw,
    )
    won = bool(report.get("won"))
    if march_ref:
        await _heroes_outcome_after_battle(vk_id, march_ref, march["army"], won)
    # Потери штурмующей рати — на месте, потери подмоги — по гарнизонам.
    await outcome.apply_battle_outcome(report["losses_a"], field=march["army"])
    await outcome.apply_battle_outcome(contingents=contingents)
    # Добыча: кладовая отдаёт лишь то, что в ней есть, и увозит её обоз.
    taken = await db.loot_clan(int(keep["clan_id"]), report.get("loot") or {}) if won else {}
    await _schedule_returns([(vk_id, march["army"])], x, y,
                            loot_by_owner={vk_id: taken} if taken else None)

    name = keep["name"]
    a_text = format_for_attacker(report, name, clan_name, loot_pending=bool(taken))
    a_card = battle_card(report, True, name, clan_name, loot_pending=bool(taken))
    a_id = await db.add_history(
        vk_id, "attack", "⚔",
        "Штурм крепости «{}» — {}".format(name, "победа" if won else "поражение"),
        _history_battle_result(report), full=a_text)
    await notify_battle(vk_id, a_text, a_id, card=a_card)
    # Братчине — тот же бой с их стороны: у крепости нет одного хозяина, поэтому
    # карточку получает каждый участник, и каждый может открыть разбор.
    d_text = format_for_defender(report, name)
    d_card = battle_card(report, False, name, "неприятель")
    for member in await db.clan_member_ids(int(keep["clan_id"])):
        member = int(member)
        if member == vk_id:
            continue
        d_id = await db.add_history(
            member, "attack", "🛡",
            "Защита крепости «{}» — {}".format(name, "поражение" if won else "победа"),
            _history_battle_result(report, attacker=False), full=d_text)
        await notify_battle(member, d_text, d_id, card=d_card)


async def scout_lines(viewer_vk_id: int, keep, *, detail: bool = False) -> list:
    """Дозор о чужой крепости: ступень, стена, засека, кладовая и её подмога.

    Точных чисел о чужой крепости не называет никто — ни птицы, ни лазутчики:
    стена идёт живой оценкой (`game.wall.scout_line`), засека — словом о
    подступах (`game.keep.zaseka_line`), кладовая — тоже словом, а подмога —
    «около сотни воинов» (`game/intel.py`). detail=True добавляет разбор по
    родам: его даёт только лазутчики.
    """
    from game import intel
    from game.wall import scout_line
    from game.worldmap import KEEP_MARK

    keep = dict(keep)
    clan = await db.get_clan(int(keep["clan_id"]))
    clan = dict(clan) if clan else {}
    built = await db.get_keep_built(int(keep["clan_id"]))
    facts = keep_facts(keep, built)
    lines = [
        "{} «{}» — крепость братчины «{}»".format(
            KEEP_MARK, keep["name"], clan.get("name") or "без имени"),
        "📍 ({}, {})".format(keep["x"], keep["y"]),
        "{} {}".format(KEEP_MARK, level_short(keep["level"])),
        scout_line(facts["wall"]) if facts["wall"] else "{} Стены нет.".format(KEEP_MARK),
    ]
    # Засека — то же, чем крепость держится, что и стена: о ней дозор говорит
    # словом, потому что иначе оставшийся процент обороны не видит никто, кроме
    # своей братчины (см. `game.keep.zaseka_line`).
    if facts["zaseka"]:
        lines.append(facts["zaseka"])
    lines.append("💰 Кладовая братчины: {}".format(treasury_glance(clan)))
    garrison = {}
    for row in await db.get_garrisons_at(int(keep["x"]), int(keep["y"])):
        for slot, count in (row.get("army") or {}).items():
            if count:
                garrison[slot] = garrison.get(slot, 0) + count
    spread = intel.spread_of(await intel.viewer_intel(int(viewer_vk_id)))
    if garrison:
        seen, total = intel.approx_army_lines(garrison, spread,
                                              rng=intel.report_rng("keep_spy", keep["x"], keep["y"]))
        lines.append("🛡 Подмога в крепости: {}".format(intel.living_total(total, spread)))
        if detail:
            lines += ["  • {}".format(line) for line in intel.living_units(seen, spread)]
    else:
        lines.append("🛡 Подмоги нет.")
    lines.append("  {}".format(intel.intel_phrase(spread).capitalize()))
    return lines


async def deliver_gift(item) -> None:
    """Караван с даром доехал: добро уходит в казну братчины."""
    vk_from = int(item["vk_from"])
    res = {r: int(v) for r, v in (item.get("res") or {}).items() if int(v) > 0}
    keep = await db.get_keep_at(int(item["x"]), int(item["y"]))
    if not keep or not res:
        if res:
            await db.apply_loot(vk_from, res, kind="gift",
                                note="дар вернулся: крепости больше нет")
        await notify(vk_from, "🐎 Крепости, куда шёл караван с даром, больше нет. "
                              "Добро вернулось на склад.")
        return
    keep = dict(keep)
    lost = await db.clan_add_gift(int(keep["clan_id"]), res, vk_from,
                                  "дар караваном в крепости «{}»".format(keep["name"]))
    clan = await db.get_clan(int(keep["clan_id"]))
    landed = {r: v - int(lost.get(r, 0)) for r, v in res.items()
              if v - int(lost.get(r, 0)) > 0}
    clan_name = (dict(clan).get("name") if clan else None) or "без имени"
    if landed:
        got = res_text(landed)
        await notify(vk_from, "🐎 Караван с даром дошёл до крепости «{}»: братчина «{}» "
                              "приняла: {}.".format(keep["name"], clan_name, got))
        await notify_clan_members(int(keep["clan_id"]),
                                  "🎁 Гость привёз братчине дар: {} (в крепости «{}»).".format(
                                      got, keep["name"]))
    if lost:
        # Кладовая конечна (game.keep.clan_store_cap): что не влезло — возвращаем
        # тем же складом, что и излишек от переполненных амбаров у караванов.
        await db.apply_loot(vk_from, lost, kind="gift",
                            note="кладовая крепости полна — дар вернулся")
        await notify(vk_from, "🐎 Караван дошёл до крепости «{}», но кладовая там полна: "
                              "{} вернулось на твой склад.".format(
                                  keep["name"], res_text(lost)))
