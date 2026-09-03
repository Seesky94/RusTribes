import random

import db
from game import worldmap
from game.units import UNIT_BY_CODE

RAID_CHECK_INTERVAL_SEC = 600
# Ватага обустраивает лагерь в случайной точке и грабит только города
# в радиусе RAID_RADIUS от него; вероятность лагеря за один проход.
RAID_SPAWN_CHANCE_PER_CHECK = 0.085
RAID_RADIUS = 30
MIN_PLAYER_AGE_HOURS = 2
TRAVEL_BASE = 120
TRAVEL_PER_DIST = 25
DEFEAT_LOOT_SHARE = 0.15
DEFEAT_TROOP_SHARE = 0.15
VICTORY_TROOP_SHARE = 0.08
SILVER_TROPHY_CHANCE = 0.30

# Лагеря ватаг: постоянные точки на карте, которые можно найти разведкой
# и уничтожить войском. Пока лагерь жив, он регулярно шлёт набеги.
MAX_CAMPS = 3
CAMP_RAID_CHANCE_PER_CHECK = 0.15   # базовый шанс набега за проход (1 город в зоне)
CAMP_RAID_DENSITY_EXTRA = 0.075      # прибавка шанса за каждый дополнительный город в зоне
CAMP_RAID_CHANCE_CAP = 0.45          # потолок шанса набега за проход
CAMP_GUARD_DIV = 10          # охрана = power // 10 пехотинцев (минимум 5)
CAMP_LOOT_GOLD_MULT = 1.5    # золото в казне лагеря = power × множитель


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
                  detinets_level: int = 0, learned: set | None = None) -> float:
    from game.sciences import defense_multiplier, health_multiplier
    power = 0.0
    for code, cnt in army.items():
        u = UNIT_BY_CODE.get(code)
        if u is None or cnt <= 0:
            continue
        # Атака почти не усиливает оборону (делитель 25): стеклянные пушки
        # (стрелки, наёмники) не должны быть лучшими защитниками.
        power += (u.health + u.defense) * cnt * (1 + avg_attack(u) / 25)
    power *= health_multiplier(learned or set())
    power *= (1 + 0.06 * chastokol_level)
    power *= (1 + 0.04 * detinets_level)
    power *= defense_multiplier(learned or set())
    return round(power * artefact_defense)


def avg_attack(u) -> float:
    if u.attack is None:
        return 0
    return (u.attack[0] + u.attack[1]) / 2


def camp_guards(power: int) -> int:
    """Общая численность охраны лагеря: оборона ≈ power × 1.25."""
    return max(5, round(power / CAMP_GUARD_DIV))


def camp_army(power: int) -> dict:
    """Составная рать лагеря ватаги: пехотинцы, стрелки, конница, ловчие.

    Роды появляются с ростом силы лагеря, общая численность равна
    camp_guards(power). Используется и в бою, и в разведке/шпионаже, чтобы
    игрок видел внятную армию, а не «30 пехотинцев».
    """
    total = camp_guards(power)
    healers = max(1, round(total * 0.05)) if power >= 500 else 0
    rest = total - healers
    melee = max(3, int(rest * 0.55))
    rest -= melee
    army = {"melee": melee}
    if power >= 60 and rest > 0:
        ranged = min(rest, max(1, round(total * 0.25)))
        army["ranged"] = ranged
        rest -= ranged
    if power >= 120 and rest > 0:
        cavalry = min(rest, max(1, round(total * 0.15)))
        army["cavalry"] = cavalry
        rest -= cavalry
    if power >= 250 and rest > 0:
        army["flying"] = rest
        rest = 0
    if rest > 0:
        army["melee"] = army.get("melee", 0) + rest
    if healers:
        army["healer"] = healers
    return {k: v for k, v in army.items() if v > 0}


def camp_loot(power: int) -> dict:
    """Казённая добыча лагеря при разорении."""
    return {"gold": max(200, round(power * CAMP_LOOT_GOLD_MULT))}


def resolve_raid(raid_power: float, defense: float) -> dict:
    won = defense >= raid_power
    return {
        "raid_power": round(raid_power),
        "defense": round(defense),
        "won": won,
        "loot_share": 0 if won else DEFEAT_LOOT_SHARE,
        "troop_share": VICTORY_TROOP_SHARE if won else DEFEAT_TROOP_SHARE,
        "silver_trophy": bool(won and random.random() < SILVER_TROPHY_CHANCE),
    }


def format_raid(report: dict, city_name: str) -> str:
    if report["won"]:
        lines = [
            f"🛡 Нападение на «{city_name}» отбито!",
            f"  Наши: {report['defense']} против ватаги {report['raid_power']}.",
        ]
        if report["silver_trophy"]:
            lines.append("  💠 В догонку враги обронили серебро (+1).")
        if report["troop_share"] > 0:
            lines.append(f"  Раненых немного (~{int(report['troop_share'] * 100)}% войска).")
    else:
        lines = [
            f"🔥 «{city_name}» не устоял!",
            f"  Ватага {report['raid_power']} смяла оборону {report['defense']}.",
            f"  Разграблено ~{int(report['loot_share'] * 100)}% казны, потеряно ~{int(report['troop_share'] * 100)}% войска.",
            "  Строй Частокол и держи больше войска дома.",
        ]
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
