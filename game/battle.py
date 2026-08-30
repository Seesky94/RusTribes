import random

from game.units import UNIT_BY_CODE

COMBAT_SLOTS = ("melee", "cavalry", "ranged", "flying", "mercenary")
SUPPORT_SLOTS = ("carrier", "healer", "caster")

BASE_CARRY = 350
CARRY_PER_CARRIER = 120

WIN_LOOT_SHARE = 0.20
LOSER_TROOP_SHARE = 0.25
WINNER_TROOP_SHARE = 0.12

# --- Ранения ---
# После боя от 10% до 60% павших на самом деле ранены; лекари лечат:
# один лекарь восстанавливает WOUND_HEAL_HP здоровья за бой.
# Приоритет лечения — от высшего тира к низшему; недолеченное гибнет.
WOUND_SHARE_MIN = 0.10
WOUND_SHARE_MAX = 0.60
WOUND_HEAL_HP = 30

# Тир юнита для приоритета лечения (выше — лечится первым).
UNIT_TIER = {"mercenary": 4, "caster": 3, "flying": 3,
             "cavalry": 2, "ranged": 2, "healer": 1, "melee": 1, "carrier": 0}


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
    """Итоговые потери: доля от каждого рода, но хрупкие гибнут первыми."""
    out = {}
    codes = [c for c, cnt in army.items() if cnt > 0]
    codes.sort(key=lambda c: UNIT_BY_CODE[c].health)
    for code in codes:
        cnt = army[code]
        lost = max(1, round(cnt * share)) if random.random() < 0.85 else 0
        if lost > 0:
            out[code] = min(cnt, lost)
    return out


def apply_wounds(losses: dict, army: dict) -> tuple[dict, dict]:
    """Потери с учётом лекарей: часть погибших на деле ранена и возвращена в строй.

    Возвращает (итоговые потери, спасённые лекарями) — спасённые уже
    вычтены из потерь.
    """
    if not losses or sum(losses.values()) <= 0:
        return {}, {}
    saved = apply_healers(losses, army, army.get("healer", 0))
    final = {c: max(0, losses[c] - saved.get(c, 0)) for c in losses}
    final = {c: n for c, n in final.items() if n > 0}
    return final, saved


def apply_healers(losses: dict, army: dict, healers: int) -> dict:
    """Механика ранений: часть потерь на самом деле ранена, лекари лечат.

    - Раненая доля потерь: от WOUND_SHARE_MIN до WOUND_SHARE_MAX (случайно).
    - Один лекарь восстанавливает WOUND_HEAL_HP здоровья за бой.
    - Приоритет лечения — от высшего тира юнита к низшему.
    - Кого лекари не успели вылечить — те погибают насовсем.

    Возвращает фактически спасённых ({код: количество}) — они остаются живы,
    остальные потери применяются как есть.
    """
    if not losses or not losses.values() or sum(losses.values()) <= 0:
        return {}
    total_lost = sum(losses.values())
    wound_share = random.uniform(WOUND_SHARE_MIN, WOUND_SHARE_MAX)
    # Бюджет лечения в единицах здоровья.
    heal_budget = max(0, healers) * WOUND_HEAL_HP
    # Раненые распределяются по родам пропорционально потерям, но не больше потерь.
    wounded = {}
    remain = total_lost * wound_share
    for code in sorted(losses, key=lambda c: -UNIT_TIER.get(c, 0)):
        if remain <= 0:
            break
        take = min(losses[code], int(remain + 0.999))
        if take > 0:
            wounded[code] = take
            remain -= take
    # Лечим от высшего тира к низшему, пока хватает бюджета здоровья.
    saved = {}
    for code in sorted(wounded, key=lambda c: -UNIT_TIER.get(c, 0)):
        if heal_budget <= 0:
            break
        hp = UNIT_BY_CODE[code].health
        can_save = min(wounded[code], int(heal_budget // hp))
        if can_save > 0:
            saved[code] = can_save
            heal_budget -= can_save * hp
    return saved

# --- Особые навыки родов ---
# Пехота «Ощетиненный строй»: пока пехоты не меньше вражеской конницы,
# она гасит конный натиск (снижает входящий урон).
INFANTRY_SHIELD = 0.30
# Конница «Удар с ходу»: на первый контакт, если конницы больше, враг
# дезорганизован — часть его атаки в этот ход гаснет.
CAVALRY_DISORG = 0.25
# Стрелки «Град стрел»: бьют до общего обмена (как хрупкие), но с 50% силы.
RANGED_VOLLEY_EFF = 0.5
# Птицы «Глаз князя»: снижают эффективность контр-бонусов врага.
FLYING_COUNTER_SUPPRESS = 0.5
# Обозники — «мясо» армии: дешёвая губка, принимает долю урона на себя.
CARRIER_SOAK_SHARE = 0.35


COUNTERS = {
    "melee": {"cavalry": 0.20},
    "cavalry": {"ranged": 0.20},
    "ranged": {"melee": 0.20},
    "flying": {"ranged": 0.25},
}


def counter_details(own: dict, enemy: dict) -> list[str]:
    """Конкретные пары контр-типов, сработавшие в текущем ходу."""
    details = []
    for src, targets in COUNTERS.items():
        own_n = own.get(src, 0)
        if own_n <= 0:
            continue
        for dst, mult in targets.items():
            enemy_n = enemy.get(dst, 0)
            if enemy_n > 0:
                effective = min(1.0, own_n / enemy_n) * mult
                details.append((src, dst, round(effective * 100)))
    return details


def counter_bonus(own: dict, enemy: dict) -> float:
    """Бонус контр-типов: чем больше контрюнитов против целей, тем сильнее."""
    bonus = 0.0
    for src, targets in COUNTERS.items():
        own_n = own.get(src, 0)
        if own_n <= 0:
            continue
        for dst, mult in targets.items():
            enemy_n = enemy.get(dst, 0)
            if enemy_n > 0:
                bonus += min(1.0, own_n / enemy_n) * mult
    return min(0.5, bonus)


def _hp_pool(army: dict) -> float:
    return sum(UNIT_BY_CODE[c].health * n for c, n in army.items() if n > 0)


def _pre_strike(army: dict, bonus: float = 0.0) -> float:
    """Выстрелы до общего обмена: наёмники (10% атаки) и первый залп стрелков (50%).

    Стеклянные пушки (1–2 HP) наносят полный пред-удар; стрелки — залп
    «Град стрел» с 50% эффективностью. Оба успевают бить, даже если погибнут."""
    raw = 0.0
    for code, n in army.items():
        if n <= 0:
            continue
        u = UNIT_BY_CODE[code]
        if not u.attack:
            continue
        avg = (u.attack[0] + u.attack[1]) / 2
        if u.health <= 2:                                  # наёмники — полный удар
            raw += avg * n * 0.1
        elif code == "ranged":                             # град стрел — 50%
            raw += avg * n * 0.1 * RANGED_VOLLEY_EFF
    if raw <= 0:
        return 0.0
    return max(1.0, raw * (1 + bonus))


def _carrier_soak(army: dict, damage: float) -> None:
    """Обозы («мясо») принимают долю урона на себя: дешёвая губка,
    защищает дорогие рода ценой собственной гибели."""
    carry = army.get("carrier", 0)
    if carry <= 0 or damage <= 0:
        return
    hp = UNIT_BY_CODE["carrier"].health
    die = min(carry, int(damage * CARRIER_SOAK_SHARE // max(1, hp)) + 1)
    army["carrier"] = max(0, carry - die)


def _kill_by_health(army: dict, damage: float) -> None:
    """Урон идёт по здоровью: хрупкие роды гибнут первыми, обозы — губка."""
    _carrier_soak(army, damage)
    codes = [c for c, n in army.items() if c != "carrier" and n > 0]
    codes.sort(key=lambda c: UNIT_BY_CODE[c].health)
    for code in codes:
        if damage <= 0:
            break
        hp = UNIT_BY_CODE[code].health
        die = min(army[code], max(1, int(damage / hp)))
        army[code] -= die
        damage -= die * hp


def formation(army: dict) -> str:
    """Боевой строй: русские названия родов с количеством."""
    from game.units import ru_name
    return ", ".join(f"{ru_name(k)} ×{v}" for k, v in army.items() if v > 0) or "нет войск"


def _side_power(army: dict, side: str) -> int:
    """Текущая сила стороны: атака (средняя атака × здоровье/10) или
    оборона (здоровье × (1 + средняя атака/25)) — без наук и артефактов.

    Атака почти не усиливает оборону (делитель 25), чтобы стеклянные пушки
    (стрелки, наёмники) не были лучшими защитниками города.
    """
    total = 0.0
    for code, n in army.items():
        if n <= 0:
            continue
        u = UNIT_BY_CODE[code]
        avg = ((u.attack[0] + u.attack[1]) / 2) if u.attack else 0.0
        if side == "atk":
            if avg <= 0:
                continue
            total += avg * (u.health / 10) * n
        else:
            total += (u.health + u.defense) * (1 + avg / 25) * n
    return round(total)


def turn_battle(atk: dict, deff: dict, atk_power: float, def_power: float, turns: int = 3) -> dict:
    """Пошаговая сводка: урон по здоровью, контр-типы усиливают наносимый урон.

    В каждом ходе фиксируются силы сторон (до потерь) и контр-бонусы,
    чтобы в отчёте было видно влияние контр-системы на исход.
    """
    a = dict(atk)
    d = dict(deff)
    # Масштаб сил ходов приводим к шкале заголовка (с науками и артефактами).
    init_a = _side_power(a, "atk") or atk_power
    init_d = _side_power(d, "def") or def_power
    scale_a = atk_power / (init_a or 1)
    scale_d = def_power / (init_d or 1)
    def _infantry_shield(own_army: dict) -> float:
        """Пехота «Ощетиненный строй»: если своей пехоты не меньше вражеской
        конницы, часть входящего урона гаснет."""
        melee = own_army.get("melee", 0)
        if melee <= 0:
            return 0.0
        return INFANTRY_SHIELD if melee * 2 >= d.get("cavalry", 0) else 0.0

    rows = []
    for turn in range(1, turns + 1):
        a_alive = sum(a.values())
        d_alive = sum(d.values())
        if not a_alive or not d_alive:
            break
        a_details = counter_details(a, d)
        d_details = counter_details(d, a)
        a_bonus = sum(value for _, _, value in a_details) / 100
        d_bonus = sum(value for _, _, value in d_details) / 100
        # Птицы «Глаз князя»: снижают эффективность контр-бонусов врага.
        if a.get("flying", 0):
            d_bonus *= 1 - FLYING_COUNTER_SUPPRESS
        if d.get("flying", 0):
            a_bonus *= 1 - FLYING_COUNTER_SUPPRESS
        # Выстрелы до общего обмена: наёмники и залп стрелков.
        strike_to_d = _pre_strike(a, a_bonus)
        strike_to_a = _pre_strike(d, d_bonus)
        if strike_to_d:
            _kill_by_health(d, strike_to_d)
        if strike_to_a:
            _kill_by_health(a, strike_to_a)
        # Конница «Удар с ходу»: на первый контакт, если конницы больше,
        # враг дезорганизован — его исходящая атака на этот ход гаснет.
        dmg_a = max(1, round(_hp_pool(d) * (def_power / max(atk_power + def_power, 1)) * 0.08 * (1 + d_bonus)))
        dmg_d = max(1, round(_hp_pool(a) * (atk_power / max(atk_power + def_power, 1)) * 0.08 * (1 + a_bonus)))
        if turn == 1:
            if a.get("cavalry", 0) > d.get("cavalry", 0):
                dmg_d = max(1, round(dmg_d * (1 - CAVALRY_DISORG)))
            if d.get("cavalry", 0) > a.get("cavalry", 0):
                dmg_a = max(1, round(dmg_a * (1 - CAVALRY_DISORG)))
        # Пехота «Ощетиненный строй»: снижает входящий урон пехоты.
        dmg_a = max(1, round(dmg_a * (1 - _infantry_shield(a))))
        dmg_d = max(1, round(dmg_d * (1 - _infantry_shield(d))))
        a_alive = sum(a.values())
        d_alive = sum(d.values())
        if not a_alive or not d_alive:
            rows.append({"turn": turn, "attackers": a_alive, "defenders": d_alive, "last": True})
            break
        rows.append({"turn": turn, "attackers": a_alive, "defenders": d_alive,
                     "power_a": round(_side_power(a, "atk") * scale_a),
                     "power_d": round(_side_power(d, "def") * scale_d),
                     "bonus_a": round(a_bonus * 100), "bonus_d": round(d_bonus * 100),
                     "counter_a": a_details, "counter_d": d_details,
                     "formation_a": formation(a), "formation_d": formation(d)})
        _kill_by_health(a, dmg_a)
        _kill_by_health(d, dmg_d)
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

    healers = atk_support.get("healer", 0)
    casters = atk_support.get("caster", 0)
    power_a = attack_power(atk_combat, atk_learned, artefact_attack=atk_art_attack) * atk_power_mult
    caster_bonus = 0.0
    if casters:
        # Жрецы благословляют войско: +1% силы атаки за каждого, до +10%.
        caster_bonus = min(0.10, casters * 0.01)
        power_a *= 1.0 + caster_bonus
    heal_mult = 1.0 - min(0.35, healers * 0.02)
    power_d = (
        defense_power(def_army, chastokol_level, artefact_defense=def_art_defense,
                      detinets_level=def_detinets, learned=def_learned) + def_extra_power
        if defender_alive else 0
    )
    # Жрецы в гарнизоне обороняющегося тоже благословляют свой город.
    def_cast = def_army.get("caster", 0) if defender_alive else 0
    if def_cast:
        power_d *= 1.0 + min(0.10, def_cast * 0.01)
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
    if caster_bonus:
        report["caster_bonus"] = round(caster_bonus * 100)
    if not atk_combat:
        report["won"] = False

    if report["won"]:
        report["losses_a"] = _roll_losses(atk_combat, WINNER_TROOP_SHARE * heal_mult)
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
        report["losses_a"] = _roll_losses(atk_combat, LOSER_TROOP_SHARE * 1.2 * heal_mult)
        report["losses_d"] = _roll_losses(def_army, WINNER_TROOP_SHARE) if defender_alive else {}
    return report


RES_NAMES = {
    "gold": "золото",
    "wood": "дерево",
    "grain": "еда",
    "stone": "камень",
    "iron": "железо",
    "silver": "серебро",
}


def format_for_attacker(report: dict, city_name: str, owner: str) -> str:
    verdict = (
        f"⚔ Городище «{city_name}» ({owner}) взято приступом!"
        if report["won"]
        else f"🛡 Осада «{city_name}» провалилась: оборона {report['power_d']} против наших {report['power_a']}."
    )
    lines = [verdict, f"  Наши: {report['power_a']} | Их: {report['power_d']}"]
    if report.get("caster_bonus"):
        lines.append(f"  🕯 Жрецы благословили войско: +{report['caster_bonus']}% к атаке")
    if report["losses_a"]:
        lost = ", ".join(f"{UNIT_BY_CODE[c].title} -{n}" for c, n in report["losses_a"].items())
        lines.append(f"  ⚰ Потери: {lost}")
    if report.get("saved_a"):
        saved = ", ".join(f"{UNIT_BY_CODE[c].title} +{n}" for c, n in report["saved_a"].items())
        lines.append(f"  💚 Лекари выходили раненых: {saved}")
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
        bonus = ""
        if row.get("bonus_a") or row.get("bonus_d"):
            pairs = []
            for src, dst, value in row.get("counter_a", []):
                pairs.append(f"{UNIT_BY_CODE[src].title} против {UNIT_BY_CODE[dst].title}: +{value}%")
            for src, dst, value in row.get("counter_d", []):
                pairs.append(f"{UNIT_BY_CODE[src].title} против {UNIT_BY_CODE[dst].title}: +{value}%")
            bonus = " · контр: " + "; ".join(pairs)
        lines.append(f"  Ход {row['turn']}: наши ⚔{row['power_a']} | их 🛡{row['power_d']}{bonus}")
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
        bonus = ""
        if row.get("bonus_d") or row.get("bonus_a"):
            pairs = []
            for src, dst, value in row.get("counter_d", []):
                pairs.append(f"{UNIT_BY_CODE[src].title} против {UNIT_BY_CODE[dst].title}: +{value}%")
            for src, dst, value in row.get("counter_a", []):
                pairs.append(f"{UNIT_BY_CODE[src].title} против {UNIT_BY_CODE[dst].title}: +{value}%")
            bonus = " · контр: " + "; ".join(pairs)
        lines.append(f"  Ход {row['turn']}: наши 🛡{row['power_d']} | враг ⚔{row['power_a']}{bonus}")
    if report["losses_d"]:
        lost = ", ".join(f"{UNIT_BY_CODE[c].title} -{n}" for c, n in report["losses_d"].items())
        lines.append(f"  ⚰ Потери: {lost}")
    if report.get("saved_d"):
        saved = ", ".join(f"{UNIT_BY_CODE[c].title} +{n}" for c, n in report["saved_d"].items())
        lines.append(f"  💚 Лекари выходили раненых: {saved}")
    return "\n".join(lines)
