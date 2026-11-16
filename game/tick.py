import time

import config
import db
from game import loyalty
from game import quests as quest_mod
from game.artefacts import artefact_bonuses
from game.balance import LOYALTY_SAFE
from game.buildings import BUILDING_BY_CODE, building_output, city_storage_cap
from game.kurgans import TIERS, resolve_expedition
from game.sciences import prod_multiplier
from game.season import resource_multiplier
from game.worldmap import biome_bonus
from game.scrolls import harvest_mult
from game.textfmt import gold
from game.units import UNIT_BY_CODE

MAX_OFFLINE_HOURS = 12
CAPPED_RESOURCES = ("gold", "wood", "grain", "stone", "iron")


def _trade_due(frac: dict, trade: dict, delta_h: float) -> dict:
    """Сколько добра торговый двор крепости отдаёт казне за этот тик.

    Доли копятся в том же запасе дробных остатков, что и добыча города
    (`res_frac`): тик случается на каждом действии игрока, и без переноса
    пошлина меньше единицы терялась бы на int() почти целиком. Считает по
    участнику: торгует тот, кто играет, — большая братчина собирает больше.
    """
    carry = frac.get("trade")
    carry = dict(carry) if isinstance(carry, dict) else {}
    out = {}
    for res, per_hour in (trade or {}).items():
        amount = float(carry.get(res, 0) or 0) + float(per_hour) * delta_h
        whole = int(amount)
        carry[res] = round(amount - whole, 4)
        if whole > 0:
            out[res] = whole
    frac["trade"] = carry
    return out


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
    """Еда, которую выращивает население: пропитание армии.

    Базовая доля на жителя умножается на уровни Мельницы и Пашен (цель —
    растущее население прокормило растущее войско).
    """
    melnica = levels.get("melnica", {}).get("level", 0)
    pashni = levels.get("pashni", {}).get("level", 0)
    mult = (1.0 + melnica * config.POP_FOOD_MELNICA_BONUS)
    mult *= (1.0 + pashni * config.POP_FOOD_PASHNI_BONUS)
    return round(population(levels, debt) * config.POP_FOOD_PER_HOUR * mult, 1)


def tax_gold_per_hour(levels: dict, debt: int = 0) -> float:
    """Оброк с населения + дань княжеского двора."""
    gorodishe = levels.get("gorodishe", {}).get("level", 0)
    rate = config.TAX_BASE_RATE * (1 + config.TAX_GORODISHE_MULT * gorodishe)
    return population(levels, debt) * rate + gorodishe * config.TAX_GORODISHE_FLAT


def science_per_hour(levels: dict, learned: set | None = None) -> float:
    from game.sciences import science_rate_multiplier

    gorodishe = levels.get("gorodishe", {}).get("level", 0)
    kapishche = levels.get("kapishche", {}).get("level", 0)
    base = gorodishe * config.SCIENCE_GORODISHE_BASE + kapishche * config.SCIENCE_KAPISHCHE_BASE
    return base * science_rate_multiplier(learned or set())


async def artefact_prod_mult(vk_id: int) -> float:
    artefacts = await db.get_artefacts(vk_id)
    return artefact_bonuses(artefacts)["prod"]


def production_per_hour(
    levels: dict, nation: str, learned: set | None = None, artefact_mult: float = 1.0,
    scroll_mult: float = 1.0, banner_mult: float = 1.0, decree_mult: float = 1.0,
    biome_y: int | None = None, estates: dict | None = None,
) -> dict:
    """Почасовой приход в точности как его начисляет тик.

    Считает здания, еду населения и владения, умножая на науки, артефакты,
    свитки, знамёна, указы, сезон и биом — чтобы экран профиля не расходился
    с тем, что реально капает в казну.
    """
    learned = learned or set()
    out = {}
    population_now = population(levels)
    for code, data in levels.items():
        b = BUILDING_BY_CODE[code]
        p = building_output(b, data["level"], nation, population_now)
        if p > 0:
            p *= prod_multiplier(b.prod_resource, learned)
            p *= artefact_mult
            p *= scroll_mult
            p *= decree_mult
            p *= banner_mult
            p *= resource_multiplier(b.prod_resource)
            if biome_y is not None:
                p *= biome_bonus(b.prod_resource, biome_y)
            out[b.prod_resource] = round(out.get(b.prod_resource, 0) + p, 1)
    # Население выращивает зерно сами (пропитание армии), Мельница усиливает.
    pf = pop_food_per_hour(levels)
    if pf > 0:
        m = (prod_multiplier("grain", learned) * artefact_mult * scroll_mult
             * decree_mult * banner_mult * resource_multiplier("grain"))
        if biome_y is not None:
            m *= biome_bonus("grain", biome_y)
        out["grain"] = round(out.get("grain", 0) + pf * m, 1)
    for r, per_hour in (estates or {}).items():
        m = (prod_multiplier(r, learned) * artefact_mult * scroll_mult
             * decree_mult * banner_mult * resource_multiplier(r))
        if biome_y is not None:
            m *= biome_bonus(r, biome_y)
        out[r] = round(out.get(r, 0) + per_hour * m, 1)
    return out


def upkeep_per_hour(army: dict, learned: set | None = None) -> dict:
    """Жалование войска за час. «Урочное дело» платит меньше — доля в balance."""
    from game.sciences import upkeep_multiplier

    out = {}
    mult = upkeep_multiplier(set(learned or ()))
    for code, count in army.items():
        if count <= 0:
            continue
        u = UNIT_BY_CODE.get(code)
        if u is None:
            continue
        for r, v in u.salary.items():
            out[r] = round(out.get(r, 0) + v * count, 2)
    if mult != 1.0:
        out = {r: round(v * mult, 2) for r, v in out.items()}
    return out


def outside_upkeep_per_hour(army: dict, learned: set | None = None) -> dict:
    """Жалование рати вне города: половина — и золота, и еды.

    Рать в походе, гарнизоне или караване стоит вне города, но не даром: она
    ест и получает половину того, что стоила бы дома (`game/balance`). Считается
    тем же счётом, что и домашнее жалование, — вместе они и есть расход игрока.
    """
    from game.balance import OUTSIDE_UPKEEP_SHARE

    return {r: round(v * OUTSIDE_UPKEEP_SHARE, 2)
            for r, v in upkeep_per_hour(army, learned).items()}


def deserters_by_slot(counts: dict, quota: int) -> dict:
    """Кому уходить: квота разложена по родам пропорционально их числу.

    Уходят только целые воины, а квота приходит от верности рати
    (`game/loyalty`): там же копится и доля недобранного воина, поэтому
    малая рать не тает мгновенно, а большая не остаётся вовсе без потерь.
    """
    total = sum(c for c in counts.values() if c > 0)
    quota = min(int(quota), total)
    if total <= 0 or quota <= 0:
        return {}
    shares = {code: quota * count / total
              for code, count in counts.items() if count > 0}
    out = {code: int(v) for code, v in shares.items()}
    # Остаток округления — тем, у кого дробная часть больше: уходит ровно quota.
    left = quota - sum(out.values())
    if left > 0:
        order = sorted(shares, key=lambda c: (shares[c] - int(shares[c]), counts[c]),
                       reverse=True)
        for code in order[:left]:
            out[code] += 1
    return {code: n for code, n in out.items() if n}


def take_units(pool: dict, wanted: dict) -> dict:
    """Снимает с рати сколько получится: не больше, чем в ней есть."""
    taken = {}
    for code, need in wanted.items():
        have = int(pool.get(code, 0) or 0)
        n = min(have, int(need))
        if n > 0:
            pool[code] = have - n
            taken[code] = n
    return taken


def desertion_text(taken: dict, unpaid: float = 0.0,
                   loyalty: float | None = None) -> str:
    """Весть об уходе рати — одна на все пути: и в чат, и в «Вести».

    Называет и то, чего жалованию не хватило, и верность рати: без первого
    игрок видит уход и не знает, сколько золота до него не дотянуло, а без
    второго — не знает меры, из которой уход вышел и которой можно вернуть
    рать (заплатил — верность растёт, и уход прекращается).
    """
    from game.units import ru_name

    who = ", ".join("{} ×{}".format(ru_name(code).capitalize(), n)
                    for code, n in taken.items())
    if unpaid >= 1:
        head = "⚠ Рать расходится: жалованию не хватило {}".format(
            gold(int(round(unpaid))))
    else:
        # Рать уходит и с полной выплатой: покуда верность не вернулась,
        # успокоить её одной платой нечем.
        head = "⚠ Рать расходится"
    if loyalty is not None:
        head += ". Верность рати: {}".format(int(loyalty))
    return "{}. Ушло: {}.".format(head, who)


async def _desert(vk_id: int, home: dict, garrisons: list, quota: int) -> dict:
    """Уводит дезертиров: сперва из города, остаток — из гарнизонов.

    Город и гарнизоны — единственная рать, что стоит на месте; идущие походы
    и караваны не трогаем: рать в пути вернётся своим сроком, а запись похода
    держат другие, и лезть в неё на ходу — ссора с ними. Из города снимаем
    прибавкой (`add_army_multi` со знаком минус), чтобы найм, доехавший в тот
    же тик, не потерялся на перезаписи.
    """
    pools = {code: int(c or 0) for code, c in (home or {}).items()}
    for g in garrisons:
        for code, count in (g.get("army") or {}).items():
            pools[code] = pools.get(code, 0) + int(count or 0)
    wanted = deserters_by_slot(pools, quota)
    if not wanted:
        return {}
    left_home = {code: int(c or 0) for code, c in (home or {}).items()}
    taken = take_units(left_home, wanted)
    if taken:
        await db.add_army_multi(vk_id, {code: -n for code, n in taken.items()})
    rest = {code: need - taken.get(code, 0) for code, need in wanted.items()}
    rest = {code: need for code, need in rest.items() if need > 0}
    for g in garrisons:
        if not rest:
            break
        army = {code: int(c or 0) for code, c in (g.get("army") or {}).items()}
        got = take_units(army, rest)
        if not got:
            continue
        for code, n in got.items():
            taken[code] = taken.get(code, 0) + n
            rest[code] -= n
        rest = {code: need for code, need in rest.items() if need > 0}
        # Опустевшую строку гарнизона оставляем — как после боя (game/outcome).
        await db.update_garrison_army(g["id"], army)
    return taken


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
    # Серебро тоже копим без потерь: младшие варницы дают < 1 серебра/ч, и на
    # коротких тиках доля иначе терялась бы на округлении.
    res["silver"] += float(frac.get("silver", 0) or 0)

    last_tick = player["last_tick"] or now
    delta_h = min((now - last_tick) / 3600.0, MAX_OFFLINE_HOURS)
    # Уход рати по недоплате: собирается здесь, весть о нём — у вызывающих
    # (screens/router для чата, game/sweepers для «Вестей»). Верность рати —
    # та же мера недоплаты, от которой уход и идёт (`game/loyalty`).
    deserted = {}
    unpaid_gold = 0.0
    deserted_loyalty = None
    loyalty_before = loyalty.from_player(player)
    loyalty_now = loyalty_before

    if delta_h > 0:
        learned = await db.get_sciences(vk_id)
        from game.sciences import population_recovery_multiplier
        from game.banners import banner_effects as _banner_eff
        beff = _banner_eff(await db.get_banners(vk_id))
        # Вместимость — тем же расчётом, что видит игрок: со «Житницей».
        cap = city_storage_cap(levels, learned)
        # Жители города: от них зависит выручка Торговых рядов (см. buildings).
        population_now = population(levels, player["population_debt"] or 0)
        army = await db.get_army(vk_id)
        salary = upkeep_per_hour(army, learned)
        # Рать вне города — походы, экспедиции, гарнизоны, караваны и сборы —
        # тоже ест и получает жалование, только половину: она стоит вне города.
        outside_salary = outside_upkeep_per_hour(await db.get_army_busy(vk_id),
                                                 learned)
        amult = await artefact_prod_mult(vk_id)
        from game import decrees as _decrees
        # «Чистый оброк» входит в тот же множитель, что и свиток урожая: он
        # поднимает всю добычу, оброк и доход владений — как и нарисовано
        # в экране профиля (`production_per_hour` знает его отдельным числом).
        smult = await harvest_mult(vk_id) * _decrees.prod_mult(await _decrees.active(vk_id))
        estates = await db.get_estates(vk_id)
        from game.estates import estate_income
        # Варница без своего гарнизона даёт половину — доход считаем по тем же
        # клеткам, где стоят наши рати, а не по одному факту владения.
        garrisons = await db.get_own_garrisons(vk_id)
        own_cells = {(g.get("x"), g.get("y")) for g in garrisons}

        for r, per_hour in estate_income(estates, garrison_cells=own_cells).items():
            mult = (
                prod_multiplier(r, learned)
                * amult
                * smult
                * beff["production"]
                * resource_multiplier(r)
                * biome_bonus(r, player["map_y"] or 100)
            )
            if r in CAPPED_RESOURCES:
                res[r] = min(res[r] + per_hour * delta_h * mult, cap)
            else:
                # Серебро варниц копится без потолка амбаров, но с теми же
                # множителями, что и на экране (Солеварение, артефакты,
                # свитки, знамёна) — раньше капала голая база, и профиль
                # показывал больше, чем реально приходило.
                res[r] = res.get(r, 0) + per_hour * delta_h * mult

        for code, data in levels.items():
            # Битый ряд здания (код убран/переименован в игре) не должен
            # ронять тик и замораживать фоновые задачи игрока.
            b = BUILDING_BY_CODE.get(code)
            if b is None:
                continue
            gain = building_output(b, data["level"], nation, population_now) * delta_h
            if gain <= 0:
                continue
            r = b.prod_resource
            if r in CAPPED_RESOURCES:
                gain *= prod_multiplier(r, learned)
                gain *= amult
                gain *= smult
                gain *= beff["production"]
                gain *= resource_multiplier(r)
                gain *= biome_bonus(r, player["map_y"] or 100)
                res[r] = min(res[r] + gain, cap)
            elif r == "silver":
                # Варницы-здания: серебро копится без потолка амбаров.
                # Усиливается наукой «Солеварение», артефактами, свитками
                # и знамёнами — теми же множителями, что видит игрок.
                gain *= prod_multiplier("silver", learned) * amult
                res[r] = res.get(r, 0) + gain * smult * beff["production"]

        pop_gold = (
            tax_gold_per_hour(levels, player["population_debt"] or 0)
            * delta_h
            * prod_multiplier("gold", learned)
            * amult
            * smult
            * beff["production"]
            * resource_multiplier("gold")
            * biome_bonus("gold", player["map_y"] or 100)
        )
        res["gold"] = min(res["gold"] + pop_gold, cap)

        # Население само выращивает зерно — так растущая армия находит пропитание.
        pop_food = pop_food_per_hour(levels, player["population_debt"] or 0)
        if pop_food > 0:
            grain_gain = (
                pop_food * delta_h
                * prod_multiplier("grain", learned)
                * amult
                * smult
                * beff["production"]
                * resource_multiplier("grain")
                * biome_bonus("grain", player["map_y"] or 100)
            )
            res["grain"] = min(res["grain"] + grain_gain, cap)

        # Крепость братчины — одна заявка на тик: и наука всей братчине
        # (прибавка от «Книжной палаты»), и пошлина торгового двора в казну.
        keep_bon = await db.keep_bonuses(vk_id)
        sp_gain = science_per_hour(levels, learned) * delta_h * beff["science"]
        if sp_gain > 0:
            sp_gain *= 1 + keep_bon["science"]
            await db.add_science_points(vk_id, sp_gain)
        trade = _trade_due(frac, keep_bon.get("trade") or {}, delta_h)
        if trade and keep_bon.get("clan_id"):
            # Кладовая конечна: что не влезло в сундуки братчины — того она
            # не получила (потолок считает сам db.clan_receive).
            await db.clan_receive(int(keep_bon["clan_id"]), trade)

        # Угнанные в полон жители постепенно возвращаются (config.POP_RECOVERY_PER_HOUR
        # в час; «Скотоводство» ускоряет восстановление в полтора раза).
        # Считаем по часам, а не по тикам: тик случается на каждом действии
        # игрока, и прежнее «не меньше одного за тик» возвращало полон в
        # десятки раз быстрее обещанного. Доли копим в том же запасе, что и
        # дробные ресурсы.
        if (player["population_debt"] or 0) > 0 and delta_h > 0:
            rate = config.POP_RECOVERY_PER_HOUR * population_recovery_multiplier(learned)
            carried = float(frac.get("pop", 0) or 0) + delta_h * rate
            back = int(carried)
            frac["pop"] = round(carried - back, 4)
            if back > 0:
                await db.add_population_debt(vk_id, -back)

        # Жалование золотом: сколько было нужно и сколько нашлось в казне.
        # Недоплата — не повод закрыть на неё глаза: она снимает верность рати,
        # а ниже безопасной черты рать расходится (`game/loyalty`).
        due_gold = (salary.get("gold", 0.0) + outside_salary.get("gold", 0.0)) * delta_h
        unpaid_gold = round(due_gold - min(due_gold, max(0.0, res.get("gold", 0.0))), 4)

        for r, v in salary.items():
            res[r] = res.get(r, 0) - v * delta_h
        # Вне города — половина того же: и еда, и золото (game/balance).
        for r, v in outside_salary.items():
            res[r] = res.get(r, 0) - v * delta_h

        # Еда и прочее добро в минус не уходят: чего не хватило — того нет.
        for r in res:
            res[r] = max(0, res[r])

        # Верность рати: недоплата её снимает, выплата возвращает. Уход идёт не
        # от сегодняшнего недобора, а от самой верности: заплатили — она
        # растёт, и уход прекращается, когда вернётся выше безопасной черты.
        unpaid_share = (unpaid_gold / due_gold) if due_gold > 0 else 0.0
        loyalty_now = loyalty.next_loyalty(loyalty_before, unpaid_share, delta_h)
        pools = {code: int(c or 0) for code, c in army.items()}
        for g in garrisons:
            for code, count in (g.get("army") or {}).items():
                pools[code] = pools.get(code, 0) + int(count or 0)
        units = sum(c for c in pools.values() if c > 0)
        worst_loyalty = min(loyalty_before, loyalty_now)
        if units > 0 and worst_loyalty < LOYALTY_SAFE:
            quota, frac["desert"] = loyalty.desertion_over(
                loyalty_before, loyalty_now, units, delta_h, frac.get("desert", 0))
            if quota > 0:
                deserted = await _desert(vk_id, army, garrisons, quota)
                # Мера, по которой ушло войско: самое низкое очко за этот час,
                # а не итог — весть об уходе рядом с «верность 78» читалась бы
                # насмешкой (см. `tick.desertion_text`).
                deserted_loyalty = round(worst_loyalty, 2)
        else:
            # Верность выше черты — недобранного воина держать не за что.
            frac.pop("desert", None)

        save = dict(res)
        for k in CAPPED_RESOURCES:
            save[k] = int(save[k])
            new_frac = res[k] - int(res[k])
            if new_frac > 0:
                frac[k] = round(new_frac, 4)
            else:
                frac.pop(k, None)
        # Серебро храним в БД целым, дробь — в res_frac (как у ресурсов),
        # чтобы профиль и траты видели целое число, а доли не терялись.
        save["silver"] = int(save["silver"])
        new_frac = res["silver"] - int(res["silver"])
        if new_frac > 0:
            frac["silver"] = round(new_frac, 4)
        else:
            frac.pop("silver", None)
        # В журнал — то, насколько изменился видимый игроку запас за этот тик:
        # добыча, потолок амбаров и жалование одним движением на ресурс.
        moves = {k: int(save[k]) - int(player[k] or 0) for k in save}
        moves = {k: v for k, v in moves.items() if v}
        await db.save_resources(vk_id, save, frac=frac, moves=moves, kind="tick",
                                loyalty=loyalty_now)

    done_research = await db.finish_researches_due(now, vk_id)

    exp_report = None
    exp_done = await db.finish_expeditions_due(now, vk_id)
    for done in exp_done:
        try:
            tier_cfg = next(t for t in TIERS if t.tier == done["tier"])
            sent_army = done.get("army") or {}
            # Знамя «Кладоискатель» усиливает и добычу из экспедиций.
            from game.banners import banner_effects as _exp_banner
            _carry_mult = _exp_banner(await db.get_banners(vk_id))["production"]
            exp_report = resolve_expedition(tier_cfg, sent_army, levels["kleti"]["level"],
                                            carry_mult=_carry_mult,
                                            learned=await db.get_sciences(vk_id))
            # Лекари в отряде возвращают раненых из потерь.
            from game.battle import apply_wounds
            final_losses, saved = apply_wounds(exp_report.get("losses", {}), sent_army)
            exp_report["losses"] = final_losses
            if saved:
                exp_report["saved"] = saved
            # Войско было списано при отправке. Потери считаем по отправленному
            # составу (не по городской рати!), а выжившие не телепортируются
            # домой: они идут обратным маршем с добычей в обозе. Склад и
            # десятина — по возвращении, как у похода и штурма орды.
            from game import outcome
            await outcome.apply_battle_outcome(exp_report.get("losses") or {},
                                               field=sent_army)
            await db.grant_expedition_finds(vk_id, exp_report)
            loot = dict(exp_report.get("resources") or {})
            if exp_report.get("silver"):
                loot["silver"] = int(exp_report["silver"])
            from game.resolve import _schedule_returns
            if done.get("x") is None or done.get("y") is None:
                # Старая запись без клетки: идти некуда — считаем, что отряд
                # уже дома, но теми же путями, что и дорога.
                exp_x = int(player["map_x"] if player.get("map_x") is not None else 100)
                exp_y = int(player["map_y"] if player.get("map_y") is not None else 100)
            else:
                exp_x, exp_y = int(done["x"]), int(done["y"])
            await _schedule_returns([(vk_id, sent_army)], exp_x, exp_y,
                                    loot_by_owner={vk_id: loot} if loot else None)
            # Курган разграблен по-настоящему: насыпь исчезает у ВСЕХ игроков.
            # Здесь, а не при отправке отряда — иначе второй игрок не успел бы
            # побороться за холм, пока первый ещё в пути.
            if done.get("x") is not None and done.get("y") is not None:
                try:
                    await db.delete_discoveries_at(int(done["x"]), int(done["y"]))
                except Exception as exc:
                    import logging
                    logging.getLogger("game").warning("discovery cleanup failed: %s", exc)
        except Exception as exc:
            # Экспедиция уже снята с очереди — при сбое рать возвращается
            # целиком, без добычи, но и без потерь.
            import logging
            logging.getLogger("game").exception("expedition resolve failed: %s", exc)
            await db.return_expedition_army(vk_id, done.get("army") or {}, {})
            if done.get("x") is not None and done.get("y") is not None:
                try:
                    await db.delete_discoveries_at(int(done["x"]), int(done["y"]))
                except Exception as exc:
                    import logging
                    logging.getLogger("game").warning("discovery cleanup failed: %s", exc)

    levels = await db.get_levels(vk_id)
    army_now = await db.get_army(vk_id)
    sciences_now = await db.get_sciences(vk_id)
    estates_now = await db.get_estates(vk_id)
    estates_count = len(estates_now)
    player_now = await db.get_player(vk_id)
    if player_now is None:
        # Игрок удалён между вызовами — тик нечего крутить.
        return None, {}
    exped_done_cnt = player_now["expeditions_done"] or 0
    scouts_done_cnt = dict(player_now).get("scouts_done") or 0
    new_step, quests_completed = await quest_mod.advance(
        player_now, levels, army_now, sciences_now,
        estates_count, exped_done_cnt, scouts_done_cnt,
    )

    from game import achievements as ach_mod

    # Успехи собирает один помощник — им же живут экраны достижений и знамён,
    # поэтому выданное здесь и показанное там не расходятся.
    stats = await ach_mod.gather_stats(player_now, levels, army_now, sciences_now, estates_now)
    have = await db.get_achievements(vk_id)
    achievements_earned = []
    for a in ach_mod.ACHIEVEMENTS:
        if a["code"] in have:
            continue
        if ach_mod.achievement_earned(a, stats, player_now, levels, army_now,
                                      sciences_now, estates_count):
            if await db.grant_achievement(vk_id, a["code"]):
                achievements_earned.append(a["title"])

    # Знамёна рати: те же статы, что у достижений. «Знамя Орды» (архикурган)
    # выдаётся отдельно за падение Архикургана и условий по статам не имеет.
    from game.banners import BANNERS as _BANNERS, banner_earned as _banner_earned
    have_banners = await db.get_banners(vk_id)
    banners_earned = []
    for b in _BANNERS:
        if b["code"] in have_banners or not b.get("stat"):
            continue
        if _banner_earned(b, stats, estates_count):
            if await db.grant_banner(vk_id, b["code"]):
                banners_earned.append(b["title"])

    # Именные витязи открываются подвигами: победами с родом в отряде, у
    # Микулы — общими победами, у Торвальда — боя́ми, где наёмники ударили
    # первыми (исход не важен). Метрику подвига знает сам конфиг витязя.
    from game import heroes as _hero_mod
    from game.heroes import HEROES as _HEROES
    have_heroes = {h["code"] for h in await db.get_heroes(vk_id)}
    win_battles = await db.get_win_battles(vk_id)
    deeds = await db.get_hero_deeds(vk_id)
    total_wins = player_now["wins"] or 0
    heroes_earned = []
    for h in _HEROES:
        if h["code"] in have_heroes:
            continue
        if _hero_mod.deed_earned(h, total_wins, win_battles, deeds):
            if await db.unlock_hero(vk_id, h["code"]):
                heroes_earned.append(h["title"])

    fresh = await db.get_player(vk_id)
    return fresh, {
        "builds": done_builds,
        "deserted": deserted,
        "deserted_gold": round(unpaid_gold, 1),
        "deserted_loyalty": deserted_loyalty,
        "loyalty": {"old": round(loyalty_before, 2), "new": round(loyalty_now, 2)},
        "research": [code for _, code in done_research],
        "expedition": exp_report,
        "nation": nation,
        "quests": quests_completed,
        "achievements": achievements_earned,
        "banners": banners_earned,
        "heroes": heroes_earned,
    }