import random
from math import ceil

import db
from game import worldmap
from game.units import ru_name

# Числа набегов и лагерей живут в game.balance — править их нужно там.
# Здесь они берутся в работу: имена остаются доступны и по старому пути
# (game.raids.VICTORY_TROOP_SHARE), поэтому тесты и экраны не пришлось переписывать.
from game.balance import (
    RAID_CHECK_INTERVAL_SEC, RAID_SPAWN_CHANCE_PER_CHECK, RAID_RADIUS,
    MIN_PLAYER_AGE_HOURS, TRAVEL_BASE, TRAVEL_PER_DIST,
    DEFEAT_LOOT_SHARE, DEFEAT_TROOP_SHARE, DEFEAT_TROOP_SHARE_CAP,
    VICTORY_TROOP_SHARE,
    MAX_CAMPS, CAMP_RAID_CHANCE_PER_CHECK, CAMP_RAID_DENSITY_EXTRA,
    CAMP_RAID_CHANCE_CAP, CAMP_GUARD_DIV, CAMP_MIN_GUARDS, CAMP_LOOT_GOLD_MULT,
    CAMP_LOOT_MIN_GOLD, CAMP_MELEE_SHARE, CAMP_RANGED_SHARE,
    CAMP_CAVALRY_SHARE, CAMP_HEALER_SHARE, CAMP_HEALER_MIN_POWER,
    CAMP_RANGED_MIN_POWER, CAMP_CAVALRY_MIN_POWER, CAMP_FLYING_MIN_POWER,
    # Реэкспорт ради совместимости: оборона стены считается в game/wall.py,
    # но старые имена пусть остаются доступными и через game.raids.
    CHASTOKOL_DEFENSE_PER_LEVEL, WALL_DEFENSE_PER_LEVEL,
)


def camp_raid_chance(density: int) -> float:
    """Шанс набега лагеря за один проход: гуще население вокруг — чаще набеги.

    За базу берётся 1 город в зоне (0.30), каждый дополнительный город
    добавляет CAMP_RAID_DENSITY_EXTRA, потолок — CAMP_RAID_CHANCE_CAP.
    """
    return min(CAMP_RAID_CHANCE_CAP,
               CAMP_RAID_CHANCE_PER_CHECK + CAMP_RAID_DENSITY_EXTRA * max(0, density - 1))


def roll_raid_power(building_levels_total: int) -> int:
    """Сила ватаги в шкале обороны (health × (1 + атака/10)).

    Калибровка под текущие статы юнитов: гарнизон ~1 мечник на уровень
    зданий (12.5 обороны) уверенно отбивает набег, пол-гарнизона —
    примерно в половине случаев. База невелика, чтобы совсем молодой
    город (5–10 уровней) не разорялся на пустом месте.
    """
    lo = 10 + 8 * building_levels_total
    hi = 30 + 14 * building_levels_total
    return random.randint(lo, hi)


def defense_power(army: dict, chastokol_level: int, artefact_defense: float = 1.0,
                  learned: set | None = None,
                  banner_defense: float = 1.0, hero_mult: dict | None = None) -> float:
    """Сила обороны — в той же шкале, что и сила атаки (боевая мера рати).

    База та же, что у нападения: урон рода плюс его живучесть
    (game.units.army_strength). Сверху — только то, что действительно
    оборону усиливает: оборонные науки (кроме «Крепостного дела» — оно ушло
    в прочность стены), стена, реликвии, знамёна. Раньше оборона мерилась
    другой мерой (здоровье + броня) и для того же войска выходила в 4–5 раз
    тяжелее атаки — зеркальные рати бились неравно.

    chastokol_level — уровень Стены: имя осталось старым, потому что так же
    называется код здания в базе.
    """
    from game.sciences import defense_multiplier, health_multiplier
    from game.units import army_strength
    from game.wall import wall_defense_mult
    power = army_strength(army, hero_mult=hero_mult)
    power *= health_multiplier(learned or set())
    power *= wall_defense_mult(chastokol_level)
    power *= defense_multiplier(learned or set())
    return round(power * artefact_defense * banner_defense)


async def city_attack(vk_id: int) -> dict:
    """Сила удара войска игрока — тем же расчётом, что и бой.

    Боевые рода дома (обоз, целители и жрецы в строй не встают), с науками,
    реликвиями, знамёнами, Двором волхвов, витязями и молитвой жрецов — ровно
    так собирает силу атакующего `resolve_pvp`. Экраны же показывали голую
    боевую меру без снаряжения, и число не сходилось с настоящим ударом.
    """
    from game import heroes as hero_mod
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.battle import caster_bonus_for, split_army
    from game.buildings import volkhvy_buffs
    from game.estates import attack_measure

    army = {s: c for s, c in (await db.get_army(vk_id)).items() if c > 0}
    combat, support = split_army(army)
    levels = await db.get_levels(vk_id)
    learned = await db.get_sciences(vk_id)
    arts = artefact_bonuses(await db.get_artefacts(vk_id))
    banners = banner_effects(await db.get_banners(vk_id))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    heroes = [h for h in await db.get_heroes(vk_id)
              if h["state"] == "home" and not h["dead"]
              and not ((h.get("wounded_until") or 0) > 0)]
    # Идут только те витязи, чей род реально есть в рати (как в походе).
    going = set(hero_mod.heroes_for_army(heroes, army))
    heroes = [h for h in heroes if h["code"] in going]

    power = attack_measure(combat, learned, artefact_attack=arts["attack"],
                           hero_mult=hero_mod.attack_mult(heroes))
    power *= banners["attack"]
    power *= 1 + caster_bonus_for(support.get("caster", 0),
                                  hero_mod.caster_mult(heroes))
    power *= (1 + vol["attack"]) * (1 + vol["health"])
    return {"power": round(power), "warriors": sum(army.values()),
            "combat": sum(combat.values()), "casters": support.get("caster", 0)}


async def city_defense(vk_id: int, x: int, y: int) -> dict:
    """Итоговая оборона города — тем же числом, каким меряется бой за него.

    Своё войско плюс все стоящие у города гарнизоны (чужая подмога тоже
    дерётся), с усилениями владельца: науки, кольчуги, знамя, Двор волхвов,
    витязи дома и стены. Ровно так собирает оборону `resolve_march`; экраны
    же показывали только своё войско и без снаряжения, поэтому «оборона» на
    них была в разы меньше настоящей.
    """
    from game import heroes as hero_mod
    from game.artefacts import artefact_bonuses
    from game.banners import banner_effects
    from game.battle import caster_bonus_for
    from game.buildings import volkhvy_buffs

    own = {s: c for s, c in (await db.get_army(vk_id)).items() if c > 0}
    combined = dict(own)
    help_armies = []
    # Без координат (игрок ещё не выбрал место) гарнизонов у города нет:
    # считаем только своё войско и не падаем на int(None).
    garrisons = (await db.get_garrisons_at(int(x), int(y))
                 if x is not None and y is not None else [])
    for g in garrisons:
        g_army = {s: c for s, c in (g.get("army") or {}).items() if c}
        if not g_army:
            continue
        owner = int(g.get("owner_vk_id") or 0)
        help_armies.append((owner, g_army))
        for slot, count in g_army.items():
            combined[slot] = combined.get(slot, 0) + count

    levels = await db.get_levels(vk_id)
    learned = await db.get_sciences(vk_id)
    arts = artefact_bonuses(await db.get_artefacts(vk_id))
    banners = banner_effects(await db.get_banners(vk_id))
    vol = volkhvy_buffs(levels.get("dvor_volkhvov", {}).get("level", 0))
    heroes = [h for h in await db.get_heroes(vk_id)
              if h["state"] == "home" and not h["dead"]
              and not ((h.get("wounded_until") or 0) > 0)]
    hero_def = hero_mod.defense_mult(heroes)
    hero_caster = hero_mod.caster_mult(heroes)
    # «Засека» — указ хозяина города: та же прибавка, что получает бой
    # (`game/resolve`, `game/sweepers`), стоит и в карточке обороны.
    from game import decrees as _decrees
    decree_def = _decrees.defense_mult(await _decrees.active(vk_id))

    def _power(army: dict) -> int:
        p = defense_power(army, levels.get("chastokol", {}).get("level", 0),
                          artefact_defense=arts["defense"],
                          learned=learned, hero_mult=hero_def)
        p *= decree_def
        p *= banners["defense"]
        p *= 1 + caster_bonus_for(army.get("caster", 0), hero_caster)
        p = (p + vol["armor"] * max(0, sum(army.values()))) * (1 + vol["health"])
        return round(p)

    own_warriors = sum(own.values())
    help_warriors = sum(sum(a.values()) for _, a in help_armies)
    return {
        "army": combined,
        "warriors": sum(combined.values()),
        "own_warriors": own_warriors,
        "help_warriors": help_warriors,
        "help_armies": help_armies,
        "power": _power(combined),
        "own_power": _power(own),
    }


def avg_attack(u) -> float:
    if u.attack is None:
        return 0
    return (u.attack[0] + u.attack[1]) / 2


def camp_guards(power: int) -> int:
    """Общая численность охраны лагеря: оборона ≈ power × 1.25."""
    return max(CAMP_MIN_GUARDS, round(power / CAMP_GUARD_DIV))


def camp_army(power: int) -> dict:
    """Составная рать лагеря ватаги: пехотинцы, стрелки, конница, ловчие.

    Роды появляются с ростом силы лагеря, общая численность равна
    camp_guards(power). Используется и в бою, и в разведке/шпионаже, чтобы
    игрок видел внятную армию, а не «30 пехотинцев».
    """
    total = camp_guards(power)
    healers = (max(1, round(total * CAMP_HEALER_SHARE))
               if power >= CAMP_HEALER_MIN_POWER else 0)
    rest = total - healers
    melee = max(3, int(rest * CAMP_MELEE_SHARE))
    rest -= melee
    army = {"melee": melee}
    if power >= CAMP_RANGED_MIN_POWER and rest > 0:
        ranged = min(rest, max(1, round(total * CAMP_RANGED_SHARE)))
        army["ranged"] = ranged
        rest -= ranged
    if power >= CAMP_CAVALRY_MIN_POWER and rest > 0:
        cavalry = min(rest, max(1, round(total * CAMP_CAVALRY_SHARE)))
        army["cavalry"] = cavalry
        rest -= cavalry
    if power >= CAMP_FLYING_MIN_POWER and rest > 0:
        army["flying"] = rest
        rest = 0
    if rest > 0:
        army["melee"] = army.get("melee", 0) + rest
    if healers:
        army["healer"] = healers
    return {k: v for k, v in army.items() if v > 0}


def camp_loot(power: int) -> dict:
    """Казённая добыча лагеря при разорении."""
    return {"gold": max(CAMP_LOOT_MIN_GOLD, round(power * CAMP_LOOT_GOLD_MULT))}


def resolve_raid(raid_power: float, defense: float) -> dict:
    won = defense >= raid_power
    if won:
        # Потери защитников зависят от накала боя: оборона, что в разы
        # сильнее ватаги, разбивает её почти без своих потерь, а равный
        # бой у стен стоит до VICTORY_TROOP_SHARE войска.
        pressure = min(1.0, raid_power / max(1.0, defense))
        troop_share = round(VICTORY_TROOP_SHARE * pressure, 4)
    else:
        # Прорыв: чем сильнее ватага подавила оборону, тем тяжелее потери
        # (до удвоенной доли при двойном перевесе).
        overrun = min(DEFEAT_TROOP_SHARE_CAP, max(1.0, raid_power / max(1.0, defense)))
        troop_share = round(DEFEAT_TROOP_SHARE * overrun, 4)
    return {
        "raid_power": round(raid_power),
        "defense": round(defense),
        "won": won,
        "loot_share": 0 if won else DEFEAT_LOOT_SHARE,
        "troop_share": troop_share,
    }


RES_LABELS = {
    "gold": "золото", "wood": "дерево", "grain": "еда",
    "stone": "камень", "iron": "железо", "silver": "серебро",
}


def _unit_items(d: dict, sign: str) -> list:
    """«пехота −3», «стрелки −1» — по пункту на род, как в карточке боя."""
    return ["{} {}{}".format(ru_name(c), sign, n) for c, n in d.items() if n]


def _res_items(d: dict, sign: str) -> list:
    """«золото −45», «дерево −20» — по пункту на ресурс."""
    return ["{} {}{}".format(RES_LABELS.get(r, r), sign, n)
            for r, n in d.items() if n]


def format_raid(report: dict, city_name: str, brief: bool = False) -> str:
    """Весть о набеге — тем же языком, что карточка боя.

    Строки о силах, потерях и разграбленном идут тем же порядком, что в карточке
    («Наша оборона: …», «⚔ Потери:» с пунктом на род), а не одной строкой через
    запятую с «Пехота − 18»: в строку всё это уезжало вправо и на телефоне
    читалось кашей. Рода зовутся как в игре — «пехота», а не «Пехота».

    brief=True — короткая весть для уведомления: исход, потери и разграбленное.
    Вышедшие лекарями и совет «Строй Стену» остаются полному отчёту — он ложится
    в «Вести», и оттуда его читают целиком.
    """
    from game.battle_report import losses_total
    from game.textfmt import headed

    losses = report.get("losses") or {}
    saved = report.get("saved") or {}
    loot = report.get("loot") or {}
    forces = "Наша оборона: {} · ватага: {}".format(ceil(report["defense"]),
                                                ceil(report["raid_power"]))
    if report["won"]:
        lines = [f"🛡 Нападение на «{city_name}» отбито!", forces]
        if saved and not brief:
            lines.append("⚔ Выбыло из строя: {}".format(losses_total(losses, saved)))
        if losses:
            lines += headed("⚔ Потери:", _unit_items(losses, "−")).splitlines()
        elif not saved:
            lines.append("🛡 Отбились без потерь.")
        if saved and not brief:
            lines += headed("💚 Лекари вернули в строй:", _unit_items(saved, "+")).splitlines()
    else:
        lines = [f"🔥 «{city_name}» не устоял!", forces]
        if saved and not brief:
            lines.append("⚔ Выбыло из строя: {}".format(losses_total(losses, saved)))
        if losses:
            lines += headed("⚔ Потери:", _unit_items(losses, "−")).splitlines()
        elif saved:
            lines.append("⚔ Никто не погиб.")
        if saved and not brief:
            lines += headed("💚 Лекари вернули в строй:", _unit_items(saved, "+")).splitlines()
        if loot:
            lines += headed("📦 Разграблено:", _res_items(loot, "−")).splitlines()
        else:
            lines.append("📦 Разграблено: ~{}% казны.".format(int(report['loot_share'] * 100)))
    return "\n".join(lines)


def format_estate_loss(estate: dict) -> str:
    """Весть о разорённой даче: имя, клетка и вернувшийся гарнизон.

    Раньше игрок читал безымянное «одно из твоих внешних владений» и не мог
    понять, что именно пропало и куда делось войско. Теперь весть называет
    владение и клетку, а гарнизон честно возвращается домой.
    """
    from game.estates import TYPE_BY_CODE

    estate = estate or {}
    typ = TYPE_BY_CODE.get(estate.get("type"))
    title = typ.title if typ else "Владение"
    lines = ["🏞 Владение «{}» ({}, {}) разорено ватагой.".format(
        title, estate.get("x"), estate.get("y"))]
    returned = {slot: count for slot, count in
                (estate.get("returned_army") or {}).items() if count}
    if returned:
        lines.append("Гарнизон вернулся домой: " + ", ".join(
            "{} ×{}".format(ru_name(slot), count) for slot, count in returned.items()))
    return "\n".join(lines)


async def raid_candidates(ox: int, oy: int) -> list:
    """Города в радиусе RAID_RADIUS от точки, доступные для набега."""
    from game.scrolls import is_active as scroll_active
    candidates = []
    for vk_id in await db.get_players_ids(MIN_PLAYER_AGE_HOURS):
        player = dict(await db.get_player(vk_id))
        if not player or player.get("map_x") is None or player.get("map_y") is None:
            continue
        if await scroll_active(vk_id, "shield"):
            continue
        if worldmap.distance(ox, oy, player["map_x"], player["map_y"]) <= RAID_RADIUS:
            candidates.append((vk_id, player))
    return candidates
