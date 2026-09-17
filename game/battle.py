import random
from dataclasses import dataclass, field
from math import ceil

from game.units import UNIT_BY_CODE, ru_name, unit_durability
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
    BATTLE_START_DISTANCE, BATTLE_DISTANCE_STEP,
    PHASE_SHOOTING_MAX, PHASE_CLOSING_MAX,
    CASTER_BONUS_PER_MAN, CASTER_BONUS_HALF_MANA,
    WINNER_TROOP_SHARE, LOSER_TROOP_SHARE, WIN_LOOT_SHARE,
    WOUND_SHARE_MIN, WOUND_SHARE_MAX, WOUND_HEAL_HP,
    WALL_DEFENSE_PER_LEVEL, WALL_SAP_PER_MAN, WALL_SAP_CLOSING_SHARE,
    WALL_TRAIN_MULT, WALL_STONE_WITHOUT_TRAIN, WALL_TRAIN_NEEDED_FROM,
    WALL_EDGE_FLOOR, WALL_EDGE_SPAN,
    WALL_BREACH_DAMAGE_BONUS, WALL_LADDER_HP_PER_MAN,
    WALL_GATE_KINDS, WALL_ASSAULT_PATIENCE, WALL_EDGE_CAP,
    SUPPORT_LOSER_SHARE, SUPPORT_FLEE_SHARE, SUPPORT_PURSUIT_SHARE,
    HERO_SHIELD_SKILL, HERO_DISORG_SKILL, HERO_SUPPRESS_SKILL,
    HERO_VOLLEY_STRIKES, HERO_MERCENARY_SURVIVE_SHARE,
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
    flanks_a: FlankState = field(default_factory=FlankState)
    flanks_d: FlankState = field(default_factory=FlankState)
    formation_a: str = "крепок"
    formation_d: str = "крепок"
    # Сколько ходов рать стоит без переднего строя — без пехоты, конницы и
    # птиц, — когда у врага он есть. Перелом считает видимое: первый эшелон
    # смят, и прикрывать стрелков и тыл больше некому (FRONTLESS_ROUNDS).
    frontless_a: int = 0
    frontless_d: int = 0
    events: list[str] = field(default_factory=list)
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


def _kept_share(now: dict, start: dict) -> float:
    """Какая доля строя устояла: боевые рода, а не весь состав рати.

    Обоз и тыл в схватку не входят, и считать победу по ним нельзя: рать,
    которая потеряла весь строй, но сохранила возчиков, «сохранила бы»
    больше. Доля считается от того же состава, что и в начале боя.
    """
    began = _combat_count(start)
    return _combat_count(now) / began if began else 0.0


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
    if _combat_count(army) <= 0 or kept <= 1 - ROUT_LOSS_SHARE:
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


def _wall_train_mult(wall: dict, perks: dict, sap_rounds: int,
                     crew: float = 0.0) -> float:
    """Во сколько раз осадный обоз ускоряет пролом на этом ходу.

    Без обоза (марш не «Осада») остаётся только пехота с топорами — множитель
    единица. «Зубцы» (VII уровень) бьют по обозу: каждый ход осадной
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
    return 1.0 + (WALL_TRAIN_MULT * scale - 1.0) * decay


def _battle_engine(atk: dict, deff: dict, atk_power: float, def_power: float,
                   max_rounds: int = MAX_ROUNDS, objective: str = "поход",
                   atk_support: dict | None = None,
                   atk_flags: set | None = None, def_flags: set | None = None,
                   damage_coef: float | None = None,
                   def_support: dict | None = None,
                   field: bool = False,
                   atk_undisciplined: bool = False,
                   def_undisciplined: bool = False,
                   wall: dict | None = None) -> dict:
    # Летальность можно переопределить для отдельного вида боя: у орды
    # Архикургана своя калибровка — это массовая сеча, а не полевой бой.
    # field=True — бой в чистом поле: там нечего удерживать, поэтому при полном
    # равенстве исход решает жребий, а не молчаливое преимущество обороны.
    # undisciplined=True — сторона дерётся толпой без строя: у неё не работают
    # счётчики родов, крылья, щиты и разгон конницы (орда Архикургана).
    # wall — стена городища (game/wall.py): прочность, перки уровня, есть ли
    # осадный обоз. Пока она цела, за ней держатся лучники, её бонус работает
    # в обороне, а штурмующие бьют пролом; пала — оборона осталась без стены.
    coef = BATTLE_DAMAGE_COEF if damage_coef is None else damage_coef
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
        # Цела ли стена на этот ход. Пока цела — она укрытие для лучников и
        # защита для строя; после пролома от неё остаётся только «Крытый ход»
        # (IX уровень): лучники ещё несколько ходов бьют со стены.
        # Пустая стена не защищает: без живого гарнизона на валу она уже не
        # держит ни лучников, ни строй.
        wall_intact = bool(wall) and wall_hp_left > 0 and _combat_count(d) > 0
        wall_hold = int(wall_perks.get("hold", 0) or 0)
        on_wall = wall_intact or (wall_breach_round is not None
                                  and round_no - wall_breach_round <= wall_hold)
        wall_shot = float(wall_perks.get("shot", 0.0) or 0.0) if on_wall else 0.0
        wall_cover = float(wall_perks.get("cover", 0.0) or 0.0) if on_wall else 0.0
        # Стрелки бьют каждый ход, но дальность решает: пока рати сходятся —
        # в полную силу, на сближении — шесть десятых, в свалке вплотную —
        # треть. «Двойной залп» Горазда удваивает только первый удар и сразу
        # ломает чужое построение.
        shot_mult = RANGED_SHOT_COLLISION_MULT if state.phase == "столкновение" \
            else RANGED_SHOT_CLOSING_MULT if state.phase == "сближение" else 1.0
        volley_a = HERO_VOLLEY_STRIKES if "volley" in a_flags and round_no == 1 else 1
        volley_d = HERO_VOLLEY_STRIKES if "volley" in d_flags and round_no == 1 else 1
        # Лучники на стене бьют сильнее, а по ним самим хуже — они стоят
        # за бруствером.
        wall_up = (1 + wall_shot) if on_wall else 1.0
        wall_down = max(0.1, 1 - wall_cover) if on_wall else 1.0
        # Отдельно — только залп лучников (без наёмников): его работу и покажем
        # в отчёте по фазам. Стена укрывает и от соколов: за бруствером птице
        # лучника не достать.
        ranged_d = _ranged_damage(a, shot_mult) * volley_a * wall_down
        ranged_a = _ranged_damage(d, shot_mult) * volley_d * wall_up
        strike_d = ranged_d + _mercenary_damage(a) * volley_a * wall_down
        strike_a = ranged_a + _mercenary_damage(d) * volley_d * wall_up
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
        # Соколиная охота: птицы бьют не строй, а чужую батарею — за ход снимают
        # лучников с их же счёта. Лучников за стеной (в фазе приступа) они не
        # достают: там свои стрелки за бруствером, и это видно в отчёте.
        hunt_d = 0.0 if on_wall else _flying_hunt(a, d, "suppress" in a_flags)
        hunt_a = 0.0 if on_wall else _flying_hunt(d, a, "suppress" in d_flags)
        if hunt_d or hunt_a:
            bucket = _shot_bucket(state.phase)
            if hunt_d:
                hunt_keep_d += hunt_d
                take = min(int(hunt_keep_d), int(d.get("ranged", 0) or 0))
                if take:
                    hunt_keep_d -= take
                    d["ranged"] -= take
                    hunt_kills_a[bucket] = hunt_kills_a.get(bucket, 0) + take
                    # Сбитые птицами лучники — настоящие потери: без этой строки
                    # они пропали бы из счёта (и раненые вернулись бы в строй).
                    pre_loss_d["ranged"] = pre_loss_d.get("ranged", 0) + take
            if hunt_a:
                hunt_keep_a += hunt_a
                take = min(int(hunt_keep_a), int(a.get("ranged", 0) or 0))
                if take:
                    hunt_keep_a -= take
                    a["ranged"] -= take
                    hunt_kills_d[bucket] = hunt_kills_d.get(bucket, 0) + take
                    pre_loss_a["ranged"] = pre_loss_a.get("ranged", 0) + take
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
        # Осадная работа: пехота с топорами и обоз бьют стену, пока она стоит.
        # В фазе сближения работа идёт вполсилы — штурмующие ещё подходят.
        if wall_intact and state.phase in ("сближение", "столкновение"):
            sap = a.get("melee", 0) * WALL_SAP_PER_MAN
            if state.phase == "сближение":
                sap *= WALL_SAP_CLOSING_SHARE
            sap *= _wall_train_mult(wall, wall_perks, wall_sap_rounds, crew_share)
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
                state.events.append("Стена проломлена — штурмующие ворвались за стену.")
        # «Котлы со смолой»: штурмующие гибнут на лестницах, пока стена держится.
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
        damage_to_a = hp_a * def_now / ratio * coef
        damage_to_d = hp_d * atk_power / ratio * coef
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
        state.formation_a = _formation_state(a, initial_a)
        state.formation_d = _formation_state(d, initial_d)
        _flank_status(a, d, state.flanks_a)
        _flank_status(d, a, state.flanks_d)
        if state.flanks_a.rear == "окружён":
            if "Наша рать окружена; пути к отступлению почти сомкнулись." not in state.events:
                state.events.append("Наша рать окружена; пути к отступлению почти сомкнулись.")
        if state.flanks_d.rear == "окружён":
            if "Вражеская рать окружена; её строй охвачен смятением." not in state.events:
                state.events.append("Вражеская рать окружена; её строй охвачен смятением.")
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
                     "formation_a": formation(a), "formation_d": formation(d),
                     "formation_state_a": state.formation_a, "formation_state_d": state.formation_d,
                     "flank_a": state.flanks_a.__dict__.copy(), "flank_d": state.flanks_d.__dict__.copy(),
                     "sector_losses_a": sector_losses_a, "sector_losses_d": sector_losses_d,
                     "rear_open_a": state.flanks_a.rear in ("под угрозой", "окружён"),
                     "rear_open_d": state.flanks_d.rear in ("под угрозой", "окружён"),
                     "event_a": event_a, "event_d": event_d, "event_kind": event_kind,
                     # Сколько воинов выбыло именно за этот ход: по этому числу
                     # отчёт говорит, где у рати сломался строй, а не только
                     # «сколько всего уцелело». Изменение строя считает сам ход
                     # (before − after), а не оценка на глаз.
                     "dead_a": max(0, start_a - after_a),
                     "dead_d": max(0, start_d - after_d)})
        # Передний строй смят: ни пехоты, ни конницы, ни птиц, а у врага он есть
        # — стрелкам и тылу некого прикрывать. Такой рати дают пару ходов
        # (FRONTLESS_ROUNDS), чтобы собраться, а потом она оставляет поле.
        # Витязь «Крепит строй» держит рать в строю: покуда он с ратью, счёт
        # ходов без переднего ряда не идёт вовсе.
        for side, own, foe in (("a", a, d), ("d", d, a)):
            flags = a_flags if side == "a" else d_flags
            rounds_without_front = getattr(state, "frontless_" + side)
            if _combat_count(own) and not _has_front(own) and _has_front(foe) \
                    and "spirit" not in flags:
                rounds_without_front += 1
            else:
                rounds_without_front = 0
            setattr(state, "frontless_" + side, rounds_without_front)
        if wall_intact and objective in WALL_GATE_KINDS \
                and round_no >= WALL_ASSAULT_PATIENCE:
            # Приступ захлебнулся: пролома нет, а гарнизон за стеной держится.
            # Рать отходит, не дожидаясь, пока её выбьют под стеной до последнего.
            wall_gave_up = True
            break
        # Покуда стена цела, гарнизон с поля не уходит: его держит сама стена,
        # а не число уцелевших. Город берут проломом — либо выбивают гарнизон
        # подчистую, и тогда держать стену уже некому.
        wall_stands = bool(wall_intact and objective in WALL_GATE_KINDS)
        keep_a_now, keep_d_now = _kept_share(a, initial_a), _kept_share(d, initial_d)
        why_a = _rout_reason(a, initial_a, state.frontless_a, keep_d_now)
        why_d = None if wall_stands else _rout_reason(d, initial_d, state.frontless_d,
                                                     keep_a_now)
        if why_a or why_d:
            retreat_round = round_no
            retreat_why_a, retreat_why_d = why_a, why_d
            break
    # Стена ещё стоит — значит есть кому её держать: защитники остаются на
    # валу, пока не сделан пролом или не кончилось терпение штурмующих.
    wall_holds = bool(wall and wall_hp_left > 0 and _combat_count(d) > 0
                      and objective in WALL_GATE_KINDS)
    if wall_gave_up:
        retreat_why_a = retreat_why_a or "приступ"
    final_a, final_d = _kept_share(a, initial_a), _kept_share(d, initial_d)
    retreat_why_a = retreat_why_a or _rout_reason(a, initial_a, state.frontless_a, final_d)
    if not wall_holds:
        retreat_why_d = retreat_why_d or _rout_reason(d, initial_d, state.frontless_d,
                                                     final_a)
    retreat_a = bool(retreat_why_a)
    retreat_d = bool(retreat_why_d)
    if (retreat_why_a or retreat_why_d) and retreat_round is None and rows:
        # Рать вышла из строя сама, а бой кончился на последнем записанном ходу:
        # по нему причина и называет перелом.
        retreat_round = rows[-1]["turn"]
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
        # Раньше здесь сравнивалась скрытая воля рати, и выходило, что рать,
        # выбившая втрое больше врагов, уходила с поля только оттого, что её
        # воля на пункт ниже: исход близкого боя решал он, а не счёт боя.
        # Считать надо по тому, что рати сделали на поле.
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
        # проломом: целая стена с живым гарнизоном держит город (WALL_GATE_KINDS).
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
            "retreat_why_a": retreat_why_a, "retreat_why_d": retreat_why_d,
            "wall_hp_left": round(wall_hp_left), "wall_breach_round": wall_breach_round,
            "wall_ladder_kills": wall_ladder_kills, "wall_gave_up": wall_gave_up,
            "retreat_d": retreat_d, "winner_a": winner_a, "pursuit": pursuit,
            "mercenary_lost_a": mercenary_lost_a,
            "mercenary_lost_d": mercenary_lost_d,
            "pre_loss_a": pre_loss_a, "pre_loss_d": pre_loss_d,
            "shot_kills_a": shot_kills_a, "shot_kills_d": shot_kills_d,
            "shot_phases": shot_phases,
            "hunt_kills_a": hunt_kills_a, "hunt_kills_d": hunt_kills_d}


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
                def_undisciplined: bool = False) -> dict:
    """Бой ратей «за один вызов»: рать против орды и подобные PvE-сечи.

    Тыл атакующего (лекари, жрецы, обоз) можно передать отдельно: тогда он
    стоит за строем, лечит и благословляет, но под удар в схватке не лезет.
    undisciplined у стороны — она дерётся толпой: без счётчиков, крыльев,
    щитов и разгона (дикая орда).
    """
    return _battle_engine(atk, deff, atk_power, def_power, turns,
                          atk_support=atk_support, atk_flags=atk_flags, def_flags=def_flags,
                          damage_coef=damage_coef,
                          atk_undisciplined=atk_undisciplined,
                          def_undisciplined=def_undisciplined)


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
        # Прислуга осадного обоза: обоз возят и собирают обозники, поэтому
        # у обоза есть своё дело и своя работа (см. siege_crew_share).
        atk_all = dict(atk_combat)
        for _code, _count in (atk_support or {}).items():
            atk_all[_code] = atk_all.get(_code, 0) + _count
        crew = int(atk_all.get("carrier", 0) or 0)
        crew_need = max(1, int(round(sum(c for c in atk_all.values() if c > 0)
                                     * SIEGE_CREW_SHARE)))
        wall = {"level": int(chastokol_level),
                "hp": _wall_hp(chastokol_level, def_learned),
                "defense_mult": _wall_def(chastokol_level),
                "train": bool(siege_train),
                "crew": crew, "crew_need": crew_need,
                "crew_share": min(1.0, crew / crew_need),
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
    # Рать, чей строй иссяк, ушла с поля — она проиграла, даже если её обоз
    # числом больше. Исход решает winner_a из движка: он учитывает и уход одной
    # стороны, и случай, когда строй кончился у обеих разом — тогда поле берёт
    # тот, кто сохранил больше строя, а не «по умолчанию» защитник.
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
        started = _combat_count(side_army)
        left = started - _combat_count(side_lost)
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


def _wall_line(report: dict) -> str | None:
    """Что стало со стеной — одна строка одна на всю игру.

    Её читают и «Условия боя» в разборе, и карточка боя: раньше это был процент
    к силе обороны (число без смысла и без способа на него повлиять), теперь —
    прочность, пролом и был ли осадный обоз. Без обоза пролома не будет: это и
    есть ответ на «почему не вышло».
    """
    wall = report.get("wall") or {}
    if not wall:
        return None
    from game.wall import wall_title
    title = wall_title(wall.get("level", 0))
    if wall.get("breached"):
        return "🏰 {} проломлена на {}-м ходу — бой пошёл за стеной.".format(
            title, wall.get("breach_round"))
    hp, left = wall.get("hp", 0), wall.get("hp_left", 0)
    # Пункты короткие нарочно: строку о стене вычитывает audit (лимит 110 знаков),
    # а всё вместе должно читаться одним взглядом. «Стена ур. 5 …» уже сказано
    # в заголовке, поэтому лишний раз повторять его словами не надо.
    parts = ["пролом не сделан (прочность {:.0f} из {:.0f})".format(left, hp)
             if left < hp else "встретила приступ целой"]
    if not wall.get("train"):
        parts.append("осадного обоза не было")
    else:
        # Обозу нужна прислуга — обозники. Без них орудиям и тарану работать
        # некому, а с ними пролом идёт скорее (см. balance.SIEGE_CREW_*).
        crew = int(wall.get("crew", 0) or 0)
        share = float(wall.get("crew_share", 0.0) or 0.0)
        if crew <= 0:
            parts.append("осадный обоз без прислуги")
        elif share < 0.999:
            parts.append("обозу не хватало обозников")
        else:
            parts.append("осадный обоз в полную силу")
    return "🏰 {}: {}.".format(title, " · ".join(parts))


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
    wall_text = _wall_line(report)
    if wall_text:
        lines.append("  " + wall_text)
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


def _enemy_loss_lines(report: dict, attacker: bool) -> list[str]:
    """Потери неприятеля — тем же счётом, что и свои.

    О чужом убытке отчёт до этого молчал: игрок видел свою цену боя и полосу
    враждебного строя, а сколько враг потерял на самом деле — считал сам.
    Числа те же, что и в «Потерях»: безвозвратные, за вычетом выхоженных
    чужими лекарями.
    """
    foe = {c: n for c, n in (report.get("losses_d" if attacker else "losses_a")
                             or {}).items() if n}
    if not foe:
        return []
    order = sorted(foe.items(), key=lambda item: (-item[1], ru_name(item[0])))
    return _list_lines("⚔ Потери врага: ",
                       ["{} −{}".format(ru_name(c), n) for c, n in order])


def _ratio_num(value: float) -> str:
    if value >= 10:
        return "{:.0f}".format(value)
    return ("{:.1f}".format(value)).rstrip("0").rstrip(".")


# С какого перевеса число перестаёт что-то значить: «×2489» — это уже не ответ
# на «почему», а сбой вывода, и внимание оно забирает, ничего не сказав.
RATIO_WORD_FROM = 100


def _ratio_word(ratio: float) -> str:
    """Перевес словами: «×2.4» — точное число, а с сотни уже «многократный»."""
    if ratio >= RATIO_WORD_FROM:
        return "многократный"
    return "×{}".format(_ratio_num(ratio))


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
    if _is_undefended(report):
        # Город без защитников: ноль в строке сил читается как ошибка счёта, а
        # «нет защитников» — это и есть сила обороны. Своя сторона тут только у
        # штурмующего: у защитника и рати-то нет, и чужая мощь не его.
        if attacker:
            return "Наши силы: {} · защитников нет".format(ceil(report["power_a"]))
        return "Наша оборона: нет защитников · враг: {}".format(ceil(report["power_a"]))
    if attacker:
        if report.get("objective") == "arch":
            foe_label = "орда"
        else:
            foe_label = "рать врага" if field else "оборона врага"
        return "Наши силы: {} · {}: {}".format(
            ceil(report["power_a"]), foe_label, ceil(report["power_d"]))
    # Подписи сторон — одним языком с обеих колоколен: «Наша рать · рать врага»
    # в поле и «Наша оборона · враг» у города. Без этого защитник в поле читал
    # «Наша рать: 213 · враг: 18027» — рать против «врага» вообще.
    mine_label = "Наша рать" if field else "Наша оборона"
    foe_label = "рать врага" if field else "враг"
    return "{}: {} · {}: {}".format(
        mine_label, ceil(report["power_d"]), foe_label, ceil(report["power_a"]))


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
    # Взяли город: гнать бегущих можно только до ворот — в самом городе конного
    # боя уже нет. Смотрим на поле боя, а не на название похода: лагерь ватаги
    # бьётся тем же «attack», но стоит в чистом поле, и городских ворот там нет.
    if (not report.get("field")
            and report.get("objective") in ("attack", "rob", "slaves", "siege")):
        return "наша конница гнала бегущих до самых городских ворот"
    return "наша конница продолжила преследование отступающих"


def _survival_line(total: int, losses: dict, tail: str | None = None,
                   counts: bool = True) -> str:
    """Итог: сколько рати уцелело (в процентах и в штуках) и что было после.

    `counts=False` — когда числа уцелевших уже стоят выше: в карточке это
    строка «⚔ Рать», и второе «из M воинов» было бы тем самым вторым счётом
    об одной рати, от которого мы уходим. Без чисел остаётся процент и то,
    что было после боя.
    """
    left = max(0, total - sum(losses.values()))
    pct = round(left * 100 / total) if total else 0
    if counts:
        # «из 1 воина», «из 2 воинов»: после «из» нужен родительный падеж.
        unit = _ru_plural(total, "воина", "воинов", "воинов")
        line = "⚔ Итог: рать уцелела на {}% ({} из {} {})".format(
            pct, left, total, unit)
    else:
        line = "⚔ Итог: рать уцелела на {}%".format(pct)
    return line + " — " + tail + "." if tail else line


# Фаза картины сечи → корзина работы лучников: их вклад стоит в своей фазе.
_GROUP_BUCKET = {"Стрельба": "дистанция", "Сближение": "сближение",
                 "Свалка": "свалка"}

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


def _pair(values: tuple) -> str:
    """«79» или «79→71»: двумя числами — только то, что вправду изменилось."""
    start, end = values
    return "{}".format(end) if start == end else "{}→{}".format(start, end)


def _ranks_line(label: str, start: int, end: int, arrows: int,
                arrow_label: str, share: float, birds: int = 0) -> str:
    """Строка одной стороны в фазе: строй и доля чужих стрел и птиц в убыли.

    Работа лучников раньше шла отдельной строкой («наши лучники выбили 170
    врагов») и читалась новостью о себе: непонятно было ни чей это убыток,
    ни входит ли он в «потери» ниже. Теперь стрелы названы долей убыли того
    самого строя, о котором идёт речь, а на фазе стало по строке на сторону.

    Цветные клетки — сколько этого строя ещё стоит от начала боя: четыре-пять
    зелёных — держится, три жёлтых — переломлен, две оранжевых — на исходе,
    одна и меньше красных — почти никого.
    """
    ranks = "{} {}".format(label, _pair((start, end)))
    if arrows:
        ranks += ", из них {} — от {}".format(arrows, arrow_label)
    if birds:
        # Работа стаи: сколько лучников сняли с этого счёта чужие соколы.
        ranks += " · {} — от птиц".format(birds)
    return "      {} · в строю {}".format(ranks, _squares(share))


def _phase_picture(report: dict, attacker: bool) -> list[str]:
    """Картина сечи: фазы боя, дистанция, строй и доля чужих стрел в убыли.

    Летопись рассказывает бой, но сам ход его приходилось собирать из реплик:
    сколько ходов рати ещё стрелялись, когда сошлись вплотную и на каком ходу
    строй иссяк. Картина показывает это одним взглядом: на каждой фазе по
    строке на сторону — сколько у неё осталось в строю, какую долю убыли сняли
    чужие стрелы и сколько строя ещё стоит (цветные клетки от начала боя).
    Всё об одной стороне стоит в одной строке, чтобы не приходилось складывать
    убыток из трёх мест.

    Одна фаза — уже картина: в коротком бою она и есть весь ход сечи, и именно
    здесь читается вклад стрел. Отдельных строк про лучников в отчёте нет:
    их работа названа долей убыли того строя, который они проредили.
    """
    turns = report.get("turns") or []
    if not turns:
        return []
    own_shots = report.get("ranged_a" if attacker else "ranged_d") or {}
    foe_shots = report.get("ranged_d" if attacker else "ranged_a") or {}
    own_hunt = report.get("hunt_a" if attacker else "hunt_d") or {}
    foe_hunt = report.get("hunt_d" if attacker else "hunt_a") or {}
    # Соседние ходы одной фазы собираем в один блок: стрельба, сближение, свалка.
    groups: list = []
    for row in turns:
        phase = _phase_group(row.get("phase") or "столкновение")
        if groups and groups[-1][0] == phase:
            groups[-1][1].append(row)
        else:
            groups.append([phase, [row]])
    # Заголовок без объяснения правил: игроку показываем ход боя, а не
    # пересказ механик — для этого есть справка «Инфо».
    lines = ["📊 Сеча по фазам:"]
    # Численность строя на начало каждой фазы берём из прошлой строки боя:
    # в её конце — после боя того хода: так строй читается от чего пришёл
    # и чем кончил.
    prev_me = report.get("combat_a_total" if attacker else "combat_d_total") or 0
    prev_foe = report.get("combat_d_total" if attacker else "combat_a_total") or 0
    start_me, start_foe = prev_me, prev_foe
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
        hunt_foe = own_hunt.get(bucket, 0)       # сколько сняли наши птицы
        hunt_me = foe_hunt.get(bucket, 0)        # сколько сняли вражеские
        lines.append(_ranks_line("наш строй", prev_me, end_me, arrows_me,
                                 "вражеских стрел",
                                 end_me / start_me if start_me else 0.0, hunt_me))
        lines.append(_ranks_line("вражеский строй", prev_foe, end_foe, arrows_foe,
                                 "наших стрел",
                                 end_foe / start_foe if start_foe else 0.0, hunt_foe))
        prev_me, prev_foe = end_me, end_foe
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
    lines += _phase_picture(report, attacker)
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
    "camp": "Лагерь ватаги",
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
    # Где сошлись — в самой строке: карточка боя коротка, и координат в ней
    # больше нет нигде, а без них игрок не найдёт ни место боя, ни свою рать.
    place = report.get("place")
    if place:
        head = "{} у ({},{})".format(head, place[0], place[1])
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
    """Где сломалась проигравшая сторона: (номер хода, это мы, отчего).

    Нужно для строки «почему»: «перевес ×2.8 и наш строй иссяк на 5-м ходу»
    объясняет игроку куда больше, чем один итог «уцелело 38%». Ход, на котором
    рать вышла из боя, движок записал сам — по нему бой и кончился; отчего она
    это сделала («иссяк», «без строя», «приступ») он тоже помнит, поэтому
    причину читаем из отчёта, а не догадываемся по строкам ходов.
    """
    my_won = report.get("won") if attacker else not report.get("won")
    if my_won:
        side, mine = ("d" if attacker else "a"), False
    else:
        side, mine = ("a" if attacker else "d"), True
    turn = report.get("retreat_round")
    if not turn:
        return None
    return turn, mine, report.get("retreat_why_" + side) or "иссяк"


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
            parts.append("наш перевес {}".format(_ratio_word(mine / foe)))
        elif foe > mine * 1.05:
            parts.append("перевес врага {}".format(_ratio_word(foe / mine)))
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
        live_a, live_d = _live_counts(report)
        mine_live = live_a if attacker else live_d
        foe_live = live_d if attacker else live_a
        if not mine_live or not foe_live:
            # Рать истреблена — тут решала не воля и не счёт: говорить «никто не
            # сломил соперника» над выбитой ратью значило бы читать своё же
            # правило ей в лицо. Счёт сохранённого строя тоже ни о чём: у одной
            # стороны этого строя нет вовсе.
            # Речь именно о строе: обоз и тыл в схватке не были и могут уцелеть
            # — «рать истреблена» о них было бы неправдой.
            parts.append("в нашем строю не осталось никого" if not mine_live
                         else "в строю неприятеля не осталось никого")
        else:
            parts.append("никто не сломил соперника")
        if mine_live and foe_live:
            if mine_kept == foe_kept:
                # Счёт равный — назвать «лучше» чью-то рать нельзя, у обеих
                # уцелел тот же строй. И про жребий молчим: исход должен
                # читаться как решение боя, а не как бросок монетки. Говорим
                # только то, что видно с поля: последнее слово осталось за
                # той ратью, что и удержала поле.
                mine_won = report.get("won") if attacker else not report.get("won")
                parts.append("строй уцелел поровну — последнее слово осталось за {}"
                             .format("нашей ратью" if mine_won else "ратью неприятеля"))
            else:
                parts.append("счётом потерь: наш строй сохранён {}".format(
                    "лучше" if mine_kept > foe_kept else "хуже"))
    decided = None if report.get("decided_by_score") else _decided_turn(report, attacker)
    if decided:
        turn, mine_broke, how = decided
        ranks = "наш строй" if mine_broke else "строй неприятеля"
        front = "наш передний строй" if mine_broke else "передний строй неприятеля"
        if how == "приступ":
            # Приступ захлебнулся у целой стены: рать ушла сама, без разгрома.
            parts.append("приступ захлебнулся на {}-м ходу".format(turn))
        elif how == "без строя":
            parts.append("{} смяли на {}-м ходу".format(front, turn))
        elif how == "перелом":
            # Рать видела, что её рубят быстрее, и отошла целой: числа обеих
            # ратей стоят на карточке строкой «⚔ Рать».
            parts.append("перелом на {}-м ходу: {} уцелел хуже чужого".format(
                turn, "наш" if mine_broke else "строй неприятеля"))
        else:
            # Иссяк именно строй: обоз и тыл стоят в тылу и могут уцелеть,
            # а бой ведут боевые рода.
            parts.append("{} иссяк на {}-м ходу".format(ranks, turn))
    elif (not report.get("decided_by_score") and not report.get("field")
            and report.get("objective") != "arch"):
        # Бой за город, на котором никто не ушёл: город берут проломом или
        # перевесом живого строя. Без
        # этого довода причина молчала бы вовсе, и игрок читал бы один перевес
        # там, где рать стояла до конца ходов, а бой всё равно кончился.
        # О механике не рассказываем: только факт — чьего строя больше осталось.
        live_a, live_d = _live_counts(report)
        if report["won"]:
            parts.append("воинов в строю у нас осталось больше"
                         if attacker else "воинов в строю у защитников не хватило")
        elif live_a <= live_d:
            parts.append("воинов в строю у нас не хватило"
                         if attacker else "воинов в строю у защитников хватило")
        # А если нашего строя осталось больше, а город всё равно удержался —
        # решила не численность: город удержала целая стена, и о ней сказано
        # строкой стены. Повторять её в причине незачем.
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

    Каждый факт стоит здесь один раз: и повороты боя («конница обошла крыло»),
    и работу родов («птицы бьют по стрелкам»).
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
    if not rows:
        return []
    rows.sort(key=lambda item: item[0])
    return ["⚑ События боя:"] + [
        "   Ход {} · {}".format(turn, text) for turn, text in rows[:limit]]


# Художественные строки взятия города без боя (сторожа разбежалась, защит нет).
_TAKE_NO_BATTLE_A = [
    "Городище «{}» не выставило защитников — рать вошла без боя, и знамя вознеслось над валом.",
    "Створы «{}» распахнулись сами: некому было держать оборону, и город сдался без сопротивления.",
    "Пустые стены «{}» молчали — рать вступила на вал без единого удара.",
]


def _battle_verdict(report: dict, attacker: bool, city_name: str, owner: str) -> str:
    """Первая строка боя — одна на карточку и на разбор.

    Собирается в одном месте, чтобы карточка и «Разбор боя» говорили одним
    голосом: расходилось ровно это место, когда вердикт правили в одном из них.
    """
    if report.get("objective") == "arch":
        # Орда Архикургана — не город и не поле: её либо рассеяли, либо нет.
        return ("⚔ Архикурган взят — орда рассеяна по степям!" if report["won"]
                else "💔 Архикурган устоял: рать отступила с потерями.")
    if _is_undefended(report):
        script = _TAKE_NO_BATTLE_A if attacker else _TAKE_NO_BATTLE_D
        return _pick_seq(*[s.format(city_name) for s in script])
    if report.get("field"):
        return _field_verdict(report, attacker)
    if attacker:
        return ("⚔ Городище «{}» ({}) взято приступом!".format(city_name, owner)
                if report["won"] else
                "🛡 Поход на «{}» завершился неудачей.".format(city_name))
    return ("🛡 Защита городища «{}» пала.".format(city_name) if report["won"]
            else "🛡 Защита городища «{}» устояла — приступ отбит.".format(city_name))


# Ступени строя: сколько клеток осталось → цвет. Цвет идёт по тому же счёту,
# что виден в самих клетках: четыре-пять стоят — строй держится (зелёный),
# три — переломлен (жёлтый), две — на исходе (оранжевый), одна и меньше —
# почти никого (красный). Полоса из «██░░» говорила только длину: цвет
# и длину видно вместе, и стороны в строке сравниваются одним взглядом.
_SQUARE_STEPS = ((4, "🟩"), (3, "🟨"), (2, "🟧"), (0, "🟥"))


def _squares(share: float, cells: int = 5) -> str:
    """Доля целого цветными квадратами: десять клеток заменены пятью цветными.

    Пустая клетка — убыль; цвет говорит, чем эта убыль обошлась рати.
    """
    share = max(0.0, min(1.0, float(share or 0.0)))
    filled = int(round(share * cells))
    colour = _SQUARE_STEPS[-1][1]
    for border, cell in _SQUARE_STEPS:
        if filled >= border:
            colour = cell
            break
    return colour * filled + "⬜" * (cells - filled)


def _live_counts(report: dict) -> tuple[int, int]:
    """Сколько живого строя осталось у атакующего и у защитника.

    Строй — боевые рода: обоз, лекари и жрецы в схватку не входят и здесь не
    считаются. Начало боя берётся из отчёта, конец — с последнего хода; у боя
    без ходов обе стороны при своих.

    Особый случай — страховка: в бою, где не погиб никто, потери назначаются
    после сечи, и счёт последнего хода о них не знает. Брать его там значило бы
    показывать целый строй рядом с «Итог»ом, который уже назвал раскатку.
    """
    start_a = report.get("combat_a_total") or 0
    start_d = report.get("combat_d_total") or 0
    if report.get("insurance"):
        return (max(0, start_a - _combat_count(report.get("losses_a") or {})),
                max(0, start_d - _combat_count(report.get("losses_d") or {})))
    turns = report.get("turns") or []
    if not turns:
        return start_a, start_d
    return (turns[-1].get("attackers") or 0, turns[-1].get("defenders") or 0)


def _kept_counts(report: dict, attacker: bool) -> tuple:
    """Сколько осталось от каждой рати: (уцелело, было) — у нас и у врага.

    Одна мера на всю карточку: вся рать (с обозом и тылом) за вычетом
    безвозвратных потерь — ровно тех `losses_*`, что стоят строкой «Потери».
    Раньше строй считался по боевым родам и по последнему ходу боя (там
    выбывшие ещё числились потерями, а потом их выхаживали лекари), а «Итог» —
    по всей рати и только по погибшим: в малом бою два числа спорили друг
    с другом, и «в строю 7 из 10» стояло рядом с «уцелела на 91%».
    """
    total_me = report.get("army_a_total" if attacker else "army_d_total") or 0
    total_foe = report.get("army_d_total" if attacker else "army_a_total") or 0
    lost_me = sum((report.get("losses_a" if attacker else "losses_d") or {}).values())
    lost_foe = sum((report.get("losses_d" if attacker else "losses_a") or {}).values())
    return ((max(0, total_me - lost_me), total_me),
            (max(0, total_foe - lost_foe), total_foe))


def _ranks_card_line(report: dict, attacker: bool) -> str | None:
    """Рати сторон цветными клетками: сколько уцелело из ушедших в поход.

    Счёт тот же, что в «Итог»е, — та же рать и те же безвозвратные потери,
    — поэтому об одной стороне в карточке говорится одним числом, а не двумя.
    Нет в отчёте числа рати (у орды) — нет и строки: считать нечего.
    """
    (left_me, all_me), (left_foe, all_foe) = _kept_counts(report, attacker)
    if not all_me or not all_foe:
        return None
    return "⚔ Рать: наш {} из {} {} · вражий {} из {} {}".format(
        left_me, all_me, _squares(left_me / all_me),
        left_foe, all_foe, _squares(left_foe / all_foe))


def battle_card(report: dict, attacker: bool, city_name: str = "", owner: str = "",
                loot_pending: bool = False) -> str:
    """Карточка боя — то, что игрок читает сразу после сечи.

    Это экран, а не летопись: исход, причина, силы, стена, строй цветными
    клетками, свои и чужие потери, добыча и итог — десяток строк вместо
    тридцати шести. Ни фаз, ни ходов: этих чисел игрок
    не решает, а места они занимают больше, чем потери и добыча вместе. Работа
    лучников не вынесена отдельной строкой: она названа долей убыли того строя,
    который проредила, — в картине фаз разбора. Всё, что здесь не названо,
    осталось движку и «Разбору боя» за кнопкой — там те же самые факты лежат
    подробно, и ни один из них не потерян.
    """
    city_name = city_name or "Городище"
    lines = [_battle_verdict(report, attacker, city_name, owner)]
    # Причина — целиком: она уже собрана из решавших фактов (перевес и на каком
    # ходу дрогнули) и в редком случае переносится на вторую строку. Брать от
    # неё только первую строку нельзя: тогда «на 14-м ходу» терялось ровно
    # в тех боях, где причина длиннее одного довода.
    if report.get("turns"):
        lines += _verdict_reason(report, attacker)
    lines.append(_forces_line(report, attacker))
    for extra in (_wall_line(report), _ranks_card_line(report, attacker)):
        if extra:
            lines.append(extra)
    losses_key = "losses_a" if attacker else "losses_d"
    lines += _loss_lines(report.get(losses_key), report.get("saved_a" if attacker
                                                            else "saved_d"))
    # Чужой убыток — рядом со своим: без него игрок читал только свою цену боя.
    lines += _enemy_loss_lines(report, attacker)
    total = report.get("army_a_total" if attacker else "army_d_total")
    if total and not _is_undefended(report):
        # Числа уцелевших стоят строкой «Рать» выше — здесь только процент
        # и то, что было после сечи.
        lines.append(_survival_line(total, report.get(losses_key, {}),
                                    _pursuit_clause(report, attacker), counts=False))
    elif total and attacker and not report.get("losses_a"):
        # Город сдался без боя: «уцелела на 100%» звучало бы насмешкой над
        # событиями — рать просто вошла, и это и есть её итог.
        lines.append("⚔ Рать вошла в город целым строем — {} {}.".format(
            total, _ru_plural(total, "воин", "воина", "воинов")))
    # Добыча — одной строкой на весь обоз. Защитник видит её только когда
    # город пал: нечего говорить об увозе тому, кто устоял.
    loot = report.get("loot") or {}
    if loot and (attacker or report.get("won")):
        head = "📦 Увезено из казны: " if not attacker else (
            "📦 Обоз везёт добычу: " if loot_pending else "📦 Добыча сдана на склад: ")
        sign = "−" if not attacker else "+"
        rows = _list_lines(head, ["{} {}{}".format(RES_NAMES.get(r, r), sign, v)
                                  for r, v in loot.items()], per_line=3)
        if attacker and loot_pending:
            rows[-1] += " — сдаст по возвращении рати"
        lines += rows
    if report.get("slaves"):
        n = report["slaves"]
        lines.append("⛓ В полон {} {} жителей".format(
            "уведено:" if attacker else "угнано:", n))
    return "\n".join(lines)


def format_for_attacker(report: dict, city_name: str, owner: str,
                        loot_pending: bool = False) -> str:
    city_name = city_name or "Городище"
    # loot_pending: трофеи ещё в пути с обозом — их начислят по возвращении рати.
    loot_head = "📦 Обоз везёт добычу" if loot_pending else "📦 Добыча сдана на склад"
    loot_tail = " — сдаст по возвращении рати" if loot_pending else ""
    # Город без защитников: победа без боя — без расстановки, начала боя и потерь.
    if _is_undefended(report):
        verdict = _battle_verdict(report, True, city_name, owner)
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
    # Вердикт — из общего места: карточка боя и разбор говорят одним голосом.
    verdict = _battle_verdict(report, True, city_name, owner)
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
    lines += _enemy_loss_lines(report, True)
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
    "Над «{}» молчали пустые стены — рать неприятеля вступила на вал, не встретив ни души.",
]


def format_for_defender(report: dict, city_name: str) -> str:
    city_name = city_name or "Городище"
    # Город без защитников: враг вошёл без боя — короткое известие о сдаче.
    if _is_undefended(report):
        verdict = _battle_verdict(report, False, city_name, "неприятель")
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
    verdict = _battle_verdict(report, False, city_name, "неприятель")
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
    lines += _enemy_loss_lines(report, False)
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
