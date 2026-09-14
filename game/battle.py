import random
from dataclasses import dataclass, field
from math import ceil

from game.units import UNIT_BY_CODE, ru_name, unit_durability
# Все числа боевого баланса живут в game.balance — править их нужно там.
# Здесь они только берутся в работу: имена остаются доступны и по старому пути
# (game.battle.MAX_ROUNDS и т. д.), чтобы экраны и тесты не пришлось переписывать.
from game.balance import (
    COMBAT_SLOTS, SUPPORT_SLOTS, UNIT_TIER,
    BATTLE_DAMAGE_COEF, BATTLE_MORALE_ATTRITION,
    MAX_ROUNDS, SHORT_BATTLE_ROUNDS, RETREAT_MORALE, CRITICAL_MORALE,
    START_MORALE, MORALE_CAP, MOMENTUM_PER_LOSS_DIFF, MORALE_PER_LOSS_DIFF,
    ENCIRCLED_MORALE_COST, VOLLEY_MORALE_PENALTY, FRONTLESS_MORALE_COST,
    RANGED_SHOT_COLLISION_MULT, RANGED_SHOT_CLOSING_MULT,
    COUNTERS, INFANTRY_SHIELD, SHIELD_MELEE_RATIO, CAVALRY_DISORG,
    FLYING_COUNTER_SUPPRESS, RANGED_SHOT_COEF,
    WING_SUPERIORITY, WING_BREAK_SUPERIORITY, WING_DAMAGE_BONUS,
    FORMATION_BROKEN_SHARE, FORMATION_THINNED_SHARE,
    BANNER_MORALE_SUPPORT, BANNER_BONUS_BASE, BANNER_BONUS_PER_MAN,
    BANNER_BONUS_CAP,
    BANNER_DROP_MORALE_LIMIT, BANNER_DROP_CHANCE, BANNER_DROP_MORALE_COST,
    PURSUIT_SHARE, PURSUIT_DISORG_MULT, PURSUIT_HP_PER_MAN, FIELD_TIE_CHANCE,
    BATTLE_START_DISTANCE, BATTLE_DISTANCE_STEP,
    PHASE_SHOOTING_MAX, PHASE_CLOSING_MAX,
    CASTER_BONUS_PER_MAN, CASTER_BONUS_HALF_MANA,
    WINNER_TROOP_SHARE, LOSER_TROOP_SHARE, WIN_LOOT_SHARE,
    WOUND_SHARE_MIN, WOUND_SHARE_MAX, WOUND_HEAL_HP,
    CHASTOKOL_DEFENSE_PER_LEVEL, DETINETS_DEFENSE_PER_LEVEL,
    SUPPORT_LOSER_SHARE, SUPPORT_FLEE_SHARE, SUPPORT_PURSUIT_SHARE,
    HERO_SHIELD_SKILL, HERO_DISORG_SKILL, HERO_SUPPRESS_SKILL,
    HERO_VOLLEY_STRIKES, HERO_MERCENARY_SURVIVE_SHARE, HERO_BANNER_HOLD_MORALE,
    HERO_HEALER_LOSS_KEEP,
)


def _combat_count(army: dict) -> int:
    """Только боевые рода: обоз, лекари и жрецы не держат строй сами по себе."""
    return sum(n for c, n in army.items() if c in COMBAT_SLOTS and n > 0)


def caster_bonus_for(casters: int, hero_mult: float = 1.0) -> float:
    """Усиление рати от жрецов — с убывающей отдачей, без потолка «десятки».

    Первый жрец даёт полную долю, дальше всё меньше: 12-й — вдвое меньше
    первого, 24-й — втрое. Раньше жрецы работали только пока их не больше
    десяти, и игроки держали «дежурную десятку» независимо от размера рати.
    Теперь чем крупнее войско, тем выгоднее взять с собой побольше волхвов.
    hero_mult — множитель витязя-покровителя жрецов (Зареслав Вещий).
    """
    if casters <= 0:
        return 0.0
    half = max(1, CASTER_BONUS_HALF_MANA)
    # Сумма убывающих долей: 1 + 1/2 + 1/3 + … до N, где N-й жрец даёт
    # долю 1 / (1 + N / half).
    total = sum(1.0 / (1.0 + (i + 1) / half) for i in range(casters))
    return CASTER_BONUS_PER_MAN * total * hero_mult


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
    morale_a: float = START_MORALE
    morale_d: float = START_MORALE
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
    """Сколько добычи увезёт ушедшая рать (см. game.units.army_carry).

    Считается по всему войску, а не по одному обозу: каждый воин несёт свою
    долю, обозник — больше всех. Множитель — от витязей и знамён.
    """
    from game.units import army_carry
    return army_carry(marched, carry_mult)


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


def _combat_weight(army: dict) -> float:
    """Вес боевых родов по живучести — из него же считается боевая мера рати."""
    total = 0.0
    for code in COMBAT_SLOTS:
        count = army.get(code, 0)
        if count > 0:
            total += unit_durability(UNIT_BY_CODE[code]) * count
    return total


# Фаза боя → как она называется в летописи о работе лучников.
SHOT_PHASES = {"первый удар": "дистанция", "стрельба": "дистанция",
               "сближение": "сближение", "столкновение": "свалка"}
# Порядок фаз боя для летописи о лучниках: от первого залпа до свалки.
SHOT_BUCKET_ORDER = ("дистанция", "сближение", "свалка")


def _shot_bucket(phase: str) -> str:
    return SHOT_PHASES.get(phase, "свалка")


def _mercenary_damage(army: dict, bonus: float = 0.0) -> float:
    """Урон наёмников в первом ударе: весь их удар, без поправок на дистанцию."""
    total = 0.0
    for code, count in army.items():
        unit = UNIT_BY_CODE.get(code)
        if code != "mercenary" or not unit or count <= 0 or not unit.attack:
            continue
        total += sum(unit.attack) / 2 * count
    return total * (1 + bonus) if total else 0.0


def _ranged_damage(army: dict, bonus: float = 0.0, mult: float = 1.0) -> float:
    """Урон стрелков за ход — от их атаки и числа, с поправкой на дистанцию.

    Стрелки — основной урон рати в начале боя: пока пехота, конница и птицы
    держат строй, лучники прореживают врага с дистанции. Урон считается от
    собственной атаки лучников, поэтому растёт и от числа стрелков, и от
    всего, что усиливает их удар (науки, снаряжение, витязи, знамёна).
    mult — доля силы стрельбы в этой фазе: на дистанции полная, на сближении
    шесть десятых, в свалке вплотную — треть.
    """
    archers = army.get("ranged", 0)
    if archers <= 0:
        return 0.0
    unit = UNIT_BY_CODE["ranged"]
    attack = sum(unit.attack) / 2 if unit.attack else 0.0
    total = archers * attack * RANGED_SHOT_COEF * mult * (1 + bonus)
    # Меньше одного здоровья — залп не стоит ни одной потери (иначе
    # округление вверх дарило бы бесплатное убийство даже за пшик).
    return total if total >= 1.0 else 0.0


def _pre_strike(army: dict, bonus: float = 0.0, mult: float = 1.0) -> float:
    """Урон до рукопашной: залп стрелков плюс разовый удар наёмников.

    Наёмники — особая статья: весь их урон уходит в первый удар, без поправок
    на дистанцию (после первого хода их уже нет в строю — стеклянная пушка).
    """
    return _ranged_damage(army, bonus, mult) + _mercenary_damage(army, bonus)


def _kill_by_health(army: dict, damage: float, carry: list | None = None) -> None:
    """Убивает воинов на переданный урон, начиная с самых хилых.

    Целые воины гибнут по урону, а дробный остаток добивает одного воина с
    шансом, равным его доле, — один бросок на весь урон. Раньше здесь стояло
    «хотя бы один»: любой урон больше нуля убивал целого воина, поэтому слабая
    рать выкашивала сильную ровно так же, как сильная слабую, и перевес в бою
    почти ничего не значил.

    carry — копилка дробного урона по ходам (см. _sector_damage). Если она
    передана, остаток не разыгрывается жребием, а ждёт следующего хода: при
    малых ратях (урон за ход меньше здоровья воина) жребий решал бой наудачу —
    сорок мечников могли «проиграть» пяти, ни разу никого не убив.
    """
    # Обозники — небоевой род: не участвуют в бою, урон берут только боевые рода.
    codes = sorted((c for c, n in army.items() if c != "carrier" and n > 0),
                   key=lambda c: UNIT_BY_CODE[c].health)
    for code in codes:
        if damage <= 0:
            break
        hp = UNIT_BY_CODE[code].health
        dead = min(army[code], int(damage / hp))
        if dead:
            army[code] -= dead
            damage -= dead * hp
    if damage <= 0:
        if carry is not None:
            carry[0] = 0.0
        return
    if carry is not None:
        # Копим остаток до целого воина — тогда урон не теряется и не решается
        # броском кубика.
        carry[0] = damage
        return
    for code in codes:
        if army.get(code, 0) > 0:
            if random.random() < damage / UNIT_BY_CODE[code].health:
                army[code] -= 1
            return


def _has_front(army: dict) -> bool:
    """Есть ли у рати передняя линия: конница, летуны или пехота.

    Строй держится на них: стрелки бьют из-за их спин. Потеряв всю переднюю
    линию, рать остаётся без прикрытия и бежит, а не перестреливается с целой
    армией до последнего лучника.
    """
    return any(army.get(code, 0) > 0 for code in ("melee", "cavalry", "flying"))


def _volley_damage(army: dict, damage: float) -> dict:
    """Урон залпа: прореживает строй, а не выедает один род целиком.

    Залп бьёт по тем, кто идёт впереди — по коннице, летунам и пехоте. Стрелки
    во втором эшелоне под него не попадают: их заслоняет строй. Если у врага
    впереди уже никого не осталось, стрелы достают второй эшелон.

    Урон делится между родами пропорционально тому, сколько здоровья каждого
    стоит в строю. Раньше он «съедал» первый отряд целиком (крылья — конницу),
    и один залп уносил почти всю конницу врага ещё до сближения, а мелкие
    различия в округлении разгонялись в лавину — сильная рать проигрывала
    слабой со стрелками. Целые воины гибнут по урону, дробный остаток добивает
    одного воина с шансом по его доле.
    """
    losses: dict = {}
    front = tuple(c for c in ("cavalry", "flying", "melee") if army.get(c, 0) > 0)
    targets = front or tuple(c for c in COMBAT_SLOTS if army.get(c, 0) > 0)
    pool = sum(UNIT_BY_CODE[c].health * army.get(c, 0) for c in targets)
    if pool <= 0 or damage <= 0:
        return losses
    take = min(damage, pool)
    for code in targets:
        count = army.get(code, 0)
        if count <= 0:
            continue
        hp = UNIT_BY_CODE[code].health
        part = take * hp * count / pool
        dead = min(count, int(part / hp))
        if dead:
            army[code] = count - dead
            losses[code] = losses.get(code, 0) + dead
            part -= dead * hp
        if part > 0 and army.get(code, 0) > 0 and random.random() < part / hp:
            army[code] -= 1
            losses[code] = losses.get(code, 0) + 1
    return losses


def _sector_damage(army: dict, damage: float, sectors: tuple[str, ...],
                   carry: list | None = None) -> dict:
    """Наносит урон выбранным секторам и возвращает фактические потери.

    carry — копилка дробного урона по ходам. Без неё остаток разыгрывается
    жребием в том же ходу; с ней он дожидается следующего, и урон копится до
    целого убийства. Это важно для малых стычек: раньше там всё решал бросок
    кубика, и рать в восемь раз сильнее могла отойти, не убив никого.
    """
    losses = {}
    remaining = max(0.0, damage) + (carry[0] if carry is not None else 0.0)
    if carry is not None:
        carry[0] = 0.0
    for sector in sectors:
        for code, count in deployment(army).get(sector, {}).items():
            if count <= 0 or remaining <= 0:
                continue
            hp = UNIT_BY_CODE[code].health
            lost = min(army.get(code, 0), int(remaining / hp))
            if not lost:
                continue
            army[code] -= lost
            losses[code] = losses.get(code, 0) + lost
            remaining -= lost * hp
    if remaining > 0:
        before = dict(army)
        _kill_by_health(army, remaining, carry=carry)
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
    if current <= start * FORMATION_BROKEN_SHARE:
        return "прорван"
    if current <= start * FORMATION_THINNED_SHARE:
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
    if distance > PHASE_SHOOTING_MAX:
        return "стрельба"
    if distance > PHASE_CLOSING_MAX:
        return "сближение"
    return "столкновение"


def banner_bonus(army: dict) -> float:
    """Боевой эффект знамени: сохранённое знамя поддерживает строй."""
    total = sum(army.values())
    return min(BANNER_BONUS_CAP, BANNER_BONUS_BASE + total / BANNER_BONUS_PER_MAN) if total else 0.0


def _flank_status(army: dict, enemy: dict, state: FlankState) -> None:
    cavalry = army.get("cavalry", 0) + army.get("flying", 0)
    enemy_cavalry = enemy.get("cavalry", 0) + enemy.get("flying", 0)
    if cavalry > enemy_cavalry * WING_SUPERIORITY and cavalry > 0:
        state.left = "под давлением"
    if cavalry > enemy_cavalry * WING_BREAK_SUPERIORITY and cavalry > 0:
        state.right = "прорван"
    if army.get("melee", 0) <= 0:
        state.center = "потерян"
    if state.left == "прорван" or state.right == "прорван":
        state.rear = "под угрозой"
    if state.left == "прорван" and state.right == "прорван":
        state.left = state.right = "потерян"
        state.rear = "окружён"


def _event(state: BattleState, own: dict, enemy: dict, side: str, first: bool,
           field: bool = False, undisciplined: bool = False) -> tuple[str, str] | None:
    """Событие стороны. Возвращает пару (текст_атакующему, текст_защитнику),
    чтобы летописи обеих сторон читали одно и то же событие зеркально.

    field=True — бой в чистом поле: там нет ни стен, ни осаждающих, поэтому
    зеркальные строки не поминают ни вал, ни приступ. undisciplined=True —
    сторона бьётся толпой: она не замышляет обходов, поэтому событий о
    крыльях у неё нет (счётчики, щиты и разгон при этом тоже отключены).
    """
    if first and own.get("mercenary", 0):
        return ("Наёмники первыми ринулись в бой, обрушив удар на передние ряды.",
                "Вражеские наёмники ринулись в бой, обрушив удар на наши передние ряды."
                if field else
                "Вражеские наёмники бросились на приступ, сея смерть у наших стен.")
    if first and own.get("ranged", 0):
        return ("Стрелки дали первый залп до сближения ратей.",
                "Вражеские стрелы ударили по нашим рядам ещё до сближения."
                if field else
                "Стрелы осаждающих застучали по валу.")
    if not undisciplined and own.get("cavalry", 0) > enemy.get("cavalry", 0) * WING_SUPERIORITY and own.get("cavalry", 0):
        return ("Конница начала обход вражеского крыла.",
                "Вражеская конница пошла в обход — крылья держат строй.")
    if own.get("flying", 0) and enemy.get("ranged", 0):
        return ("Ловчие птицы ударили с неба по вражеским стрелкам.",
                "Вражеские стрелки захлебнулись под ударами птиц с неба.")
    return None


def _battle_engine(atk: dict, deff: dict, atk_power: float, def_power: float,
                   max_rounds: int = MAX_ROUNDS, objective: str = "поход",
                   atk_support: dict | None = None,
                   atk_flags: set | None = None, def_flags: set | None = None,
                   damage_coef: float | None = None,
                   morale_attrition: float | None = None,
                   def_support: dict | None = None,
                   field: bool = False,
                   atk_undisciplined: bool = False,
                   def_undisciplined: bool = False) -> dict:
    # Летальность и давление потерь на дух можно переопределить для отдельного
    # вида боя (например, у орды Архикургана своя, более жесткая калибровка).
    # field=True — бой в чистом поле: там нечего удерживать, поэтому при полном
    # равенстве исход решает жребий, а не молчаливое преимущество обороны.
    # undisciplined=True — сторона дерётся толпой без строя: у неё не работают
    # счётчики родов, крылья, щиты и разгон конницы (орда Архикургана).
    coef = BATTLE_DAMAGE_COEF if damage_coef is None else damage_coef
    attrition = BATTLE_MORALE_ATTRITION if morale_attrition is None else morale_attrition
    a, d = dict(atk), dict(deff)
    # Именные витязи меняют константы движка для своей стороны.
    a_flags = atk_flags or set()
    d_flags = def_flags or set()
    # Толпа не строит стену щитов и не разгоняет конницу строем — этим
    # и пользуется рать игрока.
    shield_a = 0.0 if atk_undisciplined else (
        HERO_SHIELD_SKILL if "shield" in a_flags else INFANTRY_SHIELD)
    shield_d = 0.0 if def_undisciplined else (
        HERO_SHIELD_SKILL if "shield" in d_flags else INFANTRY_SHIELD)
    disorg_a = 0.0 if atk_undisciplined else (
        HERO_DISORG_SKILL if "disorg" in a_flags else CAVALRY_DISORG)
    disorg_d = 0.0 if def_undisciplined else (
        HERO_DISORG_SKILL if "disorg" in d_flags else CAVALRY_DISORG)
    suppress_a = 0.0 if atk_undisciplined else (
        HERO_SUPPRESS_SKILL if "suppress" in a_flags else FLYING_COUNTER_SUPPRESS)
    suppress_d = 0.0 if def_undisciplined else (
        HERO_SUPPRESS_SKILL if "suppress" in d_flags else FLYING_COUNTER_SUPPRESS)
    initial_a, initial_d = dict(a), dict(d)
    # Поддержка сторон (лекари, жрецы) стоит в тылу: в схватке не участвует,
    # но оживляет летопись по ходу боя. У атакующего она приходит отдельно,
    # у защитника — целиком в составе войска.
    a_healers = (atk_support or {}).get("healer", 0)
    a_casters = (atk_support or {}).get("caster", 0)
    # Поддержка защитника тоже стоит в тылу — бой ведут только боевые рода.
    # Раньше обоз и лекари обороны оставались в строю и подставлялись под удар:
    # их тела распухали HP-пул и размывали относительные потери, отчего даже
    # зеркальные рати бились с перекосом. Если поддержка не передана (прямой
    # вызов движка), берём её из состава обороны, как раньше.
    d_support = def_support if def_support is not None else {
        c: n for c, n in initial_d.items() if c not in COMBAT_SLOTS}
    d_healers = d_support.get("healer", 0)
    d_casters = d_support.get("caster", 0)
    state = BattleState(objective=objective)
    state.banner_strength_a = banner_bonus(a)
    state.banner_strength_d = banner_bonus(d)
    state.deployment_a = deployment(a)
    state.deployment_d = deployment(d)
    rows = []
    mercenary_lost_a = 0
    mercenary_lost_d = 0
    # Копилки дробного урона по ходам: рукопашный урон бывает меньше здоровья
    # воина, и без них он разыгрывался жребием — малыми ратями решал кубик.
    carry_a: list = [0.0]
    carry_d: list = [0.0]
    pre_loss_a: dict = {}
    pre_loss_d: dict = {}
    # Работа лучников по фазам боя: сколько врагов выбито на дистанции, на
    # сближении и в свалке. Заполняется в той же точке, где считается залп,
    # чтобы отчёт показывал игроку реальный вклад стрелков, а не выдумку.
    shot_kills_a: dict = {}
    shot_kills_d: dict = {}
    shot_phases: list = []
    for round_no in range(1, max(1, min(MAX_ROUNDS, max_rounds)) + 1):
        state.round = round_no
        state.distance = max(0, BATTLE_START_DISTANCE - round_no * BATTLE_DISTANCE_STEP)
        state.phase = _phase(state.distance, round_no, a)
        if _combat_count(a) <= 0 or _combat_count(d) <= 0:
            break
        # Счётчики рода против рода — это воинская наука: толпа бьёт кого
        # попало и не пользуется перевесом одного рода над другим. В отчёте
        # у неё этих счётчиков тоже нет — нечего показывать то, что не работает.
        a_details = [] if atk_undisciplined else counter_details(a, d)
        d_details = [] if def_undisciplined else counter_details(d, a)
        a_bonus = sum(v for _, _, v in a_details) / 100
        d_bonus = sum(v for _, _, v in d_details) / 100
        if a.get("flying", 0):
            d_bonus *= 1 - suppress_a
        if d.get("flying", 0):
            a_bonus *= 1 - suppress_d
        # Стрелки бьют каждый ход, но дальность решает: пока рати сходятся —
        # в полную силу, на сближении — шесть десятых, в свалке вплотную —
        # треть. «Двойной залп» Горазда удваивает только первый удар и сразу
        # давит дух врага.
        shot_mult = RANGED_SHOT_COLLISION_MULT if state.phase == "столкновение" \
            else RANGED_SHOT_CLOSING_MULT if state.phase == "сближение" else 1.0
        volley_a = HERO_VOLLEY_STRIKES if "volley" in a_flags and round_no == 1 else 1
        volley_d = HERO_VOLLEY_STRIKES if "volley" in d_flags and round_no == 1 else 1
        strike_d = _pre_strike(a, a_bonus, shot_mult) * volley_a
        strike_a = _pre_strike(d, d_bonus, shot_mult) * volley_d
        # Отдельно — только залп лучников (без наёмников): его работу и покажем
        # в отчёте по фазам.
        ranged_d = _ranged_damage(a, a_bonus, shot_mult) * volley_a
        ranged_a = _ranged_damage(d, d_bonus, shot_mult) * volley_d
        if strike_d and "volley" in a_flags and round_no == 1:
            state.morale_d = max(0, state.morale_d - VOLLEY_MORALE_PENALTY)
        if strike_a and "volley" in d_flags and round_no == 1:
            state.morale_a = max(0, state.morale_a - VOLLEY_MORALE_PENALTY)
        # Залп до сближения — тоже настоящие потери: их нужно учитывать в отчёте,
        # иначе наёмники, убитые встречным залпом, «пропадают» из летописи.
        # Бьёт он по строю — по коннице, летунам и пехоте, которые идут впереди;
        # стрелков во втором эшелоне заслоняет строй, как и задумано. Раньше залп
        # падал на самых хрупких (обоз, следом стрелки), и получалась дичь:
        # встречный залп выкашивал стрелков обеих ратей в первом же ходу.
        if strike_d or strike_a:
            before_pre_a, before_pre_d = dict(a), dict(d)
            if strike_d:
                _volley_damage(d, strike_d)
            if strike_a:
                _volley_damage(a, strike_a)
            killed_d = sum(cnt - d.get(code, 0) for code, cnt in before_pre_d.items())
            killed_a = sum(cnt - a.get(code, 0) for code, cnt in before_pre_a.items())
            for code, cnt in before_pre_a.items():
                delta = cnt - a.get(code, 0)
                if delta > 0:
                    pre_loss_a[code] = pre_loss_a.get(code, 0) + delta
            for code, cnt in before_pre_d.items():
                delta = cnt - d.get(code, 0)
                if delta > 0:
                    pre_loss_d[code] = pre_loss_d.get(code, 0) + delta
            # Вклад лучников в этих потерях — их доля в общем ударе (остальное
            # забрали наёмники, что тоже видно в отчёте отдельной строкой).
            bucket = _shot_bucket(state.phase)
            if (killed_d and ranged_d) or (killed_a and ranged_a):
                if bucket not in shot_phases:
                    shot_phases.append(bucket)
            if strike_d and killed_d and ranged_d:
                shot_kills_a[bucket] = shot_kills_a.get(bucket, 0) + round(killed_d * ranged_d / strike_d)
            if strike_a and killed_a and ranged_a:
                shot_kills_d[bucket] = shot_kills_d.get(bucket, 0) + round(killed_a * ranged_a / strike_a)
        # Стеклянная пушка: наёмники вложили всю атаку в первый удар и гибнут целиком.
        # Торвальд «Не всё решает смерть»: 25% наёмников переживают первый удар.
        if round_no == 1:
            if "survive" in a_flags and a.get("mercenary"):
                survived = round(a["mercenary"] * HERO_MERCENARY_SURVIVE_SHARE)
                mercenary_lost_a += a.pop("mercenary") - survived
                if survived:
                    a["mercenary"] = survived
            else:
                mercenary_lost_a += a.pop("mercenary", 0)
            if "survive" in d_flags and d.get("mercenary"):
                survived = round(d["mercenary"] * HERO_MERCENARY_SURVIVE_SHARE)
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
        # Урон остаётся дробным: целые воины гибнут по накопленному урону, а
        # дробный остаток добивает одного с шансом по его доле. Округление до
        # целых раньше гарантировало каждой стороне по убийству за ход и для
        # малых ратей затирало всякое соотношение сил.
        damage_to_a = _hp_pool(a) * def_power / ratio * coef * (1 + d_bonus)
        damage_to_d = _hp_pool(d) * atk_power / ratio * coef * (1 + a_bonus)
        if round_no == 1:
            if a.get("cavalry", 0) > d.get("cavalry", 0):
                damage_to_d *= (1 - disorg_a)
            if d.get("cavalry", 0) > a.get("cavalry", 0):
                damage_to_a *= (1 - disorg_d)
        if state.banner_a:
            state.morale_a = min(MORALE_CAP, state.morale_a + state.banner_strength_a * BANNER_MORALE_SUPPORT)
        if state.banner_d:
            state.morale_d = min(MORALE_CAP, state.morale_d + state.banner_strength_d * BANNER_MORALE_SUPPORT)
        if a.get("melee", 0) * SHIELD_MELEE_RATIO >= d.get("cavalry", 0):
            damage_to_a *= (1 - shield_a)
        if d.get("melee", 0) * SHIELD_MELEE_RATIO >= a.get("cavalry", 0):
            damage_to_d *= (1 - shield_d)
        # Удар по крыльям зависит от фактического перевеса конницы и летунов.
        wing_a = a.get("cavalry", 0) + a.get("flying", 0)
        wing_d = d.get("cavalry", 0) + d.get("flying", 0)
        if not atk_undisciplined and wing_a > wing_d * WING_SUPERIORITY and wing_a:
            damage_to_d *= WING_DAMAGE_BONUS
        if not def_undisciplined and wing_d > wing_a * WING_SUPERIORITY and wing_d:
            damage_to_a *= WING_DAMAGE_BONUS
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
        sector_losses_a = _sector_damage(a, damage_to_a, target_a, carry_a)
        sector_losses_d = _sector_damage(d, damage_to_d, target_d, carry_d)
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
        state.momentum = max(-MORALE_CAP, min(MORALE_CAP,
            state.momentum + (rel_loss_d - rel_loss_a) * MOMENTUM_PER_LOSS_DIFF))
        state.morale_a = max(0, min(MORALE_CAP, state.morale_a
                                   + (rel_loss_d - rel_loss_a) * MORALE_PER_LOSS_DIFF
                                   - rel_loss_a * attrition))
        state.morale_d = max(0, min(MORALE_CAP, state.morale_d
                                   + (rel_loss_a - rel_loss_d) * MORALE_PER_LOSS_DIFF
                                   - rel_loss_d * attrition))
        state.initiative = "наша" if state.momentum >= 15 else "вражеская" if state.momentum <= -15 else "нейтральна"
        state.formation_a = _formation_state(a, initial_a)
        state.formation_d = _formation_state(d, initial_d)
        _flank_status(a, d, state.flanks_a)
        _flank_status(d, a, state.flanks_d)
        if state.flanks_a.rear == "окружён":
            state.morale_a = max(0, state.morale_a - ENCIRCLED_MORALE_COST)
            if "Наша рать окружена; пути к отступлению почти сомкнулись." not in state.events:
                state.events.append("Наша рать окружена; пути к отступлению почти сомкнулись.")
        if state.flanks_d.rear == "окружён":
            state.morale_d = max(0, state.morale_d - ENCIRCLED_MORALE_COST)
            if "Вражеская рать окружена; её строй охвачен смятением." not in state.events:
                state.events.append("Вражеская рать окружена; её строй охвачен смятением.")
        # Знамя не может пасть, пока Зареслав Вещий держит строй (мораль ≥ 15).
        if "banner" in a_flags:
            state.morale_a = max(HERO_BANNER_HOLD_MORALE, state.morale_a)
        if "banner" in d_flags:
            state.morale_d = max(HERO_BANNER_HOLD_MORALE, state.morale_d)
        if state.banner_a and state.morale_a < BANNER_DROP_MORALE_LIMIT \
                and random.random() < BANNER_DROP_CHANCE and "banner" not in a_flags:
            state.banner_a = False
            state.banner_lost_a = True
            state.morale_a = max(0, state.morale_a - BANNER_DROP_MORALE_COST)
            state.events.append("Наше знамя пало; рать дрогнула.")
        if state.banner_d and state.morale_d < BANNER_DROP_MORALE_LIMIT \
                and random.random() < BANNER_DROP_CHANCE and "banner" not in d_flags:
            state.banner_d = False
            state.banner_lost_d = True
            state.morale_d = max(0, state.morale_d - BANNER_DROP_MORALE_COST)
            state.events.append("Вражеское знамя пало; неприятель дрогнул.")
        # Событие хранится парами: «что увидит атакующий / что увидит защитник».
        event_a, event_d = "", ""
        for ev in (_event(state, a, d, "a", round_no == 1, field, atk_undisciplined),
                   _event(state, d, a, "d", round_no == 1, field, def_undisciplined)):
            if ev:
                # Событие решает первая сработавшая сторона; пара уже зеркальна.
                event_a, event_d = ev[0], ev[1]
                break
        if state.formation_a == "прорван" and "Наш строй начал рассыпаться под натиском неприятеля." not in state.events:
            event_a, event_d = ("Наш строй начал рассыпаться под натиском неприятеля.",
                                "Строй неприятеля рассыпался — его натиск захлебнулся."
                                if field else
                                "Строй осаждающих рассыпался у стен — их натиск захлебнулся.")
        if state.formation_d == "прорван" and "Центр неприятеля дрогнул, и его строй был прорван." not in state.events:
            event_a, event_d = ("Центр неприятеля дрогнул, и его строй был прорван.",
                                "Центр нашего строя подался, но рать держится."
                                if field else
                                "Центр нашей обороны подался, но вал пока держит.")
        if event_a and event_a not in state.events:
            state.events.append(event_a)
        # Вставка про поддержку: лекари вытаскивают раненых, жрецы держат дух.
        # Не каждый ход — время от времени, чтобы летопись дышала, а не повторялась.
        flavor_a_parts: list[str] = []
        flavor_d_parts: list[str] = []
        # В поле обоз и лекари стоят за строем, а не «под валом»: на стены
        # опираются только в осаде, поэтому там свои строки (…_D).
        h_ours = HEALER_OURS_A if field else HEALER_OURS_D
        h_theirs = HEALER_THEIRS_A if field else HEALER_THEIRS_D
        c_ours = CASTER_OURS_A if field else CASTER_OURS_D
        c_theirs = CASTER_THEIRS_A if field else CASTER_THEIRS_D
        if (a_healers or a_casters) and random.random() < 0.40:
            if a_healers and (not a_casters or random.random() < 0.6):
                flavor_a_parts.append(_pick_seq(*HEALER_OURS_A))
                flavor_d_parts.append(_pick_seq(*h_theirs))
            else:
                flavor_a_parts.append(_pick_seq(*CASTER_OURS_A))
                flavor_d_parts.append(_pick_seq(*c_theirs))
        if (d_healers or d_casters) and random.random() < 0.40:
            if d_healers and (not d_casters or random.random() < 0.6):
                flavor_d_parts.append(_pick_seq(*h_ours))
                flavor_a_parts.append(_pick_seq(*HEALER_THEIRS_A))
            else:
                flavor_d_parts.append(_pick_seq(*c_ours))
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
        # Остались без передней линии (конницы, летунов и пехоты) — держаться
        # больше нечем: стрелкам некого прикрывать. Такая рать теряет дух
        # на глазах и вскоре бежит, но не рассыпается мгновенно: пару ходов она
        # ещё огрызается, как обычно и бывает в бою.
        if _combat_count(d) and not _has_front(d) and _has_front(a):
            state.morale_d = max(0, state.morale_d - FRONTLESS_MORALE_COST)
        if _combat_count(a) and not _has_front(a) and _has_front(d):
            state.morale_a = max(0, state.morale_a - FRONTLESS_MORALE_COST)
        if state.morale_a <= RETREAT_MORALE or state.morale_d <= RETREAT_MORALE:
            break
    retreat_a = state.morale_a <= RETREAT_MORALE
    retreat_d = state.morale_d <= RETREAT_MORALE
    if not retreat_a and not retreat_d and _combat_count(a) and _combat_count(d):
        if state.morale_a < state.morale_d and state.morale_a <= CRITICAL_MORALE:
            retreat_a = True
        elif state.morale_d < state.morale_a and state.morale_d <= CRITICAL_MORALE:
            retreat_d = True
    # Кто удержал поле. Дрогнула одна рать — исход ясен, тут поле и город
    # не отличаются.
    if retreat_a and not retreat_d:
        winner_a = False
    elif retreat_d and not retreat_a:
        winner_a = True
    elif field:
        # Полевой бой (перехват рати или каравана, вылазка, деблокада, лагерь):
        # держаться не за что — ни стен, ни ворот. Дрогнули обе разом или никто
        # не дрогнул до конца — исход решает не место боя, а остаток сил;
        # при полном равенстве рати расходятся вничью, и жребий решает, за кем
        # осталось поле. Иначе равный полевой бой всегда уходил бы одной стороне.
        if retreat_a and retreat_d:
            winner_a = state.morale_a > state.morale_d or (
                state.morale_a == state.morale_d and random.random() < FIELD_TIE_CHANCE)
        else:
            winner_a = _combat_count(a) > _combat_count(d) or (
                _combat_count(a) == _combat_count(d) and random.random() < FIELD_TIE_CHANCE)
    elif retreat_a and retreat_d:
        # Штурм: обе рати разом откатились — никто не сломил соперника, а
        # позиция осталась за обороной: город стоит, осада не удалась.
        winner_a = False
    else:
        # Штурм без бегства до конца ходов: приступ захлебнулся. Поле за тем,
        # у кого сохранено больше строя, а при равенстве — за обороной: чтобы
        # сломать стены и частокол, нужно перевесить, а не свести вничью.
        winner_a = _combat_count(a) > _combat_count(d)
    pursuit = (retreat_a or retreat_d) and bool(a.get("cavalry", 0) or d.get("cavalry", 0))
    if pursuit:
        state.pursuit = True
        winner = a if winner_a else d
        fleeing = d if winner_a else a
        cavalry = winner.get("cavalry", 0)
        # «Таран» Всеслава: погоня выкашивает вдвое больше бегущих.
        pursuit_mult = PURSUIT_DISORG_MULT if "disorg" in (d_flags if winner_a else a_flags) else 1
        extra = min(sum(fleeing.values()), max(0, round(cavalry * PURSUIT_SHARE * pursuit_mult)))
        if extra:
            _kill_by_health(fleeing, extra * PURSUIT_HP_PER_MAN)
            state.events.append("Конница бросилась в преследование бегущей рати.")
    return {"turns": rows, "state": state, "attackers_left": _combat_count(a),
            "defenders_left": _combat_count(d), "retreat_a": retreat_a,
            "retreat_d": retreat_d, "winner_a": winner_a, "pursuit": pursuit,
            "mercenary_lost_a": mercenary_lost_a,
            "mercenary_lost_d": mercenary_lost_d,
            "pre_loss_a": pre_loss_a, "pre_loss_d": pre_loss_d,
            "shot_kills_a": shot_kills_a, "shot_kills_d": shot_kills_d,
            "shot_phases": shot_phases}


def _apply_hero_loss_nerf(losses: dict, flags: set) -> dict:
    """Таислава: целители в бою теряют на 80% меньше."""
    if "hospital" in flags and losses.get("healer"):
        losses = dict(losses)
        losses["healer"] = max(1, round(losses["healer"] * HERO_HEALER_LOSS_KEEP))
    return losses


def support_losses(support: dict, loser: bool, fled: bool, pursued: bool) -> dict:
    """Потери тыла (жрецы, целители, обоз) при разгроме рати.

    Тыл не дерётся и в схватке не гибнет, но когда рать дрогнула и побежала,
    тыл накрывает: обоз переворачивают, волхвов и лекарей рубят на бегу.
    Победитель, устоявший в строю, поддержки не теряет вовсе; дрогнувший,
    даже победив (обе рати бежали), теряет малую долю; проигравший — заметную,
    а под конной погоней — ещё выше. Раньше поддержка была бессмертной:
    жрецы становились «бесплатной копилкой силы» без всякого риска.
    """
    if not support:
        return {}
    if loser:
        share = SUPPORT_LOSER_SHARE
    elif fled:
        share = SUPPORT_FLEE_SHARE
    else:
        return {}
    if pursued:
        share += SUPPORT_PURSUIT_SHARE
    return _roll_losses(support, share)


def turn_battle(atk: dict, deff: dict, atk_power: float, def_power: float, turns: int = MAX_ROUNDS,
                damage_coef: float | None = None, morale_attrition: float | None = None,
                atk_support: dict | None = None,
                atk_flags: set | None = None, def_flags: set | None = None,
                atk_undisciplined: bool = False,
                def_undisciplined: bool = False) -> dict:
    """Бой ратей «за один вызов»: рать против орды и подобные PvE-сечи.

    Тыл атакующего (лекари, жрецы, обоз) можно передать отдельно: тогда он
    стоит за строем, лечит и благословляет, но под удар в схватке не лезет.
    undisciplined у стороны — она дерётся толпой: без счётчиков, крыльев,
    щитов и разгона (дикая орда).
    """
    return _battle_engine(atk, deff, atk_power, def_power, turns,
                          atk_support=atk_support, atk_flags=atk_flags, def_flags=def_flags,
                          damage_coef=damage_coef, morale_attrition=morale_attrition,
                          atk_undisciplined=atk_undisciplined,
                          def_undisciplined=def_undisciplined)


def engine_losses(tactical: dict) -> tuple[dict, dict]:
    """Потери сторон по факту убитых в тактическом бою.

    Складывает урон каждого хода (sector_losses — потери по секторам строя),
    добивание до сближения (pre_loss — встречный залп), и наёмников, снятых
    с поля как «стеклянная пушка». Смерти движок считает по здоровью юнитов,
    счётчикам родов, флангам и падению духа — это и есть настоящее основание
    для потерь, вместо прежних фиксированных долей 12%/25%.
    """
    def _sum(key: str) -> dict:
        out: dict = {}
        for row in (tactical.get("turns") or []):
            for code, count in (row.get(key) or {}).items():
                out[code] = out.get(code, 0) + count
        return out

    losses_a = _sum("sector_losses_a")
    losses_d = _sum("sector_losses_d")
    for code, count in (tactical.get("pre_loss_a") or {}).items():
        losses_a[code] = losses_a.get(code, 0) + count
    for code, count in (tactical.get("pre_loss_d") or {}).items():
        losses_d[code] = losses_d.get(code, 0) + count
    if tactical.get("mercenary_lost_a"):
        losses_a["mercenary"] = losses_a.get("mercenary", 0) + tactical["mercenary_lost_a"]
    if tactical.get("mercenary_lost_d"):
        losses_d["mercenary"] = losses_d.get("mercenary", 0) + tactical["mercenary_lost_d"]
    return losses_a, losses_d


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
                atk_caster_mult: float = 1.0, def_caster_mult: float = 1.0,
                atk_carry_mult: float = 1.0,
                scale_winner_losses: bool = False,
                field: bool = False,
                place: tuple | None = None) -> dict:
    from game.estates import attack_measure
    from game.raids import defense_power
    healers = atk_support.get("healer", 0)
    casters = atk_support.get("caster", 0)
    # Сила нападающего — в той же боевой мере, что и оборона (живучесть боевых
    # родов). Поэтому зеркальные рати меряются одинаково и решает ход боя.
    power_a = attack_measure(atk_combat, atk_learned, artefact_attack=atk_art_attack,
                             hero_mult=atk_hero_mult) * atk_power_mult * atk_banner_mult
    caster_bonus = caster_bonus_for(casters, atk_caster_mult)
    power_a *= 1 + caster_bonus
    # Усиление рати от «Двора волхвов»: атака и здоровье — множители силы.
    atk_buffs = atk_buffs or {}
    power_a *= (1 + atk_buffs.get("attack", 0.0)) * (1 + atk_buffs.get("health", 0.0))
    power_d = (defense_power(def_army, chastokol_level, artefact_defense=def_art_defense,
                                  detinets_level=def_detinets, learned=def_learned,
                                  hero_mult=def_hero_mult) + def_extra_power) if defender_alive else 0
    caster_bonus_d = 0.0
    if defender_alive:
        power_d *= def_banner_mult
        caster_bonus_d = caster_bonus_for(def_army.get("caster", 0), def_caster_mult)
        power_d *= 1 + caster_bonus_d
        def_buffs = def_buffs or {}
        # Броня прибавляет защиту каждой рати; здоровье — общий множитель.
        power_d = (power_d + def_buffs.get("armor", 0) * max(0, sum(def_army.values()))) \
            * (1 + def_buffs.get("health", 0.0))
    # Обе рати входят в бой только боевыми родами: обоз, лекари и жрецы стоят
    # в тылу. Так атакующий и защитник сражаются одинаково — без того, чтобы
    # обозы одной стороны подставлялись под удар и размывали меру боя.
    def_combat, def_support = split_army(def_army) if defender_alive else ({}, {})
    tactical = _battle_engine(atk_combat, def_combat, power_a, power_d,
                               MAX_ROUNDS if march_kind not in ("raid", "rob") else SHORT_BATTLE_ROUNDS, march_kind,
                               atk_support, atk_flags=atk_hero_flags, def_flags=def_hero_flags,
                               def_support=def_support, field=field)
    # Поддержка сторон (обоз, лекари, жрецы) не участвует в схватке, но стоит
    # в тылу строя — показываем её в расстановке рати, а не теряем из отчёта.
    def _park_support(troop: dict, support: dict) -> None:
        if not support:
            return
        own = troop.get("тыл") or {}
        own = dict(own)
        own["healer"] = own.get("healer", 0) + support.get("healer", 0)
        own["caster"] = own.get("caster", 0) + support.get("caster", 0)
        troop["тыл"] = own
        deep = dict(troop.get("глубокий тыл") or {})
        deep["carrier"] = deep.get("carrier", 0) + support.get("carrier", 0)
        troop["глубокий тыл"] = deep

    _park_support(tactical["state"].deployment_a, atk_support or {})
    _park_support(tactical["state"].deployment_d, def_support)
    mercenary_lost_a = tactical.get("mercenary_lost_a", 0)
    mercenary_lost_d = tactical.get("mercenary_lost_d", 0)
    # Рать, чья мораль пала, бежала с поля — она проиграла, даже если её обоз
    # числом больше. Исход решает winner_a из движка: он учитывает и бегство
    # одной стороны, и случай, когда обе дрогнули разом (тогда поле за тем,
    # чей дух выше, а не «по умолчанию» за защитником).
    won = bool(atk_combat) and (not defender_alive or tactical["winner_a"])
    report = {"won": won, "power_a": power_a, "power_d": power_d, "losses_a": {}, "losses_d": {},
              "loot": {}, "carry": int(carry_capacity({**atk_combat, **atk_support}, atk_art_carry) * atk_carry_mult),
              "objective": march_kind,
              "rounds": len(tactical["turns"]),
              "formation_a": formation(atk_combat), "formation_d": formation(def_army),
              "army_a_total": sum(atk_combat.values()) + sum(atk_support.values()),
              "army_d_total": sum(def_army.values()) if defender_alive else 0,
              "turns": tactical["turns"], "battle_state": tactical["state"].__dict__,
              "events": tactical["state"].events, "pursuit": tactical["pursuit"],
              "ranged_a": tactical.get("shot_kills_a") or {},
              "ranged_d": tactical.get("shot_kills_d") or {},
              "ranged_phases": tactical.get("shot_phases") or []}
    if caster_bonus:
        report["caster_bonus"] = round(caster_bonus * 100)
    # Что из настоящих модификаторов было в этом бою: жрецы обеих сторон,
    # флаги витяжьих механик и стены. Без этих полей отчёту пришлось бы либо
    # молчать о перевесе, либо выдумывать его — а выдуманная погода и стала
    # той самой «непонятной строкой» в летописи.
    report["caster_a"] = round(caster_bonus * 100)
    report["caster_d"] = round(caster_bonus_d * 100)
    report["hero_flags_a"] = sorted(atk_hero_flags or ())
    report["hero_flags_d"] = sorted(def_hero_flags or ())
    report["field"] = bool(field)
    # Где шёл бой: (x, y) клетки. Отсюда зачин берёт рельеф и биом — иначе
    # описание места пришлось бы выдумывать, как раньше.
    report["place"] = (int(place[0]), int(place[1])) if place else None
    if not field and defender_alive and (chastokol_level or def_detinets):
        report["walls"] = {"chastokol": chastokol_level, "detinets": def_detinets}
    # Потери — по факту убитых в тактическом бою: движок считает их по HP,
    # счётчикам родов, флангам, залпам и падению духа. Доли 12%/25% остаются
    # только страховкой на случай, когда бой не состоялся (никто не погиб).
    report["losses_a"], report["losses_d"] = engine_losses(tactical)
    if not defender_alive:
        report["losses_d"] = {}
    if not any(report["losses_a"].values()) and not any(report["losses_d"].values()):
        win_share = WINNER_TROOP_SHARE * (1 - min(0.35, healers * 0.02))
        if scale_winner_losses:
            # Смягчение осталось для страховочной раскатки: чем меньше сила
            # врага относительно нашей, тем дешевле обошёлся разгром.
            ratio = min(1.0, (power_d / power_a) if power_a > 0 else 1.0)
            win_share *= max(0.08, ratio ** 0.5)
        report["losses_a"] = _roll_losses(
            atk_combat,
            win_share if report["won"]
            else LOSER_TROOP_SHARE * 1.2 * (1 - min(0.35, healers * 0.02)))
        report["losses_d"] = (_roll_losses(def_army, LOSER_TROOP_SHARE if report["won"] else WINNER_TROOP_SHARE)
                              if defender_alive else {})
        # Страховка сработала вместо боя — тыл здесь уже раскатан полным
        # прокатом (в бою с одними обозами он и есть всё войско), повторная
        # надбавка сверху вычитала бы по 30% поддержки каждый раз.
        insurance = True
    else:
        insurance = False
    if report["won"]:
        room = report["carry"]
        for resource, amount in (def_resources or {}).items():
            if room <= 0:
                break
            if resource == "silver":
                # Серебро — будущая донатная валюта: его не грабят ни в бою,
                # ни залогом в обоз. Из казны побеждённого оно не вывозится.
                continue
            taken = min(int(amount * loot_share), room)
            room -= taken
            if taken > 0:
                report["loot"][resource] = taken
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
    # Тыл (жрецы, целители, обоз) гибнет не в схватке, а при самом разгроме:
    # рать дрогнула и побежала — тыл накрывает. Победитель, устоявший в строю,
    # поддержки не теряет; дрогнувший, даже победив, теряет малую долю, а бегство
    # под конницей гонит потери выше. Проигравший здесь — та сторона, что
    # отступила (winner_a из движка); погоня уже учтена движком по строю, здесь
    # добавляется паника в тылу.
    won = report["won"]
    pursuit = bool(tactical.get("pursuit"))
    for code, count in support_losses(
            atk_support, loser=not won,
            fled=bool(tactical.get("retreat_a")),
            pursued=pursuit and not won).items():
        report["losses_a"][code] = report["losses_a"].get(code, 0) + count
    if defender_alive and not insurance:
        # При страховке (бой не состоялся) тыл защитника уже раскатан полным
        # прокатом выше — повторная надбавка списывала бы его дважды.
        for code, count in support_losses(
                def_support, loser=won,
                fled=bool(tactical.get("retreat_d")),
                pursued=pursuit and won).items():
            report["losses_d"][code] = report["losses_d"].get(code, 0) + count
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
        # Потери общей обороны сначала раскидываются по контингентам (так же,
        # как у атакующих), и только затем каждый контингент лечится своими
        # лекарями. Раньше лечение шло ДО раздачи — по пустым потерям, — а итог
        # общей обороны обнулялся; защитники выходили из боя бессмертными.
        report["losses_d"] = _apply_hero_loss_nerf(report["losses_d"], def_hero_flags or set())
        n = len(defender_contingents)
        for index, contingent in enumerate(defender_contingents):
            contingent["losses"] = {}
            for code, value in report["losses_d"].items():
                base, remainder = divmod(value, n)
                lost = base + (1 if index < remainder else 0)
                lost = min(lost, contingent.get("army", {}).get(code, 0))
                if lost:
                    contingent["losses"][code] = lost
        # Лечение — отдельно у каждого контингента: свои лекари берегут своих.
        report["losses_d"] = {}
        report["saved_d"] = {}
        for contingent in defender_contingents:
            healed, saved = apply_wounds(dict(contingent.get("losses", {})),
                                         contingent.get("army", {}),
                                         heal_mult=def_heal_mult)
            contingent["losses"] = healed
            contingent["saved"] = saved
            for code, count in healed.items():
                report["losses_d"][code] = report["losses_d"].get(code, 0) + count
            for code, count in saved.items():
                report["saved_d"][code] = report["saved_d"].get(code, 0) + count
        report["contingent_losses_d"] = [dict(c) for c in defender_contingents]
    else:
        report["losses_d"] = _apply_hero_loss_nerf(report["losses_d"], def_hero_flags or set())
        report["losses_d"], report["saved_d"] = apply_wounds(
            report["losses_d"], def_army, heal_mult=def_heal_mult)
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


# Пары секторов, которые в отчёте стоят одной строкой: иначе расстановка
# рати занимает семь строк и топит остальную летопись.
_DEPLOY_PAIRS = [
    (("левое крыло", "Левое крыло"), ("правое крыло", "Правое крыло")),
    (("центр", "Центр"), ("второй эшелон", "Второй эшелон")),
    (("тыл", "Тыл"), ("глубокий тыл", "Обоз")),
]


def _sector_text(section: dict | None) -> str:
    return ", ".join(f"{ru_name(c).capitalize()} ×{n}"
                     for c, n in (section or {}).items() if n > 0)


def _deployment_blocks(deployment: dict | None) -> list[str]:
    """Строи — коротко, по строке на группу секторов: авангард, крылья/центр и тыл."""
    deployment = deployment or {}
    blocks = []
    avant = _sector_text(deployment.get("передовая ударная линия"))
    if avant:
        blocks.append(f"Авангард: {avant}")
    for (key1, lbl1), (key2, lbl2) in _DEPLOY_PAIRS:
        parts = []
        left = _sector_text(deployment.get(key1))
        right = _sector_text(deployment.get(key2))
        if left:
            parts.append(f"{lbl1}: {left}")
        if right:
            parts.append(f"{lbl2}: {right}")
        if parts:
            blocks.append(" · ".join(parts))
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


# Погода и место боя. На исход они не влияют — это картина, а не правило,
# поэтому живут в зачине, а не рядом с настоящими модификаторами: под заголовком
# «Ратное поле» игрок искал в пейзаже механику, которой там нет. Но выдумкой они
# больше не являются: погода берётся из текущего сезона (`game/season.py`), а
# место — из самой клетки боя (`game/worldmap.py`: рельеф клетки и биом по
# широте). Раньше оба списка были общими и выбирались жребием: в июле могло
# мести, а «бой у кромки леса» шёл среди ровного поля.
SEASON_WEATHER = {
    "winter": [
        "Снежная крупа секёт лица, ветер рвёт знамёна.",
        "Мороз крепчает: дыхание белым паром, земля звенит под копытами.",
        "Низкое серое небо, снег визжит под сапогами.",
    ],
    "spring": [
        "Утренник сменился оттепелью: земля раскисла, ноги вязнут.",
        "Тёплый дождь моросит — доспехи тяжелеют от сырости.",
        "Весенний ветер несёт запах оттаявшей земли.",
    ],
    "summer": [
        "Знойный полдень; пыль стоит столбом над полем брани.",
        "Душно перед грозой — вдалеке ворчит гром.",
        "Ясный день; блеск доспехов слепит глаза с обеих сторон.",
    ],
    "autumn": [
        "Сырой туман стелется по земле, скрывая движения ратей.",
        "Холодный дождь сечёт — знамёна отяжелели от воды.",
        "Резкий ветер гонит по полю палую листву.",
    ],
}

# У края света своя непогода, и бывает она только в свой сезон: пурга в июле
# или суховей в январе — это уже не погода, а выдумка.
BIOME_WEATHER = {
    ("snow", "winter"): "Пурга метёт по тундре — в двух шагах ничего не видать.",
    ("snow", "autumn"): "С полуночи тянет стылой крупой, земля уже схватилась льдом.",
    ("desert", "summer"): "Суховей идёт по степи, неся горячую пыль.",
    ("desert", "spring"): "С полудня тянет сухим ветром — трава шуршит под ногами.",
}

# Рельеф клетки боя — из карты, а не из общего списка.
TERRAIN_LINES = {
    "🟩": "Поле ровное и открытое — до окоёма ни куста.",
    "🌲": "Поле стиснуто лесом — с флангов подступает чаща.",
    "🌾": "Поле перерезано балками, ковыль стоит по пояс.",
    "⛰": "Бой идёт на взгорье — окрест видно далеко.",
    "💧": "Поле у самой воды: в низине топь и осока.",
}
# Открытая ровность на краю света — не «ровное поле», а тундра или степь.
BIOME_PLAIN_LINES = {
    "snow": "Кругом тундра: стылая земля в пятнах снега, ветер с полуночи.",
    "desert": "Степь до самого горизонта — только ковыль под ветром.",
}

# Погода держится не на весь сезон, а на свой день и свой край: рати в одной
# округе в один день видят одно небо, а назавтра и в соседней округе — другое.
# Поэтому бой не переписывается по-новому при каждом открытии отчёта.
WEATHER_REGION = 20


def _hero_skill_lines(flags) -> list[str]:
    """Витяжьи механики, что были в бою, — словами понятными игроку."""
    from game.heroes import mechanic_rules
    return mechanic_rules(flags)


def _conditions_lines(report: dict, attacker: bool) -> list[str]:
    """Условия именно ЭТОГО боя: то, что действительно решало исход.

    Раньше здесь стояло «Ратное поле»: случайная погода, случайная местность,
    таблица «род против рода» (её игрок знает и без отчёта) и «перевес в сборке»
    — проценты без понятного смысла. Теперь блок собирается только из настоящих
    модификаторов боя: частокол и детинец, жрецы, витяжьи механики. Нет ни
    одного — нет и заголовка.
    """
    lines = []
    walls = report.get("walls") or {}
    chastokol = walls.get("chastokol", 0)
    detinets = walls.get("detinets", 0)
    wall_mult = ((1 + CHASTOKOL_DEFENSE_PER_LEVEL * chastokol)
                 * (1 + DETINETS_DEFENSE_PER_LEVEL * detinets))
    if wall_mult > 1.0:
        parts = []
        if chastokol:
            parts.append("частокол ур.{}".format(chastokol))
        if detinets:
            parts.append("детинец ур.{}".format(detinets))
        head = "Приступ на город" if attacker else "Наш город в осаде"
        where = "обороне врага" if attacker else "нашей обороне"
        lines.append("  🏰 {}: {} дают {} +{}% к силе.".format(
            head, " и ".join(parts), where, round((wall_mult - 1) * 100)))
    mine_c = report.get("caster_a" if attacker else "caster_d", 0) or 0
    foe_c = report.get("caster_d" if attacker else "caster_a", 0) or 0
    if mine_c or foe_c:
        parts = []
        if mine_c:
            parts.append("нашу на +{}%".format(mine_c))
        if foe_c:
            parts.append("вражескую на +{}%".format(foe_c))
        lines.append("  🕯 Жрецы усилили рати: " + ", ".join(parts) + ".")
    mine = _hero_skill_lines(report.get("hero_flags_a" if attacker else "hero_flags_d"))
    foe = _hero_skill_lines(report.get("hero_flags_d" if attacker else "hero_flags_a"))
    if mine:
        lines.append("  🎯 Наши витязи: " + _rules_line(mine) + ".")
    if foe:
        lines.append("  🎯 Витязи врага: " + _rules_line(foe) + ".")
    return (["⚙ Условия боя:"] + lines) if lines else []


def _rules_line(rules: list) -> str:
    """Механики витязей одной строкой. Больше двух не перечисляем — иначе
    строка уезжает за сотню знаков и её перестают читать."""
    if len(rules) <= 2:
        return "; ".join(rules)
    return "; ".join(rules[:2]) + " и другие"


PHASE_OPENERS = {
    # Первый ход — это залп и бросок передовых до сближения: зачин говорит
    # о том, что произошло, а не «рати ударили первыми» без подробностей.
    "первый удар": [
        "Первый удар обрушился на ряды ещё до сближения.",
        "Бой открылся дальним ударом — рати ещё на дистанции.",
        "Первый залп и дерзкий натиск открыли сечу.",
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
    "Рати мерятся силой — ни одна не берёт верх.",
    "Поле гудит от сечи, но перевеса нет ни у кого.",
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
    "Неприятель отвечает на наши удары лишь стонами.",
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
        "Над стенами долго кружил вражеский дождь из стрел, но камень устоял.",
    ],
    "сближение": [
        "Осаждающие долго топтались у подножия стен, готовя новый приступ.",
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


def _situation(row: dict, attacker: bool, seen: set, field: bool = False) -> str:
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
    # В поле у обороны нет ни вала, ни ворот — «зеркальные» осадные строки здесь
    # звучали бы про стены, которых нет. Берём полевые формулировки.
    siege_def = (not attacker) and not field
    deg_me = DEG_OURS_DEF if siege_def else DEG_OURS
    deg_foe = DEG_THEIRS_DEF if siege_def else DEG_THEIRS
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
        return _pick_unseen(FLANK_REAR_THEIRS_DEF if siege_def else FLANK_REAR_THEIRS, seen)
    if me_rear in ("под угрозой", "окружён"):
        return _pick_unseen(FLANK_REAR_OURS_DEF if siege_def else FLANK_REAR_OURS, seen)
    if row.get("morale_" + foe_k, 100) < 40:
        return _pick_unseen(MORALE_THEIRS_LOW_DEF if siege_def else MORALE_THEIRS_LOW, seen)
    if row.get("morale_" + me_k, 100) < 40:
        return _pick_unseen(MORALE_OURS_LOW_DEF if siege_def else MORALE_OURS_LOW, seen)
    lost_me = sum((row.get("sector_losses_" + me_k, {}) or {}).values())
    lost_foe = sum((row.get("sector_losses_" + foe_k, {}) or {}).values())
    if lost_foe > lost_me:
        return _pick_unseen(HIT_THEIRS_DEF if siege_def else HIT_THEIRS, seen)
    if lost_me > lost_foe:
        return _pick_unseen(HIT_OURS_DEF if siege_def else HIT_OURS, seen)
    # В чистом поле ни стен, ни осады — про «осаду идёт на равных» здесь
    # говорить нечего: полевая рать читает нейтральное описание.
    if field:
        return _pick_unseen(BALANCED, seen)
    return _pick_unseen(BALANCED_DEF_FELL if attacker else BALANCED_DEF, seen)


def _battle_lines(report: dict, attacker: bool) -> list[str]:
    """Художественная летопись боя: значимые ходы — по одному, тихие серии
    однотипных ходов сливаются в одну строку «Ходы N–M».

    Если бой затянулся, летопись не растягивается на десятки строк: показываем
    первые блоки, середину сжимаем многоточием и доводим до финала. Статс-строка
    выводится только при значимом изменении силы сторон — и подписана словами
    («силы: мы 99% · враг 22% · дух: мы 79 · враг 68»): без подписей «⚔118798 ·
    🛡32810 · дух 79/68» игрок не понимал, что это за числа и к кому они.
    """
    turns = report.get("turns", [])
    if not turns:
        return []
    me_k = "a" if attacker else "d"
    foe_k = "d" if attacker else "a"
    # Зачины фаз и «тихие» строки атакующего — про поле вообще, без стен;
    # у обороны в осаде — свои, про вал и ворота.
    siege_def = (not attacker) and not bool(report.get("field"))
    openers = PHASE_OPENERS_DEF if siege_def else PHASE_OPENERS
    merged = PHASE_MERGED_OPENERS_DEF if siege_def else PHASE_MERGED_OPENERS
    # Порог значимого изменения силы для показа статс-строки (15%).
    STAT_DELTA = 0.15
    # Сокращение: если значимых блоков больше, чем MAX_BLOCKS, середину сжимаем.
    MAX_BLOCKS = 6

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
    seen_open: set = set()
    seen_flavor: set = set()
    flavor_shown = 0
    lines = []
    prev_power_me = prev_power_foe = None
    base_me = report.get("power_a" if attacker else "power_d", 0)
    base_foe = report.get("power_d" if attacker else "power_a", 0)
    # Первый ход рассказывает то же событие, что и зачин боя, — отдаём его телу
    # первого хода, чтобы залп до сближения не описывался дважды.
    opening = _opening_chronicle(report.get("battle_state") or {}, attacker,
                                 bool(report.get("field")))
    prelude_done = False
    for entry in show:
        if entry is None:
            lines.append("… бой шёл своим чередом, и на поле копилась усталость и кровь.")
            continue
        i, j = entry
        first, last = turns[i], turns[j]
        phase = first.get("phase", "столкновение")
        if i == j:
            lines.append("Ход {} · {}".format(
                first.get("turn", 0),
                _pick_unseen(openers.get(phase, openers["столкновение"]), seen_open)))
        else:
            lines.append("Ходы {}–{} · {}".format(
                first.get("turn", 0), last.get("turn", 0),
                _pick_unseen(merged.get(phase, merged["столкновение"]), seen_open)))
        if not prelude_done and opening and phase == "первый удар":
            prelude_done = True
            lines += ["  " + p for p in opening]
        else:
            sit = _situation(first, attacker, seen, field=bool(report.get("field")))
            if sit:
                lines.append("  " + sit)
        # Флёвор: одна фраза на ход, не две склеенные.
        flav = (first.get("flavor_a") if attacker else first.get("flavor_d")) or ""
        if flav and flav not in seen_flavor and flavor_shown < 3:
            first_phrase = flav.split(". ")[0].rstrip(".")
            seen_flavor.add(flav)
            if first_phrase:
                flavor_shown += 1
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
            # Силы — в процентах от начала боя, а не шестизначными числами:
            # «⚔118798 · 🛡32810» не читалось никак, а доля рати видна сразу.
            lines.append("  силы: мы {}% · враг {}% · дух: мы {} · враг {}".format(
                _pair((_share(me_p[0], base_me), _share(me_p[1], base_me))),
                _pair((_share(foe_p[0], base_foe), _share(foe_p[1], base_foe))),
                _pair((me_m[0], me_m[1])), _pair((foe_m[0], foe_m[1]))))
    return lines


def _opening_chronicle(state: dict, attacker: bool, field: bool = False) -> list[str]:
    """Первый удар до основного сближения: залп стрелков и бросок наёмников.

    Строки идут телом первого хода летописи, а не отдельным заголовком: раньше
    тот же залп описывался дважды — сначала в «Начале боя», потом в «Ходе 1»,
    и игрок читал одно и то же дважды разными словами. У защитника — своё
    прочтение того же пролога: в осаде он стоит на валу, в поле — в строю.
    Каждое событие — своей строкой.
    """
    # В чистом поле нет ни стен, ни вала, ни штурмующих: у обороны своя речь.
    def _field_or(siege_text: str, field_text: str) -> str:
        return field_text if field else siege_text
    own = state.get("deployment_a" if attacker else "deployment_d", {}) or {}
    foe = state.get("deployment_d" if attacker else "deployment_a", {}) or {}
    own_strike = any((own.get("передовая ударная линия") or {}).values())
    foe_strike = any((foe.get("передовая ударная линия") or {}).values())
    own_ranged = any((own.get("второй эшелон") or {}).values())
    foe_ranged = any((foe.get("второй эшелон") or {}).values())
    parts = []
    if own_strike:
        parts.append("Наши наёмники первыми ринулись в бой и, исполнив свой кровавый труд, полегли на поле."
                     if attacker else
                     _field_or("Наши наёмники первыми встретили приступ у стен и полегли на валу.",
                               "Наши наёмники первыми приняли удар на себя и полегли в поле."))
    if own_ranged:
        parts.append("Наши стрелки дали первый залп до сближения ратей."
                     if attacker else
                     _field_or("Наши стрелки встретили штурмующих первым залпом со стен.",
                               "Наши стрелки дали первый залп до сближения ратей."))
    if foe_strike:
        parts.append("Вражеские наёмники ударили первыми, сея смерть в наших рядах."
                     if attacker else
                     _field_or("Вражеские наёмники бросились на приступ, сея смерть у наших стен.",
                               "Вражеские наёмники ударили первыми, сея смерть в наших рядах."))
    if foe_ranged:
        parts.append("Вражеские стрелы ударили по нашим рядам ещё до сближения."
                     if attacker else
                     _field_or("Стрелы осаждающих полетели на вал.",
                               "Вражеские стрелы ударили по нашим рядам ещё до сближения."))
    return parts


def _fmt_count(code: str, n: int) -> str:
    return "{} {}".format(ru_name(code), n)


def _fmt_counts(counts: dict) -> str:
    return ", ".join(_fmt_count(c, n) for c, n in counts.items())


def _list_lines(head: str, items: list, per_line: int = 4) -> list[str]:
    """Длинный перечень — по несколько единиц в строке.

    После боя потерь и добычи набирается на восемь-девять родов: всё в одну
    строку вытягивалось за сотню знаков, и её не читали. Первая строка несёт
    заголовок, продолжения идут с отступом в два знака.
    """
    if not items:
        return []
    return [(head if i == 0 else "  ") + ", ".join(items[i:i + per_line])
            for i in range(0, len(items), per_line)]


def _loss_lines(net: dict | None, saved: dict | None) -> list[str]:
    """Потери без провалов: выбывшие, вернувшиеся в строй и погибшие.

    `losses` — это уже ЧИСТЫЙ итог (за вычетом выхоженных). Если юнит выбыл,
    а лекари вернули его целиком, в чистом итоге его нет вовсе — и выходило,
    будто птиц «воскрешают» без потерь. Поэтому при лечении показываем
    и выбывших, и вернувшихся, и только потом — безвозвратных.
    """
    net = {c: n for c, n in (net or {}).items() if n}
    saved = {c: n for c, n in (saved or {}).items() if n}
    if not net and not saved:
        return []
    if not saved:
        return _list_lines("⚰ Погибли: ", [_fmt_count(c, n) for c, n in net.items()])
    gross = dict(net)
    for c, n in saved.items():
        gross[c] = gross.get(c, 0) + n
    lines = _list_lines("⚔ Выбыло из строя: ", [_fmt_count(c, n) for c, n in gross.items()])
    lines += _list_lines("💚 Вернулись в строй: ", [_fmt_count(c, n) for c, n in saved.items()])
    if net:
        lines += _list_lines("⚰ Погибли: ", [_fmt_count(c, n) for c, n in net.items()])
    return lines


def _ratio_num(value: float) -> str:
    if value >= 10:
        return "{:.0f}".format(value)
    return ("{:.1f}".format(value)).rstrip("0").rstrip(".")


def _ratio_words(mine: float, foe: float) -> str:
    """Перевес словами: игроку мало двух чисел, ему нужен их смысл."""
    if mine <= 0 and foe <= 0:
        return "сил нет"
    if mine <= 0:
        return "враг сильнее многократно"
    if foe <= 0:
        return "сопротивления нет"
    if mine > foe * 1.05:
        return "наш перевес ×{}".format(_ratio_num(mine / foe))
    if foe > mine * 1.05:
        return "перевес врага ×{}".format(_ratio_num(foe / mine))
    return "силы почти равны"


def _forces_line(report: dict, attacker: bool) -> str:
    """Силы сторон одной строкой: числа и сразу понятный перевес.

    Подписи «Наши силы:» и «Наша рать:» сохранены: игрок узнаёт знакомую
    строку, и это же ждут проверки старых тестов. В осаде у стороны есть
    оборона (город), в поле — только рать: там «оборона врага» звучала бы
    про стену, которой в чистом поле нет.
    """
    field = bool(report.get("field"))
    if attacker:
        foe_label = "рать врага" if field else "оборона врага"
        return "Наши силы: {} · {}: {} — {}".format(
            ceil(report["power_a"]), foe_label, ceil(report["power_d"]),
            _ratio_words(report["power_a"], report["power_d"]))
    mine_label = "Наша рать" if field else "Наша оборона"
    return "{}: {} · враг: {} — {}".format(
        mine_label, ceil(report["power_d"]), ceil(report["power_a"]),
        _ratio_words(report["power_d"], report["power_a"]))


def _survival_line(total: int, losses: dict) -> str:
    """Итог: сколько рати уцелело (в процентах и в штуках)."""
    left = max(0, total - sum(losses.values()))
    pct = round(left * 100 / total) if total else 0
    # «из 1 воина», «из 2 воинов»: после «из» нужен родительный падеж.
    unit = _ru_plural(total, "воина", "воинов", "воинов")
    return "⚔ Итог: рать уцелела на {}% ({} из {} {})".format(pct, left, total, unit)


# Фаза картины сечи → корзина работы лучников: их вклад стоит в своей фазе.
_GROUP_BUCKET = {"Стрельба": "дистанция", "Сближение": "сближение",
                 "Свалка": "свалка"}
# Корзина → словами: «дистанция: 365» читалось загадкой.
_BUCKET_WORD = {"дистанция": "на дистанции", "сближение": "на сближении",
                "свалка": "в свалке"}


# Картина сечи знает три фазы, как их и переживает игрок: сначала рати
# стреляются (первый залп и перестрелка — это одна и та же фаза), потом
# сближаются, потом рубятся вплотную.
_PHASE_TITLES = {"первый удар": "Стрельба", "стрельба": "Стрельба",
                 "сближение": "Сближение", "столкновение": "Свалка"}
_PHASE_ICONS = {"первый удар": "🏹", "стрельба": "🏹",
                "сближение": "⚔", "столкновение": "🗡"}


def _phase_group(phase: str) -> str:
    """К какой из трёх фаз картины относится ход боя."""
    return _PHASE_TITLES.get(phase or "", "Свалка")


def _ru_plural(count: int, one: str, few: str, many: str) -> str:
    """Русское согласование числительного: 1 враг · 2 врага · 5 врагов."""
    tail = count % 100
    if 11 <= tail <= 14:
        return many
    last = count % 10
    if last == 1:
        return one
    if last in (2, 3, 4):
        return few
    return many


def _morale_bar(morale: float) -> str:
    """Шкала духа на десять клеток: заполнена — держится, пустеет — ломается."""
    cells = 10
    filled = int(round(max(0.0, min(float(MORALE_CAP), morale)) / MORALE_CAP * cells))
    return "▓" * filled + "░" * (cells - filled)


def _pair(values: tuple) -> str:
    """«79» или «79→71»: двумя числами — только то, что вправду изменилось."""
    start, end = values
    return "{}".format(end) if start == end else "{}→{}".format(start, end)


def _share(part: float, total: float) -> int:
    """Сколько силы рати осталось — в процентах от начала боя."""
    return int(round(part * 100 / total)) if total else 0


def _phase_picture(report: dict, attacker: bool) -> list[str]:
    """Картина сечи: фазы боя, дистанция, дух ратей и работа лучников.

    Летопись рассказывает бой, но сам ход его приходилось собирать из реплик:
    сколько ходов рати ещё стрелялись, когда сошлись вплотную и на каком ходу
    дрогнули. Картина показывает это одним взглядом — и там же стоит работа
    лучников: в какой фазе сколько врагов они выбили. Каждая цифра подписана
    («мы», «враг», «дух»), а шкала объяснена в заголовке: иначе «▓▓▓» с числом
    читались как что угодно, только не дух рати.
    """
    turns = report.get("turns") or []
    if len(turns) < 2:
        return []
    me_k = "a" if attacker else "d"
    foe_k = "d" if attacker else "a"
    own_shots = report.get("ranged_a" if attacker else "ranged_d") or {}
    foe_shots = report.get("ranged_d" if attacker else "ranged_a") or {}
    # Соседние ходы одной фазы собираем в один блок: стрельба, сближение, свалка.
    groups: list = []
    for row in turns:
        phase = _phase_group(row.get("phase") or "столкновение")
        if groups and groups[-1][0] == phase:
            groups[-1][1].append(row)
        else:
            groups.append([phase, [row]])
    lines = ["📊 Сеча по фазам (дух — воля рати к бою: 100 держится, 0 бежит):"]
    for title, rows in groups:
        first, last = rows[0], rows[-1]
        d1, d2 = first.get("distance"), last.get("distance")
        span = "дистанция {} кл.".format(d1) if d1 == d2 \
            else "дистанция {}→{} кл.".format(d1, d2)
        turn_lo, turn_hi = first.get("turn", 1), last.get("turn", 1)
        turn_txt = "ход {}".format(turn_lo) if turn_lo == turn_hi \
            else "ходы {}–{}".format(turn_lo, turn_hi)
        lines.append("   {} {} · {} · {}".format(
            _PHASE_ICONS.get(first.get("phase") or "", "·"), title,
            turn_txt, span))
        bucket = _GROUP_BUCKET.get(title)
        killed, lost = own_shots.get(bucket, 0), foe_shots.get(bucket, 0)
        if killed or lost:
            parts = []
            if killed:
                parts.append("наши лучники выбили {} {}".format(
                    killed, _ru_plural(killed, "врага", "врага", "врагов")))
            if lost:
                parts.append("вражеские лучники выбили {} наших".format(lost))
            lines.append("      🏹 " + " · ".join(parts))
        me_m1, me_m2 = first.get("morale_" + me_k, 0), last.get("morale_" + me_k, 0)
        foe_m1, foe_m2 = first.get("morale_" + foe_k, 0), last.get("morale_" + foe_k, 0)
        lines.append("      дух: мы {} {} · враг {} {}".format(
            _pair((me_m1, me_m2)), _morale_bar(me_m2),
            _pair((foe_m1, foe_m2)), _morale_bar(foe_m2)))
    return lines


def _header_lines(report: dict, attacker: bool) -> list[str]:
    """Шапка летописи: расстановка ратей и картина сечи по фазам."""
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
    # Картина фаз идёт перед летописью: сначала костяк боя (сколько ходов
    # стрелялись, когда сошлись, где дрогнули), потом рассказ о нём.
    chart = _phase_picture(report, attacker)
    lines += chart or _archer_totals(report, attacker)
    return lines


def _archer_totals(report: dict, attacker: bool) -> list[str]:
    """Работа лучников за весь бой — когда картины фаз нет (бой в один ход).

    В обычном бою вклад лучников стоит в той самой фазе, где они били: видно,
    на дистанции или в свалке они проредили врага. Здесь он остаётся строкой
    на весь бой — чтобы цифры не пропали вовсе.
    """
    own = report.get("ranged_a" if attacker else "ranged_d") or {}
    foe = report.get("ranged_d" if attacker else "ranged_a") or {}
    lines = []
    own_total = sum(own.values())
    if own_total:
        detail = " · ".join("{}: {}".format(_BUCKET_WORD.get(b, b), own[b])
                             for b in SHOT_BUCKET_ORDER if own.get(b))
        lines.append("🏹 Наши лучники сразили {} {} ({}).".format(
            own_total, _ru_plural(own_total, "врага", "врага", "врагов"), detail))
    foe_total = sum(foe.values())
    if foe_total:
        detail = " · ".join("{}: {}".format(_BUCKET_WORD.get(b, b), foe[b])
                             for b in SHOT_BUCKET_ORDER if foe.get(b))
        lines.append("🏹 Вражеские лучники выбили наших воинов — {} ({}).".format(
            foe_total, detail))
    return lines


def _is_undefended(report: dict) -> bool:
    """Город без защитников: power_d == 0 и ни одного хода боя."""
    return report["won"] and round(report.get("power_d", 0)) == 0 and not report.get("turns")


# Как называется полевая сеча в отчёте: вылазка, деблокада, перехват, встречный
# бой. Города в ней нет, поэтому и вердикт — про поле, а не про городище.
_FIELD_HEADS = {
    "meet": "Встречный бой",
    "sortie": "Вылазка",
    "relief": "Деблокада",
    "intercept": "Перехват",
    "raid": "Налёт в поле",
    "rob": "Грабёж",
}


def _field_head(report: dict) -> str:
    return _FIELD_HEADS.get(report.get("objective"), "Бой в поле")


def _field_verdict(report: dict, attacker: bool) -> str:
    """Вердикт полевого боя: ни города, ни стен — только кто удержал поле.

    Раньше обе стороны читали городские формулировки («Защита городища
    «X» пала»), хотя бой шёл в поле: у рати в чистом поле нет ни вала, ни
    посадского двора, который можно потерять или удержать.
    """
    head = _field_head(report)
    won = report["won"]
    if attacker:
        return ("⚔ {}: поле осталось за нами — вражеская рать отступила.".format(head)
                if won else
                "⚔ {}: поле осталось за неприятелем — наша рать отступила.".format(head))
    return ("⚔ {}: мы не удержали поле — рать отступила.".format(head) if won else
            "🛡 {}: мы удержали поле — вражеская рать отступила.".format(head))


# --- Художественный каркас летописи: зачин, перелом, финал ---

# Зачин боя: как вышли рати. Погода живёт отдельно — иначе зачин и туман
# дважды говорили бы про ветер и знамёна.
_SCENE_OPENERS_A = [
    "Рать вышла на поле — впереди ощетинился строй вражеских копий.",
    "Земля гудела под тысячей ног: рать шла на бой, и копья звенели о щиты.",
    "Трубы запели над строем — рать двинулась вперёд.",
]
_SCENE_OPENERS_D = [
    "Защитники замерли на валу: за спинами — дома и очаги, впереди — тьма вражеских стягов.",
    "На стенах ни звука: каждый знал — отступать некуда, за валами их городище.",
    "Защитники перехватили копья крепче: рать врага уже близко.",
]
# Полевой бой: та же сторона, но ни вала, ни посадa за спиной — там рать
# выходит навстречу врагу, а не отсиживается за стенами.
_SCENE_OPENERS_D_FIELD = [
    "Наша рать встала в чистом поле — позади только обоз и вольный ветер.",
    "Рати сошлись на открытом месте: укрыться негде, вся надежда на строй.",
    "Наше войско вышло на поле и выровняло ряды: за спиной остались дома и очаги.",
]


def _weather_line(place, season: str | None = None, day: int | None = None) -> str:
    """Погода боя — из сезона, а формулировка — из дня и края.

    Сезон берётся из `game/season.py`, край — из биома широты клетки. Сама
    формулировка выбирается по (день, округа, биом): она одинакова для одной
    округи в один день и меняется на другой день — то есть держится как
    настоящая погода, а не подбрасывается заново при каждом отчёте.
    """
    from game import worldmap
    if season is None:
        from game.season import current_season_key
        season = current_season_key()
    if day is None:
        from datetime import date
        day = date.today().timetuple().tm_yday
    x = y = None
    if place:
        x, y = int(place[0]), int(place[1])
    biome = worldmap.biome_at_y(y) if y is not None else None
    # Особый случай края света (пурга в тундре зимой) важнее общего списка сезона.
    special = BIOME_WEATHER.get((biome, season))
    if special:
        return special
    lines = SEASON_WEATHER.get(season) or SEASON_WEATHER["summer"]
    if x is None or y is None:
        return lines[0]
    seed = "{}|{}|{}|{}|{}".format(day, x // WEATHER_REGION, y // WEATHER_REGION,
                                   biome, season)
    return random.Random(seed).choice(lines)


def _terrain_line(place) -> str:
    """Место боя — по клетке: рельеф берём с карты, биом — по широте."""
    from game import worldmap
    if not place:
        # Без места (старый отчёт, тестовый бой) — нейтральное ровное поле.
        return TERRAIN_LINES["🟩"]
    x, y = int(place[0]), int(place[1])
    base = worldmap.terrain_base(worldmap.terrain_at(x, y))
    if base == "🟩":
        plain = BIOME_PLAIN_LINES.get(worldmap.biome_at_y(y))
        if plain:
            return plain
    return TERRAIN_LINES.get(base, TERRAIN_LINES["🟩"])


def _scene_lines(attacker: bool, report: dict) -> list[str]:
    """Зачин боя: как вышли рати, какая стояла погода и какое было место.

    Погода и место — картина, а не правило: на исход боя они не влияют, поэтому
    идут сразу за зачином, а не под заголовком модификаторов. Берутся они из
    правды мира: погода — из сезона, место — из клетки боя (`report["place"]`).
    """
    field = bool(report.get("field"))
    if attacker:
        openers = _SCENE_OPENERS_A
    else:
        openers = _SCENE_OPENERS_D_FIELD if field else _SCENE_OPENERS_D
    place = report.get("place")
    return ["{} {}".format(_pick_seq(*openers), _weather_line(place)),
            _terrain_line(place)]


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
    # В поле перелом — про строй и напор, в осаде — про вал и штурм.
    field = bool(report.get("field"))
    if my_won:
        win_lines = (
            ("Перелом наступил на {}-м ходу: строй неприятеля был прорван, и его ряды покатились назад.",
             "На {}-м ходу вражеская линия лопнула — рать хлынула в пролом.")
            if attacker else
            (("Перелом наступил на {}-м ходу: неприятель дрогнул — его напор иссяк на середине поля.",
              "На {}-м ходу враг потерял строй и отступил, не выдержав боя.")
             if field else
             ("Перелом наступил на {}-м ходу: натиск штурмующих захлебнулся — враг откатился от стен.",
              "На {}-м ходу неприятель потерял строй и отступил, не выдержав обороны.")))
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
            (("Перелом наступил на {}-м ходу: наш строй был прорван, и поле осталось за врагом.",
              "На {}-м ходу нас прорвали — рать искала спасения в отступлении.")
             if field else
             ("Перелом наступил на {}-м ходу: вал не выдержал, и враг ворвался в городище.",
              "На {}-м ходу оборона пала — штурмующие хлынули за частокол.")))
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


_CLOSING_WIN_A_FIELD = [
    "Поле осталось за нами: трубы смолкли, и рать стала на отдых среди брошенных щитов.",
    "Отступление врага обратилось в бегство — до самого окоёма поле было нашим.",
    "Победа в чистом поле: рать подняла знамя над полем брани.",
]
_CLOSING_LOSE_D_FIELD = [
    "Наша рать отошла с поля, унося раненых и злобу.",
    "Поле осталось за врагом: рать отступила, но не рассыпалась.",
    "Нас одолели в поле — уцелевшие уходили, унося знамя.",
]
_CLOSING_WIN_D_FIELD = [
    "Мы удержали поле: враг отступил, и рать осталась на месте боя.",
    "Неприятель откатился, оставив подранков и брошенные щиты, — поле за нами.",
    "Ряды выстояли: поле осталось за нами, и рать не сдвинулась с места.",
]


def _closing_line(report: dict, attacker: bool) -> str:
    field = bool(report.get("field"))
    if attacker:
        win = _CLOSING_WIN_A_FIELD if field else _CLOSING_WIN_A
        # Проигрыш атакующего и в поле, и под стенами читается одинаково:
        # рать уходит с поля строем, а не рассыпается.
        return _pick_seq(*(win if report["won"] else _CLOSING_LOSE_A))
    if field:
        return _pick_seq(*(_CLOSING_LOSE_D_FIELD if report["won"] else _CLOSING_WIN_D_FIELD))
    return _pick_seq(*(_CLOSING_LOSE_D if report["won"] else _CLOSING_WIN_D))


# Художественные строки взятия города без боя (сторожа разбежалась, защит нет).
_TAKE_NO_BATTLE_A = [
    "Городище «{}» не выставило защитников — рать вошла без боя, и знамя вознеслось над валом.",
    "Створы «{}» распахнулись сами: некому было держать оборону, и город сдался без сопротивления.",
    "«{}» встретил нас молчанием пустых стен — рать вступила на вал без единого удара.",
]


def format_for_attacker(report: dict, city_name: str, owner: str,
                        loot_pending: bool = False) -> str:
    city_name = city_name or "Городище"
    # loot_pending: трофеи ещё в пути с обозом — их начислят по возвращении рати.
    loot_head = "📦 Обоз везёт добычу" if loot_pending else "📦 Добыча сдана на склад"
    loot_tail = " — сдаст по возвращении рати" if loot_pending else ""
    # Город без защитников: победа без боя — без расстановки, начала боя и потерь.
    if _is_undefended(report):
        verdict = _pick_seq(*[s.format(city_name) for s in _TAKE_NO_BATTLE_A])
        lines = [verdict, f"Наши силы: {ceil(report['power_a'])} | Оборона: нет защитников"]
        if report.get("army_a_total"):
            n = report["army_a_total"]
            lines.append("⚔ Рать вошла в город целым строем — {} {}.".format(
                n, _ru_plural(n, "воин", "воина", "воинов")))
        if report.get("loot"):
            loot_lines = _list_lines(loot_head + ": ",
                                     ["{} +{}".format(RES_NAMES.get(r, r), v)
                                      for r, v in report["loot"].items()], per_line=3)
            loot_lines[-1] += loot_tail
            lines += loot_lines
        return "\n".join(lines)
    if report.get("field"):
        # В поле город не берут и не теряют: вердикт — про то, за кем осталось поле.
        verdict = _field_verdict(report, True)
    else:
        verdict = f"⚔ Городище «{city_name}» ({owner}) взято приступом!" if report["won"] else f"🛡 Поход на «{city_name}» завершился неудачей."
    lines = [verdict, _forces_line(report, True)]
    lines += _scene_lines(True, report)
    lines += _conditions_lines(report, True)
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
    lines += _loss_lines(report.get("losses_a"), report.get("saved_a"))
    if report.get("army_a_total"):
        lines.append(_survival_line(report["army_a_total"], report.get("losses_a", {})))
    if report.get("loot"):
        loot_lines = _list_lines(loot_head + ": ",
                                 ["{} +{}".format(RES_NAMES.get(r, r), v)
                                  for r, v in report["loot"].items()], per_line=3)
        loot_lines[-1] += loot_tail
        lines += loot_lines
    if report.get("slaves"):
        lines.append("⛓ В полон уведено: {} жителей — проданы за {} золота".format(
            report["slaves"], report.get("slave_gold", 0)))
    if report.get("pursuit"):
        # Преследует только победитель: если мы бежали, гонится вражеская конница.
        if report["won"]:
            if report.get("objective") in ("attack", "rob", "slaves", "siege"):
                # Взяли город: гнать бегущих можно только до ворот — в самом
                # городе конный бой уже не идёт.
                lines.append("🏇 Наша конница гнала бегущих до самых городских ворот.")
            else:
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
            n = report["army_a_total"]
            lines.append("⚔ Рать неприятеля вошла в город — {} {}.".format(
                n, _ru_plural(n, "воин", "воина", "воинов")))
        if report.get("loot"):
            lines += _list_lines("📦 Потеряно: ",
                                 ["{} −{}".format(RES_NAMES.get(r, r), v)
                                  for r, v in report["loot"].items()], per_line=3)
        return "\n".join(lines)
    if report.get("field"):
        verdict = _field_verdict(report, False)
    else:
        verdict = (f"🛡 Защита городища «{city_name}» пала." if report["won"]
                   else f"🛡 Защита городища «{city_name}» устояла — приступ отбит.")
    lines = [verdict, _forces_line(report, False)]
    lines += _scene_lines(False, report)
    lines += _conditions_lines(report, False)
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
        lines.append("🏳 Наше знамя пало — рать пошатнулась." if report.get("field")
                     else "🏳 Наше знамя пало — оборона пошатнулась.")
    lines += _loss_lines(report.get("losses_d"), report.get("saved_d"))
    if report.get("army_d_total"):
        lines.append(_survival_line(report["army_d_total"], report.get("losses_d", {})))
    # Что именно вывезли из казны: защитник раньше не видел этого вовсе —
    # только в отчёте о сдаче города без боя.
    if report.get("won") and report.get("loot"):
        lines += _list_lines("📦 Потеряно: ",
                             ["{} −{}".format(RES_NAMES.get(r, r), v)
                              for r, v in report["loot"].items()], per_line=3)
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
