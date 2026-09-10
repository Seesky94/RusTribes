import random
from dataclasses import dataclass, field
from math import ceil

from game.units import UNIT_BY_CODE, ru_name

COMBAT_SLOTS = ("melee", "cavalry", "ranged", "flying", "mercenary")


def _combat_count(army: dict) -> int:
    """Только боевые рода: обоз, лекари и жрецы не держат строй сами по себе."""
    return sum(n for c, n in army.items() if c in COMBAT_SLOTS and n > 0)
SUPPORT_SLOTS = ("carrier", "healer", "caster")
BASE_CARRY = 350
CARRY_PER_CARRIER = 120
WIN_LOOT_SHARE = 0.20
LOSER_TROOP_SHARE = 0.25
WINNER_TROOP_SHARE = 0.12
WOUND_SHARE_MIN = 0.10
WOUND_SHARE_MAX = 0.60
WOUND_HEAL_HP = 30
UNIT_TIER = {"mercenary": 4, "caster": 3, "flying": 3, "cavalry": 2,
             "ranged": 2, "healer": 1, "melee": 1, "carrier": 0}

INFANTRY_SHIELD = 0.30
CAVALRY_DISORG = 0.25
RANGED_VOLLEY_EFF = 1.0
FLYING_COUNTER_SUPPRESS = 0.50
MAX_ROUNDS = 30
RETREAT_MORALE = 18
CRITICAL_MORALE = 30

COUNTERS = {
    "melee": {"cavalry": 0.20},
    "cavalry": {"ranged": 0.20},
    "ranged": {"melee": 0.20},
    "flying": {"ranged": 0.25},
}


@dataclass
class FlankState:
    left: str = "устойчив"
    center: str = "устойчив"
    right: str = "устойчив"
    rear: str = "прикрыт"


@dataclass
class BattleState:
    round: int = 0
    phase: str = "первый удар"
    distance: int = 100
    morale_a: float = 80.0
    morale_d: float = 80.0
    readiness_a: float = 100.0
    readiness_d: float = 100.0
    initiative: str = "нейтральна"
    momentum: float = 0.0
    flanks_a: FlankState = field(default_factory=FlankState)
    flanks_d: FlankState = field(default_factory=FlankState)
    formation_a: str = "крепок"
    formation_d: str = "крепок"
    banner_a: bool = True
    banner_d: bool = True
    banner_strength_a: float = 1.0
    banner_strength_d: float = 1.0
    banner_lost_a: bool = False
    banner_lost_d: bool = False
    active_effects: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    pursuit: bool = False
    objective: str = "поход"
    deployment_a: dict = field(default_factory=dict)
    deployment_d: dict = field(default_factory=dict)


def march_duration(dist: int) -> int:
    return 150 + dist * 50


def split_army(army: dict) -> tuple:
    combat = {c: n for c, n in army.items() if c in COMBAT_SLOTS and n > 0}
    support = {c: n for c, n in army.items() if c not in COMBAT_SLOTS and n > 0}
    return combat, support


def carry_capacity(marched: dict, carry_mult: float = 1.0) -> int:
    return int((BASE_CARRY + marched.get("carrier", 0) * CARRY_PER_CARRIER) * carry_mult)


def apply_healers(losses: dict, army: dict, healers: int, heal_mult: float = 1.0) -> dict:
    if not losses or sum(losses.values()) <= 0:
        return {}
    wounded = {}
    remain = sum(losses.values()) * random.uniform(WOUND_SHARE_MIN, WOUND_SHARE_MAX)
    for code in sorted(losses, key=lambda c: -UNIT_TIER.get(c, 0)):
        if remain <= 0:
            break
        take = min(losses[code], int(remain + 0.999))
        if take:
            wounded[code] = take
            remain -= take
    # «Полевой госпиталь» Таиславы: бюджет лечения растёт (баф +25% и ×1.5).
    budget = max(0, healers) * WOUND_HEAL_HP * heal_mult
    saved = {}
    for code in sorted(wounded, key=lambda c: -UNIT_TIER.get(c, 0)):
        hp = UNIT_BY_CODE[code].health
        count = min(wounded[code], int(budget // hp))
        if count:
            saved[code] = count
            budget -= count * hp
    return saved


def apply_wounds(losses: dict, army: dict, heal_mult: float = 1.0) -> tuple[dict, dict]:
    if not losses or sum(losses.values()) <= 0:
        return {}, {}
    # Наёмники-стеклянные пушки погибают в первом ударе целиком и не воскресают
    # лекарями (их нельзя «вернуть в строй» после полной гибели до боя).
    healable = {c: n for c, n in losses.items() if c != "mercenary"}
    merc = losses.get("mercenary", 0)
    saved = apply_healers(healable, army, army.get("healer", 0), heal_mult=heal_mult)
    final = {code: max(0, count - saved.get(code, 0)) for code, count in healable.items()}
    if merc:
        final["mercenary"] = merc
    return {code: count for code, count in final.items() if count}, saved


def _roll_losses(army: dict, share: float) -> dict:
    result = {}
    for code in sorted((c for c, n in army.items() if n > 0),
                       key=lambda c: UNIT_BY_CODE[c].health):
        count = army[code]
        lost = max(1, round(count * share)) if random.random() < 0.85 else 0
        if lost:
            result[code] = min(count, lost)
    return result


def counter_details(own: dict, enemy: dict) -> list[tuple]:
    result = []
    for source, targets in COUNTERS.items():
        own_count = own.get(source, 0)
        if own_count <= 0:
            continue
        for target, maximum in targets.items():
            enemy_count = enemy.get(target, 0)
            if enemy_count > 0:
                result.append((source, target,
                               round(min(1.0, own_count / enemy_count) * maximum * 100)))
    return result


def counter_bonus(own: dict, enemy: dict) -> float:
    return min(0.5, sum(value for _, _, value in counter_details(own, enemy)) / 100)


def _hp_pool(army: dict) -> float:
    return sum(UNIT_BY_CODE[c].health * n for c, n in army.items() if n > 0)


def _side_power(army: dict, side: str) -> int:
    total = 0.0
    for code, count in army.items():
        unit = UNIT_BY_CODE.get(code)
        if not unit or count <= 0:
            continue
        average = sum(unit.attack) / 2 if unit.attack else 0
        if side == "atk":
            total += average * unit.health / 10 * count
        else:
            total += (unit.health + unit.defense) * (1 + average / 25) * count
    return round(total)


def _pre_strike(army: dict, bonus: float = 0.0) -> float:
    total = 0.0
    for code, count in army.items():
        unit = UNIT_BY_CODE.get(code)
        if not unit or count <= 0 or not unit.attack:
            continue
        average = sum(unit.attack) / 2
        if code == "mercenary":
            # Стеклянная пушка: весь свой урон наёмники вкладывают в первый удар.
            total += average * count
        elif code == "ranged":
            total += average * count * 0.10 * RANGED_VOLLEY_EFF
    return max(1.0, total * (1 + bonus)) if total else 0.0


def _kill_by_health(army: dict, damage: float) -> None:
    # Обозники — небоевой род: не участвуют в бою, урон берут только боевые рода.
    for code in sorted((c for c, n in army.items() if c != "carrier" and n > 0),
                       key=lambda c: UNIT_BY_CODE[c].health):
        if damage <= 0:
            break
        hp = UNIT_BY_CODE[code].health
        dead = min(army[code], max(1, int(damage / hp)))
        army[code] -= dead
        damage -= dead * hp


def _sector_damage(army: dict, damage: float, sectors: tuple[str, ...]) -> dict:
    """Наносит урон выбранным секторам и возвращает фактические потери."""
    losses = {}
    remaining = max(0.0, damage)
    for sector in sectors:
        for code, count in deployment(army).get(sector, {}).items():
            if count <= 0 or remaining <= 0:
                continue
            hp = UNIT_BY_CODE[code].health
            lost = min(army.get(code, 0), max(1, int(remaining / hp)))
            army[code] -= lost
            losses[code] = losses.get(code, 0) + lost
            remaining -= lost * hp
    if remaining > 0:
        before = dict(army)
        _kill_by_health(army, remaining)
        for code, count in before.items():
            delta = count - army.get(code, 0)
            if delta:
                losses[code] = losses.get(code, 0) + delta
    return losses


def formation(army: dict) -> str:
    return ", ".join(f"{ru_name(code).capitalize()} ×{count}" for code, count in army.items() if count > 0) or "нет войск"


def _formation_state(army: dict, initial: dict) -> str:
    current = _hp_pool(army)
    start = max(1, _hp_pool(initial))
    if current <= start * 0.25:
        return "прорван"
    if current <= start * 0.60:
        return "разрежен"
    return "крепок"


def deployment(army: dict) -> dict:
    """Автоматически распределяет каждого ратника ровно в один сектор."""
    cavalry = army.get("cavalry", 0)
    flying = army.get("flying", 0)
    return {
        "левое крыло": {"cavalry": (cavalry + 1) // 2, "flying": (flying + 1) // 2},
        "центр": {"melee": army.get("melee", 0)},
        "правое крыло": {"cavalry": cavalry // 2, "flying": flying // 2},
        "второй эшелон": {"ranged": army.get("ranged", 0)},
        "тыл": {"caster": army.get("caster", 0), "healer": army.get("healer", 0)},
        "глубокий тыл": {"carrier": army.get("carrier", 0)},
        "передовая ударная линия": {"mercenary": army.get("mercenary", 0)},
    }


def _phase(distance: int, round_no: int, army: dict) -> str:
    if round_no == 1 and (army.get("mercenary", 0) or army.get("ranged", 0)):
        return "первый удар"
    if distance > 65:
        return "стрельба"
    if distance > 25:
        return "сближение"
    return "столкновение"


def banner_bonus(army: dict) -> float:
    """Боевой эффект знамени: сохранённое знамя поддерживает строй."""
    total = sum(army.values())
    return min(0.10, 0.04 + total / 2500) if total else 0.0


def _flank_status(army: dict, enemy: dict, state: FlankState) -> None:
    cavalry = army.get("cavalry", 0) + army.get("flying", 0)
    enemy_cavalry = enemy.get("cavalry", 0) + enemy.get("flying", 0)
    if cavalry > enemy_cavalry * 1.5 and cavalry > 0:
        state.left = "под давлением"
    if cavalry > enemy_cavalry * 2 and cavalry > 0:
        state.right = "прорван"
    if army.get("melee", 0) <= 0:
        state.center = "потерян"
    if state.left == "прорван" or state.right == "прорван":
        state.rear = "под угрозой"
    if state.left == "прорван" and state.right == "прорван":
        state.left = state.right = "потерян"
        state.rear = "окружён"


def _event(state: BattleState, own: dict, enemy: dict, side: str, first: bool) -> tuple[str, str] | None:
    """Событие стороны. Возвращает пару (текст_атакующему, текст_защитнику),
    чтобы летописи обеих сторон читали одно и то же событие зеркально."""
    if first and own.get("mercenary", 0):
        return ("Наёмники первыми ринулись в бой, обрушив удар на передние ряды.",
                "Вражеские наёмники бросились на приступ, сея смерть у наших стен.")
    if first and own.get("ranged", 0):
        return ("Стрелки дали первый залп до сближения ратей.",
                "Стрелы осаждающих ударили по защитникам первым залпом.")
    if own.get("cavalry", 0) > enemy.get("cavalry", 0) * 1.5 and own.get("cavalry", 0):
        return ("Конница начала обход вражеского крыла.",
                "Вражеская конница пошла в обход — крылья держат строй.")
    if own.get("flying", 0) and enemy.get("ranged", 0):
        return ("Ловчие птицы ударили с неба по вражеским стрелкам.",
                "Вражеские стрелки захлебнулись под ударами птиц с неба.")
    return None


def _battle_engine(atk: dict, deff: dict, atk_power: float, def_power: float,
                   max_rounds: int = MAX_ROUNDS, objective: str = "поход",
                   atk_support: dict | None = None,
                   atk_flags: set | None = None, def_flags: set | None = None) -> dict:
    a, d = dict(atk), dict(deff)
    # Именные витязи меняют константы движка для своей стороны.
    a_flags = atk_flags or set()
    d_flags = def_flags or set()
    shield_a = 0.40 if "shield" in a_flags else INFANTRY_SHIELD
    shield_d = 0.40 if "shield" in d_flags else INFANTRY_SHIELD
    disorg_a = 0.35 if "disorg" in a_flags else CAVALRY_DISORG
    disorg_d = 0.35 if "disorg" in d_flags else CAVALRY_DISORG
    suppress_a = 0.35 if "suppress" in a_flags else FLYING_COUNTER_SUPPRESS
    suppress_d = 0.35 if "suppress" in d_flags else FLYING_COUNTER_SUPPRESS
    initial_a, initial_d = dict(a), dict(d)
    # Поддержка сторон (лекари, жрецы) стоит в тылу: в схватке не участвует,
    # но оживляет летопись по ходу боя. У атакующего она приходит отдельно,
    # у защитника — целиком в составе войска.
    a_healers = (atk_support or {}).get("healer", 0)
    a_casters = (atk_support or {}).get("caster", 0)
    d_healers = initial_d.get("healer", 0)
    d_casters = initial_d.get("caster", 0)
    state = BattleState(objective=objective)
    state.banner_strength_a = banner_bonus(a)
    state.banner_strength_d = banner_bonus(d)
    state.deployment_a = deployment(a)
    state.deployment_d = deployment(d)
    rows = []
    mercenary_lost_a = 0
    mercenary_lost_d = 0
    pre_loss_a: dict = {}
    pre_loss_d: dict = {}
    for round_no in range(1, max(1, min(MAX_ROUNDS, max_rounds)) + 1):
        state.round = round_no
        state.distance = max(0, 100 - round_no * 10)
        state.phase = _phase(state.distance, round_no, a)
        if _combat_count(a) <= 0 or _combat_count(d) <= 0:
            break
        a_details = counter_details(a, d)
        d_details = counter_details(d, a)
        a_bonus = sum(v for _, _, v in a_details) / 100
        d_bonus = sum(v for _, _, v in d_details) / 100
        if a.get("flying", 0):
            d_bonus *= 1 - suppress_a
        if d.get("flying", 0):
            a_bonus *= 1 - suppress_d
        # «Двойной залп» Горазда: первый залп бьёт дважды и давит мораль врага.
        strike_d = _pre_strike(a, a_bonus) * (2 if "volley" in a_flags else 1) \
            if state.phase in ("первый удар", "стрельба") else 0
        strike_a = _pre_strike(d, d_bonus) * (2 if "volley" in d_flags else 1) \
            if state.phase in ("первый удар", "стрельба") else 0
        if strike_d and "volley" in a_flags and round_no == 1:
            state.morale_d = max(0, state.morale_d - 5)
        if strike_a and "volley" in d_flags and round_no == 1:
            state.morale_a = max(0, state.morale_a - 5)
        # Залп до сближения — тоже настоящие потери: их нужно учитывать в отчёте,
        # иначе наёмники, убитые встречным залпом, «пропадают» из летописи.
        if strike_d or strike_a:
            before_pre_a, before_pre_d = dict(a), dict(d)
            if strike_d:
                _kill_by_health(d, strike_d)
            if strike_a:
                _kill_by_health(a, strike_a)
            for code, cnt in before_pre_a.items():
                delta = cnt - a.get(code, 0)
                if delta > 0:
                    pre_loss_a[code] = pre_loss_a.get(code, 0) + delta
            for code, cnt in before_pre_d.items():
                delta = cnt - d.get(code, 0)
                if delta > 0:
                    pre_loss_d[code] = pre_loss_d.get(code, 0) + delta
        # Стеклянная пушка: наёмники вложили всю атаку в первый удар и гибнут целиком.
        # Торвальд «Не всё решает смерть»: 25% наёмников переживают первый удар.
        if round_no == 1:
            if "survive" in a_flags and a.get("mercenary"):
                survived = round(a["mercenary"] * 0.25)
                mercenary_lost_a += a.pop("mercenary") - survived
                if survived:
                    a["mercenary"] = survived
            else:
                mercenary_lost_a += a.pop("mercenary", 0)
            if "survive" in d_flags and d.get("mercenary"):
                survived = round(d["mercenary"] * 0.25)
                mercenary_lost_d += d.pop("mercenary") - survived
                if survived:
                    d["mercenary"] = survived
            else:
                mercenary_lost_d += d.pop("mercenary", 0)
        if _combat_count(a) <= 0 or _combat_count(d) <= 0:
            # Первый удар успел решить исход — всё равно записываем этот ход,
            # чтобы летопись не оказалась пустой (напр. атака одними наёмниками).
            if rows:
                break
        ratio = max(1, atk_power + def_power)
        damage_to_a = max(1, round(_hp_pool(a) * def_power / ratio * 0.18 * (1 + d_bonus)))
        damage_to_d = max(1, round(_hp_pool(d) * atk_power / ratio * 0.18 * (1 + a_bonus)))
        if round_no == 1:
            if a.get("cavalry", 0) > d.get("cavalry", 0):
                damage_to_d = max(1, round(damage_to_d * (1 - disorg_a)))
            if d.get("cavalry", 0) > a.get("cavalry", 0):
                damage_to_a = max(1, round(damage_to_a * (1 - disorg_d)))
        if state.banner_a:
            state.morale_a = min(100, state.morale_a + state.banner_strength_a * 0.20)
        if state.banner_d:
            state.morale_d = min(100, state.morale_d + state.banner_strength_d * 0.20)
        if a.get("melee", 0) * 2 >= d.get("cavalry", 0):
            damage_to_a = max(1, round(damage_to_a * (1 - shield_a)))
        if d.get("melee", 0) * 2 >= a.get("cavalry", 0):
            damage_to_d = max(1, round(damage_to_d * (1 - shield_d)))
        # Удар по крыльям зависит от фактического перевеса конницы и летунов.
        wing_a = a.get("cavalry", 0) + a.get("flying", 0)
        wing_d = d.get("cavalry", 0) + d.get("flying", 0)
        if wing_a > wing_d * 1.5 and wing_a:
            damage_to_d = max(1, round(damage_to_d * 1.08))
        if wing_d > wing_a * 1.5 and wing_d:
            damage_to_a = max(1, round(damage_to_a * 1.08))
        before_a, before_d = sum(a.values()), sum(d.values())
        power_before_a = round(_side_power(a, "atk") * atk_power / max(1, _side_power(initial_a, "atk")))
        power_before_d = round(_side_power(d, "def") * def_power / max(1, _side_power(initial_d, "def")))
        flank_a = state.flanks_a
        flank_d = state.flanks_d
        target_d = ("левое крыло", "центр", "правое крыло")
        target_a = ("левое крыло", "центр", "правое крыло")
        if flank_a.rear in ("под угрозой", "окружён"):
            target_a += ("тыл", "глубокий тыл")
        if flank_d.rear in ("под угрозой", "окружён"):
            target_d += ("тыл", "глубокий тыл")
        sector_losses_a = _sector_damage(a, damage_to_a, target_a)
        sector_losses_d = _sector_damage(d, damage_to_d, target_d)
        after_a, after_d = sum(a.values()), sum(d.values())
        loss_a, loss_d = before_a - after_a, before_d - after_d
        # Мораль и натиск сравнивают ОТНОСИТЕЛЬНЫЕ потери сторон: у большой
        # армии абсолютные потери больше даже при меньшей доле, поэтому
        # сравнение в штуках наказывало численно превосходящую рать.
        rel_loss_a = loss_a / max(1, before_a)
        rel_loss_d = loss_d / max(1, before_d)
        # Разница относительных потерь двигает натиск и дух сильно (×100),
        # а собственные потери всегда давят на мораль (×12). Так большая рать
        # не падает духом из-за больших абсолютных потерь, но слабая — бежит,
        # не дожидаясь полного истребления.
        state.momentum = max(-100, min(100, state.momentum + (rel_loss_d - rel_loss_a) * 50))
        state.morale_a = max(0, min(100, state.morale_a + (rel_loss_d - rel_loss_a) * 100 - rel_loss_a * 12))
        state.morale_d = max(0, min(100, state.morale_d + (rel_loss_a - rel_loss_d) * 100 - rel_loss_d * 12))
        state.initiative = "наша" if state.momentum >= 15 else "вражеская" if state.momentum <= -15 else "нейтральна"
        state.formation_a = _formation_state(a, initial_a)
        state.formation_d = _formation_state(d, initial_d)
        _flank_status(a, d, state.flanks_a)
        _flank_status(d, a, state.flanks_d)
        if state.flanks_a.rear == "окружён":
            state.morale_a = max(0, state.morale_a - 3)
            if "Наша рать окружена; пути к отступлению почти сомкнулись." not in state.events:
                state.events.append("Наша рать окружена; пути к отступлению почти сомкнулись.")
        if state.flanks_d.rear == "окружён":
            state.morale_d = max(0, state.morale_d - 3)
            if "Вражеская рать окружена; её строй охвачен смятением." not in state.events:
                state.events.append("Вражеская рать окружена; её строй охвачен смятением.")
        # Знамя не может пасть, пока Зареслав Вещий держит строй (мораль ≥ 15).
        if "banner" in a_flags:
            state.morale_a = max(15, state.morale_a)
        if "banner" in d_flags:
            state.morale_d = max(15, state.morale_d)
        if state.banner_a and state.morale_a < 35 and random.random() < 0.04 and "banner" not in a_flags:
            state.banner_a = False
            state.banner_lost_a = True
            state.morale_a = max(0, state.morale_a - 15)
            state.events.append("Наше знамя пало; рать дрогнула.")
        if state.banner_d and state.morale_d < 35 and random.random() < 0.04 and "banner" not in d_flags:
            state.banner_d = False
            state.banner_lost_d = True
            state.morale_d = max(0, state.morale_d - 15)
            state.events.append("Вражеское знамя пало; неприятель дрогнул.")
        # Событие хранится парами: «что увидит атакующий / что увидит защитник».
        event_a, event_d = "", ""
        for ev in (_event(state, a, d, "a", round_no == 1), _event(state, d, a, "d", round_no == 1)):
            if ev:
                # Событие решает первая сработавшая сторона; пара уже зеркальна.
                event_a, event_d = ev[0], ev[1]
                break
        if state.formation_a == "прорван" and "Наш строй начал рассыпаться под натиском неприятеля." not in state.events:
            event_a, event_d = ("Наш строй начал рассыпаться под натиском неприятеля.",
                                "Строй осаждающих рассыпался у стен — их натиск захлебнулся.")
        if state.formation_d == "прорван" and "Центр неприятеля дрогнул, и его строй был прорван." not in state.events:
            event_a, event_d = ("Центр неприятеля дрогнул, и его строй был прорван.",
                                "Центр нашей обороны подался, но вал пока держит.")
        if event_a and event_a not in state.events:
            state.events.append(event_a)
        # Вставка про поддержку: лекари вытаскивают раненых, жрецы держат дух.
        # Не каждый ход — время от времени, чтобы летопись дышала, а не повторялась.
        flavor_a_parts: list[str] = []
        flavor_d_parts: list[str] = []
        if (a_healers or a_casters) and random.random() < 0.40:
            if a_healers and (not a_casters or random.random() < 0.6):
                flavor_a_parts.append(_pick_seq(*HEALER_OURS_A))
                flavor_d_parts.append(_pick_seq(*HEALER_THEIRS_D))
            else:
                flavor_a_parts.append(_pick_seq(*CASTER_OURS_A))
                flavor_d_parts.append(_pick_seq(*CASTER_THEIRS_D))
        if (d_healers or d_casters) and random.random() < 0.40:
            if d_healers and (not d_casters or random.random() < 0.6):
                flavor_d_parts.append(_pick_seq(*HEALER_OURS_D))
                flavor_a_parts.append(_pick_seq(*HEALER_THEIRS_A))
            else:
                flavor_d_parts.append(_pick_seq(*CASTER_OURS_D))
                flavor_a_parts.append(_pick_seq(*CASTER_THEIRS_A))
        flavor_a = " ".join(flavor_a_parts)
        flavor_d = " ".join(flavor_d_parts)
        state.active_effects = []
        if state.flanks_a.rear in ("под угрозой", "окружён"):
            state.active_effects.append("наша рать открыла тыл")
        if state.flanks_d.rear in ("под угрозой", "окружён"):
            state.active_effects.append("тыл неприятеля открыт")
        rows.append({"turn": round_no, "phase": state.phase, "distance": state.distance,
                     "attackers": after_a, "defenders": after_d,
                     "power_a": power_before_a,
                     "power_d": power_before_d,
                     "morale_a": round(state.morale_a), "morale_d": round(state.morale_d),
                     "momentum": round(state.momentum), "initiative": state.initiative,
                     "formation_a": formation(a), "formation_d": formation(d),
                     "formation_state_a": state.formation_a, "formation_state_d": state.formation_d,
                     "flank_a": state.flanks_a.__dict__.copy(), "flank_d": state.flanks_d.__dict__.copy(),
                     "bonus_a": round(a_bonus * 100), "bonus_d": round(d_bonus * 100),
                     "counter_a": a_details, "counter_d": d_details,
                     "sector_losses_a": sector_losses_a, "sector_losses_d": sector_losses_d,
                     "rear_open_a": state.flanks_a.rear in ("под угрозой", "окружён"),
                     "rear_open_d": state.flanks_d.rear in ("под угрозой", "окружён"),
                     "event_a": event_a, "event_d": event_d,
                     "flavor_a": flavor_a, "flavor_d": flavor_d})
        if state.morale_a <= RETREAT_MORALE or state.morale_d <= RETREAT_MORALE:
            break
    retreat_a = state.morale_a <= RETREAT_MORALE
    retreat_d = state.morale_d <= RETREAT_MORALE
    if not retreat_a and not retreat_d and _combat_count(a) and _combat_count(d):
        if state.morale_a < state.morale_d and state.morale_a <= CRITICAL_MORALE:
            retreat_a = True
        elif state.morale_d < state.morale_a and state.morale_d <= CRITICAL_MORALE:
            retreat_d = True
    pursuit = (retreat_a or retreat_d) and bool(a.get("cavalry", 0) or d.get("cavalry", 0))
    if pursuit:
        state.pursuit = True
        winner = d if retreat_a else a
        fleeing = a if retreat_a else d
        cavalry = winner.get("cavalry", 0)
        # «Таран» Всеслава: погоня выкашивает вдвое больше бегущих.
        pursuit_mult = 2 if "disorg" in (a_flags if retreat_a else d_flags) else 1
        extra = min(sum(fleeing.values()), max(0, round(cavalry * 0.08 * pursuit_mult)))
        if extra:
            _kill_by_health(fleeing, extra * 3)
            state.events.append("Конница бросилась в преследование бегущей рати.")
    return {"turns": rows, "state": state, "attackers_left": _combat_count(a),
            "defenders_left": _combat_count(d), "retreat_a": retreat_a,
            "retreat_d": retreat_d, "pursuit": pursuit,
            "mercenary_lost_a": mercenary_lost_a,
            "mercenary_lost_d": mercenary_lost_d,
            "pre_loss_a": pre_loss_a, "pre_loss_d": pre_loss_d}


def _apply_hero_loss_nerf(losses: dict, flags: set) -> dict:
    """Таислава: целители в бою теряют на 80% меньше."""
    if "hospital" in flags and losses.get("healer"):
        losses = dict(losses)
        losses["healer"] = max(1, round(losses["healer"] * 0.2))
    return losses


def turn_battle(atk: dict, deff: dict, atk_power: float, def_power: float, turns: int = MAX_ROUNDS) -> dict:
    return _battle_engine(atk, deff, atk_power, def_power, turns)


def resolve_pvp(atk_combat: dict, atk_support: dict, def_army: dict,
                chastokol_level: int, atk_learned: set | None = None,
                def_resources: dict | None = None, defender_alive: bool = True,
                atk_art_attack: float = 1.0, atk_art_carry: float = 1.0,
                def_art_defense: float = 1.0, def_detinets: int = 0,
                def_extra_power: float = 0, def_learned: set | None = None,
                loot_share: float = WIN_LOOT_SHARE,
                atk_power_mult: float = 1.0, march_kind: str = "attack",
                attacker_contingents: list[dict] | None = None,
                defender_contingents: list[dict] | None = None,
                atk_buffs: dict | None = None, def_buffs: dict | None = None,
                atk_banner_mult: float = 1.0, def_banner_mult: float = 1.0,
                atk_hero_flags: set | None = None, def_hero_flags: set | None = None,
                atk_hero_mult: dict | None = None, def_hero_mult: dict | None = None,
                atk_heal_mult: float = 1.0, def_heal_mult: float = 1.0,
                atk_caster_cap: float = 0.10, def_caster_cap: float = 0.10,
                atk_carry_mult: float = 1.0,
                scale_winner_losses: bool = False) -> dict:
    from game.estates import attack_power
    from game.raids import defense_power
    healers = atk_support.get("healer", 0)
    casters = atk_support.get("caster", 0)
    power_a = attack_power(atk_combat, atk_learned, artefact_attack=atk_art_attack,
                           hero_mult=atk_hero_mult) * atk_power_mult * atk_banner_mult
    caster_bonus = min(atk_caster_cap, casters * 0.01)
    power_a *= 1 + caster_bonus
    # Усиление рати от «Двора волхвов»: атака и здоровье — множители силы.
    atk_buffs = atk_buffs or {}
    power_a *= (1 + atk_buffs.get("attack", 0.0)) * (1 + atk_buffs.get("health", 0.0))
    power_d = (defense_power(def_army, chastokol_level, artefact_defense=def_art_defense,
                                  detinets_level=def_detinets, learned=def_learned,
                                  hero_mult=def_hero_mult) + def_extra_power) if defender_alive else 0
    if defender_alive:
        power_d *= def_banner_mult
        power_d *= 1 + min(def_caster_cap, def_army.get("caster", 0) * 0.01)
        def_buffs = def_buffs or {}
        # Броня прибавляет защиту каждой рати; здоровье — общий множитель.
        power_d = (power_d + def_buffs.get("armor", 0) * max(0, sum(def_army.values()))) \
            * (1 + def_buffs.get("health", 0.0))
    tactical = _battle_engine(atk_combat, def_army if defender_alive else {}, power_a, power_d,
                               MAX_ROUNDS if march_kind not in ("raid", "rob") else 8, march_kind,
                               atk_support, atk_flags=atk_hero_flags, def_flags=def_hero_flags)
    # Атакующая поддержка (обоз, лекари, жрецы) не участвует в схватке, но стоит
    # в тылу строя — показываем её в расстановке рати, а не теряем из отчёта.
    if atk_support:
        dep = tactical["state"].deployment_a
        rear = dict(dep.get("тыл") or {})
        rear["healer"] = rear.get("healer", 0) + atk_support.get("healer", 0)
        rear["caster"] = rear.get("caster", 0) + atk_support.get("caster", 0)
        dep["тыл"] = rear
        deep = dict(dep.get("глубокий тыл") or {})
        deep["carrier"] = deep.get("carrier", 0) + atk_support.get("carrier", 0)
        dep["глубокий тыл"] = deep
    mercenary_lost_a = tactical.get("mercenary_lost_a", 0)
    mercenary_lost_d = tactical.get("mercenary_lost_d", 0)
    # Рать, чья мораль пала, бежала с поля — она проиграла, даже если её обоз
    # числом больше. Атакующий берёт городище, только если сам не отступил.
    won = bool(atk_combat) and not tactical["retreat_a"] and (
        not defender_alive or tactical["retreat_d"]
        or tactical["attackers_left"] >= tactical["defenders_left"])
    report = {"won": won, "power_a": power_a, "power_d": power_d, "losses_a": {}, "losses_d": {},
              "loot": {}, "carry": int(carry_capacity(atk_support, atk_art_carry) * atk_carry_mult),
              "objective": march_kind,
              "rounds": len(tactical["turns"]),
              "formation_a": formation(atk_combat), "formation_d": formation(def_army),
              "army_a_total": sum(atk_combat.values()) + sum(atk_support.values()),
              "army_d_total": sum(def_army.values()) if defender_alive else 0,
              "turns": tactical["turns"], "battle_state": tactical["state"].__dict__,
              "events": tactical["state"].events, "pursuit": tactical["pursuit"]}
    if caster_bonus:
        report["caster_bonus"] = round(caster_bonus * 100)
    if report["won"]:
        win_share = WINNER_TROOP_SHARE * (1 - min(0.35, healers * 0.02))
        if scale_winner_losses:
            # Разгром слабого врага не должен стоить 12% своей рати: чем меньше
            # сила врага относительно нашей, тем меньше потери (корень смягчает).
            # Равный бой — как раньше; десятикратный перевес — ~каждый двадцатый.
            ratio = min(1.0, (power_d / power_a) if power_a > 0 else 1.0)
            win_share *= max(0.08, ratio ** 0.5)
        report["losses_a"] = _roll_losses(atk_combat, win_share)
        report["losses_d"] = _roll_losses(def_army, LOSER_TROOP_SHARE) if defender_alive else {}
        room = report["carry"]
        for resource, amount in (def_resources or {}).items():
            if room <= 0:
                break
            taken = min(int(amount * loot_share), room)
            room -= taken
            if taken > 0:
                report["loot"][resource] = taken
    else:
        report["losses_a"] = _roll_losses(atk_combat, LOSER_TROOP_SHARE * 1.2 * (1 - min(0.35, healers * 0.02)))
        report["losses_d"] = _roll_losses(def_army, WINNER_TROOP_SHARE) if defender_alive else {}
    # Стеклянная пушка: наёмники погибли в первом ударе ВСЕ, кем бы их ни набрали.
    # Их учёт ведёт движок (встречный залп + остаток, снятый с поля), а не прокат
    # потерь: иначе наёмники, убитые залпом до сближения, «пропадали» из летописи.
    pre_merc_a = (tactical.get("pre_loss_a") or {}).get("mercenary", 0)
    pre_merc_d = (tactical.get("pre_loss_d") or {}).get("mercenary", 0)
    report["losses_a"].pop("mercenary", None)
    report["losses_d"].pop("mercenary", None)
    if mercenary_lost_a or pre_merc_a:
        report["losses_a"]["mercenary"] = mercenary_lost_a + pre_merc_a
    if defender_alive and (mercenary_lost_d or pre_merc_d):
        report["losses_d"]["mercenary"] = mercenary_lost_d + pre_merc_d
    if attacker_contingents:
        # В массовом бою общий объём потерь делится поровну между участниками.
        # Внутри своей доли потери распределяются только по реально внесённым родам войск.
        n = len(attacker_contingents)
        for index, contingent in enumerate(attacker_contingents):
            contingent["losses"] = {}
            for code, value in report["losses_a"].items():
                base, remainder = divmod(value, n)
                lost = base + (1 if index < remainder else 0)
                lost = min(lost, contingent.get("army", {}).get(code, 0))
                if lost:
                    contingent["losses"][code] = lost
        report["contingent_losses_a"] = [dict(c) for c in attacker_contingents]
    report["losses_a"] = _apply_hero_loss_nerf(report["losses_a"], atk_hero_flags or set())
    report["losses_a"], report["saved_a"] = apply_wounds(
        report["losses_a"], {**atk_combat, **atk_support}, heal_mult=atk_heal_mult)
    if defender_contingents:
        # Для массовой обороны лечение также считается отдельно у каждого контингента.
        for contingent in defender_contingents:
            raw_losses = dict(contingent.get("losses", {}))
            healed, saved = apply_wounds(raw_losses, contingent.get("army", {}))
            contingent["losses"] = healed
            contingent["saved"] = saved
        report["saved_d"] = {}
        report["losses_d"] = {}
        for contingent in defender_contingents:
            for code, count in contingent.get("losses", {}).items():
                report["losses_d"][code] = report["losses_d"].get(code, 0) + count
            for code, count in contingent.get("saved", {}).items():
                report["saved_d"][code] = report["saved_d"].get(code, 0) + count
    else:
        report["losses_d"] = _apply_hero_loss_nerf(report["losses_d"], def_hero_flags or set())
        report["losses_d"], report["saved_d"] = apply_wounds(
            report["losses_d"], def_army, heal_mult=def_heal_mult)
    if defender_contingents:
        n = len(defender_contingents)
        for index, contingent in enumerate(defender_contingents):
            contingent["losses"] = {}
            for code, value in report["losses_d"].items():
                base, remainder = divmod(value, n)
                lost = base + (1 if index < remainder else 0)
                lost = min(lost, contingent.get("army", {}).get(code, 0))
                if lost:
                    contingent["losses"][code] = lost
        report["contingent_losses_d"] = [dict(c) for c in defender_contingents]
    return report


RES_NAMES = {"gold": "золото", "wood": "дерево", "grain": "еда", "stone": "камень", "iron": "железо", "silver": "серебро"}


def _pick_unseen(options: tuple[str, ...], seen: set) -> str:
    """Берёт вариант, которого ещё не было в seen; если все были — любой."""
    fresh = [o for o in options if o not in seen]
    if fresh:
        pick = _pick_seq(*fresh)
        seen.add(pick)
        return pick
    return _pick_seq(*options)


def _pick_seq(*options):
    """Случайный вариант из набора равнозначных художественных формулировок."""
    return options[random.randrange(len(options))]


# Порядок и подписи секторов для художественной расстановки рати.
DEPLOY_LABELS = [
    ("передовая ударная линия", "Авангард"),
    ("левое крыло", "Левое крыло"),
    ("центр", "Центр"),
    ("правое крыло", "Правое крыло"),
    ("второй эшелон", "Второй эшелон"),
    ("тыл", "Тыл"),
    ("глубокий тыл", "Обоз в глубоком тылу"),
]


def _deployment_blocks(deployment: dict | None) -> list[str]:
    """Сектора строя — по строке на эшелон/фланг (как звенья берестяной грамоты)."""
    deployment = deployment or {}
    blocks = []
    # Полный заголовок рати: каждый сектор показывает своего солдата.
    for key, label in DEPLOY_LABELS:
        sec = deployment.get(key) or {}
        items = [f"{ru_name(c).capitalize()} ×{n}" for c, n in sec.items() if n > 0]
        if items:
            blocks.append(f"{label}: {', '.join(items)}")
    return blocks


def _deployment_blocks_with_support(army: dict, support: dict | None = None) -> list[str]:
    """Заголовок рати с полным составом: combat (по секторам) + поддержка в секторе."""
    blocks = _deployment_blocks(deployment(army))
    if support is None:
        support = {c: n for c, n in army.items() if c not in COMBAT_SLOTS and n > 0}
    else:
        support = {c: n for c, n in support.items() if n > 0}
    if support:
        # поддержка расписывается отдельной строкой (обоз, лекари, жрецы)
        lines = []
        for c, n in support.items():
            if n > 0:
                lines.append(f"«{ru_name(c).capitalize()}» ×{n}")
        if lines:
            blocks.append("Поддержка: " + ", ".join(lines))
    return blocks


WEATHER_LINES = [
    "Знойный полдень; пыль стоит столбом над полем брани.",
    "Сырой туман стелется по земле, скрывая движения ратей.",
    "Холодный ветер рвёт знамёна и несёт пыль в лица воинам.",
    "Моросит; земля под ногами раскисла, шаг даётся тяжело.",
    "Ясный день; блеск доспехов слепит глаза с обеих сторон.",
]
TERRAIN_LINES = [
    "Поле ровное и открытое — коннице есть где развернуться.",
    "Битва идёт на взгорье: тот, кто выше, видит дальше.",
    "Местность пересечена оврагами — строй то и дело рвётся.",
    "У кромки поля тянется лес; с флангов подступает чаша.",
    "Степь до самого горизонта — ни укрыться, ни отойти незаметно.",
]


_COUNTER_ACCUSATIVE = {
    "melee": "пехоту", "cavalry": "конницу", "ranged": "стрелков",
    "flying": "ловчих птиц", "healer": "целителей", "caster": "жрецов",
    "mercenary": "наёмников", "carrier": "обозников",
}


def _battlewide_lines(turns: list[dict], attacker: bool) -> list[str]:
    """Модификаторы, действующие весь бой: превосходство родов войск друг над другом.

    Вместо сухой таблицы «Стрелки>Пехота +15%» — живое описание постоянного
    перевеса, плюс итоговый перевес в умении обеих сторон.
    """
    if not turns:
        return []
    seen: set = set()
    parts = []
    for s, d, v in turns[0].get("counter_a", []) + turns[0].get("counter_d", []):
        key = (ru_name(s).lower(), ru_name(d).lower())
        if key in seen:
            continue
        seen.add(key)
        parts.append("{} бьют {} на +{}%".format(
            ru_name(s), _COUNTER_ACCUSATIVE.get(d, ru_name(d)), v))
    lines = []
    if parts:
        lines.append("  ⚔ Весь бой: " + "; ".join(parts) + ".")
    b_a = turns[0].get("bonus_a", 0)
    b_d = turns[0].get("bonus_d", 0)
    if b_a or b_d:
        # Своя сторона идёт первой: у атакующего своя атака (⚔), у защитника — оборона (🛡).
        if attacker:
            lines.append(f"  Перевес в умении: наши ⚔+{b_a}% · врага 🛡+{b_d}%")
        else:
            lines.append(f"  Перевес в умении: наши 🛡+{b_d}% · врага ⚔+{b_a}%")
    return lines


def _modifiers_lines(turns: list[dict], attacker: bool) -> list[str]:
    """Модификаторы ратного поля: погода, местность и перевес всего боя."""
    if not turns:
        return []
    return (["🌀 Модификаторы ратного поля:",
             "  " + _pick_seq(*WEATHER_LINES) + " " + _pick_seq(*TERRAIN_LINES)]
            + _battlewide_lines(turns, attacker))


PHASE_OPENERS = {
    "первый удар": [
        "Первый удар обрушился на ряды неприятеля.",
        "Битва началась с дерзкого первого натиска.",
        "Ещё не сойдясь вплотную, рати ударили первыми.",
    ],
    "стрельба": [
        "Стрелы свистят над полем — рати перестреливаются, не сходясь.",
        "Град стрел обрушивается на щиты и засеки.",
        "Воздух дрожит от натянутых тетив.",
    ],
    "сближение": [
        "Рати сближаются, то и дело ощёриваясь копьями.",
        "Шаг за шагом рати сходятся; в воздухе звенит железо.",
        "Строй сжимается, клики воевод слышны всё отчётливей.",
    ],
    "столкновение": [
        "Строи столкнулись грудь в грудь — бой закипел по всей линии.",
        "Топот, лязг и крики: рати сошлись вплотную.",
        "Передние ряды сшиблись; битва вошла в самый свой накал.",
    ],
}

DEG_OURS = [
    "Наш строй даёт трещину — центр отходит под натиском.",
    "Наши ряды рвутся; строй медленно отползает назад.",
    "В нашем строю растёт смятение, воины начинают пятиться.",
    "Под напором ряды подаются, строй теряет цельность.",
    "Сеча гнёт нашу линию — щиты подаются назад.",
    "В гуще боя наш клин размывается, воины мешаются.",
]
DEG_THEIRS = [
    "Строй неприятеля прорван — в его центре замешательство.",
    "Вражеская линия дрогнула и прорвалась.",
    "Неприятель теряет стройность, его ряды зыблются.",
    "Врага качает под ударом — его линия едва держится.",
    "Неприятельский клин размывается под нашим напором.",
    "Вражеские ряды гнутся и пятятся.",
]
FLANK_REAR_OURS = [
    "Наш тыл под угрозой — неприятель ищет обхода.",
    "Позади неспокойно: враг заходит с фланга.",
]
FLANK_REAR_THEIRS = [
    "Тыл неприятеля открыт — удар пришёлся по обозу.",
    "Вражеский тыл оголился; обоз в опасности.",
]
MORALE_OURS_LOW = [
    "Боевой дух нашей рати на исходе.",
    "Наши воины выбиваются из сил и теряют пыл.",
]
MORALE_THEIRS_LOW = [
    "Неприятель явно выдыхается.",
    "Дух вражеской рати падает.",
]
HIT_OURS = [
    "Наши ряды редеют под градом ударов.",
    "Мы несём заметные потери.",
]
HIT_THEIRS = [
    "Неприятель несёт тяжёлые потери.",
    "Вражеские ряды редеют под нашим напором.",
]
BALANCED = [
    "Силы сторон почти равны — бой идёт на встречных курсах.",
    "Никто не уступает; исход решит упорство.",
]

# --- Зеркальные описания для защитника: мы обороняем городище. ---
PHASE_OPENERS_DEF = {
    "первый удар": [
        "Вражеская рать пошла на приступ с первого натиска.",
        "Неприятель ударил по стенам, не дав защитникам опомниться.",
        "Штурм начался: враг рвётся к стенам с ходу.",
    ],
    "стрельба": [
        "Стрелы осаждающих свистят над головами защитников.",
        "Град стрел бьёт по стенам и башням.",
        "Воздух над валами дрожит от вражеских тетив.",
    ],
    "сближение": [
        "Неприятель лезет на валы; защитники жмутся к зубцам.",
        "Враг сближается, таща тараны и лестницы.",
        "Осаждающие смыкают ряды у подножия стен.",
    ],
    "столкновение": [
        "Схватка закипела на стенах и у ворот.",
        "Рукопашный бой: свои и чужие мечи перемешались на валу.",
        "Враги лезут на частокол — защитники бьются за каждый шаг.",
    ],
}
DEG_OURS_DEF = [
    "Оборона трещит — неприятель врывается на вал.",
    "Стены дрогнули; защитники отходят к башням.",
    "Ворота под натиском; строй защитников рвётся.",
    "Вал под напором — защитники сбились в клин и держат последний рубеж.",
    "Неприятель лезет на частокол, но защитники встречают его грудью.",
    "Строй защитников теряет стройность, но каждый воин стоит до конца.",
    "Волна за волной бьётся о ворота — защитники стиснули зубы и держат.",
]
DEG_THEIRS_DEF = [
    "Натиск неприятеля выдохся — его прорыв захлебнулся.",
    "Штурмующие дрогнули и откатились от стен.",
    "Порядок осаждающих зыблется — их строй прорван.",
]
FLANK_REAR_OURS_DEF = [
    "Враг заходит в тыл обороны — за спинами защитников неспокойно.",
    "Осаждающие ищут обход — тыл под угрозой.",
]
FLANK_REAR_THEIRS_DEF = [
    "Тыл штурмующих оголился — удар пришёлся по их обозу.",
    "За спиной осаждающих неспокойно: их обоз в опасности.",
]
MORALE_OURS_LOW_DEF = [
    "Дух защитников на исходе — люди устали от осады.",
    "Обороняющиеся выдыхаются, вера в удержание города тает.",
]
MORALE_THEIRS_LOW_DEF = [
    "Осаждающие теряют пыл — штурм выдыхается.",
    "Неприятель утомлён приступами и теряет уверенность.",
]
HIT_OURS_DEF = [
    "Защитники несут тяжёлые потери на стенах.",
    "Наши ряды на валу редеют под натиском.",
]
HIT_THEIRS_DEF = [
    "Неприятель несёт потери под стенами.",
    "Штурмующие редеют под градом камней и стрел.",
    "Неприятель отвечает на наши удары лишь обморками.",
    "Вражеские ряды не выдерживают — их численность медленно тает.",
    "У неприятеля не остаётся сил для очной схватки.",
]
BALANCED_DEF = [
    "Осада идёт на равных: ни одна сторона не уступает.",
    "Стены держат; штурмующие упорствуют.",
]
HIT_OURS_DEF_STEADY = [
    "Защитники сражаются спокойно — город выстоит.",
    "Враг ждёт, чего не ждёт: защитники стойко держат вал.",
]
BALANCED_DEF_FELL = [
    "Осада идёт на равных, но защитники всё выше поднимают головы.",
    "Стены держат; штурмующие упорствуют, а защитники отвечают тем же.",
]

# Вставки про поддержку по ходу боя: лекари вытаскивают раненых, жрецы держат дух.
# Каждый банк — пара зеркальных строк: «что увидит атакующий / что увидит защитник».
HEALER_OURS_A = [
    "Наши лекари вытаскивают раненых из сечи.",
    "Лекари уносят павших с поля — многие ещё живы.",
    "Под свист стрел лекари перевязывают раненых за строем.",
    "Через свалку боя лекари пробираются к своим, вынося пострадавших.",
]
HEALER_OURS_D = [
    "Лекари защитников вытаскивают раненых из-под вала.",
    "Под прикрытием стен лекари уносят раненых с вала.",
    "Лекари обороны подбирают павших у башен и уводят их в город.",
    "В дыму и грохоте лекари обороны спешат к каждому упавшему ратнику.",
]
HEALER_THEIRS_A = [
    "Вражеские лекари выносят своих раненых из сечи.",
    "Лекари неприятеля суетятся, унося пострадавших с поля.",
    "В тылу врага лекари без устали латают раны своих воинов.",
]
HEALER_THEIRS_D = [
    "Лекари осаждающих выносят раненых из-под стен.",
    "Вражеские лекари подбирают своих у подножия вала.",
    "В стане осаждающих лекари без устали латают раны штурмующих.",
]
CASTER_OURS_A = [
    "Жрецы поддерживают дух нашей рати.",
    "Жрецы поют боевые песни — рать стоит крепко.",
    "Жрецы благословляют строй, и воины не унывают.",
    "С молитвой на устах жрецы идут вдоль рядов, укрепляя ратников.",
]
CASTER_OURS_D = [
    "Жрецы поднимают дух защитников с вала.",
    "Жрецы обороны держат молитву — люди верят в победу.",
    "Жрецы у алтаря молят о стойкости — защитники держатся.",
    "Голос жрецов плывёт над стенами, вселяя веру в обороняющихся.",
]
CASTER_THEIRS_A = [
    "Жрецы неприятеля укрепляют дух своей рати.",
    "Вражеские жрецы поют заклинания — их воины не унывают.",
    "За рядами врага жрецы воздевают руки, поддерживая своих.",
]
CASTER_THEIRS_D = [
    "Жрецы осаждающих поднимают дух штурмующих.",
    "Вражеские жрецы укрепляют дух неприятеля у стен.",
    "В стане осаждающих жрецы воздевают руки, поднимая боевой пыл.",
]

# Художественные строки для слитых серий однотипных ходов, когда ничего значимого не происходит.
PHASE_MERGED_OPENERS = {
    "первый удар": [
        "Первые удары обрушились на ряды, и рати сошлись в долгой схватке.",
        "Натиск первого удара захлебнулся — бой растянулся во времени.",
    ],
    "стрельба": [
        "Долго длилась перестрелка — стрелы свистели, не стихая.",
        "Стороны осыпали друг друга стрелами, не решаясь на сближение.",
    ],
    "сближение": [
        "Рати медленно сходились, меряясь силой на дистанции.",
        "Шаг за шагом рати приближались; поле гудело от бряцанья доспехов.",
    ],
    "столкновение": [
        "Затяжная сеча кипела без перевеса — ни одна рать не уступала.",
        "Бой шёл на равных: строй на строй, и никто не отступал.",
    ],
}
PHASE_MERGED_OPENERS_DEF = {
    "первый удар": [
        "Приступы следовали один за другим, но стены стояли.",
        "Волна за волной враг бился о стены — защитники держались.",
    ],
    "стрельба": [
        "Долго свистели стрелы осаждающих над стенами, не принося решающего вреда.",
        "Перестрелка тянулась час за часом — стены держали удар.",
        "Над стенами долго кружил вражеский дождь из стрел, но каменное дно не разбилось.",
    ],
    "сближение": [
        "Осаждающие долго топтались у подногия стен, готовя новый приступ.",
        "Враг вновь и вновь смыкал ряды у стен, но не решался на штурм.",
        "Осаждающие вертелись у подножия стен — кто влезет, а кто отступит.",
        "Враг мерялся силой у стен, но знамя не было поднято.",
    ],
    "столкновение": [
        "Долгая схватка кипела на валу — защитники держали строй.",
        "Сеча у стен не стихала: вал переходил из рук в руки, но оборону держали.",
"На валу кровь текла рекой, но защитники стояли на своих местах до конца.",
        "Враги лезли на частокол волнами — каждый натиск разбивался о щиты защитников.",
    ],
}


def _quiet_between(prev: dict, cur: dict) -> bool:
    """Между соседними ходами не случилось ничего значимого — их можно слить в летописи."""
    if cur.get("event_a") or cur.get("event_d"):
        return False
    for key in ("phase", "formation_state_a", "formation_state_d", "initiative"):
        if prev.get(key) != cur.get(key):
            return False
    if (prev.get("flank_a") or {}) != (cur.get("flank_a") or {}):
        return False
    if (prev.get("flank_d") or {}) != (cur.get("flank_d") or {}):
        return False
    return True


def _situation(row: dict, attacker: bool, seen: set) -> str:
    """Художественная строка происходящего: событие движка, строй, фланги, дух.

    Приоритет построен так, чтобы обе стороны видели бой со своей колокольни:
    своё событие — как его переживаешь сам, чужую разруху — как победу над
    противником. Защитник читает зеркальную летопись: враг отступает — значит
    мы держимся, а не «пятимся».

    Дедупликация: situation-фраза не повторяется, пока в `seen` уже есть
    её точный текст — это убирает «Наш строй даёт трещину» пять ходов подряд.
    """
    me_k = "a" if attacker else "d"
    foe_k = "d" if attacker else "a"
    ev = row.get("event_a" if attacker else "event_d") or ""
    if ev and ev not in seen:
        seen.add(ev)
        return ev
    me_fs = row.get("formation_state_" + me_k)
    foe_fs = row.get("formation_state_" + foe_k)
    deg_me = DEG_OURS if attacker else DEG_OURS_DEF
    deg_foe = DEG_THEIRS if attacker else DEG_THEIRS_DEF
    # Хуже всего звучит «наш строй рушится» — говорим о нём только когда
    # наше положение действительно хуже вражеского. Если враг дрогнул первым
    # или так же плох — описываем его (для читателя это победа).
    sev = {"крепок": 0, "разрежен": 1, "прорван": 2}
    me_s, foe_s = sev.get(me_fs, 0), sev.get(foe_fs, 0)
    # Собираем кандидата, но не возвращаем, если он уже был показан.
    if foe_s > me_s or (foe_s == me_s and foe_s > 0):
        return _pick_unseen(deg_foe, seen)
    if me_s > 0:
        return _pick_unseen(deg_me, seen)
    me_rear = (row.get("flank_" + me_k, {}) or {}).get("rear")
    foe_rear = (row.get("flank_" + foe_k, {}) or {}).get("rear")
    if foe_rear in ("под угрозой", "окружён"):
        return _pick_unseen(FLANK_REAR_THEIRS if attacker else FLANK_REAR_THEIRS_DEF, seen)
    if me_rear in ("под угрозой", "окружён"):
        return _pick_unseen(FLANK_REAR_OURS if attacker else FLANK_REAR_OURS_DEF, seen)
    if row.get("morale_" + foe_k, 100) < 40:
        return _pick_unseen(MORALE_THEIRS_LOW if attacker else MORALE_THEIRS_LOW_DEF, seen)
    if row.get("morale_" + me_k, 100) < 40:
        return _pick_unseen(MORALE_OURS_LOW if attacker else MORALE_OURS_LOW_DEF, seen)
    lost_me = sum((row.get("sector_losses_" + me_k, {}) or {}).values())
    lost_foe = sum((row.get("sector_losses_" + foe_k, {}) or {}).values())
    if lost_foe > lost_me:
        return _pick_unseen(HIT_THEIRS if attacker else HIT_THEIRS_DEF, seen)
    if lost_me > lost_foe:
        return _pick_unseen(HIT_OURS if attacker else HIT_OURS_DEF, seen)
    return _pick_unseen(BALANCED_DEF_FELL if attacker else BALANCED_DEF, seen)


def _battle_lines(report: dict, attacker: bool) -> list[str]:
    """Художественная летопись боя: значимые ходы — по одному, тихие серии
    однотипных ходов сливаются в одну строку «Ходы N–M».

    Если бой затянулся, летопись не растягивается на десятки строк: показываем
    первые блоки, середину сжимаем многоточием и доводим до финала. Статс-строка
    (сила и дух) выводится только при значимом изменении силы сторон.
    """
    turns = report.get("turns", [])
    if not turns:
        return []
    me_k = "a" if attacker else "d"
    foe_k = "d" if attacker else "a"
    me_mark = "⚔" if attacker else "🛡"
    foe_mark = "🛡" if attacker else "⚔"
    openers = PHASE_OPENERS if attacker else PHASE_OPENERS_DEF
    merged = PHASE_MERGED_OPENERS if attacker else PHASE_MERGED_OPENERS_DEF
    # Порог значимого изменения силы для показа статс-строки (15%).
    STAT_DELTA = 0.15
    # Сокращение: если значимых блоков больше, чем MAX_BLOCKS, середину сжимаем.
    MAX_BLOCKS = 9

    # Сначала разбиваем бой на блоки (слитые тихие серии + одиночные ходы).
    blocks = []
    i = 0
    while i < len(turns):
        j = i
        while j + 1 < len(turns) and _quiet_between(turns[j], turns[j + 1]):
            j += 1
        blocks.append((i, j))
        i = j + 1

    # Решаем, что показываем: при переборе сжимаем середину многоточием.
    if len(blocks) > MAX_BLOCKS:
        show = blocks[:4] + [None] + blocks[-2:]
    else:
        show = blocks

    seen: set = set()
    seen_flavor: set = set()
    lines = []
    prev_power_me = prev_power_foe = None
    for entry in show:
        if entry is None:
            lines.append("… бой шёл своим чередом, и на поле копилась усталость и кровь.")
            continue
        i, j = entry
        first, last = turns[i], turns[j]
        phase = first.get("phase", "столкновение")
        if i == j:
            lines.append("Ход {} · {}".format(
                first.get("turn", 0), _pick_seq(*openers.get(phase, openers["столкновение"]))))
        else:
            lines.append("Ходы {}–{} · {}".format(
                first.get("turn", 0), last.get("turn", 0),
                _pick_seq(*merged.get(phase, merged["столкновение"]))))
        sit = _situation(first, attacker, seen)
        if sit:
            lines.append("  " + sit)
        # Флёвор: одна фраза на ход, не две склеенные.
        flav = (first.get("flavor_a") if attacker else first.get("flavor_d")) or ""
        if flav and flav not in seen_flavor:
            first_phrase = flav.split(". ")[0].rstrip(".")
            seen_flavor.add(flav)
            if first_phrase:
                lines.append("  ✦ " + first_phrase + ".")
        # Статс-строка: только если силы сменились заметно или сменилась инициатива.
        me_p = (first.get("power_" + me_k, 0), last.get("power_" + me_k, 0))
        foe_p = (first.get("power_" + foe_k, 0), last.get("power_" + foe_k, 0))
        me_m = (first.get("morale_" + me_k, 0), last.get("morale_" + me_k, 0))
        foe_m = (first.get("morale_" + foe_k, 0), last.get("morale_" + foe_k, 0))
        show_stat = True
        if prev_power_me is not None:
            d_me = abs(me_p[1] - prev_power_me) / max(1, prev_power_me)
            d_foe = abs(foe_p[1] - prev_power_foe) / max(1, prev_power_foe)
            is_last = (j == len(turns) - 1)
            show_stat = is_last or d_me >= STAT_DELTA or d_foe >= STAT_DELTA
        if show_stat:
            prev_power_me, prev_power_foe = me_p[1], foe_p[1]
            if i == j:
                lines.append(f"  {me_mark}{me_p[0]} · {foe_mark}{foe_p[0]} · дух {me_m[0]}/{foe_m[0]}")
            else:
                d1, d2 = first.get("distance"), last.get("distance")
                dist = f" · {d1}→{d2} кл." if d1 is not None and d1 != d2 else ""
                lines.append(f"  {me_mark}{me_p[0]}→{me_p[1]} · {foe_mark}{foe_p[0]}→{foe_p[1]}"
                             f" · дух {me_m[0]}→{me_m[1]}/{foe_m[0]}→{foe_m[1]}{dist}")
    return lines


def _opening_chronicle(state: dict, attacker: bool) -> list[str]:
    """Первый удар до основного сближения: залп стрелков и бросок наёмников.
    У защитника — своё, оборонительное прочтение того же пролога.
    Собирается в одну строку, чтобы не занимать 3–4 строки летописи."""
    own = state.get("deployment_a" if attacker else "deployment_d", {}) or {}
    foe = state.get("deployment_d" if attacker else "deployment_a", {}) or {}
    own_strike = any((own.get("передовая ударная линия") or {}).values())
    foe_strike = any((foe.get("передовая ударная линия") or {}).values())
    own_ranged = any((own.get("второй эшелон") or {}).values())
    foe_ranged = any((foe.get("второй эшелон") or {}).values())
    parts = []
    if own_strike:
        if attacker:
            parts.append("наёмники всей силой врубились в первый ряд и, исполнив свой кровавый труд, полегли на поле")
        else:
            parts.append("наши наёмники первыми встретили приступ у стен и полегли на валу")
    if own_ranged:
        if attacker:
            parts.append("стрелки дали первый залп ещё до сближения ратей")
        else:
            parts.append("стрелки защитников встретили штурмующих первым залпом со стен")
    if foe_strike:
        if attacker:
            parts.append("вражеские наёмники бросились очертя голову, сея смерть в наших рядах")
        else:
            parts.append("вражеские наёмники бросились на приступ, сея смерть у наших стен")
    if foe_ranged:
        if attacker:
            parts.append("со стороны врага полетел первый залп — стрелы ударили по нашим рядам")
        else:
            parts.append("стрелы осаждающих ударили по защитникам первым залпом")
    if parts:
        return ["  " + "; ".join(parts) + "."]
    return []


def _survival_line(total: int, losses: dict) -> str:
    """Итог: сколько рати уцелело (в процентах и в штуках)."""
    left = max(0, total - sum(losses.values()))
    pct = round(left * 100 / total) if total else 0
    return "⚔ Итог: рать уцелела на {}% ({} из {} воинов)".format(pct, left, total)


def _header_lines(report: dict, attacker: bool) -> list[str]:
    """Шапка летописи: расстановка рати по секторам, модификаторы и первый удар."""
    state = report.get("battle_state", {})
    own_key = "deployment_a" if attacker else "deployment_d"
    foe_key = "deployment_d" if attacker else "deployment_a"
    own_fallback = "formation_a" if attacker else "formation_d"
    foe_fallback = "formation_d" if attacker else "formation_a"
    own_blocks = _deployment_blocks(state.get(own_key))
    foe_blocks = _deployment_blocks(state.get(foe_key))
    lines = []
    if own_blocks:
        lines.append("🧭 Расстановка рати:")
        lines += ["  " + b for b in own_blocks]
    else:
        lines.append("🧭 Расстановка рати: " + report.get(own_fallback, "нет войск"))
    if foe_blocks:
        lines.append("🧭 Расстановка противника:")
        lines += ["  " + b for b in foe_blocks]
    else:
        lines.append("🧭 Расстановка противника: " + report.get(foe_fallback, "нет войск"))
    lines += _modifiers_lines(report.get("turns", []), attacker)
    opening = _opening_chronicle(state or {}, attacker)
    if opening:
        lines.append("⚔ Начало боя:")
        lines += opening
    return lines


def _is_undefended(report: dict) -> bool:
    """Город без защитников: power_d == 0 и ни одного хода боя."""
    return report["won"] and round(report.get("power_d", 0)) == 0 and not report.get("turns")


# --- Художественный каркас летописи: зачин, перелом, финал ---

_SCENE_OPENERS_A = [
    "Рать вышла на поле — ветер трепал знамёна, впереди вставала стена вражеских щитов.",
    "Земля гудела под тысячей ног: рать шла на бой, и копья звенели о щиты.",
    "Трубы запели над строем — рать двинулась вперёд, и пыль встала столбом над дорогой.",
]
_SCENE_OPENERS_D = [
    "Защитники замерли на валу: за спинами — дома и очаги, впереди — тьма вражеских стягов.",
    "На стенах ни звука: каждый знал — отступать некуда, за валами их городище.",
    "Ветер нёс пыль от приближающейся рати — защитники перехватили копья крепче.",
]


def _scene_line(attacker: bool) -> str:
    return _pick_seq(*(_SCENE_OPENERS_A if attacker else _SCENE_OPENERS_D))


def _turning_point(report: dict, attacker: bool):
    """Краткая строка о переломном моменте боя или None, если перелома не было.

    Перелом описывается с точки зрения исхода и стороны: победитель читает
    «враг дрогнул», проигравший — «дрогнули мы». Для защитника «won» — это
    победа атакующего, поэтому зеркалится.
    """
    turns = report.get("turns", [])
    my_won = report.get("won") if attacker else not report.get("won")
    me_k = "a" if attacker else "d"
    foe_k = "d" if attacker else "a"
    if my_won:
        win_lines = (
            ("Перелом наступил на {}-м ходу: строй неприятеля был прорван, и его ряды покатились назад.",
             "На {}-м ходу вражеская линия лопнула — рать хлынула в пролом.")
            if attacker else
            ("Перелом наступил на {}-м ходу: натиск штурмующих захлебнулся — враг откатился от стен.",
             "На {}-м ходу неприятель потерял строй и отступил, не выдержав обороны."))
        for row in reversed(turns):
            turn = row.get("turn", 0)
            if row.get("formation_state_" + foe_k) == "прорван":
                return _pick_seq(*win_lines).format(turn)
            if row.get("morale_" + foe_k, 80) < 25:
                return _pick_seq(
                    "Перелом наступил на {}-м ходу: дух неприятеля пал, его рать дрогнула.",
                    "На {}-м ходу враг потерял веру в победу и стал пятиться.").format(turn)
    else:
        lose_lines = (
            ("Перелом наступил на {}-м ходу: наш строй был прорван, и ряды покатились назад.",
             "На {}-м ходу нас прорвали — рать искала спасения в отступлении.")
            if attacker else
            ("Перелом наступил на {}-м ходу: вал не выдержал, и враг ворвался в городище.",
             "На {}-м ходу оборона пала — штурмующие хлынули за частокол."))
        for row in reversed(turns):
            turn = row.get("turn", 0)
            if row.get("formation_state_" + me_k) == "прорван":
                return _pick_seq(*lose_lines).format(turn)
            if row.get("morale_" + me_k, 80) < 25:
                return _pick_seq(
                    "Перелом наступил на {}-м ходу: дух войска пал, и рать дрогнула.",
                    "На {}-м ходу наша рать потеряла веру в победу.").format(turn)
    return None


_CLOSING_WIN_A = [
    "Победный клич взметнулся над полем — рать вступала в поверженное городище.",
    "Вечер опустился на поле, усеянное павшими; рать несла на копьях победное знамя.",
    "Трубы возвестили победу: враг отступил, и поле осталось за нами.",
]
_CLOSING_LOSE_A = [
    "Рать отступила с поля, оставив его врагу, — но за плечами остались живые, готовые к новой сече.",
    "Отступление было горьким, но не позорным: рать уходила строем, унося раненых.",
    "Поле осталось за неприятелем, но клинки ещё помнят тепло боя — будет и на нашей улице праздник.",
]
_CLOSING_WIN_D = [
    "Стены устояли. Ночь спустилась на городище под тихий перезвон победных колоколов.",
    "Осада откатилась, как волна: защитники подняли знамя над уцелевшим валом.",
    "Враг отступил от стен — городище выстояло, и люди вернулись к очагам.",
]
_CLOSING_LOSE_D = [
    "Городище пало. Дым поднялся над валом, и чужие стяги зашелестели на ветру.",
    "Ворота распахнулись, и город перешёл под чужую руку — но память о защитниках осталась в камнях.",
    "Ночь опустилась на взятый город; уцелевшие укрылись в лесах, клянясь вернуться.",
]


def _closing_line(report: dict, attacker: bool) -> str:
    if attacker:
        return _pick_seq(*(_CLOSING_WIN_A if report["won"] else _CLOSING_LOSE_A))
    return _pick_seq(*(_CLOSING_LOSE_D if report["won"] else _CLOSING_WIN_D))


# Художественные строки взятия города без боя (сторожа разбежалась, защит нет).
_TAKE_NO_BATTLE_A = [
    "Городище «{}» не выставило защитников — рать вошла без боя, и знамя вознеслось над валом.",
    "Створы «{}» распахнулись сами: некому было держать оборону, и город сдался без сопротивления.",
    "«{}» встретил нас молчанием пустых стен — рать вступила на вал без единого удара.",
]


def format_for_attacker(report: dict, city_name: str, owner: str) -> str:
    city_name = city_name or "Городище"
    # Город без защитников: победа без боя — без расстановки, начала боя и потерь.
    if _is_undefended(report):
        verdict = _pick_seq(*[s.format(city_name) for s in _TAKE_NO_BATTLE_A])
        lines = [verdict, f"Наши силы: {ceil(report['power_a'])} | Оборона: нет защитников"]
        if report.get("army_a_total"):
            lines.append("⚔ Рать: {} воинов вошло в город целым строем.".format(report["army_a_total"]))
        if report.get("loot"):
            lines.append("📦 Добыча: " + ", ".join(f"{RES_NAMES.get(r, r)} +{v}" for r, v in report["loot"].items()))
        return "\n".join(lines)
    verdict = f"⚔ Городище «{city_name}» ({owner}) взято приступом!" if report["won"] else f"🛡 Поход на «{city_name}» завершился неудачей."
    lines = [verdict, f"Наши силы: {ceil(report['power_a'])} | Оборона: {ceil(report['power_d'])}"]
    lines.append(_scene_line(True))
    lines += _header_lines(report, True)
    lines.extend(_battle_lines(report, True))
    state = report.get("battle_state", {})
    if report.get("turns"):
        tp = _turning_point(report, True)
        if tp:
            lines.append("⏳ " + tp)
    if state.get("banner_lost_a"):
        lines.append("🏳 Наше знамя пало — рать понесла удар по духу.")
    if state.get("banner_lost_d"):
        lines.append("🏳 Вражеское знамя пало — неприятель дрогнул.")
    if report.get("losses_a"):
        lines.append("⚰ Потери: " + ", ".join(f"{ru_name(c)} −{n}" for c, n in report["losses_a"].items()))
    if report.get("saved_a"):
        lines.append("💚 Лекари вернули в строй: " + ", ".join(f"{ru_name(c)} +{n}" for c, n in report["saved_a"].items()))
    if report.get("army_a_total"):
        lines.append(_survival_line(report["army_a_total"], report.get("losses_a", {})))
    if report.get("loot"):
        lines.append("📦 Добыча: " + ", ".join(f"{RES_NAMES.get(r, r)} +{v}" for r, v in report["loot"].items()))
    if report.get("slaves"):
        lines.append("⛓ В полон уведено: {} жителей — проданы за {} золота".format(
            report["slaves"], report.get("slave_gold", 0)))
    if report.get("pursuit"):
        # Преследует только победитель: если мы бежали, гонится вражеская конница.
        if report["won"]:
            lines.append("🏇 Наша конница продолжила преследование отступающих.")
        else:
            lines.append("🏇 Вражеская конница бросилась в погоню за отступающей ратью.")
    lines.append(_closing_line(report, True))
    return "\n".join(lines)


# Зеркальные строки для защитника, чей город сдали без боя.
_TAKE_NO_BATTLE_D = [
    "Городище «{}» пало без боя: некому было встать на валу, и враг вошёл в ворота.",
    "Створы «{}» распахнулись перед неприятелем — защитников не нашлось, и город заняли без сопротивления.",
    "«{}» встретил врага пустыми стенами — рать неприятеля вступила на вал, не встретив ни души.",
]


def format_for_defender(report: dict, city_name: str) -> str:
    city_name = city_name or "Городище"
    # Город без защитников: враг вошёл без боя — короткое известие о сдаче.
    if _is_undefended(report):
        verdict = _pick_seq(*[s.format(city_name) for s in _TAKE_NO_BATTLE_D])
        lines = [verdict, f"Наша оборона: нет защитников | Враг: {ceil(report['power_a'])}"]
        if report.get("army_a_total"):
            lines.append("⚔ Рать неприятеля: {} воинов вошло в город.".format(report["army_a_total"]))
        if report.get("loot"):
            lines.append("📦 Потеряно: " + ", ".join(f"{RES_NAMES.get(r, r)} −{v}" for r, v in report["loot"].items()))
        return "\n".join(lines)
    lines = [f"🛡 Защита городища «{city_name}» завершена.",
             f"Наша оборона: {ceil(report['power_d'])} | Враг: {ceil(report['power_a'])}"]
    lines.append(_scene_line(False))
    lines += _header_lines(report, False)
    lines.extend(_battle_lines(report, False))
    state = report.get("battle_state", {})
    if report.get("turns"):
        tp = _turning_point(report, False)
        if tp:
            lines.append("⏳ " + tp)
    if state.get("banner_lost_a"):
        lines.append("🏳 Знамя неприятеля пало — его рать дрогнула.")
    if state.get("banner_lost_d"):
        lines.append("🏳 Наше знамя пало — оборона пошатнулась.")
    if report.get("losses_d"):
        lines.append("⚰ Потери: " + ", ".join(f"{ru_name(c)} −{n}" for c, n in report["losses_d"].items()))
    if report.get("saved_d"):
        lines.append("💚 Лекари вернули в строй: " + ", ".join(f"{ru_name(c)} +{n}" for c, n in report["saved_d"].items()))
    if report.get("army_d_total"):
        lines.append(_survival_line(report["army_d_total"], report.get("losses_d", {})))
    if report.get("slaves"):
        lines.append("⛓ В полон угнано: {} жителей".format(report["slaves"]))
    if report.get("pursuit"):
        # Для защитника «won» — это победа атакующего: преследуем мы, только если отбили приступ.
        if not report["won"]:
            lines.append("🏇 Наша конница бросилась в погоню за бегущей ратью.")
        else:
            lines.append("🏇 Вражеская конница бросилась в погоню за отступающей ратью.")
    lines.append(_closing_line(report, False))
    return "\n".join(lines)
