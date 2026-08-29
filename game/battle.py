import random

from game.units import UNIT_BY_CODE

COMBAT_SLOTS = ("melee", "cavalry", "ranged", "flying", "unique", "mercenary")
SUPPORT_SLOTS = ("carrier", "healer", "caster")

BASE_CARRY = 350
CARRY_PER_CARRIER = 120

WIN_LOOT_SHARE = 0.20
LOSER_TROOP_SHARE = 0.25
WINNER_TROOP_SHARE = 0.12


def march_duration(dist: int) -> int:
    return 150 + dist * 50


def split_army(army: dict) -> tuple:
    """(боевые, поддержка) слоты."""
    combat = {c: n for c, n in army.items() if c in COMBAT_SLOTS and n > 0}
    support = {c: n for c, n in army.items() if c not in COMBAT_SLOTS and n > 0}
    return combat, support


def carry_capacity(marched: dict, carry_mult: float = 1.0) -> int:
    return int((BASE_CARRY + marched.get("carrier", 0) * CARRY_PER_CARRIER) * carry_mult)


def _roll_losses(army: dict, share: float) -> dict:
    out = {}
    for code, cnt in army.items():
        if cnt <= 0:
            continue
        lost = max(1, round(cnt * share)) if random.random() < 0.85 else 0
        if lost > 0:
            out[code] = min(cnt, lost)
    return out


COUNTERS = {
    "melee": {"cavalry": 0.85},
    "cavalry": {"ranged": 0.85},
    "ranged": {"melee": 0.85},
    "flying": {"ranged": 0.9},
}


def formation(army: dict) -> str:
    names = {"melee": "пехота", "cavalry": "конница", "ranged": "стрелки", "flying": "летуны"}
    return ", ".join(f"{names.get(k, k)} ×{v}" for k, v in army.items() if v > 0) or "нет войск"


def turn_battle(atk: dict, deff: dict, atk_power: float, def_power: float, turns: int = 3) -> dict:
    """Детерминированная пошаговая сводка: контр-типы меняют вклад сторон."""
    a = dict(atk)
    d = dict(deff)
    rows = []
    for turn in range(1, turns + 1):
        a_alive = sum(a.values())
        d_alive = sum(d.values())
        if not a_alive or not d_alive:
            break
        a_bonus = sum(min(a.get(src, 0), d.get(dst, 0)) for src, targets in COUNTERS.items() for dst, mult in targets.items()) * 0.03
        d_bonus = sum(min(d.get(src, 0), a.get(dst, 0)) for src, targets in COUNTERS.items() for dst, mult in targets.items()) * 0.03
        a_loss = max(1, round(d_alive * (def_power / max(atk_power + def_power, 1)) * 0.08 * (1 + d_bonus)))
        d_loss = max(1, round(a_alive * (atk_power / max(atk_power + def_power, 1)) * 0.08 * (1 + a_bonus)))
        for code in list(a):
            if a_loss <= 0: break
            lost = min(a[code], a_loss); a[code] -= lost; a_loss -= lost
        for code in list(d):
            if d_loss <= 0: break
            lost = min(d[code], d_loss); d[code] -= lost; d_loss -= lost
        rows.append({"turn": turn, "attackers": sum(a.values()), "defenders": sum(d.values()), "formation_a": formation(a), "formation_d": formation(d)})
    return {"turns": rows, "attackers_left": sum(a.values()), "defenders_left": sum(d.values())}


def resolve_pvp(
    atk_combat: dict,
    atk_support: dict,
    def_army: dict,
    chastokol_level: int,
    atk_learned: set | None = None,
    def_resources: dict | None = None,
    defender_alive: bool = True,
    atk_art_attack: float = 1.0,
    atk_art_carry: float = 1.0,
    def_art_defense: float = 1.0,
    def_detinets: int = 0,
    def_extra_power: float = 0,
    def_learned: set | None = None,
    loot_share: float = WIN_LOOT_SHARE,
    atk_power_mult: float = 1.0,
) -> dict:
    from game.estates import attack_power
    from game.raids import defense_power

    power_a = attack_power(atk_combat, atk_learned, artefact_attack=atk_art_attack) * atk_power_mult
    power_d = (
        defense_power(def_army, chastokol_level, artefact_defense=def_art_defense,
                      detinets_level=def_detinets, learned=def_learned) + def_extra_power
        if defender_alive else 0
    )
    won = power_a >= power_d and defender_alive or (not defender_alive)

    tactical = turn_battle(atk_combat, def_army, power_a, power_d)
    won = tactical["attackers_left"] >= tactical["defenders_left"] and bool(atk_combat)
    report = {
        "won": bool(won),
        "power_a": power_a,
        "power_d": power_d,
        "losses_a": {},
        "losses_d": {},
        "loot": {},
        "carry": carry_capacity(atk_support, atk_art_carry),
        "formation_a": formation(atk_combat),
        "formation_d": formation(def_army),
        "turns": tactical["turns"],
    }
    if not atk_combat:
        report["won"] = False

    if report["won"]:
        report["losses_a"] = _roll_losses(atk_combat, WINNER_TROOP_SHARE)
        report["losses_d"] = _roll_losses(def_army, LOSER_TROOP_SHARE) if defender_alive else {}
        room = report["carry"]
        for res_name, amount in (def_resources or {}).items():
            if room <= 0:
                break
            take = min(int(amount * loot_share), room)
            room -= take
            if take > 0:
                report["loot"][res_name] = take
    else:
        report["losses_a"] = _roll_losses(atk_combat, LOSER_TROOP_SHARE * 1.2)
        report["losses_d"] = _roll_losses(def_army, WINNER_TROOP_SHARE) if defender_alive else {}
    return report


RES_NAMES = {
    "gold": "золото",
    "wood": "дерево",
    "grain": "еда",
    "stone": "камень",
    "iron": "железо",
}


def format_for_attacker(report: dict, city_name: str, owner: str) -> str:
    verdict = (
        f"⚔ Городище «{city_name}» ({owner}) взято приступом!"
        if report["won"]
        else f"🛡 Осада «{city_name}» провалилась: оборона {report['power_d']} против наших {report['power_a']}."
    )
    lines = [verdict, f"  Наши: {report['power_a']} | Их: {report['power_d']}"]
    if report["losses_a"]:
        lost = ", ".join(f"{UNIT_BY_CODE[c].title} -{n}" for c, n in report["losses_a"].items())
        lines.append(f"  ⚰ Потери: {lost}")
    if report["loot"]:
        loot = ", ".join(f"{RES_NAMES[r]} +{v}" for r, v in report["loot"].items())
        lines.append(f"  📦 Добыча: {loot}")
    elif report["won"]:
        lines.append("  📦 Амбары почти пусты — унести нечего.")
    if report.get("slaves"):
        lines.append(f"  ⛓ В полон уведено: {report['slaves']} — {report['slave_gold']} золота.")
    if report.get("demolished"):
        lines.append(f"  🔥 Сломано: {', '.join(report['demolished'])}.")
    lines.append("  🧭 Расстановка: наши — " + report.get("formation_a", "нет") + "; противник — " + report.get("formation_d", "нет"))
    for row in report.get("turns", []):
        lines.append(f"  Ход {row['turn']}: наши {row['attackers']}, противник {row['defenders']}")
    return "\n".join(lines)


def format_for_defender(report: dict, city_name: str) -> str:
    if report["won"]:
        lines = [f"🔥 Твоё городище «{city_name}» разграблено!"]
        if report["loot"]:
            loot = ", ".join(f"{RES_NAMES[r]} -{v}" for r, v in report["loot"].items())
            lines.append(f"  📦 Утрачено: {loot}")
    else:
        lines = [f"🛡 Ты отбил нападение на «{city_name}»!", f"  Сила врага: {report['power_a']}."]
    if report.get("slaves"):
        lines.append(f"  ⛓ Уведено в полон: {report['slaves']} жителей.")
    if report.get("demolished"):
        lines.append(f"  🔥 Сломано зданий: {', '.join(report['demolished'])}.")
    lines.append("  🧭 Расстановка: наши — " + report.get("formation_d", "нет") + "; враг — " + report.get("formation_a", "нет"))
    for row in report.get("turns", []):
        lines.append(f"  Ход {row['turn']}: наши {row['attackers']}, противник {row['defenders']}")
    if report["losses_d"]:
        lost = ", ".join(f"{UNIT_BY_CODE[c].title} -{n}" for c, n in report["losses_d"].items())
        lines.append(f"  ⚰ Потери: {lost}")
    return "\n".join(lines)
