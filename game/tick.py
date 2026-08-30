import time

import config
import db
from game import quests as quest_mod
from game.artefacts import artefact_bonuses
from game.buildings import BUILDING_BY_CODE, prod_for, storage_cap
from game.kurgans import TIERS, resolve_expedition
from game.sciences import prod_multiplier, SCIENCES
from game.season import resource_multiplier
from game.worldmap import biome_bonus
from game.scrolls import harvest_mult
from game.units import UNIT_BY_CODE

MAX_OFFLINE_HOURS = 12
CAPPED_RESOURCES = ("gold", "wood", "grain", "stone", "iron")
OBEREG_BONUS = 0.02


def population_capacity(levels: dict) -> int:
    """Сколько жителей вмещают избы: посад, дворы и стены городища."""
    izby = levels.get("izby", {}).get("level", 0)
    gorodishe = levels.get("gorodishe", {}).get("level", 0)
    per_house = BUILDING_BY_CODE["izby"].prod_per_level
    return config.POPULATION_BASE + int(izby * per_house) + gorodishe * config.POPULATION_GORODISHE_BONUS


def population(levels: dict, debt: int = 0) -> int:
    """Жители городища: посад, дворы изб и стены городища.

    Угнанные в полон (population_debt) временно не работают и не едят,
    но постепенно возвращаются.
    """
    return max(5, population_capacity(levels) - max(0, debt))


def pop_food_per_hour(levels: dict, debt: int = 0) -> float:
    """Еда на пропитание населения в час."""
    return round(population(levels, debt) * config.POP_FOOD_PER_HOUR, 1)


def tax_gold_per_hour(levels: dict, debt: int = 0) -> float:
    """Оброк с населения + дань княжеского двора."""
    gorodishe = levels.get("gorodishe", {}).get("level", 0)
    return population(levels, debt) * 0.02 * (1 + 0.1 * gorodishe) + gorodishe * 1.0


def science_per_hour(levels: dict, learned: set | None = None) -> float:
    from game.sciences import science_rate_multiplier

    gorodishe = levels.get("gorodishe", {}).get("level", 0)
    return gorodishe * config.SCIENCE_GORODISHE_BASE * science_rate_multiplier(learned or set())


async def artefact_prod_mult(vk_id: int) -> float:
    artefacts = await db.get_artefacts(vk_id)
    return artefact_bonuses(artefacts)["prod"]


def production_per_hour(
    levels: dict, nation: str, learned: set | None = None, artefact_mult: float = 1.0
) -> dict:
    learned = learned or set()
    out = {}
    for code, data in levels.items():
        b = BUILDING_BY_CODE[code]
        p = prod_for(b, data["level"], nation)
        if p > 0:
            p *= prod_multiplier(b.prod_resource, learned)
            p *= artefact_mult
            p *= resource_multiplier(b.prod_resource)
            out[b.prod_resource] = round(out.get(b.prod_resource, 0) + p, 1)
    return out


def upkeep_per_hour(army: dict) -> dict:
    out = {}
    for code, count in army.items():
        if count <= 0:
            continue
        u = UNIT_BY_CODE.get(code)
        if u is None:
            continue
        for r, v in u.salary.items():
            out[r] = round(out.get(r, 0) + v * count, 2)
    return out


async def collect(player):
    """Ленивый тик: стройки, добыча, жалование. Возвращает (игрок, события dict)."""
    vk_id = player["vk_id"]
    nation = player["nation"]
    now = int(time.time())

    done_builds = await db.finish_constructions(vk_id, now)
    levels = await db.get_levels(vk_id)

    res = {k: player[k] for k in CAPPED_RESOURCES}
    res["silver"] = player["silver"]

    # Дробные остатки от предыдущих тиков — чтобы добыча меньше 1 единицы
    # за короткий тик не терялась на int().
    import json as _json
    frac = {}
    try:
        frac = _json.loads(player["res_frac"] or "{}")
    except Exception:
        frac = {}
    for k in CAPPED_RESOURCES:
        res[k] += float(frac.get(k, 0) or 0)

    last_tick = player["last_tick"] or now
    delta_h = min((now - last_tick) / 3600.0, MAX_OFFLINE_HOURS)

    if delta_h > 0:
        cap = storage_cap(levels.get("kleti", {}).get("level", 0))
        army = await db.get_army(vk_id)
        salary = upkeep_per_hour(army)
        learned = await db.get_sciences(vk_id)
        amult = await artefact_prod_mult(vk_id)
        smult = await harvest_mult(vk_id)
        estates = await db.get_estates(vk_id)
        from game.estates import estate_income

        for r, per_hour in estate_income(estates).items():
            mult = (
                prod_multiplier(r, learned)
                * amult
                * smult
                * resource_multiplier(r)
                * biome_bonus(r, player["map_y"] or 100)
            )
            if r in CAPPED_RESOURCES:
                res[r] = min(res[r] + per_hour * delta_h * mult, cap)
            else:
                res[r] = res.get(r, 0) + per_hour * delta_h

        for code, data in levels.items():
            b = BUILDING_BY_CODE[code]
            gain = prod_for(b, data["level"], nation) * delta_h
            if gain <= 0:
                continue
            r = b.prod_resource
            if r in CAPPED_RESOURCES:
                gain *= prod_multiplier(r, learned)
                gain *= amult
                gain *= smult
                gain *= resource_multiplier(r)
                gain *= biome_bonus(r, player["map_y"] or 100)
                res[r] = min(res[r] + gain, cap)

        pop_gold = (
            tax_gold_per_hour(levels, player["population_debt"] or 0)
            * delta_h
            * prod_multiplier("gold", learned)
            * amult
            * smult
            * resource_multiplier("gold")
            * biome_bonus("gold", player["map_y"] or 100)
        )
        res["gold"] = min(res["gold"] + pop_gold, cap)

        sp_gain = science_per_hour(levels, learned) * delta_h
        if sp_gain > 0:
            await db.add_science_points(vk_id, sp_gain)

        # Угнанные в полон жители постепенно возвращаются (~2 человека в час).
        if (player["population_debt"] or 0) > 0 and delta_h > 0:
            await db.add_population_debt(vk_id, -max(1, int(delta_h * 2)))

        for r, v in salary.items():
            res[r] = res.get(r, 0) - v * delta_h

        # Пропитание: население ест зерно; без запасов еда просто кончается.
        pop_food = pop_food_per_hour(levels, player["population_debt"] or 0) * delta_h
        if pop_food > 0:
            res["grain"] = max(0, res.get("grain", 0) - pop_food)

        # Жалование и прочие расходы не уходят в минус — войско не дезертирует.
        for r in res:
            res[r] = max(0, res[r])

        save = dict(res)
        for k in CAPPED_RESOURCES:
            save[k] = int(save[k])
            new_frac = res[k] - int(res[k])
            if new_frac > 0:
                frac[k] = round(new_frac, 4)
            else:
                frac.pop(k, None)
        save["silver"] = round(save["silver"], 2)
        await db.save_resources(vk_id, save, frac=frac)

    done_research = await db.finish_researches_due(now, vk_id)

    exp_report = None
    exp_done = await db.finish_expeditions_due(now, vk_id)
    for done in exp_done:
        tier_cfg = next(t for t in TIERS if t.tier == done["tier"])
        sent_army = done.get("army") or {}
        exp_report = resolve_expedition(tier_cfg, sent_army, levels["kleti"]["level"])
        # Лекари в отряде возвращают раненых из потерь.
        from game.battle import apply_wounds
        final_losses, saved = apply_wounds(exp_report.get("losses", {}), sent_army)
        exp_report["losses"] = final_losses
        if saved:
            exp_report["saved"] = saved
        # Войско было списано при отправке. Возвращаем выживших именно из
        # отправленного состава, а не заменяем ими армию города.
        returned = dict(sent_army)
        for slot, lost in exp_report.get("losses", {}).items():
            returned[slot] = max(0, returned.get(slot, 0) - lost)
        await db.return_expedition_army(vk_id, sent_army, exp_report.get("losses", {}))
        fresh_p = await db.apply_expedition_rewards(vk_id, exp_report)

    levels = await db.get_levels(vk_id)
    army_now = await db.get_army(vk_id)
    sciences_now = await db.get_sciences(vk_id)
    estates_count = len(await db.get_estates(vk_id))
    player_now = await db.get_player(vk_id)
    if player_now is None:
        # Игрок удалён между вызовами — тик нечего крутить.
        return None, {}
    exped_done_cnt = player_now["expeditions_done"] or 0
    new_step, quests_completed = await quest_mod.advance(
        player_now, levels, army_now, sciences_now,
        estates_count, exped_done_cnt,
    )

    from game import achievements as ach_mod
    from game.ranks import compute_rating

    stats = {
        "wins": player_now["wins"] or 0,
        "expeditions": exped_done_cnt,
        "artefacts": await db.get_artefacts(vk_id),
        "clan_id": None,
        "rating": compute_rating(player_now, levels, sciences_now),
    }
    member_clan = await db.get_member_clan(vk_id)
    stats["clan_id"] = member_clan["id"] if member_clan else None
    have = await db.get_achievements(vk_id)
    achievements_earned = []
    for a in ach_mod.ACHIEVEMENTS:
        if a["code"] in have:
            continue
        if a["check"](stats, player_now, levels, army_now, sciences_now, estates_count):
            if await db.grant_achievement(vk_id, a["code"]):
                achievements_earned.append(a["title"])

    fresh = await db.get_player(vk_id)
    return fresh, {
        "builds": done_builds,
        "research": [code for _, code in done_research],
        "expedition": exp_report,
        "nation": nation,
        "quests": quests_completed,
        "achievements": achievements_earned,
    }