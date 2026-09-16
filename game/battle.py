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
    CITY_STORM_EDGE,
    START_MORALE, MORALE_CAP, MOMENTUM_PER_LOSS_DIFF, MORALE_EXCHANGE_COST,
    ENCIRCLED_MORALE_COST, VOLLEY_MORALE_PENALTY, FRONTLESS_MORALE_COST,
    RANGED_SHOT_COLLISION_MULT, RANGED_SHOT_CLOSING_MULT,
    COUNTERS, INFANTRY_SHIELD, SHIELD_MELEE_RATIO, CAVALRY_DISORG,
    FLYING_COUNTER_SUPPRESS, RANGED_SHOT_COEF,
    WING_SUPERIORITY, WING_BREAK_SUPERIORITY, WING_DAMAGE_BONUS,
    FORMATION_BROKEN_SHARE, FORMATION_THINNED_SHARE,
    MORALE_WEAK_LIMIT, MORALE_BROKEN_LIMIT,
    MORALE_WEAK_DAMAGE, MORALE_BROKEN_DAMAGE,
    HEROISM_CHANCE, HEROISM_LIMIT_PER_BATTLE, HEROISM_EDGE,
    HEROISM_STAND_MORALE, HEROISM_WING_MORALE, HEROISM_MERCENARY_MORALE,
    HEROISM_BREACH_MORALE,
    PURSUIT_SHARE, PURSUIT_DISORG_MULT, PURSUIT_HP_PER_MAN, FIELD_TIE_CHANCE,
    BATTLE_START_DISTANCE, BATTLE_DISTANCE_STEP,
    PHASE_SHOOTING_MAX, PHASE_CLOSING_MAX,
    CASTER_BONUS_PER_MAN, CASTER_BONUS_HALF_MANA,
    WINNER_TROOP_SHARE, LOSER_TROOP_SHARE, WIN_LOOT_SHARE,
    WOUND_SHARE_MIN, WOUND_SHARE_MAX, WOUND_HEAL_HP,
    WALL_DEFENSE_PER_LEVEL, WALL_SAP_PER_MAN, WALL_SAP_CLOSING_SHARE,
    WALL_TRAIN_MULT, WALL_STONE_WITHOUT_TRAIN, WALL_TRAIN_NEEDED_FROM,
    WALL_EDGE_FLOOR, WALL_EDGE_SPAN,
    WALL_BREACH_DAMAGE_BONUS, WALL_BREACH_MORALE, WALL_LADDER_HP_PER_MAN,
    WALL_GATE_KINDS, WALL_ASSAULT_PATIENCE, WALL_STUCK_MORALE_COST, WALL_EDGE_CAP,
    SUPPORT_LOSER_SHARE, SUPPORT_FLEE_SHARE, SUPPORT_PURSUIT_SHARE,
    HERO_SHIELD_SKILL, HERO_DISORG_SKILL, HERO_SUPPRESS_SKILL,
    HERO_VOLLEY_STRIKES, HERO_MERCENARY_SURVIVE_SHARE, HERO_MORALE_FLOOR,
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
    initiative: str = "нейтральна"
    momentum: float = 0.0
    flanks_a: FlankState = field(default_factory=FlankState)
    flanks_d: FlankState = field(default_factory=FlankState)
    formation_a: str = "крепок"
    formation_d: str = "крепок"
    # Чем подорван дух рати: причина → сколько духа она унесла (или вернула).
    # Это не украшение: без такой записи «дух 48→11» в картине сечи читается
    # как чей-то злой умысел — непонятно, отчего рать сломалась.
    morale_cause_a: dict = field(default_factory=dict)
    morale_cause_d: dict = field(default_factory=dict)
    events: list[str] = field(default_factory=list)
    # Геройства, случившиеся с каждой ратью: вид — чтобы одна и та же доблесть
    # не повторялась, а всего их не больше HEROISM_LIMIT_PER_BATTLE.
    hero_kinds_a: set = field(default_factory=set)
    hero_kinds_d: set = field(default_factory=set)
    pursuit: bool = False
    objective: str = "поход"
    deployment_a: dict = field(default_factory=dict)
    deployment_d: dict = field(default_factory=dict)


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


def _spend_morale(state: BattleState, side: str, delta: float, cause: str) -> None:
    """Сдвинуть дух рати и запомнить, чем именно он сдвинут.

    Дух меняет многое: свои потери, чужие залпы, обход, окружение, пролом,
    доблести. Отчёт показывает только итог — «дух 48→11», и игрок не знает,
    что именно его сломало. Здесь каждая правка ложится в книгу причин
    (delta < 0 — убыло, > 0 — прибыло), а отчёт печатает крупнейшие из них.
    """
    if not delta:
        return
    key = "morale_a" if side == "a" else "morale_d"
    was = float(getattr(state, key))
    now = max(0.0, min(float(MORALE_CAP), was + delta))
    if now == was:
        return
    setattr(state, key, now)
    book = state.morale_cause_a if side == "a" else state.morale_cause_d
    book[cause] = book.get(cause, 0.0) + (now - was)


def _kept_share(now: dict, start: dict) -> float:
    """Какая доля строя устояла: боевые рода, а не весь состав рати.

    Обоз и тыл в схватку не входят, и считать победу по ним нельзя: рать,
    которая потеряла весь строй, но сохранила возчиков, «сохранила бы»
    больше. Доля считается от того же состава, что и в начале боя.
    """
    began = _combat_count(start)
    return _combat_count(now) / began if began else 0.0


def _morale_floor(state: BattleState, side: str, floor: float, cause: str) -> None:
    """Поднять дух до нижней границы — и только поднять, не опустить.

    Стена и витязь рать держат: ниже порога её дух не падает. В бою это
    писалось как max(порог, дух), и знак был не важен — а вот в книге причин
    важен: без этой проверки «стена держит» само опускало бы дух гарнизона
    до порога, то есть делало бы ровно обратное своему имени.
    """
    value = state.morale_a if side == "a" else state.morale_d
    if value < floor:
        _spend_morale(state, side, floor - value, cause)


def _morale_damage_mult(morale: float) -> float:
    """Насколько сильно бьёт рать при таком духе.

    Раньше дух только решал, кто уйдёт первым, и на сам бой не влиял: слова
    «зыбок» и «изнемог» в отчёте были ярлыками. Теперь изнемогающая рать и
    дерётся хуже — пороги те же, что у ступеней в отчёте.
    """
    if morale < MORALE_BROKEN_LIMIT:
        return 1.0 - MORALE_BROKEN_DAMAGE
    if morale < MORALE_WEAK_LIMIT:
        return 1.0 - MORALE_WEAK_DAMAGE
    return 1.0


def _heroism(state: BattleState, side: str, gain: float, kind: str,
             behind: bool = False, roll: bool = True) -> bool:
    """Геройство рати: дух растёт. True — если оно и вправду случилось.

    Геройство — не награда за победу, а вызов судьбе. Доблести двух родов:

    * дело (обет наёмников, взятый пролом, — `roll=False`)
      творится непременно: его сделали, и рать от него крепче;
    * удача боя (стойкость под перевесом, смятое крыло, — `roll=True`) бывает
      только у того, кто уступает духом (`behind=True`): у ведущей рати чудес
      не случается. Значит, бой можно переломить, но нельзя этим злоупотребить.

    Доблесть не творится дважды одним и тем же способом, и всего их бывает не
    больше HEROISM_LIMIT_PER_BATTLE на рать — иначе бой не кончится.
    """
    kinds = state.hero_kinds_a if side == "a" else state.hero_kinds_d
    if kind in kinds or len(kinds) >= HEROISM_LIMIT_PER_BATTLE:
        return False
    if behind:
        mine, foe = ((state.morale_a, state.morale_d) if side == "a"
                     else (state.morale_d, state.morale_a))
        if mine >= foe:
            return False
    if roll and random.random() > HEROISM_CHANCE:
        return False
    kinds.add(kind)
    # В книгу причин доблесть идёт своим именем: «обет наёмников», «смятое
    # крыло», — иначе в отчёте всё было бы свалено в одно слово «доблести».
    _spend_morale(state, side, gain, kind)
    return True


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
           field: bool = False, undisciplined: bool = False) -> tuple[str, str, str] | None:
    """Событие стороны: (вид, текст атакующему, текст защитнику).

    Тексты идут парой, чтобы обе стороны читали одно событие зеркально,
    а вид («volley», «mercenary», «flank», «flying») нужен отчёту: по нему он
    решает, рассказывать ли событие вовсе — открывающий залп и так виден
    в фазе «Стрельба».

    field=True — бой в чистом поле: там нет ни стен, ни осаждающих, поэтому
    зеркальные строки не поминают ни вал, ни приступ. undisciplined=True —
    сторона бьётся толпой: она не замышляет обходов, поэтому событий о
    крыльях у неё нет (счётчики, щиты и разгон при этом тоже отключены).
    """
    if first and own.get("mercenary", 0):
        return ("mercenary",
                "Наёмники первыми ринулись в бой, обрушив удар на передние ряды.",
                "Вражеские наёмники ринулись в бой, обрушив удар на наши передние ряды."
                if field else
                "Вражеские наёмники бросились на приступ, сея смерть у наших стен.")
    if first and own.get("ranged", 0):
        return ("volley",
                "Стрелки дали первый залп до сближения ратей.",
                "Вражеские стрелы ударили по нашим рядам ещё до сближения."
                if field else
                "Стрелы осаждающих застучали по валу.")
    if not undisciplined and own.get("cavalry", 0) > enemy.get("cavalry", 0) * WING_SUPERIORITY and own.get("cavalry", 0):
        return ("flank",
                "Конница начала обход вражеского крыла.",
                "Вражеская конница пошла в обход — крылья держат строй.")
    if own.get("flying", 0) and enemy.get("ranged", 0):
        return ("flying",
                "Ловчие птицы ударили с неба по вражеским стрелкам.",
                "Вражеские стрелки захлебнулись под ударами птиц с неба.")
    return None


def _wall_train_mult(wall: dict, perks: dict, sap_rounds: int) -> float:
    """Во сколько раз осадный обоз ускоряет пролом на этом ходу.

    Без обоза (марш не «Осада») остаётся только пехота с топорами — множитель
    единица. «Стрельницы» (VII уровень) бьют по обозу: каждый ход осадной
    работы его вклад слабеет, пока не останутся только топоры. Счёт идёт именно
    по ходам работы у стены, а не по ходам боя: иначе обоз успевал сгореть ещё
    на перестрелке, до которой ему дела нет.
    """
    if not wall.get("train"):
        return 1.0
    harass = float(perks.get("train_harass", 0.0) or 0.0)
    decay = max(0.0, 1.0 - harass * max(0, sap_rounds))
    return 1.0 + (WALL_TRAIN_MULT - 1.0) * decay


def _battle_engine(atk: dict, deff: dict, atk_power: float, def_power: float,
                   max_rounds: int = MAX_ROUNDS, objective: str = "поход",
                   atk_support: dict | None = None,
                   atk_flags: set | None = None, def_flags: set | None = None,
                   damage_coef: float | None = None,
                   morale_attrition: float | None = None,
                   morale_exchange: float | None = None,
                   def_support: dict | None = None,
                   field: bool = False,
                   atk_undisciplined: bool = False,
                   def_undisciplined: bool = False,
                   wall: dict | None = None) -> dict:
    # Летальность, давление потерь на дух и голос размена крови можно
    # переопределить для отдельного вида боя (у орды Архикургана своя
    # калибровка: она дерётся толпой, и мерить её строем нельзя).
    # field=True — бой в чистом поле: там нечего удерживать, поэтому при полном
    # равенстве исход решает жребий, а не молчаливое преимущество обороны.
    # undisciplined=True — сторона дерётся толпой без строя: у неё не работают
    # счётчики родов, крылья, щиты и разгон конницы (орда Архикургана).
    # wall — стена городища (game/wall.py): прочность, перки уровня, есть ли
    # осадный обоз. Пока она цела, за ней держатся лучники, её бонус работает
    # в обороне, а штурмующие бьют пролом; пала — оборона осталась без стены.
    coef = BATTLE_DAMAGE_COEF if damage_coef is None else damage_coef
    attrition = BATTLE_MORALE_ATTRITION if morale_attrition is None else morale_attrition
    # Насколько громко дух слушает размен крови. У орды это число своё: она
    # дерётся толпой и вразнобой, и мерить её тем же голосом, что строй, нельзя.
    exchange_cost = MORALE_EXCHANGE_COST if morale_exchange is None else morale_exchange
    # Пустая стена не защищает: если за ней некому стоять, она не считается.
    if wall and _combat_count(deff) <= 0:
        wall = None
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
    # Стена городища: прочность тает по ходам, пока не сделан пролом. Перки
    # уровня дают лучникам залп и укрытие, подавляют обход крыльев, губят
    # штурмующих на лестницах и смягчают сам пролом.
    wall_perks = dict((wall or {}).get("perks") or {})
    wall_hp_left = float((wall or {}).get("hp", 0) or 0)
    wall_breach_round: int | None = None
    wall_ladder_kills = 0
    wall_gave_up = False
    # Ход, на котором пала воля рати. Движок знает его точно, и только он:
    # в строках ходов дух округлён, и «18» там может быть настоящим порогом,
    # а может — округлённым 18.4, на котором бой шёл дальше.
    retreat_round = None
    wall_sap_rounds = 0
    for round_no in range(1, max(1, min(MAX_ROUNDS, max_rounds)) + 1):
        state.round = round_no
        state.distance = max(0, BATTLE_START_DISTANCE - round_no * BATTLE_DISTANCE_STEP)
        state.phase = _phase(state.distance, round_no, a)
        if _combat_count(a) <= 0 or _combat_count(d) <= 0:
            break
        # Численность строя на начало хода. Считаем её до первого удара: залп
        # и бросок наёмников бьют ещё до сближения, и без этого «выбыло за ход»
        # не видело бы самого начала боя — того самого, где рать и ломается.
        start_a, start_d = sum(a.values()), sum(d.values())
        # Дух влияет на удар: изнемогающая рать бьёт слабее. Берём его до боя
        # этого хода — рать бьётся так, какова она на его начало.
        morale_mult_a = _morale_damage_mult(state.morale_a)
        morale_mult_d = _morale_damage_mult(state.morale_d)
        # Доблести этого хода: их может выпасть не одна, и каждая идёт в летопись.
        hero_a_texts: list = []
        hero_d_texts: list = []
        # Цела ли стена на этот ход. Пока цела — она укрытие для лучников и
        # защита для строя; после пролома от неё остаётся только «Боевой ход»
        # (IX уровень): лучники ещё несколько ходов бьют со стены.
        # Пустая стена не защищает: без живого гарнизона на валу она уже не
        # держит ни лучников, ни строй.
        wall_intact = bool(wall) and wall_hp_left > 0 and _combat_count(d) > 0
        wall_hold = int(wall_perks.get("hold", 0) or 0)
        on_wall = wall_intact or (wall_breach_round is not None
                                  and round_no - wall_breach_round <= wall_hold)
        wall_shot = float(wall_perks.get("shot", 0.0) or 0.0) if on_wall else 0.0
        wall_cover = float(wall_perks.get("cover", 0.0) or 0.0) if on_wall else 0.0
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
        strike_d = _pre_strike(a, a_bonus, shot_mult) * volley_a * morale_mult_a
        strike_a = _pre_strike(d, d_bonus, shot_mult) * volley_d * morale_mult_d
        # Лучники на стене: их залп сильнее, а по ним самим бьют хуже — они
        # стоят за бруствером. В поле такого преимущества нет ни у кого.
        if on_wall:
            strike_a *= 1 + wall_shot
            strike_d *= max(0.1, 1 - wall_cover)
        # Отдельно — только залп лучников (без наёмников): его работу и покажем
        # в отчёте по фазам.
        ranged_d = _ranged_damage(a, a_bonus, shot_mult) * volley_a * morale_mult_a \
            * (max(0.1, 1 - wall_cover) if on_wall else 1.0)
        ranged_a = _ranged_damage(d, d_bonus, shot_mult) * volley_d * morale_mult_d \
            * (1 + wall_shot if on_wall else 1.0)
        if strike_d and "volley" in a_flags and round_no == 1:
            _spend_morale(state, "d", -VOLLEY_MORALE_PENALTY, "volley")
        if strike_a and "volley" in d_flags and round_no == 1:
            _spend_morale(state, "a", -VOLLEY_MORALE_PENALTY, "volley")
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
            # Наёмников в бою было столько-то: их обет — не гибель, а доблесть,
            # и рать, за которую они полегли, от неё только крепче духом.
            merc_a, merc_d = a.get("mercenary", 0), d.get("mercenary", 0)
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
            if merc_a and _heroism(state, "a", HEROISM_MERCENARY_MORALE, "mercenary",
                                   roll=False):
                hero_a_texts.append("Наёмники исполнили свой обет — рать воспрянула.")
            if merc_d and _heroism(state, "d", HEROISM_MERCENARY_MORALE, "mercenary",
                                   roll=False):
                hero_d_texts.append("Наёмники исполнили свой обет — рать воспрянула.")
        if _combat_count(a) <= 0 or _combat_count(d) <= 0:
            # Первый удар успел решить исход — всё равно записываем этот ход,
            # чтобы летопись не оказалась пустой (напр. атака одними наёмниками).
            if rows:
                break
        # Осадная работа: пехота с топорами и обоз бьют стену, пока она стоит.
        # В фазе сближения работа идёт вполсилы — штурмующие ещё подходят.
        if wall_intact and state.phase in ("сближение", "столкновение"):
            sap = a.get("melee", 0) * WALL_SAP_PER_MAN
            if state.phase == "сближение":
                sap *= WALL_SAP_CLOSING_SHARE
            sap *= _wall_train_mult(wall, wall_perks, wall_sap_rounds)
            wall_sap_rounds += 1
            # Пролом делают с перевесом в силах: при равенстве сапёры почти не
            # работают, полуторный перевес даёт полную работу (см. balance.py).
            edge = (_combat_count(a) / max(1, _combat_count(d)) - 1.0) * WALL_EDGE_SPAN
            sap *= max(WALL_EDGE_FLOOR, min(WALL_EDGE_CAP, edge))
            if not wall.get("train") and (
                    int(wall.get("level", 0) or 0) >= WALL_TRAIN_NEEDED_FROM
                    or wall_perks.get("stone")):
                # Без осадного обоза высокую стену за время приступа не
                # разгрызть: работа идёт в четверть силы. Низкую стену
                # ломают и топорами — для того порог и есть.
                sap *= WALL_STONE_WITHOUT_TRAIN
            wall_hp_left = max(0.0, wall_hp_left - sap)
            if wall_hp_left <= 0:
                wall_breach_round = round_no
                wall_intact = False
                on_wall = wall_hold > 0
                breach_morale = WALL_BREACH_MORALE * float(
                    wall_perks.get("breach_morale", 1.0) or 1.0)
                _spend_morale(state, "d", -breach_morale, "breach")
                state.events.append("Стена проломлена — штурмующие ворвались за стену.")
                # Пролом — не новость для летописи: о нём говорит строка стены
                # в «условиях боя». Поэтому от пролома берём только то, чего там
                # нет, — дух, что он придал штурмующим; и об этом скажет книга
                # причин («пролом взят +6»), а не второй рассказ о стене.
                _heroism(state, "a", HEROISM_BREACH_MORALE, "stormed", roll=False)
        # Штурм вязнет: покуда стена стоит, она давит на дух штурмующих — рать
        # отходит сама, не дожидаясь, пока её выбьют до последнего воина.
        if wall_intact and objective in WALL_GATE_KINDS and state.phase != "стрельба":
            _spend_morale(state, "a", -WALL_STUCK_MORALE_COST, "wall")
        # «Смола и камни»: штурмующие гибнут на лестницах, пока стена держится.
        ladder_share = float(wall_perks.get("ladder", 0.0) or 0.0)
        if wall_intact and ladder_share and state.phase != "стрельба" and _combat_count(a):
            want = max(1, round(ladder_share * _combat_count(a)))
            before_ladder = dict(a)
            _kill_by_health(a, want * WALL_LADDER_HP_PER_MAN)
            for code, cnt in before_ladder.items():
                delta = cnt - a.get(code, 0)
                if delta > 0:
                    pre_loss_a[code] = pre_loss_a.get(code, 0) + delta
                    wall_ladder_kills += delta
        # Бонус стены к обороне тает вместе с самой стеной: пробитая стена
        # укрывает хуже целой, а после пролома не даёт ничего. Иначе бой
        # решался бы одним порогом — «пробили сразу или не пробили вовсе».
        def_now = def_power
        if wall:
            full = max(1e-6, float(wall.get("defense_mult", 1.0) or 1.0))
            share = (wall_hp_left / wall["hp"]) if wall.get("hp") else 0.0
            share = max(0.0, min(1.0, share))
            def_now = def_power / full * (1 + (full - 1) * share)
        ratio = max(1, atk_power + def_now)
        # Урон остаётся дробным: целые воины гибнут по накопленному урону, а
        # дробный остаток добивает одного с шансом по его доле. Округление до
        # целых раньше гарантировало каждой стороне по убийству за ход и для
        # малых ратей затирало всякое соотношение сил.
        hp_a, hp_d = _hp_pool(a), _hp_pool(d)
        damage_to_a = hp_a * def_now / ratio * coef * (1 + d_bonus) * morale_mult_d
        damage_to_d = hp_d * atk_power / ratio * coef * (1 + a_bonus) * morale_mult_a
        if wall_breach_round is not None:
            # Пролом открыт — удар по городу идёт через него.
            damage_to_d *= 1 + WALL_BREACH_DAMAGE_BONUS
        if round_no == 1:
            if a.get("cavalry", 0) > d.get("cavalry", 0):
                damage_to_d *= (1 - disorg_a)
            if d.get("cavalry", 0) > a.get("cavalry", 0):
                damage_to_a *= (1 - disorg_d)
        if a.get("melee", 0) * SHIELD_MELEE_RATIO >= d.get("cavalry", 0):
            damage_to_a *= (1 - shield_a)
        if d.get("melee", 0) * SHIELD_MELEE_RATIO >= a.get("cavalry", 0):
            damage_to_d *= (1 - shield_d)
        # Удар по крыльям зависит от фактического перевеса конницы и летунов.
        # «Башня» (VI уровень) глушит обход: за стеной крыло не обойти.
        wing_a = a.get("cavalry", 0) + a.get("flying", 0)
        wing_d = d.get("cavalry", 0) + d.get("flying", 0)
        if not atk_undisciplined and wing_a > wing_d * WING_SUPERIORITY and wing_a:
            wing_bonus = WING_DAMAGE_BONUS
            if wall_intact and wall_perks.get("wing"):
                wing_bonus = 1 + (wing_bonus - 1) * float(wall_perks["wing"])
            damage_to_d *= wing_bonus
            # Смятое крыло — доблесть конницы, и она поднимает дух рати.
            if _heroism(state, "a", HEROISM_WING_MORALE, "wing", behind=True):
                hero_a_texts.append("Конница смяла вражеское крыло — рать воспрянула.")
        if not def_undisciplined and wing_d > wing_a * WING_SUPERIORITY and wing_d:
            damage_to_a *= WING_DAMAGE_BONUS
            if _heroism(state, "d", HEROISM_WING_MORALE, "wing", behind=True):
                hero_d_texts.append("Конница смяла вражеское крыло — рать воспрянула.")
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
        # Дух двигают два голоса, и в книге причин они стоят порознь: «размен
        # крови» — кому ход дался дороже (голос боя, он и решает исход), и
        # «потери» — просто усталь от своей убыли (вполголоса). Порознь видно,
        # чего рать не вынесла: размена или своей крови.
        # Ход отбит в свою пользу — если вражеский удар лёг на его строй тяжелее,
        # чем его — на наш. Меру берём в HP, а не в головах: урон в головах идёт
        # целыми воинами, и на малой рати один воин — это два процента, то есть
        # дух скакал бы от случая к случаю. Эта же мера — та, которой движок
        # бьёт: она говорит, чьи удары весомее.
        edge = (damage_to_d / max(1.0, hp_d)) - (damage_to_a / max(1.0, hp_a))
        _spend_morale(state, "a", edge * exchange_cost, "exchange")
        _spend_morale(state, "d", -edge * exchange_cost, "exchange")
        _spend_morale(state, "a", -rel_loss_a * attrition, "losses")
        _spend_morale(state, "d", -rel_loss_d * attrition, "losses")
        state.initiative = "наша" if state.momentum >= 15 else "вражеская" if state.momentum <= -15 else "нейтральна"
        state.formation_a = _formation_state(a, initial_a)
        state.formation_d = _formation_state(d, initial_d)
        _flank_status(a, d, state.flanks_a)
        _flank_status(d, a, state.flanks_d)
        if state.flanks_a.rear == "окружён":
            _spend_morale(state, "a", -ENCIRCLED_MORALE_COST, "encircled")
            if "Наша рать окружена; пути к отступлению почти сомкнулись." not in state.events:
                state.events.append("Наша рать окружена; пути к отступлению почти сомкнулись.")
        if state.flanks_d.rear == "окружён":
            _spend_morale(state, "d", -ENCIRCLED_MORALE_COST, "encircled")
            if "Вражеская рать окружена; её строй охвачен смятением." not in state.events:
                state.events.append("Вражеская рать окружена; её строй охвачен смятением.")
        # Витязь крепит дух: Зареслав Вещий не даёт рати пасть духом до последнего.
        for side, flags in (("a", a_flags), ("d", d_flags)):
            if "spirit" in flags:
                _morale_floor(state, side, HERO_MORALE_FLOOR, "hero")
        # Событие хранится парами: «что увидит атакующий / что увидит защитник».
        event_a, event_d, event_kind = "", "", ""
        for ev in (_event(state, a, d, "a", round_no == 1, field, atk_undisciplined),
                   _event(state, d, a, "d", round_no == 1, field, def_undisciplined)):
            if ev:
                # Событие решает первая сработавшая сторона; пара уже зеркальна.
                event_kind, event_a, event_d = ev
                break
        if state.formation_a == "прорван" and "Наш строй начал рассыпаться под натиском неприятеля." not in state.events:
            event_kind = "formation"
            event_a, event_d = ("Наш строй начал рассыпаться под натиском неприятеля.",
                                "Строй неприятеля рассыпался — его натиск захлебнулся."
                                if field else
                                "Строй осаждающих рассыпался у стен — их натиск захлебнулся.")
        if state.formation_d == "прорван" and "Центр неприятеля дрогнул, и его строй был прорван." not in state.events:
            event_kind = "formation"
            event_a, event_d = ("Центр неприятеля дрогнул, и его строй был прорван.",
                                "Центр нашего строя подался, но рать держится."
                                if field else
                                "Центр нашей обороны подался, но вал пока держит.")
        if wall_breach_round == round_no:
            # Пролом — событие хода: дальше его рассказывают «условия боя»,
            # где стоит и прочность стены. Вид ставим, чтобы отчёт не повторил
            # этот факт ещё и в списке событий.
            event_kind = "breach"
            event_a = "Стена проломлена — штурмующие ворвались за стену."
            event_d = "Стена пала — неприятель ворвался в пролом."
        if event_a and event_a not in state.events:
            state.events.append(event_a)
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
                     "event_a": event_a, "event_d": event_d, "event_kind": event_kind,
                     # Доблести хода — у каждой своя сторона: чудо не бывает общим.
                     "hero_a": hero_a_texts, "hero_d": hero_d_texts,
                     # Сколько воинов выбыло именно за этот ход: по этому числу
                     # отчёт говорит, где у рати сломался строй, а не только
                     # «сколько всего уцелело». Изменение строя считает сам ход
                     # (before − after), а не оценка по духу.
                     "dead_a": max(0, start_a - after_a),
                     "dead_d": max(0, start_d - after_d)})
        # Остались без передней линии (конницы, летунов и пехоты) — держаться
        # больше нечем: стрелкам некого прикрывать. Такая рать теряет дух
        # на глазах и вскоре бежит, но не рассыпается мгновенно: пару ходов она
        # ещё огрызается, как обычно и бывает в бою.
        if _combat_count(d) and not _has_front(d) and _has_front(a):
            _spend_morale(state, "d", -FRONTLESS_MORALE_COST, "frontless")
        if _combat_count(a) and not _has_front(a) and _has_front(d):
            _spend_morale(state, "a", -FRONTLESS_MORALE_COST, "frontless")
        # Стойкость против сильнейшего: рать стоит под чужим перевесом — и её
        # дух крепнет. Это шанс для того, кто уступает силой, и одна из тех
        # случайностей боя, из-за которых исход не решается заранее.
        if def_power >= atk_power * HEROISM_EDGE and state.morale_a > RETREAT_MORALE:
            if _heroism(state, "a", HEROISM_STAND_MORALE, "stand", behind=True):
                hero_a_texts.append("Ратники стоят против сильнейшего — дух крепнет.")
        if atk_power >= def_power * HEROISM_EDGE and state.morale_d > RETREAT_MORALE:
            if _heroism(state, "d", HEROISM_STAND_MORALE, "stand", behind=True):
                hero_d_texts.append("Ратники стоят против сильнейшего — дух крепнет.")
        # Стена держит гарнизон: покуда она цела, защитники не разбегаются.
        # Город берут проломом, а не переломом духа обороны.
        if wall_intact and objective in WALL_GATE_KINDS:
            _morale_floor(state, "d", RETREAT_MORALE + 1, "wall_hold")
        if wall_intact and objective in WALL_GATE_KINDS \
                and round_no >= WALL_ASSAULT_PATIENCE:
            # Приступ захлебнулся: пролома нет, а гарнизон держится. Рать
            # отходит, не дожидаясь, пока её выбьют под стеной до последнего.
            wall_gave_up = True
            break
        if state.morale_a <= RETREAT_MORALE or state.morale_d <= RETREAT_MORALE:
            retreat_round = round_no
            break
    # Стена ещё стоит — значит и гарнизон стоит: защитники держатся за ней,
    # пока не сделан пролом или не кончилось терпение штурмующих.
    # Стена стоит — гарнизон не разбегается: город берут проломом, а не тем,
    # что защитники пали духом. Порога бегства для этого мало: правило «чья рать
    # надломленнее, та и ушла» обходило его стороной — гарнизон с духом 19 уходил
    # с поля, оставив неприступный город за спиной.
    wall_holds = bool(wall and wall_hp_left > 0 and _combat_count(d) > 0
                      and objective in WALL_GATE_KINDS)
    if wall_holds:
        _morale_floor(state, "d", RETREAT_MORALE + 1, "wall_hold")
    retreat_a = state.morale_a <= RETREAT_MORALE or wall_gave_up
    retreat_d = state.morale_d <= RETREAT_MORALE
    if not retreat_a and not retreat_d and _combat_count(a) and _combat_count(d):
        # Никто не бежал до конца ходов, но одна рать надломлена сильнее другой —
        # поле остаётся за той, чей дух крепче. Решила его дух, а не счёт — и
        # решила на последнем ходу боя.
        if state.morale_a < state.morale_d and state.morale_a <= CRITICAL_MORALE:
            retreat_a = True
            retreat_round = round_no
        elif (state.morale_d < state.morale_a and state.morale_d <= CRITICAL_MORALE
                and not wall_holds):
            retreat_d = True
            retreat_round = round_no
    decided_by_score = False
    keep_a = _kept_share(a, initial_a)
    keep_d = _kept_share(d, initial_d)
    # Кто удержал поле. Дрогнула одна рать — исход ясен, тут поле и город
    # не отличаются.
    if retreat_a and not retreat_d:
        winner_a = False
    elif retreat_d and not retreat_a:
        winner_a = True
    elif field:
        # Полевой бой (перехват рати или каравана, вылазка, деблокада, лагерь):
        # держаться не за что — ни стен, ни ворот. Коли никто не сломил
        # соперника — дрогнули обе рати или никто не дрогнул до конца ходов, —
        # поле остаётся за тем, кто сохранил большую долю своего строя.
        # Раньше здесь сравнивался дух, и выходило, что рать, выбившая втрое
        # больше врагов, уходила с поля только оттого, что её дух на единицу
        # ниже: исход близкого боя решал пункт духа, а не счёт боя. Дух решает
        # другое — кто из ратей не выдержал и ушёл; коли не выдержали обе,
        # судить надо по тому, что они сделали на поле.
        decided_by_score = True
        winner_a = keep_a > keep_d if keep_a != keep_d \
            else random.random() < FIELD_TIE_CHANCE
    elif retreat_a and retreat_d:
        # Штурм: обе рати разом откатились — никто не сломил соперника, а
        # позиция осталась за обороной: город стоит, осада не удалась.
        winner_a = False
    else:
        # Штурм без бегства до конца ходов: приступ захлебнулся. Здесь счёт
        # потерь не решает: городу мало сохранить строй — его надо взять,
        # а для этого нужно перевесить живого силой (а не долей), и при
        # равенстве позиция остаётся за обороной. Если же у города стоит целая
        # стена и пролома так и не сделали — города не взяли: оборону берут
        # проломом или сломленным духом (WALL_GATE_KINDS).
        winner_a = _combat_count(a) > _combat_count(d) * CITY_STORM_EDGE
        if (wall and wall_breach_round is None and _combat_count(d) > 0
                and objective in WALL_GATE_KINDS):
            # Стена устояла, и есть кому её держать — города не взяли.
            winner_a = False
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
            "retreat_round": retreat_round,
            "decided_by_score": decided_by_score, "keep_a": keep_a, "keep_d": keep_d,
            "wall_hp_left": round(wall_hp_left), "wall_breach_round": wall_breach_round,
            "wall_ladder_kills": wall_ladder_kills, "wall_gave_up": wall_gave_up,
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
                morale_exchange: float | None = None,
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
                          morale_exchange=morale_exchange,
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
                def_art_defense: float = 1.0,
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
                siege_train: bool = False,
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
                                  learned=def_learned,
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
    # Стена городища: прочность, перки уровня и осадный обоз. Только у города —
    # в чистом поле стены нет. «Крепостное дело» усиливает саму стену, а не
    # общую оборону: раньше оно молча добавляло +20% любой обороне, даже когда
    # за спиной не было ни одного тына.
    wall = None
    if not field and defender_alive and chastokol_level:
        from game.wall import wall_defense_mult as _wall_def
        from game.wall import wall_hp as _wall_hp
        from game.wall import wall_perks as _wall_perks
        wall = {"level": int(chastokol_level),
                "hp": _wall_hp(chastokol_level, def_learned),
                "defense_mult": _wall_def(chastokol_level),
                "train": bool(siege_train),
                "perks": _wall_perks(chastokol_level)}
    tactical = _battle_engine(atk_combat, def_combat, power_a, power_d,
                               MAX_ROUNDS if march_kind not in ("raid", "rob") else SHORT_BATTLE_ROUNDS, march_kind,
                               atk_support, atk_flags=atk_hero_flags, def_flags=def_hero_flags,
                               def_support=def_support, field=field, wall=wall)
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
              # Сколько воинов стоит в строю на начало боя: только боевые рода —
              # обоз, лекари и жрецы в схватку не вступают. По этим числам отчёт
              # говорит, как истончался строй по фазам.
              "combat_a_total": sum(atk_combat.values()),
              "combat_d_total": sum(def_combat.values()),
              "turns": tactical["turns"], "battle_state": tactical["state"].__dict__,
              "events": tactical["state"].events, "pursuit": tactical["pursuit"],
              # Чем решился близкий бой: если никто не сломил соперника, поле
              # берут счётом потерь, а не пунктом духа. Доли строя — для строки
              # «почему» в отчёте.
              "decided_by_score": bool(tactical.get("decided_by_score")),
              # Ход, на котором пала воля проигравшей рати: «дрогнула на 7-м ходу»
              # берётся отсюда, а не из строк ходов — там дух округлён.
              "retreat_round": tactical.get("retreat_round"),
              "keep_a": tactical.get("keep_a", 0.0),
              "keep_d": tactical.get("keep_d", 0.0),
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
    if wall:
        # Что стало со стеной: сколько прочности снесли, был ли пролом и на
        # каком ходу. Из этих чисел отчёт и летопись берут свои строки.
        report["wall"] = {
            "level": wall["level"],
            "hp": wall["hp"],
            "hp_left": tactical.get("wall_hp_left", wall["hp"]),
            "breach_round": tactical.get("wall_breach_round"),
            "breached": tactical.get("wall_breach_round") is not None,
            "gave_up": tactical.get("wall_gave_up", False),
            "train": wall["train"],
            "ladder_kills": tactical.get("wall_ladder_kills", 0),
        }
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


def _pick_seq(*options):
    """Случайный вариант из набора равнозначных художественных формулировок."""
    return options[random.randrange(len(options))]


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
    модификаторов боя: стена, жрецы, витяжьи механики. Нет ни одного — нет и
    заголовка.
    """
    lines = []
    # Стена говорит о себе сама: сколько у неё было прочности, сколько осталось
    # и был ли пролом. Раньше здесь стоял процент к силе обороны — число без
    # понятного игроку смысла и без единого способа на него повлиять.
    wall = report.get("wall") or {}
    if wall:
        from game.wall import wall_title
        title = wall_title(wall.get("level", 0))
        hp, left = wall.get("hp", 0), wall.get("hp_left", 0)
        if wall.get("breached"):
            lines.append("  🏰 {} проломлена на {}-м ходу — бой пошёл за стеной.".format(
                title, wall.get("breach_round")))
        else:
            # Стена устояла: говорим и о том, чем её ломают. Без осадного обоза
            # пролома не будет — это и есть ответ на «почему не вышло».
            parts = ["устояла: пролом не сделан (прочность {} из {})".format(left, hp)
                     if left < hp else "встретила приступ целой"]
            if not wall.get("train"):
                parts.append("осадного обоза в походе не было")
            lines.append("  🏰 {} {}.".format(title, " · ".join(parts)))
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
    """Механики витязей одной строкой — только названия, без объяснений.

    Больше двух не перечисляем: иначе строка уезжает за сотню знаков и её
    перестают читать.
    """
    if len(rules) <= 2:
        return ", ".join(rules)
    return ", ".join(rules[:2]) + " и другие"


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
    """Потери: одна строка безвозвратных и одна — про тех, кого выходили лекари.

    `losses` — это уже ЧИСТЫЙ итог (за вычетом выхоженных). Раньше здесь было
    три списка — «выбыло из строя», «вернулись в строй» и «погибли», — и третий
    почти дословно повторял первый: игрок читал одни и те же восемь родов
    трижды и всё равно должен был сам вычитать одно из другого. Теперь главное
    стоит дважды: кого не вернём и кого вернули лекари; роды идут по величине
    потерь — самое дорогое видно первым. Если род вылечили целиком, он остаётся
    виден в строке лекарей: иначе выходило «лекари воскрешают без потерь».
    """
    net = {c: n for c, n in (net or {}).items() if n}
    saved = {c: n for c, n in (saved or {}).items() if n}
    if not net and not saved:
        return []
    lines = []
    if net:
        order = sorted(net.items(), key=lambda item: (-item[1], ru_name(item[0])))
        lines += _list_lines("⚔ Потери: ",
                             ["{} −{}".format(ru_name(c), n) for c, n in order])
    if saved:
        lines += _list_lines("💚 Лекари вернули в строй: ",
                             ["{} +{}".format(ru_name(c), n) for c, n in saved.items()])
    return lines


def _ratio_num(value: float) -> str:
    if value >= 10:
        return "{:.0f}".format(value)
    return ("{:.1f}".format(value)).rstrip("0").rstrip(".")


def _forces_line(report: dict, attacker: bool) -> str:
    """Силы сторон одной строкой: только числа, без приговора.

    Перевес словами стоит в «причине» — там он и читается как причина исхода.
    В двух соседних строках один и тот же «перевес ×1.1» игрок читал как
    повтор, а без него строка стала парой к «Воины: у нас … · у врага …».

    Подписи «Наши силы:» и «Наша рать:» сохранены: игрок узнаёт знакомую
    строку, и это же ждут проверки старых тестов. В осаде у стороны есть
    оборона (город), в поле — только рать: там «оборона врага» звучала бы
    про стену, которой в чистом поле нет.
    """
    field = bool(report.get("field"))
    if attacker:
        foe_label = "рать врага" if field else "оборона врага"
        return "Наши силы: {} · {}: {}".format(
            ceil(report["power_a"]), foe_label, ceil(report["power_d"]))
    mine_label = "Наша рать" if field else "Наша оборона"
    return "{}: {} · враг: {}".format(
        mine_label, ceil(report["power_d"]), ceil(report["power_a"]))


def _pursuit_clause(report: dict, attacker: bool) -> str | None:
    """Погоня — хвост итоговой строки, а не отдельное известие.

    Раньше погоня стояла своей строкой после итога: выходило четыре концовки
    подряд. Теперь это одна фраза о том, чем бой кончился для бегущих.
    """
    if not report.get("pursuit"):
        return None
    # Гонит всегда победитель — значит, для победившего это «наша» конница,
    # а для бежавшего «вражеская», с какой бы стороны он ни был.
    mine_won = report["won"] if attacker else not report["won"]
    if not mine_won:
        return "вражеская конница бросилась в погоню"
    if not attacker:
        return "наша конница бросилась в погоню"
    # Взяли город: гнать бегущих можно только до ворот — в самом городе
    # конного боя уже нет.
    if report.get("objective") in ("attack", "rob", "slaves", "siege"):
        return "наша конница гнала бегущих до самых городских ворот"
    return "наша конница продолжила преследование отступающих"


def _survival_line(total: int, losses: dict, tail: str | None = None) -> str:
    """Итог: сколько рати уцелело (в процентах и в штуках) и что было после."""
    left = max(0, total - sum(losses.values()))
    pct = round(left * 100 / total) if total else 0
    # «из 1 воина», «из 2 воинов»: после «из» нужен родительный падеж.
    unit = _ru_plural(total, "воина", "воинов", "воинов")
    line = "⚔ Итог: рать уцелела на {}% ({} из {} {})".format(pct, left, total, unit)
    return line + " — " + tail + "." if tail else line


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


# Ступени духа: порог, цвет клеток, слово о духе рати и что это слово значит
# для боя. Слова одной мерки — краткие сказуемые в летописном ладу: твёрд —
# крепок — зыбок — изнемог — надломлен — сломлен. Последняя ступень — ровно
# RETREAT_MORALE: на этих числах рать не «слабеет духом», а бежит, и слово
# называет это прямо («сломлен» — тот же корень, что в движке и балансе:
# «дух защитников не сломлен»); «надломлен» — то самое CRITICAL_MORALE, за
# которым бой уже надломлен. Цвет идёт по тем же порогам, что и слово, —
# картинка не спорит с текстом. Четвёртый столбец — что ступень отнимает
# у удара. Границы столбца — те же числа, что в движке (MORALE_WEAK_LIMIT,
# MORALE_BROKEN_LIMIT), поэтому подпись не обещает потерю, которой рать не
# несёт: «зыбок» бьёт ещё в полную силу — и цены у него нет. Раньше было
# пять ступеней, и «зыбок» стоял с ценой −10%, которая на самом деле начиналась
# только со следующей ступени.
_MORALE_STEPS = (
    (85, "🟩", "твёрд", ""),
    (70, "🟩", "крепок", ""),
    (MORALE_WEAK_LIMIT, "🟨", "зыбок", ""),
    (MORALE_BROKEN_LIMIT, "🟧", "изнемог",
     ", удар −{}%".format(int(MORALE_WEAK_DAMAGE * 100))),
    (RETREAT_MORALE + 1, "🟥", "надломлен",
     ", удар −{}%".format(int(MORALE_BROKEN_DAMAGE * 100))),
    (0, "🟥", "сломлен", ", удар −{}%, бежит".format(int(MORALE_BROKEN_DAMAGE * 100))),
)


def _morale_meter(morale: float) -> str:
    """Дух рати: пять клеток, ступень словом и что эта ступень значит.

    Раньше стояла полоса из десяти «▓▓░░», и главное — по ней было видно только
    число, которое и так стояло рядом: у бегущей рати читалась вереница пустых
    клеток, а понять, что рать сломалась, приходилось по цифре. Теперь клетки
    подкрашены по состоянию, а слово называет ступень и её цену: дух твёрд (рать
    верит в победу), крепок, зыбок (заколебалась, но бьёт в полную силу),
    изнемог (удар слабее), надломлен (на исходе), сломлен (бежит).
    """
    value = max(0.0, min(float(MORALE_CAP), morale))
    cells = 5
    filled = int(round(value / MORALE_CAP * cells))
    colour, word, cost = _MORALE_STEPS[-1][1], _MORALE_STEPS[-1][2], _MORALE_STEPS[-1][3]
    for border, cell_colour, step_word, step_cost in _MORALE_STEPS:
        if value >= border:
            colour, word, cost = cell_colour, step_word, step_cost
            break
    return "{}{} {}{}".format(colour * filled, "⬜" * (cells - filled), word, cost)


def _pair(values: tuple) -> str:
    """«79» или «79→71»: двумя числами — только то, что вправду изменилось."""
    start, end = values
    return "{}".format(end) if start == end else "{}→{}".format(start, end)


def _ranks_line(label: str, start: int, end: int, arrows: int,
                arrow_label: str, m1: float, m2: float) -> str:
    """Строка одной стороны в фазе: строй, доля стрел и дух — в одном месте.

    Работа лучников раньше шла отдельной строкой («наши лучники выбили 170
    врагов») и читалась новостью о себе: непонятно было ни чей это убыток,
    ни входит ли он в «потери» ниже. Теперь стрелы названы долей убыли того
    самого строя, о котором идёт речь, а на фазе стало по строке на сторону.
    """
    ranks = "{} {}".format(label, _pair((start, end)))
    if arrows:
        ranks += ", из них {} — от {}".format(arrows, arrow_label)
    return "      {} · дух {} {}".format(ranks, _pair((m1, m2)), _morale_meter(m2))


def _phase_picture(report: dict, attacker: bool) -> list[str]:
    """Картина сечи: фазы боя, дистанция, строй, стрелы и дух ратей.

    Летопись рассказывает бой, но сам ход его приходилось собирать из реплик:
    сколько ходов рати ещё стрелялись, когда сошлись вплотную и на каком ходу
    дрогнули. Картина показывает это одним взглядом: на каждой фазе по строке
    на сторону — сколько у неё осталось в строю, какую долю убыли сняли чужие
    стрелы и каким стал её дух. Всё об одной стороне стоит в одной строке,
    чтобы не приходилось складывать убыток из трёх мест.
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
    # Заголовок без объяснения правил: игроку показываем ход боя, а не
    # пересказ того, как устроен дух, — для этого есть справка «Инфо».
    lines = ["📊 Сеча по фазам:"]
    # Численность строя на начало каждой фазы берём из прошлой строки боя:
    # в её конце — после боя того хода. Так «в строю» читается тем же способом,
    # что и дух: от чего пришли и чем кончили.
    prev_me = report.get("combat_a_total" if attacker else "combat_d_total") or 0
    prev_foe = report.get("combat_d_total" if attacker else "combat_a_total") or 0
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
        # Сколько в строю осталось к концу фазы (после боя её последнего хода):
        # в конце отчёта цифры есть, но там уже не видно, где рать кончилась.
        # Конец берём у обоих один — по последнему ходу фазы (раньше у врага
        # брался первый ход, и «вражеский 2120→2017» показывал не конец фазы).
        end_me = last.get("attackers" if attacker else "defenders") or prev_me
        end_foe = last.get("defenders" if attacker else "attackers") or prev_foe
        bucket = _GROUP_BUCKET.get(title)
        arrows_foe = own_shots.get(bucket, 0)    # сколько сняли наши стрелы
        arrows_me = foe_shots.get(bucket, 0)     # сколько сняли вражеские
        me_m1, me_m2 = first.get("morale_" + me_k, 0), last.get("morale_" + me_k, 0)
        foe_m1, foe_m2 = first.get("morale_" + foe_k, 0), last.get("morale_" + foe_k, 0)
        lines.append(_ranks_line("наш строй", prev_me, end_me, arrows_me,
                                 "вражеских стрел", me_m1, me_m2))
        lines.append(_ranks_line("вражеский строй", prev_foe, end_foe, arrows_foe,
                                 "наших стрел", foe_m1, foe_m2))
        prev_me, prev_foe = end_me, end_foe
    lines += _morale_cause_lines(report, attacker)
    return lines


# Чем движок объясняет дух рати: ключ книги причин → (как читает своя сторона,
# как читает чужая). Чужое названо глазами читателя: их залпы для нас — «залпы
# врага», наши для них — «наши залпы».
_MORALE_CAUSES = (
    # Размен крови — главный голос: кому ход дался дороже. Знак говорит сам
    # за себя: «размен крови −37» — наша рать платила за ход дороже вражеской.
    ("exchange", "размен крови", "размен крови"),
    ("losses", "потери", "потери"),
    ("volley", "залпы врага", "наши залпы"),
    ("breach", "пролом", "пролом"),
    ("wall", "вязнем у стены", "вязнет у стены"),
    ("wall_hold", "стена держит", "стена держит"),
    ("encircled", "окружение", "окружение"),
    ("frontless", "нет переднего строя", "нет переднего строя"),
    # Доблести — каждая своим именем: в книге причин видно, какая именно
    # подняла дух, а не безликое «доблести +11».
    ("mercenary", "обет наёмников", "обет вражеских наёмников"),
    ("stormed", "пролом взят", "пролом взят врагом"),
    ("wing", "крыло врага смято", "наше крыло смято"),
    ("stand", "стойкость под перевесом", "стойкость врага под перевесом"),
    ("hero", "витязь крепит дух", "витязь врага крепит дух"),
)


# Мельче этого причины в отчёт не идут: два пункта духа ничего не решают.
_MORALE_CAUSE_MIN = 3
# Длиннее этого строка причин не становится: игрок её не читает, а причины
# мелкие уходят и так — поэтому список обрывается по ширине, не по числу.
_CAUSE_LINE_WIDTH = 100


def _morale_cause_lines(report: dict, attacker: bool) -> list[str]:
    """Отчего двигался дух ратей — крупнейшие причины каждой стороны.

    Картина сечи говорит, что дух пал («дух 48→11»), но не говорит отчего:
    рать словно сломалась сама. Книгу причин ведёт `_spend_morale`, а здесь
    из неё берём три крупнейшие — сперва то, что дух подорвало, потом то,
    что его держало («+» у чужих доблестей и целой стены).
    """
    state = report.get("battle_state", {})
    book_me = state.get("morale_cause_a" if attacker else "morale_cause_d") or {}
    book_foe = state.get("morale_cause_d" if attacker else "morale_cause_a") or {}
    if not book_me and not book_foe:
        return []
    lines = []
    for book, mine, label in ((book_me, True, "наш"), (book_foe, False, "вражеский")):
        parts = []
        for key, own_ru, foe_ru in _MORALE_CAUSES:
            value = float(book.get(key) or 0)
            if not round(value):
                continue
            parts.append((value, "{} {}{}".format(own_ru if mine else foe_ru,
                                                   "+" if value > 0 else "−",
                                                   abs(round(value)))))
        if not parts:
            continue
        parts.sort(key=lambda item: (-abs(item[0]), item[1]))
        # Мелочь вроде пары пунктов не называется: в строке она занимает место,
        # а исход не объясняет. Если кроме мелочи ничего нет — берём её одну.
        meaty = [item for item in parts if abs(item[0]) >= _MORALE_CAUSE_MIN]
        pool = meaty or parts[:1]
        # Порядок разбора: сперва то, что дух подорвало, потом то, что его
        # держало, — внутри каждой половины по весу.
        ordered = [item for item in pool if item[0] < 0] + [item for item in pool if item[0] > 0]
        # Берём причины, покуда строка читается, но по одной с каждой стороны
        # счёта — всегда. Иначе крупная убыль вытесняла из строки и доблесть,
        # и размен, а они-то и отвечают на «что рать всё-таки удержало».
        chosen: list = []
        for item in ordered:
            candidate = chosen + [item]
            line = "   {}: {}".format(label, " · ".join(text for _, text in candidate))
            if len(line) > _CAUSE_LINE_WIDTH and any(value > 0 for value, _ in chosen):
                break
            chosen = candidate
        if not chosen:
            chosen = ordered[:1]
        lines.append("   {}: {}".format(label, " · ".join(text for _, text in chosen)))
    if not lines:
        return []
    return ["🪖 Дух рати — из-за чего:"] + lines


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
        lines.append("🏹 Наши лучники выбили из строя {} {} ({}).".format(
            own_total, _ru_plural(own_total, "врага", "врага", "врагов"), detail))
    foe_total = sum(foe.values())
    if foe_total:
        detail = " · ".join("{}: {}".format(_BUCKET_WORD.get(b, b), foe[b])
                             for b in SHOT_BUCKET_ORDER if foe.get(b))
        lines.append("🏹 Вражеские лучники выбили из строя {} наших ({}).".format(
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


def _decided_turn(report: dict, attacker: bool):
    """Где сломалась проигравшая сторона: (номер хода, это мы, «дух» или «строй»).

    Нужно для строки «почему»: «перевес ×2.8 и рать дрогнула на 2-м ходу»
    объясняет игроку куда больше, чем один итог «уцелело 38%». Духовые потери
    важнее прорыва строя: сперва ищем ход, где пала воля, и только если её не
    было — ход, где сломали строй.
    """
    my_won = report.get("won") if attacker else not report.get("won")
    if my_won:
        side, mine = ("d" if attacker else "a"), False
    else:
        side, mine = ("a" if attacker else "d"), True
    # Ход, где пала воля, движок записал сам — он на нём и остановил бой.
    # Искать его по строкам ходов нельзя: дух там округлён до целого, и строка
    # с «18» бывает не порогом бегства, а округлённым 18.4 — тогда отчёт
    # объявлял бы перелом на ход раньше, чем он случился.
    turn = report.get("retreat_round")
    if turn:
        return turn, mine, "дух"
    rows = report.get("turns") or []
    for row in rows:
        if row.get("formation_state_" + side) == "прорван":
            return row.get("turn", 0), mine, "строй"
    return None


def _wrap_parts(head: str, parts: list, width: int = 100) -> list:
    """Строка из частей, разложенная по строкам так, чтобы её читали.

    «Причина» собирается из фактов и легко перерастает сотню знаков — такие
    строки игрок не читает вовсе. Перенос идёт по разделителю « · », а
    продолжения — с отступом, как в перечнях потерь.
    """
    out, cur = [], None
    for part in parts:
        if cur is None:
            cur = head + part
        elif len(cur) + 3 + len(part) > width:
            out.append(cur)
            cur = "  " + part
        else:
            cur += " · " + part
    if cur:
        out.append(cur)
    return out


def _verdict_reason(report: dict, attacker: bool) -> list:
    """Почему бой кончился именно так — одними фактами, без догадок.

    Игрок ищет ответ сразу после вердикта, а раньше его не было вовсе:
    приходилось самому сопоставлять «условия боя», силы и итог. Числа берём
    ровно те, что решали: перевес в силах и ход, на котором дрогнула
    проигравшая сторона. О стене здесь молчим: её прочность, пролом
    и осадный обоз стоят в «условиях боя», а один факт — одно место в отчёте.
    """
    parts = []
    # Порядок — по важности: сперва перевес в силах, потом перелом.
    mine = report.get("power_a" if attacker else "power_d") or 0
    foe = report.get("power_d" if attacker else "power_a") or 0
    if mine and foe:
        if mine > foe * 1.05:
            parts.append("наш перевес ×{}".format(_ratio_num(mine / foe)))
        elif foe > mine * 1.05:
            parts.append("перевес врага ×{}".format(_ratio_num(foe / mine)))
        else:
            parts.append("силы почти равны")
    if report.get("decided_by_score"):
        # Бой решил не перелом, а счёт: никто не сломил соперника (обе рати
        # дрогнули или ни одна не дрогнула до конца ходов), и поле осталось
        # за тем, кто сохранил больше своего строя. Про перелом молчим: он
        # исход не решал, а ход, где рать вышла из боя, и так виден в картине
        # сечи.
        mine_kept = float(report.get("keep_a" if attacker else "keep_d") or 0)
        foe_kept = float(report.get("keep_d" if attacker else "keep_a") or 0)
        parts.append("никто не сломил соперника")
        if mine_kept == foe_kept:
            # Счёт равный — берут не счётом, а жребием: так и говорим, иначе
            # отчёт называл бы «хуже» рать с тем же уцелевшим строем.
            parts.append("строй уцелел поровну — поле взято жребием")
        else:
            parts.append("счётом потерь: наш строй сохранён {}".format(
                "лучше" if mine_kept > foe_kept else "хуже"))
    decided = None if report.get("decided_by_score") else _decided_turn(report, attacker)
    if decided:
        turn, mine_broke, how = decided
        if how == "дух":
            parts.append("{} на {}-м ходу".format(
                "наша рать дрогнула" if mine_broke else "неприятель дрогнул", turn))
        else:
            parts.append("{} на {}-м ходу".format(
                "наш строй был прорван" if mine_broke else "строй неприятеля был прорван",
                turn))
    return _wrap_parts("Причина: ", parts) if parts else []


def _warriors_line(report: dict, attacker: bool) -> str | None:
    """Сколько воинов вышло с каждой стороны — в людях, а не только в мощи.

    «Наши силы: 151825 · оборона врага: 420463» читалось как счёт из другой
    игры: игрок считает воинов, а не условную мощь.
    """
    mine = report.get("army_a_total" if attacker else "army_d_total", 0)
    foe = report.get("army_d_total" if attacker else "army_a_total", 0)
    if not mine:
        return None
    if not foe:
        return "Воины: у нас {} · у врага защитников нет".format(mine)
    return "Воины: у нас {} · у врага {}".format(mine, foe)


def _event_log(report: dict, attacker: bool, limit: int = 6) -> list[str]:
    """События боя по ходам — факты, каждый назван один раз.

    Художественная летопись заменена списком: игроку нужны события («конница
    обошла крыло», «птицы били по стрелкам»), а не зачины фаз и повторяющиеся
    жалобы на редеющие ряды.

    Два факта сюда не пускаем, потому что у них есть своё место в отчёте:
    пролом с прочностью живёт в «условиях боя», а первый залп — это и есть
    фаза «Стрельба» в картине сечи. Иначе игрок читает одно и то же дважды.

    Событиями идут и доблести рати («конница смяла вражеское крыло», «ратники
    стоят против сильнейшего»). Движок считал их и раньше — они поднимали дух, —
    но в отчёт не попадали, и рост духа в картине сечи выглядел беспричинным.
    """
    me_k = "a" if attacker else "d"
    # Картина сечи есть только у боя длиннее одного хода — и только тогда
    # открывающий залп уже рассказан фазой «Стрельба».
    chart = len(report.get("turns") or []) >= 2
    rows = []
    seen: set = set()
    for row in report.get("turns") or []:
        turn = row.get("turn", 0)
        text = row.get("event_" + me_k) or ""
        kind = row.get("event_kind") or ""
        if text and text not in seen and kind != "breach" \
                and not (kind == "volley" and chart):
            seen.add(text)
            rows.append((turn, text))
        for deed in row.get("hero_" + me_k) or []:
            if deed not in seen:
                seen.add(deed)
                rows.append((turn, deed))
    if not rows:
        return []
    rows.sort(key=lambda item: item[0])
    return ["⚑ События боя:"] + [
        "   Ход {} · {}".format(turn, text) for turn, text in rows[:limit]]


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
    # Отчёт — строгий рапорт: вердикт, причина, силы, условия, расстановка,
    # ход боя, события, потери и итог. Ни зачина с погодой, ни финальных
    # художественных строк: художка мешала читать главное, а причина исхода
    # вообще не называлась.
    lines = [verdict]
    lines += _verdict_reason(report, True)
    lines.append(_forces_line(report, True))
    warriors = _warriors_line(report, True)
    if warriors:
        lines.append(warriors)
    lines += _conditions_lines(report, True)
    lines += _header_lines(report, True)
    lines += _event_log(report, True)
    # Перелом и павшее знамя стоят в «причине», погоня — в хвосте итога:
    # один факт — одно место, а концовка у отчёта одна.
    lines += _loss_lines(report.get("losses_a"), report.get("saved_a"))
    if report.get("army_a_total"):
        lines.append(_survival_line(report["army_a_total"], report.get("losses_a", {}),
                                    _pursuit_clause(report, True)))
    if report.get("loot"):
        loot_lines = _list_lines(loot_head + ": ",
                                 ["{} +{}".format(RES_NAMES.get(r, r), v)
                                  for r, v in report["loot"].items()], per_line=3)
        loot_lines[-1] += loot_tail
        lines += loot_lines
    if report.get("slaves"):
        lines.append("⛓ В полон уведено: {} жителей — проданы за {} золота".format(
            report["slaves"], report.get("slave_gold", 0)))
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
    # Строгий рапорт: вердикт, причина, силы в мощи и в воинах, условия боя,
    # расстановка, картина ходов и события. Без зачина, погоды и финальной лирики.
    lines = [verdict]
    lines += _verdict_reason(report, False)
    lines.append(_forces_line(report, False))
    warriors = _warriors_line(report, False)
    if warriors:
        lines.append(warriors)
    lines += _conditions_lines(report, False)
    lines += _header_lines(report, False)
    lines += _event_log(report, False)
    # Перелом и павшее знамя стоят в «причине», погоня — в хвосте итога.
    lines += _loss_lines(report.get("losses_d"), report.get("saved_d"))
    if report.get("army_d_total"):
        lines.append(_survival_line(report["army_d_total"], report.get("losses_d", {}),
                                    _pursuit_clause(report, False)))
    # Что именно вывезли из казны: защитник раньше не видел этого вовсе —
    # только в отчёте о сдаче города без боя.
    if report.get("won") and report.get("loot"):
        lines += _list_lines("📦 Потеряно: ",
                             ["{} −{}".format(RES_NAMES.get(r, r), v)
                              for r, v in report["loot"].items()], per_line=3)
    if report.get("slaves"):
        lines.append("⛓ В полон угнано: {} жителей".format(report["slaves"]))
    return "\n".join(lines)
