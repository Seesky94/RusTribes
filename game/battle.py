"""Движок боя: числа, а не тексты.

Здесь считаются рати — строй, фазы, потери, стены и обоз. Всё, что игрок
читает после боя (карточка, разбор, отчёты атакующему и защитнику), живёт в
`game/battle_report.py`: раньше это был один файл на 2366 строк, и правка
формулировки шла через чтение механики, а правка числа — через тексты.

Имена летописи и чисел баланса остаются доступны по старому пути
(``game.battle.format_for_attacker``, ``game.battle.MAX_ROUNDS``): экраны и
проверки берут их отсюда, и переписывать больше сотни мест ради переезда
смысла нет.
"""
import random
from dataclasses import dataclass, field

from game.units import (UNIT_BY_CODE, combat_count, deployment,
                        ru_name, unit_durability)
# Летопись — отдельный модуль, но её имена живут и здесь: по старому пути их
# берут экраны и проверки, включая внутренние помощники карточки (клетки строя,
# строку итога, слова о погоде и рельефе). Список не «на всякий случай»:
# каждое имя здесь кто-то читает из game.battle.
from game.battle_report import (  # noqa: F401
    BIOME_PLAIN_LINES, BIOME_WEATHER, RES_NAMES, SEASON_WEATHER, TERRAIN_LINES,
    _is_undefended, _live_counts, _squares, _survival_line, _terrain_line,
    _weather_line, battle_card, format_for_attacker, format_for_defender,
)
# Все числа боевого баланса живут в game.balance — править их нужно там.
# Здесь они только берутся в работу: имена остаются доступны и по старому пути
# (game.battle.MAX_ROUNDS и т. д.), чтобы экраны и тесты не пришлось переписывать.
from game.balance import (
    COMBAT_SLOTS, SUPPORT_SLOTS, UNIT_TIER,
    BATTLE_DAMAGE_COEF,
    MAX_ROUNDS, SHORT_BATTLE_ROUNDS, ROUT_LOSS_SHARE, ROUT_KEPT_LEAD, FRONTLESS_ROUNDS,
    CITY_STORM_EDGE,
    RANGED_SHOT_COLLISION_MULT, RANGED_SHOT_CLOSING_MULT,
    INFANTRY_SHIELD, SHIELD_MELEE_RATIO, CAVALRY_DISORG,
    FLYING_SUPPRESS, FLYING_HUNT_PER_BIRD, FLYING_HUNT_CONTESTED,
    FLYING_HUNT_CONTESTED_EDGE,
    SIEGE_CREW_SHARE, SIEGE_CREW_BONUS, RANGED_SHOT_COEF,
    WING_SUPERIORITY, WING_BREAK_SUPERIORITY, WING_DAMAGE_BONUS,
    FORMATION_BROKEN_SHARE, FORMATION_THINNED_SHARE,
    PURSUIT_SHARE, PURSUIT_DISORG_MULT, PURSUIT_HP_PER_MAN, FIELD_TIE_CHANCE,
    PURSUIT_EDGE_SHARE, PURSUIT_EDGE_CAP,
    BATTLE_START_DISTANCE, BATTLE_DISTANCE_STEP,
    PHASE_SHOOTING_MAX, PHASE_CLOSING_MAX,
    CASTER_BONUS_PER_MAN, CASTER_BONUS_HALF_MANA,
    WINNER_TROOP_SHARE, LOSER_TROOP_SHARE, WIN_LOOT_SHARE,
    WOUND_SHARE_MIN, WOUND_SHARE_MAX, WOUND_HEAL_HP,
    WALL_DEFENSE_PER_LEVEL, WALL_SAP_PER_MAN, WALL_SAP_CLOSING_SHARE,
    WALL_TRAIN_MULT,
    WALL_EDGE_FLOOR, WALL_EDGE_SPAN,
    WALL_BREACH_DAMAGE_BONUS, WALL_LADDER_HP_PER_MAN,
    WALL_GATE_KINDS, WALL_ASSAULT_PATIENCE, WALL_EDGE_CAP,
    SIEGE_RAM_CREW_LOSS, SIEGE_RAM_EDGE,
    SUPPORT_LOSER_SHARE, SUPPORT_FLEE_SHARE, SUPPORT_PURSUIT_SHARE,
    HERO_SHIELD_SKILL, HERO_DISORG_SKILL, HERO_SUPPRESS_SKILL,
    HERO_VOLLEY_STRIKES, HERO_MERCENARY_SURVIVE_SHARE,
    HERO_HEALER_LOSS_KEEP,
)
# Замысел боя: слова в game/plans.py, числа эффектов — в game/balance выше.
from game.balance import (
    PLAN_DAMAGE, PLAN_SAP, PLAN_STEP, PLAN_TAKEN, PLAN_WALL, PLAN_WING,
    PLAN_WING_EDGE,
)
from game.plans import FLANK as FLANK_PLAN
from game.plans import key_of as _plan_key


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
    flanks_a: FlankState = field(default_factory=FlankState)
    flanks_d: FlankState = field(default_factory=FlankState)
    formation_a: str = "крепок"
    formation_d: str = "крепок"
    # Сколько ходов рать стоит без переднего строя — без пехоты, конницы и
    # птиц, — когда у врага он есть. Перелом считает видимое: первый эшелон
    # смят, и прикрывать стрелков и тыл больше некому (FRONTLESS_ROUNDS).
    frontless_a: int = 0
    frontless_d: int = 0
    pursuit: bool = False
    # Кого добила погоня: по кодам родов. Счёт отдельный — добивают уже после
    # последнего хода, и этих смертей нет в строках ходов.
    pursuit_kills: dict = field(default_factory=dict)
    objective: str = "поход"
    deployment_a: dict = field(default_factory=dict)
    deployment_d: dict = field(default_factory=dict)


def split_army(army: dict) -> tuple:
    combat = {c: n for c, n in army.items() if c in COMBAT_SLOTS and n > 0}
    support = {c: n for c, n in army.items() if c not in COMBAT_SLOTS and n > 0}
    return combat, support


def carry_capacity(marched: dict, carry_mult: float = 1.0, learned=None) -> int:
    """Сколько добычи увезёт ушедшая рать (см. game.units.army_carry).

    Считается по всему войску, а не по одному обозу: каждый воин несёт свою
    долю, обозник — больше всех. Множитель — от витязей и знамён, learned —
    науки (своё «Обозное дело»).
    """
    from game.units import army_carry
    return army_carry(marched, carry_mult, learned)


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


def _live_power(army: dict, initial: dict, power: float) -> float:
    """Боевая мощь стороны на этот ход: сила стороны, урезанная живым строем.

    power — сила стороны на начало боя со всеми усилениями (науки, знамёна,
    реликвии, жрецы), initial — рать, с которой бой начался. Мерой убыли
    служит живучесть боевых родов (`_combat_weight`) — та же шкала, по которой
    считаются и удар, и оборона, поэтому обе стороны мерятся одним весом.
    """
    full = _combat_weight(initial)
    if full <= 0:
        return 0.0
    return float(power or 0.0) * (_combat_weight(army) / full)


def _ram_edge(a: dict, d: dict, atk_power: float, def_power: float,
              initial_a: dict, initial_d: dict) -> float:
    """Перевес ратей по боевой мощи — не по счёту воинов.

    Счёт воинов обманывал: масса дешёвой пехоты «перевешивала» рать, которая
    бьёт сильнее, и таран шёл в дело у того, кто слабее. Здесь сходятся живые
    силы обеих ратей со всеми усилениями (науки, знамёна, реликвии, жрецы) —
    та же мера, что игрок читает в «наших силах и обороне». Стена в перевес не
    входит: она сама по себе, а не рать, и своё у неё в прочности и перках
    (def_power приходит уже без её множителя).
    """
    foe = _live_power(d, initial_d, def_power)
    if foe <= 0:
        # Обороняться некому — перевес такой, что таран идёт в полную силу.
        return float(WALL_EDGE_CAP / WALL_EDGE_SPAN + 2.0)
    return _live_power(a, initial_a, atk_power) / foe


# Фаза боя → как она называется в летописи о работе лучников.
SHOT_PHASES = {"первый удар": "дистанция", "стрельба": "дистанция",
               "сближение": "сближение", "столкновение": "свалка"}
# Порядок фаз боя для летописи о лучниках: от первого залпа до свалки.
SHOT_BUCKET_ORDER = ("дистанция", "сближение", "свалка")


def _shot_bucket(phase: str) -> str:
    return SHOT_PHASES.get(phase, "свалка")


def _mercenary_damage(army: dict) -> float:
    """Урон наёмников в первом ударе: весь их удар, без поправок на дистанцию."""
    total = 0.0
    for code, count in army.items():
        unit = UNIT_BY_CODE.get(code)
        if code != "mercenary" or not unit or count <= 0 or not unit.attack:
            continue
        total += sum(unit.attack) / 2 * count
    return total if total else 0.0


def _ranged_damage(army: dict, mult: float = 1.0) -> float:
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
    total = archers * attack * RANGED_SHOT_COEF * mult
    # Меньше одного здоровья — залп не стоит ни одной потери (иначе
    # округление вверх дарило бы бесплатное убийство даже за пшик).
    return total if total >= 1.0 else 0.0


def _pre_strike(army: dict, mult: float = 1.0) -> float:
    """Урон до рукопашной: залп стрелков плюс разовый удар наёмников.

    Наёмники — особая статья: весь их урон уходит в первый удар, без поправок
    на дистанцию (после первого хода их уже нет в строю — стеклянная пушка).
    """
    return _ranged_damage(army, mult) + _mercenary_damage(army)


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


def _phase(distance: int, round_no: int, army: dict) -> str:
    if round_no == 1 and (army.get("mercenary", 0) or army.get("ranged", 0)):
        return "первый удар"
    if distance > PHASE_SHOOTING_MAX:
        return "стрельба"
    if distance > PHASE_CLOSING_MAX:
        return "сближение"
    return "столкновение"


def _kept_share(now: dict, start: dict) -> float:
    """Какая доля строя устояла: боевые рода, а не весь состав рати.

    Обоз и тыл в схватку не входят, и считать победу по ним нельзя: рать,
    которая потеряла весь строй, но сохранила возчиков, «сохранила бы»
    больше. Доля считается от того же состава, что и в начале боя.
    """
    began = combat_count(start)
    return combat_count(now) / began if began else 0.0


def _rout_reason(army: dict, start: dict, frontless_rounds: int = 0,
                 foe_kept: float | None = None) -> str | None:
    """Отчего рать оставляет поле — по тому, что видно в строю, а не по воле.

    Три повода, и все считаются по живым воинам:
      * «иссяк» — от боевых родов осталась треть и меньше (ROUT_LOSS_SHARE):
        держаться больше некому, уцелевшие разбегаются;
      * «без строя» — ни пехоты, ни конницы, ни птиц, а у врага передний ряд
        есть: стрелкам и тылу некого прикрывать, и рать уходит через
        FRONTLESS_ROUNDS ходов;
      * «перелом» — чужой строй сохранился на ROUT_KEPT_LEAD лучше нашего:
        бой идёт в одну калитку, и рать это видит по своим рядам. Без этого
        правила разгром заведомо слабого шёл бы до последнего хода: сама
        убыль у обеих сторон идёт долями, и перевес 10:1 не выбивает слабого
        за тридцать ходов.
    Рать ещё держится — отчего нет.
    """
    kept = _kept_share(army, start)
    if combat_count(army) <= 0 or kept <= 1 - ROUT_LOSS_SHARE:
        return "иссяк"
    if frontless_rounds >= FRONTLESS_ROUNDS:
        return "без строя"
    if foe_kept is not None and kept + ROUT_KEPT_LEAD <= foe_kept:
        return "перелом"
    return None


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


def _flank_strength(army: dict, plan: str = "") -> int:
    """Кто идёт в обход: конница и птицы, а при «ударе с фланга» — и пешие.

    Крыло в обычном бою — дело конное: его гнёт тот, у кого перевес в коннице
    и птицах. Замысел «удар с фланга» ведёт в обход всю переднюю рать, поэтому
    пехота считается наравне: обходят пешие, всадники и птицы вместе.
    """
    wing = int((army or {}).get("cavalry", 0) or 0) + int((army or {}).get("flying", 0) or 0)
    if plan == FLANK_PLAN:
        wing += int((army or {}).get("melee", 0) or 0)
    return wing


def siege_crew_share(army: dict) -> float:
    """Доля прислуги у осадного обоза: каждый двадцатый воин рати.

    Обоз возят и собирают обозники: без них орудиям и тарану некому работать.
    Возвращает долю от полной прислуги (0…1) — её и берёт множитель обоза.
    Здесь же будет расти отдача осадных орудий, когда мы их добавим: орудия
    усилят тот же множитель, а не заведут отдельный счёт урона по стене.
    """
    total = sum(c for c in (army or {}).values() if c > 0)
    if total <= 0:
        return 0.0
    need = max(1, round(total * SIEGE_CREW_SHARE))
    return min(1.0, (army or {}).get("carrier", 0) / need)


def _flying_hunt(own: dict, enemy: dict, hero: bool = False) -> float:
    """Сколько чужих лучников сбивают ловчие птицы за ход.

    Соколиная охота — вторая работа птиц: они бьют не строй, а саму батарею
    врага. Покуда у врага есть лучники, стая выбивает их по FLYING_HUNT_PER_BIRD
    на птицу. Небо бывает и чужим: если вражеская стая вдвое больше, она отгоняет
    нашу и охота идёт вполсилы — разумеется, кроме Высогора Птицелова, чьи соколы
    хозяева в любом небе.
    """
    birds = int((own or {}).get("flying", 0) or 0)
    archers = int((enemy or {}).get("ranged", 0) or 0)
    if birds <= 0 or archers <= 0:
        return 0.0
    share = 1.0
    if not hero and int((enemy or {}).get("flying", 0) or 0) >= birds * FLYING_HUNT_CONTESTED_EDGE:
        share = FLYING_HUNT_CONTESTED
    return min(birds * FLYING_HUNT_PER_BIRD * share, float(archers))


def _ram_state(wall: dict | None) -> dict | None:
    """Что известно про таран до боя: уровень гильдии и живой расчёт.

    Таран идёт только с осадным обозом (wall["train"]) — тот возят «Поход»
    и ратный сбор братчины; в грабеже, набеге и у рабов он не катится. Расчёт — обозники рати: запасные встают на место убитых,
    потому и считается живой остаток, а не исходное число.
    """
    if not wall or not wall.get("train"):
        return None
    level = int(wall.get("ram", 0) or 0)
    if level <= 0:
        return None
    crew = max(0, int(wall.get("crew", 0) or 0))
    # Умение бить тараном — наука «Таранное дело» у атакующего рати.
    return {"level": level, "crew": crew, "left": float(crew),
            "skill": max(0.0, float(wall.get("ram_skill", 1.0) or 1.0)),
            "rounds": 0, "fallen": 0.0, "share": 0.0, "used": False}


def _ram_work(ram: dict | None, perks: dict, stronger: bool, phase: str) -> float:
    """Множитель тарана на этот ход и расход его расчёта.

    Таран бьёт, когда рать сильнее обороны по боевой мощи (`_ram_edge`),
    а не по числу воинов: правило перевеса он не отменяет, иначе равные рати
    брали бы город одним тараном. Пока таран стоит у стены,
    его расчёт редеет — и от огня самой стены (SIEGE_RAM_CREW_LOSS), и от её
    «Зубцов» (train_harass), которые бьют именно по осадному обозу.
    """
    if not ram:
        return 1.0
    from game.ram import ram_mult, ram_share
    if not stronger or ram["left"] <= 0:
        return 1.0
    ram["share"] = ram_share(ram["left"])
    ram["used"] = True
    mult = ram_mult(ram["level"], ram["share"], ram.get("skill", 1.0))
    # Залп по обозу слабеет на сближении: штурмующие ещё только подходят.
    loss = SIEGE_RAM_CREW_LOSS + float(perks.get("train_harass", 0.0) or 0.0)
    if phase == "сближение":
        loss *= WALL_SAP_CLOSING_SHARE
    died = min(ram["left"], ram["left"] * loss)
    ram["left"] -= died
    ram["fallen"] += died
    ram["rounds"] += 1
    return mult


def _ram_report(ram: dict | None) -> dict | None:
    """Что стало с тараном — для отчёта и карточки боя.

    Числа, а не готовые фразы: строку про таран собирает `game/ram.py`, чтобы
    карточка боя, разбор и летопись говорили одно и то же.
    """
    if not ram:
        return None
    return {"level": int(ram["level"]), "crew": int(ram["crew"]),
            "left": int(round(ram["left"])), "fallen": int(round(ram["fallen"])),
            "rounds": int(ram["rounds"]),
            "share": round(float(ram["share"]), 3), "used": bool(ram["used"])}


def _wall_train_mult(wall: dict, perks: dict, sap_rounds: int,
                     crew: float = 0.0, plan: str = "") -> float:
    """Во сколько раз осадный обоз ускоряет пролом на этом ходу.

    Без обоза (грабёж, рабы и налёт его не возят) остаётся только пехота
    с топорами — множитель единица. «Зубцы» (VII уровень) бьют по обозу: каждый ход осадной
    работы его вклад слабеет, пока не останутся только топоры. Счёт идёт именно
    по ходам работы у стены, а не по ходам боя: иначе обоз успевал сгореть ещё
    на перестрелке, до которой ему дела нет.

    crew — доля прислуги из обозников (siege_crew_share): обозу нужны руки,
    и полная прислуга добавляет к его работе SIEGE_CREW_BONUS.
    """
    if not wall.get("train"):
        return 1.0
    harass = float(perks.get("train_harass", 0.0) or 0.0)
    decay = max(0.0, 1.0 - harass * max(0, sap_rounds))
    scale = 1.0 + SIEGE_CREW_BONUS * max(0.0, min(1.0, crew))
    work = 1.0 + (WALL_TRAIN_MULT * scale - 1.0) * decay
    # Замысел «осада»: обоз бьёт стену старательнее — его вклад удваивается.
    return 1.0 + (work - 1.0) * PLAN_WALL.get(plan, 1.0)


@dataclass
class _BattleCtx:
    """Контекст боя: всё переменное состояние движка _battle_engine.

    Фазы хода (_wall_round, _ranged_phase, ...) делят один объект вместо
    десятка локальных переменных: у каждой фазы свой кусок, но они все делят
    рати a/d, потери, стену и строки летописи.
    """

    a: dict
    d: dict
    initial_a: dict
    initial_d: dict
    atk_power: float
    def_power: float
    objective: str = "поход"
    # Замысел боя (game/plans.py): пусто — рать вышла без замысла.
    plan: str = ""
    is_field: bool = False
    coef: float = 1.0
    shield_a: float = 0.0
    shield_d: float = 0.0
    disorg_a: float = 0.0
    disorg_d: float = 0.0
    a_flags: set = field(default_factory=set)
    d_flags: set = field(default_factory=set)
    atk_undisciplined: bool = False
    def_undisciplined: bool = False
    # Орда не считает перевес: толпа без воевод уходит только когда её строй
    # иссяк, а разрыв в доле уцелевших её не гонит с поля (Архикурган).
    def_no_lead_rout: bool = False
    # Погоня от перевеса: победившая рать добивает долю бегущих, равную своей
    # кратности (Архикурган), а не только то, что успела конница.
    pursuit_by_edge: bool = False
    wall: dict | None = None
    wall_perks: dict = field(default_factory=dict)
    wall_hp_left: float = 0.0
    wall_breach_round: int | None = None
    wall_ladder_kills: int = 0
    wall_sap_rounds: int = 0
    wall_gave_up: bool = False
    ram: dict | None = None
    crew_share: float = 0.0
    state: BattleState = field(default_factory=BattleState)
    rows: list = field(default_factory=list)
    mercenary_lost_a: int = 0
    mercenary_lost_d: int = 0
    carry_a: list = field(default_factory=list)
    carry_d: list = field(default_factory=list)
    pre_loss_a: dict = field(default_factory=dict)
    pre_loss_d: dict = field(default_factory=dict)
    shot_kills_a: dict = field(default_factory=dict)
    shot_kills_d: dict = field(default_factory=dict)
    shot_phases: list = field(default_factory=list)
    hunt_kills_a: dict = field(default_factory=dict)
    hunt_kills_d: dict = field(default_factory=dict)
    hunt_keep_a: float = 0.0
    hunt_keep_d: float = 0.0
    retreat_round: int | None = None
    retreat_why_a: str | None = None
    retreat_why_d: str | None = None
    round_no: int = 0
    start_a: int = 0
    start_d: int = 0
    wall_intact: bool = False
    on_wall: bool = False
    wall_hold: int = 0
    wall_shot: float = 0.0
    wall_cover: float = 0.0



def _new_battle_ctx(atk: dict, deff: dict, atk_power: float, def_power: float,
                      objective: str = "поход",
                      atk_support: dict | None = None,
                      atk_flags: set | None = None,
                      def_flags: set | None = None,
                      damage_coef: float | None = None,
                      def_support: dict | None = None,
                      field: bool = False,
                      atk_undisciplined: bool = False,
                      def_undisciplined: bool = False,
                      def_no_lead_rout: bool = False,
                      pursuit_by_edge: bool = False,
                      wall: dict | None = None, plan: str = "") -> _BattleCtx:
    """Собирает контекст боя из составов ратей, флагов и стены."""

    coef = BATTLE_DAMAGE_COEF if damage_coef is None else damage_coef
    # Замысел боя: натиск рубится злее, осада бережёт своих.
    coef *= PLAN_DAMAGE.get(plan, 1.0)
    # Пустая стена не защищает: если за ней некому стоять, она не считается.
    if wall and combat_count(deff) <= 0:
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
        HERO_SUPPRESS_SKILL if "suppress" in a_flags else FLYING_SUPPRESS)
    suppress_d = 0.0 if def_undisciplined else (
        HERO_SUPPRESS_SKILL if "suppress" in d_flags else FLYING_SUPPRESS)
    # Птицы срывают чужое построение: пока в воздухе вражеские ловчие, щит
    # пехоты и разгон конницы работают у врага хуже. Раньше подавление срезало
    # таблицу перевесов рода над родом, а её в игре больше нет — «Глаз князя»
    # теперь гасит именно построение, и это единственное, что птицы с неба
    # могут сделать со строем на земле.
    if a.get("flying", 0):
        shield_d *= 1 - suppress_a
        disorg_d *= 1 - suppress_a
    if d.get("flying", 0):
        shield_a *= 1 - suppress_d
        disorg_a *= 1 - suppress_d
    initial_a, initial_d = dict(a), dict(d)
    # Прислуга осадного обоза — по составу на начало боя: обозники не гибнут
    # в сече, но рать тает, и от счётчика «каждый двадцатый воин» работа
    # обоза слабеть не должна.
    crew_share = siege_crew_share(initial_a)
    # но оживляет летопись по ходу боя. У атакующего она приходит отдельно,
    # у защитника — целиком в составе войска.
    a_healers = (atk_support or {}).get("healer", 0)
    a_casters = (atk_support or {}).get("caster", 0)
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
    # Соколиная охота по фазам: сколько чужих лучников сняли птицы. Считаем
    # отдельно от залпа: это работа стаи, и в отчёте она называется своим словом.
    hunt_kills_a: dict = {}
    hunt_kills_d: dict = {}
    # Копилки дробной охоты: у малой стаи за ход выходит меньше лучника, и без
    # копилки урон терялся бы вовсе.
    hunt_keep_a = 0.0
    hunt_keep_d = 0.0
    # Стена городища: прочность тает по ходам, пока не сделан пролом. Перки
    # уровня дают лучникам залп и укрытие, подавляют обход крыльев, губят
    # штурмующих на лестницах и смягчают сам пролом.
    wall_perks = dict((wall or {}).get("perks") or {})
    wall_hp_left = float((wall or {}).get("hp", 0) or 0)
    wall_breach_round: int | None = None
    wall_ladder_kills = 0
    wall_gave_up = False
    # Ход, на котором рать оставила поле, и отчего: «иссяк» (строй кончился),
    # «без строя» (передний ряд смят) или «терпение» (приступ захлебнулся).
    # Движок знает его точно — по строкам ходов этого не видно: там счёт
    # строя после боя хода, и по нему не понять, чей удар переломил сечу.
    retreat_round = None
    retreat_a = False
    retreat_d = False
    retreat_why_a: str | None = None
    retreat_why_d: str | None = None
    wall_sap_rounds = 0
    # Таран осадной гильдии: живой расчёт и его работа по ходам у стены.
    ram = _ram_state(wall)
    return _BattleCtx(
        a=a, d=d, initial_a=initial_a, initial_d=initial_d,
        atk_power=atk_power, def_power=def_power, objective=objective, plan=plan,
        is_field=field, coef=coef, shield_a=shield_a, shield_d=shield_d,
        disorg_a=disorg_a, disorg_d=disorg_d, a_flags=a_flags, d_flags=d_flags,
        atk_undisciplined=atk_undisciplined,
        def_undisciplined=def_undisciplined,
        def_no_lead_rout=def_no_lead_rout, pursuit_by_edge=pursuit_by_edge,
        wall=wall, wall_perks=wall_perks,
        wall_hp_left=wall_hp_left, wall_breach_round=wall_breach_round,
        wall_ladder_kills=wall_ladder_kills, wall_sap_rounds=wall_sap_rounds,
        wall_gave_up=wall_gave_up, ram=ram, crew_share=crew_share, state=state,
        rows=rows, mercenary_lost_a=mercenary_lost_a,
        mercenary_lost_d=mercenary_lost_d, carry_a=carry_a, carry_d=carry_d,
        pre_loss_a=pre_loss_a, pre_loss_d=pre_loss_d,
        shot_kills_a=shot_kills_a, shot_kills_d=shot_kills_d,
        shot_phases=shot_phases, hunt_kills_a=hunt_kills_a,
        hunt_kills_d=hunt_kills_d, hunt_keep_a=hunt_keep_a,
        hunt_keep_d=hunt_keep_d, retreat_round=retreat_round,
        retreat_why_a=retreat_why_a, retreat_why_d=retreat_why_d)



def _wall_round(ctx: _BattleCtx) -> None:
    """Стена на этот ход: цела ли она и что даёт лучникам."""
    # Цела ли стена на этот ход. Пока цела — она укрытие для лучников и
    # защита для строя; после пролома от неё остаётся только «Крытый ход»
    # (IX уровень): лучники ещё несколько ходов бьют со стены.
    # Пустая стена не защищает: без живого гарнизона на валу она уже не
    # держит ни лучников, ни строй.
    ctx.wall_intact = bool(ctx.wall) and ctx.wall_hp_left > 0 and combat_count(ctx.d) > 0
    ctx.wall_hold = int(ctx.wall_perks.get("hold", 0) or 0)
    ctx.on_wall = ctx.wall_intact or (ctx.wall_breach_round is not None
                              and ctx.round_no - ctx.wall_breach_round <= ctx.wall_hold)
    ctx.wall_shot = float(ctx.wall_perks.get("shot", 0.0) or 0.0) if ctx.on_wall else 0.0
    ctx.wall_cover = float(ctx.wall_perks.get("cover", 0.0) or 0.0) if ctx.on_wall else 0.0


def _ranged_phase(ctx: _BattleCtx) -> None:
    """Залп: стрельба и наёмники до сближения, с учётом стены."""
    # Стрелки бьют каждый ход, но дальность решает: пока рати сходятся —
    # в полную силу, на сближении — шесть десятых, в свалке вплотную —
    # треть. «Двойной залп» Горазда удваивает только первый удар и сразу
    # ломает чужое построение.
    shot_mult = RANGED_SHOT_COLLISION_MULT if ctx.state.phase == "столкновение" \
        else RANGED_SHOT_CLOSING_MULT if ctx.state.phase == "сближение" else 1.0
    volley_a = HERO_VOLLEY_STRIKES if "volley" in ctx.a_flags and ctx.round_no == 1 else 1
    volley_d = HERO_VOLLEY_STRIKES if "volley" in ctx.d_flags and ctx.round_no == 1 else 1
    # Лучники на стене бьют сильнее, а по ним самим хуже — они стоят
    # за бруствером.
    wall_up = (1 + ctx.wall_shot) if ctx.on_wall else 1.0
    wall_down = max(0.1, 1 - ctx.wall_cover) if ctx.on_wall else 1.0
    # Отдельно — только залп лучников (без наёмников): его работу и покажем
    # в отчёте по фазам. Стена укрывает и от соколов: за бруствером птице
    # лучника не достать.
    ranged_d = _ranged_damage(ctx.a, shot_mult) * volley_a * wall_down
    ranged_a = _ranged_damage(ctx.d, shot_mult) * volley_d * wall_up
    strike_d = ranged_d + _mercenary_damage(ctx.a) * volley_a * wall_down
    strike_a = ranged_a + _mercenary_damage(ctx.d) * volley_d * wall_up
    # Залп до сближения — тоже настоящие потери: их нужно учитывать в отчёте,
    # иначе наёмники, убитые встречным залпом, «пропадают» из летописи.
    # Бьёт он по строю — по коннице, летунам и пехоте, которые идут впереди;
    # стрелков во втором эшелоне заслоняет строй, как и задумано. Раньше залп
    # падал на самых хрупких (обоз, следом стрелки), и получалась дичь:
    # встречный залп выкашивал стрелков обеих ратей в первом же ходу.
    if strike_d or strike_a:
        before_pre_a, before_pre_d = dict(ctx.a), dict(ctx.d)
        if strike_d:
            _volley_damage(ctx.d, strike_d)
        if strike_a:
            _volley_damage(ctx.a, strike_a)
        killed_d = sum(cnt - ctx.d.get(code, 0) for code, cnt in before_pre_d.items())
        killed_a = sum(cnt - ctx.a.get(code, 0) for code, cnt in before_pre_a.items())
        for code, cnt in before_pre_a.items():
            delta = cnt - ctx.a.get(code, 0)
            if delta > 0:
                ctx.pre_loss_a[code] = ctx.pre_loss_a.get(code, 0) + delta
        for code, cnt in before_pre_d.items():
            delta = cnt - ctx.d.get(code, 0)
            if delta > 0:
                ctx.pre_loss_d[code] = ctx.pre_loss_d.get(code, 0) + delta
        # Вклад лучников в этих потерях — их доля в общем ударе (остальное
        # забрали наёмники, что тоже видно в отчёте отдельной строкой).
        bucket = _shot_bucket(ctx.state.phase)
        if (killed_d and ranged_d) or (killed_a and ranged_a):
            if bucket not in ctx.shot_phases:
                ctx.shot_phases.append(bucket)
        if strike_d and killed_d and ranged_d:
            ctx.shot_kills_a[bucket] = ctx.shot_kills_a.get(bucket, 0) + round(killed_d * ranged_d / strike_d)
        if strike_a and killed_a and ranged_a:
            ctx.shot_kills_d[bucket] = ctx.shot_kills_d.get(bucket, 0) + round(killed_a * ranged_a / strike_a)


def _hunt_phase(ctx: _BattleCtx) -> None:
    """Соколиная охота: птицы снимают чужих лучников."""
    # Соколиная охота: птицы бьют не строй, а чужую батарею — за ход снимают
    # лучников с их же счёта. Лучников за стеной (в фазе приступа) они не
    # достают: там свои стрелки за бруствером, и это видно в отчёте.
    hunt_d = 0.0 if ctx.on_wall else _flying_hunt(ctx.a, ctx.d, "suppress" in ctx.a_flags)
    hunt_a = 0.0 if ctx.on_wall else _flying_hunt(ctx.d, ctx.a, "suppress" in ctx.d_flags)
    if hunt_d or hunt_a:
        bucket = _shot_bucket(ctx.state.phase)
        if hunt_d:
            ctx.hunt_keep_d += hunt_d
            take = min(int(ctx.hunt_keep_d), int(ctx.d.get("ranged", 0) or 0))
            if take:
                ctx.hunt_keep_d -= take
                ctx.d["ranged"] -= take
                ctx.hunt_kills_a[bucket] = ctx.hunt_kills_a.get(bucket, 0) + take
                # Сбитые птицами лучники — настоящие потери: без этой строки
                # они пропали бы из счёта (и раненые вернулись бы в строй).
                ctx.pre_loss_d["ranged"] = ctx.pre_loss_d.get("ranged", 0) + take
        if hunt_a:
            ctx.hunt_keep_a += hunt_a
            take = min(int(ctx.hunt_keep_a), int(ctx.a.get("ranged", 0) or 0))
            if take:
                ctx.hunt_keep_a -= take
                ctx.a["ranged"] -= take
                ctx.hunt_kills_d[bucket] = ctx.hunt_kills_d.get(bucket, 0) + take
                ctx.pre_loss_a["ranged"] = ctx.pre_loss_a.get("ranged", 0) + take


def _mercenary_first_strike(ctx: _BattleCtx) -> None:
    """Стеклянная пушка: наёмники гибнут целиком в первом ударе."""
    # Стеклянная пушка: наёмники вложили всю атаку в первый удар и гибнут целиком.
    # Торвальд «Не всё решает смерть»: 25% наёмников переживают первый удар.
    if ctx.round_no == 1:
        if "survive" in ctx.a_flags and ctx.a.get("mercenary"):
            survived = round(ctx.a["mercenary"] * HERO_MERCENARY_SURVIVE_SHARE)
            ctx.mercenary_lost_a += ctx.a.pop("mercenary") - survived
            if survived:
                ctx.a["mercenary"] = survived
        else:
            ctx.mercenary_lost_a += ctx.a.pop("mercenary", 0)
        if "survive" in ctx.d_flags and ctx.d.get("mercenary"):
            survived = round(ctx.d["mercenary"] * HERO_MERCENARY_SURVIVE_SHARE)
            ctx.mercenary_lost_d += ctx.d.pop("mercenary") - survived
            if survived:
                ctx.d["mercenary"] = survived
        else:
            ctx.mercenary_lost_d += ctx.d.pop("mercenary", 0)


def _siege_phase(ctx: _BattleCtx) -> None:
    """Осадная работа: сапёры и таран бьют стену до пролома."""
    # Осадная работа: пехота с топорами и обоз бьют стену, пока она стоит.
    # В фазе сближения работа идёт вполсилы — штурмующие ещё подходят.
    if ctx.wall_intact and ctx.state.phase in ("сближение", "столкновение"):
        sap = ctx.a.get("melee", 0) * WALL_SAP_PER_MAN
        if ctx.state.phase == "сближение":
            sap *= WALL_SAP_CLOSING_SHARE
        sap *= _wall_train_mult(ctx.wall, ctx.wall_perks, ctx.wall_sap_rounds,
                                ctx.crew_share, ctx.plan)
        # Замысел «осада»: вся работа по стене идёт старательнее.
        sap *= PLAN_SAP.get(ctx.plan, 1.0)
        ctx.wall_sap_rounds += 1
        # Таран катят с перевесом в боевой мощи (см. `_ram_edge`), а не по
        # счёту воинов: стену берёт та рать, которая и без него сильнее.
        # Множитель стены из обороны убираем — своё у неё в прочности и перках.
        wall_mult = float(ctx.wall.get("defense_mult", 1.0) or 1.0)
        sap *= _ram_work(ctx.ram, ctx.wall_perks, _ram_edge(
            ctx.a, ctx.d, ctx.atk_power, ctx.def_power / max(1e-6, wall_mult),
            ctx.initial_a, ctx.initial_d) >= SIEGE_RAM_EDGE, ctx.state.phase)
        # Пролом делают с перевесом в силах: при равенстве сапёры почти не
        # работают, полуторный перевес даёт полную работу (см. balance.py).
        edge = (combat_count(ctx.a) / max(1, combat_count(ctx.d)) - 1.0) * WALL_EDGE_SPAN
        sap *= max(WALL_EDGE_FLOOR, min(WALL_EDGE_CAP, edge))
        ctx.wall_hp_left = max(0.0, ctx.wall_hp_left - sap)
        if ctx.wall_hp_left <= 0:
            ctx.wall_breach_round = ctx.round_no
            ctx.wall_intact = False
            ctx.on_wall = ctx.wall_hold > 0


def _ladder_phase(ctx: _BattleCtx) -> None:
    """Лестницы: штурмующие гибнут на лестницах, пока стена держится."""
    # «Котлы со смолой»: штурмующие гибнут на лестницах, пока стена держится.
    ladder_share = float(ctx.wall_perks.get("ladder", 0.0) or 0.0)
    if ctx.wall_intact and ladder_share and ctx.state.phase != "стрельба" and combat_count(ctx.a):
        want = max(1, round(ladder_share * combat_count(ctx.a)))
        before_ladder = dict(ctx.a)
        _kill_by_health(ctx.a, want * WALL_LADDER_HP_PER_MAN)
        for code, cnt in before_ladder.items():
            delta = cnt - ctx.a.get(code, 0)
            if delta > 0:
                ctx.pre_loss_a[code] = ctx.pre_loss_a.get(code, 0) + delta
                ctx.wall_ladder_kills += delta


def _melee_phase(ctx: _BattleCtx) -> None:
    """Рукопашная: урон, крылья, сектора — и строка хода в летописи."""
    # Бонус стены к обороне тает вместе с самой стеной: пробитая стена
    # укрывает хуже целой, а после пролома не даёт ничего. Иначе бой
    # решался бы одним порогом — «пробили сразу или не пробили вовсе».
    def_now = ctx.def_power
    if ctx.wall:
        full = max(1e-6, float(ctx.wall.get("defense_mult", 1.0) or 1.0))
        share = (ctx.wall_hp_left / ctx.wall["hp"]) if ctx.wall.get("hp") else 0.0
        share = max(0.0, min(1.0, share))
        def_now = ctx.def_power / full * (1 + (full - 1) * share)
    ratio = max(1, ctx.atk_power + def_now)
    # Урон остаётся дробным: целые воины гибнут по накопленному урону, а
    # дробный остаток добивает одного с шансом по его доле. Округление до
    # целых раньше гарантировало каждой стороне по убийству за ход и для
    # малых ратей затирало всякое соотношение сил.
    hp_a, hp_d = _hp_pool(ctx.a), _hp_pool(ctx.d)
    damage_to_a = hp_a * def_now / ratio * ctx.coef
    # Осада бережёт своих: рать подходит не спеша и не лезет на рожон.
    damage_to_a *= PLAN_TAKEN.get(ctx.plan, 1.0)
    damage_to_d = hp_d * ctx.atk_power / ratio * ctx.coef
    if ctx.wall_breach_round is not None:
        # Пролом открыт — удар по городу идёт через него.
        damage_to_d *= 1 + WALL_BREACH_DAMAGE_BONUS
    if ctx.round_no == 1:
        if ctx.a.get("cavalry", 0) > ctx.d.get("cavalry", 0):
            damage_to_d *= (1 - ctx.disorg_a)
        if ctx.d.get("cavalry", 0) > ctx.a.get("cavalry", 0):
            damage_to_a *= (1 - ctx.disorg_d)
    if ctx.a.get("melee", 0) * SHIELD_MELEE_RATIO >= ctx.d.get("cavalry", 0):
        damage_to_a *= (1 - ctx.shield_a)
    if ctx.d.get("melee", 0) * SHIELD_MELEE_RATIO >= ctx.a.get("cavalry", 0):
        damage_to_d *= (1 - ctx.shield_d)
    # Удар по крыльям зависит от фактического перевеса конницы и летунов.
    # «Башня» (VI уровень) глушит обход: за стеной крыло не обойти.
    # «Удар с фланга» ведёт в обход всю переднюю рать — пеших, всадников
    # и птиц, — и крыло считается сильнее уже с меньшего перевеса. Дальше
    # бонус только слабеет — от «Башни» (перк стены VI уровня).
    wing_a = _flank_strength(ctx.a, ctx.plan)
    wing_d = _flank_strength(ctx.d)
    wing_edge = WING_SUPERIORITY * PLAN_WING_EDGE.get(ctx.plan, 1.0)
    if not ctx.atk_undisciplined and wing_a > wing_d * wing_edge and wing_a:
        wing_bonus = WING_DAMAGE_BONUS * PLAN_WING.get(ctx.plan, 1.0)
        if ctx.wall_intact and ctx.wall_perks.get("wing"):
            wing_bonus = 1 + (wing_bonus - 1) * float(ctx.wall_perks["wing"])
        damage_to_d *= wing_bonus
    if not ctx.def_undisciplined and wing_d > wing_a * WING_SUPERIORITY and wing_d:
        damage_to_a *= WING_DAMAGE_BONUS
    before_a, before_d = sum(ctx.a.values()), sum(ctx.d.values())
    power_before_a = round(_side_power(ctx.a, "atk") * ctx.atk_power / max(1, _side_power(ctx.initial_a, "atk")))
    power_before_d = round(_side_power(ctx.d, "def") * ctx.def_power / max(1, _side_power(ctx.initial_d, "def")))
    flank_a = ctx.state.flanks_a
    flank_d = ctx.state.flanks_d
    target_d = ("левое крыло", "центр", "правое крыло")
    target_a = ("левое крыло", "центр", "правое крыло")
    if flank_a.rear in ("под угрозой", "окружён"):
        target_a += ("тыл", "глубокий тыл")
    if flank_d.rear in ("под угрозой", "окружён"):
        target_d += ("тыл", "глубокий тыл")
    sector_losses_a = _sector_damage(ctx.a, damage_to_a, target_a, ctx.carry_a)
    sector_losses_d = _sector_damage(ctx.d, damage_to_d, target_d, ctx.carry_d)
    after_a, after_d = sum(ctx.a.values()), sum(ctx.d.values())
    loss_a, loss_d = before_a - after_a, before_d - after_d
    ctx.state.formation_a = _formation_state(ctx.a, ctx.initial_a)
    ctx.state.formation_d = _formation_state(ctx.d, ctx.initial_d)
    _flank_status(ctx.a, ctx.d, ctx.state.flanks_a)
    _flank_status(ctx.d, ctx.a, ctx.state.flanks_d)
    ctx.rows.append({"turn": ctx.round_no, "phase": ctx.state.phase, "distance": ctx.state.distance,
                 "attackers": after_a, "defenders": after_d,
                 "power_a": power_before_a,
                 "power_d": power_before_d,
                 "formation_a": formation(ctx.a), "formation_d": formation(ctx.d),
                 "formation_state_a": ctx.state.formation_a, "formation_state_d": ctx.state.formation_d,
                 "flank_a": ctx.state.flanks_a.__dict__.copy(), "flank_d": ctx.state.flanks_d.__dict__.copy(),
                 "sector_losses_a": sector_losses_a, "sector_losses_d": sector_losses_d,
                 "rear_open_a": ctx.state.flanks_a.rear in ("под угрозой", "окружён"),
                 "rear_open_d": ctx.state.flanks_d.rear in ("под угрозой", "окружён"),
                 # Сколько воинов выбыло именно за этот ход: по этому числу
                 # отчёт говорит, где у рати сломался строй, а не только
                 # «сколько всего уцелело». Изменение строя считает сам ход
                 # (before − after), а не оценка на глаз.
                 "dead_a": max(0, ctx.start_a - after_a),
                 "dead_d": max(0, ctx.start_d - after_d)})


def _frontless_update(ctx: _BattleCtx) -> None:
    """Крылья: счётчик ходов без переднего строя."""
    # Передний строй смят: ни пехоты, ни конницы, ни птиц, а у врага он есть
    # — стрелкам и тылу некого прикрывать. Такой рати дают пару ходов
    # (FRONTLESS_ROUNDS), чтобы собраться, а потом она оставляет поле.
    # Витязь «Крепит строй» держит рать в строю: покуда он с ратью, счёт
    # ходов без переднего ряда не идёт вовсе.
    for side, own, foe in (("a", ctx.a, ctx.d), ("d", ctx.d, ctx.a)):
        flags = ctx.a_flags if side == "a" else ctx.d_flags
        rounds_without_front = getattr(ctx.state, "frontless_" + side)
        if combat_count(own) and not _has_front(own) and _has_front(foe) \
                and "spirit" not in flags:
            rounds_without_front += 1
        else:
            rounds_without_front = 0
        setattr(ctx.state, "frontless_" + side, rounds_without_front)


def _rout_phase(ctx: _BattleCtx) -> tuple[object, object]:
    """Перелом: стоит ли рати держать поле, или она отходит."""
    # Покуда стена цела, гарнизон с поля не уходит: его держит сама стена,
    # а не число уцелевших. Город берут проломом — либо выбивают гарнизон
    # подчистую, и тогда держать стену уже некому.
    wall_stands = bool(ctx.wall_intact and ctx.objective in WALL_GATE_KINDS)
    keep_a_now, keep_d_now = _kept_share(ctx.a, ctx.initial_a), _kept_share(ctx.d, ctx.initial_d)
    why_a = _rout_reason(ctx.a, ctx.initial_a, ctx.state.frontless_a, keep_d_now)
    # Орда перевеса не чует (def_no_lead_rout): ей не считается «перелом»,
    # и с поля она уходит только когда строй иссяк или смят передний ряд.
    why_d = None if wall_stands else _rout_reason(
        ctx.d, ctx.initial_d, ctx.state.frontless_d,
        None if ctx.def_no_lead_rout else keep_a_now)
    return why_a, why_d


def _finish_engine(ctx: _BattleCtx) -> dict:
    """Финал боя: кто удержал поле, преследование, возврат летописи."""
    # Стена ещё стоит — значит есть кому её держать: защитники остаются на
    # валу, пока не сделан пролом или не кончилось терпение штурмующих.
    wall_holds = bool(ctx.wall and ctx.wall_hp_left > 0 and combat_count(ctx.d) > 0
                      and ctx.objective in WALL_GATE_KINDS)
    if ctx.wall_gave_up:
        ctx.retreat_why_a = ctx.retreat_why_a or "приступ"
    final_a, final_d = _kept_share(ctx.a, ctx.initial_a), _kept_share(ctx.d, ctx.initial_d)
    ctx.retreat_why_a = ctx.retreat_why_a or _rout_reason(ctx.a, ctx.initial_a, ctx.state.frontless_a, final_d)
    if not wall_holds:
        ctx.retreat_why_d = ctx.retreat_why_d or _rout_reason(
            ctx.d, ctx.initial_d, ctx.state.frontless_d,
            None if ctx.def_no_lead_rout else final_a)
    retreat_a = bool(ctx.retreat_why_a)
    retreat_d = bool(ctx.retreat_why_d)
    if (ctx.retreat_why_a or ctx.retreat_why_d) and ctx.retreat_round is None and ctx.rows:
        # Рать вышла из строя сама, а бой кончился на последнем записанном ходу:
        # по нему причина и называет перелом.
        ctx.retreat_round = ctx.rows[-1]["turn"]
    decided_by_score = False
    keep_a = _kept_share(ctx.a, ctx.initial_a)
    keep_d = _kept_share(ctx.d, ctx.initial_d)
    # Кто удержал поле. Дрогнула одна рать — исход ясен, тут поле и город
    # не отличаются.
    if retreat_a and not retreat_d:
        winner_a = False
    elif retreat_d and not retreat_a:
        winner_a = True
    elif ctx.is_field:
        # Полевой бой (перехват рати или каравана, лагерь, встреча):
        # держаться не за что — ни стен, ни ворот. Коли никто не сломил
        # соперника — дрогнули обе рати или никто не дрогнул до конца ходов, —
        # поле остаётся за тем, кто сохранил большую долю своего строя.
        # Раньше здесь сравнивалась скрытая воля рати, и выходило, что рать,
        # выбившая втрое больше врагов, уходила с поля только оттого, что её
        # воля на пункт ниже: исход близкого боя решал он, а не счёт боя.
        # Считать надо по тому, что рати сделали на поле.
        decided_by_score = True
        winner_a = keep_a > keep_d if keep_a != keep_d \
            else random.random() < FIELD_TIE_CHANCE
    elif retreat_a and retreat_d:
        # Штурм: обе рати разом откатились — никто не сломил соперника, а
        # позиция осталась за обороной: город стоит, приступ не удался.
        winner_a = False
    else:
        # Штурм без бегства до конца ходов: приступ захлебнулся. Здесь счёт
        # потерь не решает: городу мало сохранить строй — его надо взять,
        # а для этого нужно перевесить живого силой (а не долей), и при
        # равенстве позиция остаётся за обороной. Если же у города стоит целая
        # стена и пролома так и не сделали — города не взяли: оборону берут
        # проломом: целая стена с живым гарнизоном держит город (WALL_GATE_KINDS).
        winner_a = combat_count(ctx.a) > combat_count(ctx.d) * CITY_STORM_EDGE
        if (ctx.wall and ctx.wall_breach_round is None and combat_count(ctx.d) > 0
                and ctx.objective in WALL_GATE_KINDS):
            # Стена устояла, и есть кому её держать — города не взяли.
            winner_a = False
    pursuit = (retreat_a or retreat_d) and bool(ctx.a.get("cavalry", 0) or ctx.d.get("cavalry", 0))
    if pursuit:
        ctx.state.pursuit = True
        winner = ctx.a if winner_a else ctx.d
        fleeing = ctx.d if winner_a else ctx.a
        cavalry = winner.get("cavalry", 0)
        # «Таран» Всеслава: погоня выкашивает вдвое больше бегущих.
        pursuit_mult = PURSUIT_DISORG_MULT if "disorg" in (ctx.d_flags if winner_a else ctx.a_flags) else 1
        extra = min(sum(fleeing.values()), max(0, round(cavalry * PURSUIT_SHARE * pursuit_mult)))
        hp = extra * PURSUIT_HP_PER_MAN
        fleeing_before = dict(fleeing)
        if ctx.pursuit_by_edge and winner_a and fleeing:
            # Орда бежит, но рать, что давила её втрое-пятеро, догоняет
            # и рубит больше, чем успела бы одна конница: доля уходящих —
            # по кратности перевеса, не больше половины (PURSUIT_EDGE_CAP).
            # Гибнут целые воины, поэтому урон считается по среднему здоровью
            # толпы: так доля бегущих — это доля тел, а не условных единиц.
            bodies = sum(fleeing.values())
            edge = ctx.atk_power / max(1.0, ctx.def_power)
            share = min(PURSUIT_EDGE_CAP, PURSUIT_EDGE_SHARE * edge)
            extra = min(bodies, max(0, round(bodies * share)))
            hp = extra * (_hp_pool(fleeing) / max(1, bodies))
        if extra:
            _kill_by_health(fleeing, hp)
        # Кого достала погоня: отдельный счёт, потому что добивают уже после
        # последнего хода, и в строках ходов этих смертей нет. Без него урон
        # погони виден в карточке, но не списывается с бежавшей рати.
        killed = {code: count - fleeing.get(code, 0)
                  for code, count in fleeing_before.items()
                  if count - fleeing.get(code, 0) > 0}
        if killed:
            ctx.state.pursuit_kills = killed
    return {"turns": ctx.rows, "state": ctx.state, "attackers_left": combat_count(ctx.a),
            "defenders_left": combat_count(ctx.d), "retreat_a": retreat_a,
            "pursuit_kills_a": ctx.state.pursuit_kills if pursuit and not winner_a else {},
            "pursuit_kills_d": ctx.state.pursuit_kills if pursuit and winner_a else {},
            "retreat_round": ctx.retreat_round,
            "decided_by_score": decided_by_score, "keep_a": keep_a, "keep_d": keep_d,
            "retreat_why_a": ctx.retreat_why_a, "retreat_why_d": ctx.retreat_why_d,
            "wall_hp_left": round(ctx.wall_hp_left), "wall_breach_round": ctx.wall_breach_round,
            "ram": _ram_report(ctx.ram),
            "wall_ladder_kills": ctx.wall_ladder_kills, "wall_gave_up": ctx.wall_gave_up,
            "retreat_d": retreat_d, "winner_a": winner_a, "pursuit": pursuit,
            "mercenary_lost_a": ctx.mercenary_lost_a,
            "mercenary_lost_d": ctx.mercenary_lost_d,
            "pre_loss_a": ctx.pre_loss_a, "pre_loss_d": ctx.pre_loss_d,
            "shot_kills_a": ctx.shot_kills_a, "shot_kills_d": ctx.shot_kills_d,
            "shot_phases": ctx.shot_phases,
            "hunt_kills_a": ctx.hunt_kills_a, "hunt_kills_d": ctx.hunt_kills_d}



def _battle_engine(atk: dict, deff: dict, atk_power: float, def_power: float,
                   max_rounds: int = MAX_ROUNDS, objective: str = "поход",
                   atk_support: dict | None = None,
                   atk_flags: set | None = None, def_flags: set | None = None,
                   damage_coef: float | None = None,
                   def_support: dict | None = None,
                   field: bool = False,
                   atk_undisciplined: bool = False,
                   def_undisciplined: bool = False,
                   def_no_lead_rout: bool = False,
                   pursuit_by_edge: bool = False,
                   wall: dict | None = None, plan: str = "") -> dict:
    """Движок боя: сборка контекста, цикл фаз, финал — механика та же."""

    # Летальность можно переопределить для отдельного вида боя: у орды
    # Архикургана своя калибровка — это массовая сеча, а не полевой бой.
    # field=True — бой в чистом поле: там нечего удерживать, поэтому при полном
    # равенстве исход решает жребий, а не молчаливое преимущество обороны.
    # undisciplined=True — сторона дерётся толпой без строя: у неё не работают
    # счётчики родов, крылья, щиты и разгон конницы (орда Архикургана).
    # wall — стена городища (game/wall.py): прочность, перки уровня, есть ли
    # осадный обоз. Пока она цела, за ней держатся лучники, её бонус работает
    # в обороне, а штурмующие бьют пролом; пала — оборона осталась без стены.
    ctx = _new_battle_ctx(
        atk, deff, atk_power, def_power, objective=objective,
        atk_support=atk_support, atk_flags=atk_flags, def_flags=def_flags,
        damage_coef=damage_coef, def_support=def_support, field=field,
        atk_undisciplined=atk_undisciplined,
        def_undisciplined=def_undisciplined,
        def_no_lead_rout=def_no_lead_rout, pursuit_by_edge=pursuit_by_edge,
        wall=wall, plan=plan)
    for round_no in range(1, max(1, min(MAX_ROUNDS, max_rounds)) + 1):
        ctx.round_no = round_no
        ctx.state.round = round_no
        # Замысел решает, как скоро рати сходятся: натиск бежит вперёд,
        # осада подходит не спеша и дольше стреляет.
        step = BATTLE_DISTANCE_STEP * PLAN_STEP.get(plan, 1.0)
        ctx.state.distance = max(0, BATTLE_START_DISTANCE - round_no * step)
        ctx.state.phase = _phase(ctx.state.distance, round_no, ctx.a)
        if combat_count(ctx.a) <= 0 or combat_count(ctx.d) <= 0:
            break
        # Численность строя на начало хода. Считаем её до первого удара: залп
        # и бросок наёмников бьют ещё до сближения, и без этого «выбыло за ход»
        # не видело бы самого начала боя — того самого, где рать и ломается.
        ctx.start_a, ctx.start_d = sum(ctx.a.values()), sum(ctx.d.values())
        _wall_round(ctx)
        _ranged_phase(ctx)
        _hunt_phase(ctx)
        _mercenary_first_strike(ctx)
        if combat_count(ctx.a) <= 0 or combat_count(ctx.d) <= 0:
            # Первый удар успел решить исход — всё равно записываем этот ход,
            # чтобы летопись не оказалась пустой (напр. атака одними наёмниками).
            if ctx.rows:
                break
        _siege_phase(ctx)
        _ladder_phase(ctx)
        _melee_phase(ctx)
        _frontless_update(ctx)
        if ctx.wall_intact and ctx.objective in WALL_GATE_KINDS \
                and round_no >= WALL_ASSAULT_PATIENCE:
            # Приступ захлебнулся: пролома нет, а гарнизон за стеной держится.
            # Рать отходит, не дожидаясь, пока её выбьют под стеной до последнего.
            ctx.wall_gave_up = True
            break
        why_a, why_d = _rout_phase(ctx)
        if why_a or why_d:
            ctx.retreat_round = round_no
            ctx.retreat_why_a, ctx.retreat_why_d = why_a, why_d
            break
    return _finish_engine(ctx)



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
                damage_coef: float | None = None,
                atk_support: dict | None = None,
                atk_flags: set | None = None, def_flags: set | None = None,
                atk_undisciplined: bool = False,
                def_undisciplined: bool = False,
                def_no_lead_rout: bool = False,
                pursuit_by_edge: bool = False) -> dict:
    """Бой ратей «за один вызов»: рать против орды и подобные PvE-сечи.

    Тыл атакующего (лекари, жрецы, обоз) можно передать отдельно: тогда он
    стоит за строем, лечит и благословляет, но под удар в схватке не лезет.
    undisciplined у стороны — она дерётся толпой: без счётчиков, крыльев,
    щитов и разгона (дикая орда). def_no_lead_rout — оборона не считает
    перевес и уходит только когда строй иссяк; pursuit_by_edge — победившая
    рать добивает долю бегущих по своей кратности (оба — для Архикургана).
    """
    return _battle_engine(atk, deff, atk_power, def_power, turns,
                          atk_support=atk_support, atk_flags=atk_flags, def_flags=def_flags,
                          damage_coef=damage_coef,
                          atk_undisciplined=atk_undisciplined,
                          def_undisciplined=def_undisciplined,
                          def_no_lead_rout=def_no_lead_rout,
                          pursuit_by_edge=pursuit_by_edge)


def engine_losses(tactical: dict) -> tuple[dict, dict]:
    """Потери сторон по факту убитых в тактическом бою.

    Складывает урон каждого хода (sector_losses — потери по секторам строя),
    добивание до сближения (pre_loss — встречный залп), и наёмников, снятых
    с поля как «стеклянная пушка».    Смерти движок считает по здоровью юнитов,
    секторам строя, флангам и работе стрелков — это и есть настоящее основание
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


def _share_losses(total: dict, contingents: list[dict]) -> None:
    """Разложить общий убыток боя по контингентам — без остатка в никуда.

    Схватка общая, поэтому потери делятся поровну. Доля каждого упирается в то,
    что он привёл: нельзя потерять род, которого не приводил. Но и пропадать
    убытку негде — недостающее добирается с тех, у кого этот род ещё есть.
    Без этого в ратном сборе хватало привести по одному воину, чтобы растащить
    по себе чужую кровь: десять пустышек уменьшали потери остальных в разы,
    а прислуга тарана гибла «понарошку» — обозник стоит 25 золота, и платить
    за него должен тот, кто его привёл.
    """
    count = max(1, len(contingents))
    for contingent in contingents:
        contingent["losses"] = {}
    for code, value in total.items():
        value = int(value or 0)
        if value <= 0:
            continue
        base, remainder = divmod(value, count)
        for index, contingent in enumerate(contingents):
            lost = base + (1 if index < remainder else 0)
            lost = min(lost, int(contingent.get("army", {}).get(code, 0) or 0))
            if lost:
                contingent["losses"][code] = lost
        rest = value - sum(c["losses"].get(code, 0) for c in contingents)
        # Остаток добирается крупными долями, и не воином за раз: бой идёт
        # в тике для многих городов сразу, и лишний перебор там ни к чему.
        while rest > 0:
            room = [(c, int(c.get("army", {}).get(code, 0) or 0) - c["losses"].get(code, 0))
                    for c in contingents
                    if int(c.get("army", {}).get(code, 0) or 0) > c["losses"].get(code, 0)]
            if not room:
                break
            step = max(1, rest // len(room))
            for contingent, free in room:
                if rest <= 0:
                    break
                take = min(free, step, rest)
                contingent["losses"][code] = contingent["losses"].get(code, 0) + take
                rest -= take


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
                def_power_mult: float = 1.0,
                atk_hero_flags: set | None = None, def_hero_flags: set | None = None,
                atk_hero_mult: dict | None = None, def_hero_mult: dict | None = None,
                atk_heal_mult: float = 1.0, def_heal_mult: float = 1.0,
                atk_caster_mult: float = 1.0, def_caster_mult: float = 1.0,
                atk_carry_mult: float = 1.0,
                scale_winner_losses: bool = False,
                field: bool = False,
                siege_train: bool = False,
                siege_ram: int = 0,
                place: tuple | None = None,
                plan: str = "") -> dict:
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
        power_d *= def_banner_mult * def_power_mult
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
        # Прислуга осадного обоза: обоз возят и собирают обозники, поэтому
        # у обоза есть своё дело и своя работа (см. siege_crew_share).
        atk_all = dict(atk_combat)
        for _code, _count in (atk_support or {}).items():
            atk_all[_code] = atk_all.get(_code, 0) + _count
        crew = int(atk_all.get("carrier", 0) or 0)
        crew_need = max(1, int(round(sum(c for c in atk_all.values() if c > 0)
                                     * SIEGE_CREW_SHARE)))
        from game.sciences import ram_skill_multiplier
        wall = {"level": int(chastokol_level),
                "hp": _wall_hp(chastokol_level, def_learned),
                "defense_mult": _wall_def(chastokol_level),
                "train": bool(siege_train),
                "crew": crew, "crew_need": crew_need,
                "crew_share": min(1.0, crew / crew_need),
                # Уровень Осадной гильдии у атакующего: сам таран — не предмет,
                # а его умение. Движок возьмёт его только вместе с обозом,
                # а «Таранное дело» усилит работу обоза тем же тараном.
                "ram": int(siege_ram or 0),
                "ram_skill": ram_skill_multiplier(atk_learned),
                "perks": _wall_perks(chastokol_level)}
    tactical = _battle_engine(atk_combat, def_combat, power_a, power_d,
                               MAX_ROUNDS if march_kind not in ("raid", "rob") else SHORT_BATTLE_ROUNDS, march_kind,
                               atk_support, atk_flags=atk_hero_flags, def_flags=def_hero_flags,
                               def_support=def_support, field=field, wall=wall,
                               plan=_plan_key(plan))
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
    # Рать, чей строй иссяк, ушла с поля — она проиграла, даже если её обоз
    # числом больше. Исход решает winner_a из движка: он учитывает и уход одной
    # стороны, и случай, когда строй кончился у обеих разом — тогда поле берёт
    # тот, кто сохранил больше строя, а не «по умолчанию» защитник.
    won = bool(atk_combat) and (not defender_alive or tactical["winner_a"])
    report = {"won": won, "power_a": power_a, "power_d": power_d, "losses_a": {}, "losses_d": {},
              "loot": {}, "carry": int(carry_capacity({**atk_combat, **atk_support}, atk_art_carry, atk_learned) * atk_carry_mult),
              "objective": march_kind,
              # Замысел боя: его выбрал игрок до сечи, и по нему видно, почему
              # бой шёл так, а не иначе.
              "plan": _plan_key(plan),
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
              "pursuit": tactical["pursuit"],
              # Чем решился близкий бой: если никто не сломил соперника, поле
              # берут счётом потерь, а не чьим-то преимуществом на пункт.
              # Доли строя — для строки «почему» в отчёте.
              "decided_by_score": bool(tactical.get("decided_by_score")),
              # Ход, на котором проигравшая рать вышла из боя, и отчего: «строй
              # иссяк на 7-м ходу» берётся у движка, а не из строк ходов.
              "retreat_round": tactical.get("retreat_round"),
              "retreat_why_a": tactical.get("retreat_why_a"),
              "retreat_why_d": tactical.get("retreat_why_d"),
              "keep_a": tactical.get("keep_a", 0.0),
              "keep_d": tactical.get("keep_d", 0.0),
              "ranged_a": tactical.get("shot_kills_a") or {},
              "ranged_d": tactical.get("shot_kills_d") or {},
              "hunt_a": tactical.get("hunt_kills_a") or {},
              "hunt_d": tactical.get("hunt_kills_d") or {},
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
            "crew": wall.get("crew", 0),
            "crew_share": wall.get("crew_share", 0.0),
            "ladder_kills": tactical.get("wall_ladder_kills", 0),
            "ram": tactical.get("ram"),
        }
    # Потери — по факту убитых в тактическом бою: движок считает их по HP,
    # счётчикам родов, флангам и залпам. Доли 12%/25% остаются
    # только страховкой на случай, когда бой не состоялся (никто не погиб).
    report["losses_a"], report["losses_d"] = engine_losses(tactical)
    if not defender_alive:
        report["losses_d"] = {}
    # Город без защитников — не бой, и страховочная раскатка ему не нужна: рать
    # входит в пустые ворота целой. Раньше она теряла на этом 12% состава,
    # а отчёт при этом говорил «вошла целым строем» — игрок справедливо
    # читал это как обман.
    if (not any(report["losses_a"].values()) and not any(report["losses_d"].values())
            and not _is_undefended(report)):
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
        # Доли считаются от строя, а строй бывает крошечным: у рати из одного
        # воина доля округляется до него самого, и победитель терял **всю**
        # рать. Отчёт читался как «поле осталось за нами» рядом с «рать уцелела
        # на 0%» — победа, которой некому держать поле. Оставляем победителю
        # хотя бы одного бойца в строю: остальное — беда проигравшего.
        side_lost = report["losses_a"] if report["won"] else report["losses_d"]
        side_army = atk_combat if report["won"] else def_army
        started = combat_count(side_army)
        left = started - combat_count(side_lost)
        need = 1 - left if started else 0
        while need > 0:
            code = max((c for c, n in side_lost.items() if c in COMBAT_SLOTS and n > 0),
                       key=lambda c: side_lost[c], default=None)
            if code is None:
                break
            side_lost[code] -= 1
            need -= 1
            if not side_lost[code]:
                del side_lost[code]
    else:
        insurance = False
    # Страховку видно отчёту: ходы о ней не знают (в бою никто не погиб), и без
    # этого признака карточка показывала целый строй там, где «Итог» уже
    # называл полную раскатку.
    report["insurance"] = insurance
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
    # Расчёт тарана — обозники, и их гибель — настоящая потеря: они стоят у
    # стены в самой гуще, под камнями и смолой. Без этой надбавки прислуга
    # тарана «оживала» после боя, а обозник стоил бы городу целого тарана.
    ram_info = ((report.get("wall") or {}).get("ram") or {})
    crew_room = int((atk_support or {}).get("carrier", 0) or 0)
    if ram_info.get("fallen") and crew_room > 0:
        already = int(report["losses_a"].get("carrier", 0) or 0)
        take = max(0, min(int(ram_info["fallen"]), crew_room - already))
        if take:
            report["losses_a"]["carrier"] = already + take
    report["losses_a"] = _apply_hero_loss_nerf(report["losses_a"], atk_hero_flags or set())
    if attacker_contingents:
        # Потери сбора ложатся на участников и лечатся у каждого своими лекарями
        # — так же, как у контингентов обороны. Раньше сбор платил по потерям
        # ДО лечения: карточка боя обещала «лекари вернули в строй», а войско
        # этого не видело, и лечебные послабления в сборе не работали вовсе.
        _share_losses(report["losses_a"], attacker_contingents)
        report["losses_a"], report["saved_a"] = {}, {}
        for contingent in attacker_contingents:
            healed, saved = apply_wounds(dict(contingent.get("losses", {})),
                                         contingent.get("army", {}),
                                         heal_mult=atk_heal_mult)
            contingent["losses"] = healed
            contingent["saved"] = saved
            for code, amount in healed.items():
                report["losses_a"][code] = report["losses_a"].get(code, 0) + amount
            for code, amount in saved.items():
                report["saved_a"][code] = report["saved_a"].get(code, 0) + amount
        report["contingent_losses_a"] = [dict(c) for c in attacker_contingents]
    else:
        report["losses_a"], report["saved_a"] = apply_wounds(
            report["losses_a"], {**atk_combat, **atk_support}, heal_mult=atk_heal_mult)
    if defender_contingents:
        # Потери общей обороны сначала раскидываются по контингентам (так же,
        # как у атакующих), и только затем каждый контингент лечится своими
        # лекарями. Раньше лечение шло ДО раздачи — по пустым потерям, — а итог
        # общей обороны обнулялся; защитники выходили из боя бессмертными.
        report["losses_d"] = _apply_hero_loss_nerf(report["losses_d"], def_hero_flags or set())
        _share_losses(report["losses_d"], defender_contingents)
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


# Старое имя помощника: его берут проверки и экраны по пути game.battle.
_combat_count = combat_count
