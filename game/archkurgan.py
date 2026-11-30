"""Архикурган — фиксированное место (100;100) с ордой диких племен.

Спавн, неделя покоя, эскалация, сокровищница и бой.
Полные механики (урон армии, награды) интегрируются через
resolve_pvp и battle движок.
"""

from dataclasses import dataclass, field, fields
from typing import Dict, Optional, Tuple
import random
import time

# Числа орды живут в game.balance — править их нужно там. Здесь они берутся
# в работу, поэтому старый путь (game.archkurgan.ARCHKURGAN_X) остаётся рабочим
# для карты, экранов и тестов.
from game.balance import (
    ARCHKURGAN_X, ARCHKURGAN_Y, ARCHKURGAN_ATTACK_CD, ARCHKURGAN_REWARD_TOP,
    ARCHKURGAN_GRACE_DAYS, ARCHKURGAN_RESPAWN_MAX_DAYS, ARCHKURGAN_RESPAWN_MIN_DAYS,
    ARCH_DAMAGE_COEF, ARCH_LOOT_SHARE, ARCH_FALL_SHARE,
    ARCH_POOL_CAP_PER_RES, ARCH_POOL_PER_HOUR, HORDE_DISCIPLINE,
    HORDE_UNDISCIPLINED,
)

# --- Юниты орды ---

@dataclass(frozen=True)
class ArchUnit:
    code: str
    title: str
    attack: Tuple[int, int]  # (min, max)
    health: int
    defense: int
    role: str  # "melee", "ranged", "support"
    many: str = ""  # как зовут толпу этих воинов: «Дикари-пехотинцы»

ARCH_UNITS: Tuple[ArchUnit, ...] = (
    # 40% infantry
    ArchUnit("arch_inf", "Дикарь-пехотинец", (2, 3), 10, 6, "melee",
             "Дикари-пехотинцы"),
    # 25% riders
    ArchUnit("arch_rid", "Дикарь-пращник", (15, 20), 5, 1, "ranged",
             "Дикари-пращники"),
    # 20% berserkers
    ArchUnit("arch_ber", "Дикарь-берсерк", (3, 4), 13, 5, "melee",
             "Дикари-берсерки"),
    # 10% shamans
    ArchUnit("arch_sha", "Дикарь-шаман", (2, 3), 6, 3, "support",
             "Дикари-шаманы"),
    # 5% chiefs (elite)
    ArchUnit("arch_chf", "Дикарь-вождь", (5, 7), 25, 10, "melee",
             "Дикари-вожди"),
)

# Proportions for random selection
ARCH_PROPORTIONS = [40, 25, 20, 10, 5]

# Соответствие юнитов орды боевым родам игрока: движок боя (game.battle)
# знает только роды игрока, а орда хранится своими кодами arch_*.
HORDE_SLOT_MAP = {
    "arch_inf": "melee",
    "arch_ber": "melee",
    "arch_rid": "ranged",
    "arch_sha": "caster",
    "arch_chf": "cavalry",
}

@dataclass
class ArchkurganState:
    """Встояние Архикургана."""
    spawn_time: Optional[float] = None      # когда сповался (Unix timestamp)
    grace_end: Optional[float] = None       # когда заканчивается неделя покоя
    fallen_time: Optional[float] = None     # когда пал (если был)
    respawn_at: Optional[float] = None      # когда вернётся (выпало при падении)
    arch_power: int = 5000                  # мощь орды (минимум 5000)
    remaining_army: Optional[Dict[str, int]] = None  # текущая армия
    escalation: float = 1.0               # множитель урона с течением дней
    last_escalation_update: float = field(default_factory=time.time)
    alive: bool = True
    player_attack_cd: Dict[str, float] = field(default_factory=dict)  # vk_id -> время последнего удара
    player_damage: Dict[str, int] = field(default_factory=dict)  # vk_id -> всего урона орде (воинов)
    # Сокровищница орды: дань степей, копится сама, покуда орда жива
    # (см. accrue_pool), и достаётся тем, кто её сокрушит.
    pool: Dict[str, int] = field(default_factory=dict)
    last_pool_update: float = field(default_factory=time.time)  # с какого часа копится пул


_STATE_FIELDS = {f.name for f in fields(ArchkurganState)}


def state_from_raw(raw: Optional[dict]) -> "ArchkurganState":
    """Состояние из записи БД.

    Записи старых версий несут поля снятых механик (счёт волн и их ключи),
    поэтому берём только то, что есть у нынешнего состояния: без этого
    `ArchkurganState(**raw)` падал бы у каждого читателя на первой же записи
    старого образца.
    """
    return ArchkurganState(**{k: v for k, v in (raw or {}).items()
                              if k in _STATE_FIELDS})


def generate_army_from_proportions(total_count: int) -> Dict[str, int]:
    """Генерирует армию Архикургана заданного общего размера по пропорциям."""
    army: Dict[str, int] = {}
    remaining = total_count
    counts = {}
    for i, unit in enumerate(ARCH_UNITS):
        weight = ARCH_PROPORTIONS[i]
        count = max(1, round(total_count * weight / 100)) if total_count > 0 else 0
        counts[unit.code] = count
        remaining -= count

    # Adjust to match total_count exactly
    if remaining != 0:
        fractions = {}
        for i, unit in enumerate(ARCH_UNITS):
            weight = ARCH_PROPORTIONS[i]
            exact = total_count * weight / 100 if total_count > 0 else 0
            fractions[unit.code] = exact - counts.get(unit.code, 0)
        sorted_codes = sorted(fractions.keys(), key=lambda c: fractions[c], reverse=True)
        for code in sorted_codes:
            if remaining == 0:
                break
            counts[code] = counts.get(code, 0) + 1
            remaining -= 1

    army.update(counts)
    return army


def compute_arch_power(total_server_attack: int) -> int:
    """Мощь Архикургана: 40% от общей атаки сервера, минимум 5000."""
    p = int(0.4 * total_server_attack)
    return max(p, 5000)


def arch_attack_power(army: Dict[str, int], learned: Optional[set] = None,
                      artefact_attack: float = 1.0, banner_attack: float = 1.0,
                      vol: Optional[dict] = None, caster_mult: float = 1.0) -> int:
    """Сила удара по орде: рать со всеми усилениями, единая точка расчёта.

    Учитывает науки, реликвии, знамя, Двор волхвов и молитву жрецов.
    Без последней сбор братчины вёл жрецов в бой, но их благословение в силе
    удара не срабатывало — а одиночный штурм его считал.
    """
    from game.battle import caster_bonus_for
    from game.estates import attack_power
    vol = vol or {}
    power = attack_power(army, learned, artefact_attack=artefact_attack,
                         banner_attack=banner_attack)
    power *= (1 + vol.get("attack", 0.0)) * (1 + vol.get("health", 0.0))
    power *= 1 + caster_bonus_for(army.get("caster", 0), caster_mult)
    return round(power)


def horde_size_for_power(arch_power: int) -> int:
    """Размер армии орды (воинов), соответствующий заданной мощи.

    Средний воин орды даёт ~5 мощи (средняя атака 2.6 × среднее здоровье
    11.8 / 10), поэтому размер = мощь // 5, минимум 2000 — при малом
    сервере орда всё ещё серьёзная сила, которую в соло не вынести.
    """
    return max(2000, int(arch_power) // 5)


def random_reward_artefact() -> str:
    """Случайный артефакт для награды за урон орде (всегда что-то выпадает)."""
    pool = ["obereg_rod"] * 3 + ["obereg_okhoty"] * 2 + ["mech_askolda"] * 2 + ["kolchuga_ratibora"] * 2
    return random.choice(pool)


def archkurgan_fall_rewards(state: "ArchkurganState") -> list:
    """Награды топ-3 по урону орде при падении Архикургана.

    Возвращает список (vk_id, урон, серебро, код артефакта), отсортированный
    по урону по убыванию. Серебро делится из пула 50/30/20.
    """
    dmg = state.player_damage or {}
    top = sorted(((int(k), v) for k, v in dmg.items() if v > 0),
                 key=lambda x: -x[1])[:ARCHKURGAN_REWARD_TOP]
    pool = int(state.arch_power * max(1.0, state.escalation) * 0.10)
    shares = [0.5, 0.3, 0.2]
    return [(pid, d, int(pool * shares[i]), random_reward_artefact())
            for i, (pid, d) in enumerate(top)]


def roll_respawn_at(fallen_time: float) -> float:
    """Когда орда вернётся: срок в 10–14 дней от падения, выпавший один раз."""
    days = random.randint(ARCHKURGAN_RESPAWN_MIN_DAYS, ARCHKURGAN_RESPAWN_MAX_DAYS)
    return fallen_time + days * 86400


def respawn_at_of(state: "ArchkurganState") -> Optional[float]:
    """Срок возвращения орды для карточки и подсказок.

    Для записей, сделанных до появления поля `respawn_at`, берём самый
    ранний срок: обещать точный день, которого никто не назначал, нельзя.
    """
    if state.respawn_at:
        return state.respawn_at
    if state.fallen_time:
        return state.fallen_time + ARCHKURGAN_RESPAWN_MIN_DAYS * 86400
    return None


def mark_fallen(state: "ArchkurganState", now: float) -> None:
    """Орда сокрушена: падение, пустая рать и назначенный однажды срок возврата."""
    state.alive = False
    state.fallen_time = now
    state.respawn_at = roll_respawn_at(now)
    state.remaining_army = {}


def player_attack_remaining(state: "ArchkurganState", vk_id: int, now: float = None) -> float:
    """Секунд до разрешённого следующего удара игрока; 0 — можно атаковать."""
    now = time.time() if now is None else now
    last = (state.player_attack_cd or {}).get(str(vk_id), 0)
    left = ARCHKURGAN_ATTACK_CD - (now - last)
    return max(0.0, left)


def horde_power(state: "ArchkurganState") -> int:
    """Мощь орды в бою: базовая мощь × эскалация, но с учётом потерь.

    Пока орда цела, её мощь = arch_power × эскалация. По мере того как
    воинов выбивают, орда слабеет: остаток в 200 воинов из 2000 дерётся
    далеко не с полной мощью. Доля остатка считается от полной рати
    (horde_size_for_power) и множит базовую мощь, так что отчёт боя и
    подсказки в карточке не «врут» о силе издыхающей орды.
    """
    base = int(state.arch_power * state.escalation)
    if state.remaining_army is None:
        return base  # остаток неизвестен — показываем полную мощь
    total = sum(n for n in state.remaining_army.values() if n > 0)
    if total <= 0:
        return 0
    full = horde_size_for_power(state.arch_power)
    share = min(1.0, total / max(1, full))
    return max(1, int(round(base * share)))


def rally_army(armies) -> Dict[str, int]:
    """Общая рать сбора: вклады всех, кто уже в дружине и ещё в пути.

    Один счёт на карточку и на бой: сила дружины на карточке обязана совпасть
    с «Нашими силами» в отчёте, а не считаться второй раз и по-своему.
    """
    combined: Dict[str, int] = {}
    for army in armies:
        for slot, count in (army or {}).items():
            count = int(count or 0)
            if count > 0:
                combined[slot] = combined.get(slot, 0) + count
    return combined


def horde_battle_power(state: "ArchkurganState") -> int:
    """Сила орды в бою: мощь толпы без строя.

    Орда не держит строй, и в сече она слабее своей мощи (HORDE_DISCIPLINE).
    Одно число на всех: его берёт бой и его же показывает карточка, иначе
    «мощь» на карте и «орда» в отчёте — два разных числа об одном войске.
    """
    return max(1, int(round(horde_power(state) * HORDE_DISCIPLINE)))


def horde_composition(remaining_army: Optional[Dict[str, int]]) -> list:
    """Кто именно стоит в орде: [(«Дикари-пехотинцы», 6621), …].

    Порядок — постоянный (как в `ARCH_UNITS`), чтобы состав в карточке не
    переставлялся от открытия к открытию и путь убыли было видно глазом.
    Пустые рода не называются: из нуля строк делать нечего.
    """
    army = remaining_army or {}
    out = []
    for unit in ARCH_UNITS:
        count = int(army.get(unit.code) or 0)
        if count > 0:
            out.append((unit.many or unit.title, count))
    return out


def arch_army_to_slots(remaining_army: Optional[Dict[str, int]]) -> Dict[str, int]:
    """Переводит армию орды (arch_*) в боевые рода игрока для движка боя."""
    out: Dict[str, int] = {}
    for code, count in (remaining_army or {}).items():
        if count <= 0:
            continue
        slot = HORDE_SLOT_MAP.get(code, "melee")
        out[slot] = out.get(slot, 0) + count
    return out


def apply_horde_losses(remaining_army: Dict[str, int], losses_d: Dict[str, int]) -> Dict[str, int]:
    """Списывает потери орды (в родах игрока) с остатка армии arch_*.

    Потери каждого рода распределяются по юнитам орды, отображённым в этот род,
    пропорционально их доле в остатке.
    """
    remaining = dict(remaining_army or {})
    by_slot: Dict[str, list] = {}
    for code in remaining:
        by_slot.setdefault(HORDE_SLOT_MAP.get(code, "melee"), []).append(code)
    for slot, lost in losses_d.items():
        codes = [c for c in by_slot.get(slot, []) if remaining.get(c, 0) > 0]
        if not codes or lost <= 0:
            continue
        total = sum(remaining[c] for c in codes)
        left = min(total, lost)
        for index, code in enumerate(codes):
            if left <= 0:
                break
            if index == len(codes) - 1:
                take = left  # остаток — последнему роду, чтобы списать ровно lost
            else:
                take = min(remaining[code], int(left * remaining[code] / total))
            remaining[code] = max(0, remaining[code] - take)
            left -= take
    return {c: n for c, n in remaining.items() if n > 0}


def split_rally_losses(contrib_armies: list, losses_a: Dict[str, int]) -> list:
    """Раскладывает потери рати по участникам ратного сбора.

    Возвращает список той же длины, что и contrib_armies: для каждого
    участника словарь «слот: сколько воинов он потерял». Потери каждого
    слота делятся между теми, кто вёл этот слот, пропорционально вкладу,
    с точным списанием (сумма по слоту ровно равна loss, остаток по
    largest remainder раздаётся самым «дробным» долям).
    """
    out = [{} for _ in contrib_armies]
    for slot, lost in (losses_a or {}).items():
        if lost <= 0:
            continue
        idxs = [i for i, a in enumerate(contrib_armies) if a.get(slot, 0) > 0]
        if not idxs:
            continue
        weights = [contrib_armies[i].get(slot, 0) for i in idxs]
        total = sum(weights)
        if total <= 0:
            continue
        exact = [lost * w / total for w in weights]
        takes = [int(v) for v in exact]
        remain = lost - sum(takes)
        # Остаток — по одному тем, у кого дробная часть больше.
        order = sorted(range(len(idxs)), key=lambda k: (exact[k] - takes[k], k), reverse=True)
        for k in order:
            if remain <= 0:
                break
            takes[k] += 1
            remain -= 1
        for k, i in enumerate(idxs):
            out[i][slot] = takes[k]
    return out


def _loot_by_share(state: "ArchkurganState", shares: Dict[str, float],
                   times: float = 1.0) -> Dict[str, int]:
    """Добыча по долям мощи орды: одно место на все ставки выдачи.

    Доли живут в `game.balance` (`ARCH_LOOT_SHARE`, `ARCH_FALL_SHARE`), здесь
    только счёт: мощь × эскалация × доля × times, целыми единицами. Множитель
    `times` — доля орды, за которую платят: за удар её считает
    `archkurgan_loot` от числа убитых.
    """
    mult = max(1.0, state.escalation)
    out: Dict[str, int] = {}
    for res, share in shares.items():
        amount = int(state.arch_power * mult * share * times)
        if amount > 0:
            out[res] = amount
    return out


def archkurgan_loot(state: "ArchkurganState", killed: int, before: int) -> Dict[str, int]:
    """Добыча за победный удар по орде: золото, зерно, дерево и железо.

    Серебра тут нет с 18.09: орда — это не варница, а серебро в мире идёт
    только с промыслов. Доли — `ARCH_LOOT_SHARE`: с 29.11 орда платит
    вшестеро больше золотом и, сверх того, тремя ресурсами, иначе штурм
    не отбивал и малой доли погибших воинов.

    Платит не сам факт победы, а доля истреблённой орды. `killed` — выбитые
    за удар воины, знаменатель — целая орда (`horde_size_for_power`), а если
    в записи стоит орда больше расчётной, то она (`before`): иначе тысяча
    убитых из восьми тысяч платила бы как за целую орду. С 30.11 без доли
    убитых добивание горстки в три сотни приносило те же 23,7 тыс. золота,
    что и разгром шестнадцати тысяч, — удар по остатку был денежным краном.
    Падение платит отдельно (`archkurgan_fall_loot`) и не делится.
    """
    full = max(horde_size_for_power(state.arch_power), int(before or 0))
    return _loot_by_share(state, ARCH_LOOT_SHARE,
                          times=min(1.0, max(0, int(killed or 0)) / full))


def archkurgan_fall_loot(state: "ArchkurganState") -> Dict[str, int]:
    """Добыча за падение Архикургана: становище орды целиком.

    Одна выдача на обе дороги — одиночный штурм (`screens/map`) и ратный
    сбор (`game/sweepers`): раньше сбор получал за падение только обычную
    долю удара, и братчине было невыгодно добивать орду вместе. Здесь
    золото, серебро и четыре ресурса по `ARCH_FALL_SHARE`.
    """
    return _loot_by_share(state, ARCH_FALL_SHARE)


def accrue_pool(state: "ArchkurganState", now: float) -> None:
    """Дань степей копится в становище сама, покуда орда жива.

    Норма — почасовая (`ARCH_POOL_PER_HOUR`), а срок считается целыми часами:
    если брать долю каждого прохода задачника, дробный остаток на пятиминутных
    шагах терялся бы и пул рос бы не по норме. Потолок — `ARCH_POOL_CAP_PER_RES`
    на ресурс. Серебро не копится: оно не грабится.
    """
    pool = state.pool if state.pool is not None else {}
    if not state.last_pool_update:
        state.last_pool_update = now
        state.pool = pool
        return
    hours = int((now - state.last_pool_update) // 3600)
    if hours <= 0:
        state.pool = pool
        return
    for res, rate in ARCH_POOL_PER_HOUR.items():
        got = int(pool.get(res) or 0) + rate * hours
        if got > 0:
            pool[res] = min(ARCH_POOL_CAP_PER_RES, got)
    state.pool = pool
    state.last_pool_update += hours * 3600


def split_pool(pool: Dict[str, int], ids: list) -> Dict[int, Dict[str, int]]:
    """Делит сокровищницу орды поровну между теми, кто её сокрушил.

    Доля не зависит от размера рати: смысл именно в том, чтобы братчина брала
    с собой новичков — им достаётся настоящий куш, а не крохи. Остаток от
    деления раздаётся по одному первым в списке.
    """
    order = list(dict.fromkeys(int(i) for i in (ids or [])))
    if not order or not pool:
        return {}
    out: Dict[int, Dict[str, int]] = {i: {} for i in order}
    for res, total in pool.items():
        total = int(total or 0)
        if total <= 0:
            continue
        base, rem = divmod(total, len(order))
        for index, pid in enumerate(order):
            part = base + (1 if index < rem else 0)
            if part > 0:
                out[pid][res] = part
    return out


def archkurgan_banner_winner(state: "ArchkurganState") -> Optional[int]:
    """Кому достаётся Знамя Орды: нанёсшему орде наибольший урон.

    Знамя — подвиг воина, а не братчины: оно уходит игроку, а не в общий
    закром, поэтому его берёт тот, чей вклад в падение орды больше.
    """
    best_id, best_dmg = None, 0
    for raw_id, raw_dmg in (state.player_damage or {}).items():
        try:
            pid, dmg = int(raw_id), int(raw_dmg)
        except (TypeError, ValueError):
            continue
        if dmg > best_dmg:
            best_id, best_dmg = pid, dmg
    return best_id


def resolve_archkurgan_battle(state: "ArchkurganState", army: Dict[str, int], my_power: int) -> dict:
    """Штурм Архикургана пришедшей ратью: бой с ордой до исхода.

    Рать ведёт бой по правилам: строй дерётся, а тыл (лекари, жрецы, обоз)
    стоит за строем — целители вытаскивают раненых, волхвы усиливают рать,
    обоз увозит добычу. Орда же бьётся толпой без строя: у неё не работают
    счётчики родов, крылья и щиты (см. HORDE_UNDISCIPLINED).

    Два правила — только у орды: она не оценивает перевес и уходит с поля,
    лишь когда строй иссяк (`def_no_lead_rout`), а победившая рать догоняет
    и рубит долю бегущих по своей кратности (`pursuit_by_edge`). Без первого
    пятикратная рать срезала лишь треть (толпа разбегалась через три хода),
    а без второго тыл орды — пращники и шаманы — уходил целёхонек.

    Возвращает отчёт с потерями обеих сторон и исходом.
    """
    from game.battle import MAX_ROUNDS, apply_wounds, split_army, support_losses, turn_battle

    horde = arch_army_to_slots(state.remaining_army)
    if not horde:
        # Остаток орды потерян (например, состояние правили вручную):
        # восстанавливаем рать по мощи, чтобы удар шёл по настоящей орде,
        # а не по пустому месту с полной мощью.
        state.remaining_army = generate_army_from_proportions(
            horde_size_for_power(state.arch_power))
        horde = arch_army_to_slots(state.remaining_army)
    # Толпа без строя не выжимает и своей мощи: в бою орда бьётся вразнобой
    # (HORDE_DISCIPLINE), а её счётчики, крылья и щиты отключены.
    def_power = horde_battle_power(state)
    atk_combat, atk_support = split_army(army)
    # Жёсткость орды держится на летальности (ARCH_DAMAGE_COEF): в массовой сече
    # рати выбивают друг друга быстрее, чем в поле. Отход орды — свой: она не
    # считает перевес, а погоня рубит бегущих по кратности рати.
    tactical = turn_battle(atk_combat, horde, max(1, my_power), max(1, def_power), MAX_ROUNDS,
                           damage_coef=ARCH_DAMAGE_COEF,
                           atk_support=atk_support,
                           def_undisciplined=HORDE_UNDISCIPLINED,
                           def_no_lead_rout=True,
                           pursuit_by_edge=True)

    def _sum(key: str) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for row in tactical.get("turns", []):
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
    # Погоня добивает бегущих уже после последнего хода, и в строках ходов этих
    # смертей нет: без отдельного счёта они были бы в карточке, но не в орде на
    # карте — следующий удар опять встречал бы уже убитых.
    for code, count in (tactical.get("pursuit_kills_d") or {}).items():
        losses_d[code] = losses_d.get(code, 0) + count

    won = bool(atk_combat) and not tactical["retreat_a"] and (
        tactical["retreat_d"] or tactical["attackers_left"] >= tactical["defenders_left"]
    )
    # Тыл не дерётся, но гибнет при разгроме: дрогнувшая рать теряет обоз,
    # лекарей и волхвов на бегу. Победитель, устоявший в строю, — не теряет.
    for code, count in support_losses(
            atk_support, loser=not won, fled=bool(tactical.get("retreat_a")),
            pursued=bool(tactical.get("pursuit")) and not won).items():
        losses_a[code] = losses_a.get(code, 0) + count

    losses_a, saved_a = apply_wounds(losses_a, army)
    losses_d, saved_d = apply_wounds(losses_d, horde)

    return {
        # objective="arch" — орда не город и не поле: у неё и вердикт свой,
        # и подпись сил («орда», а не «оборона врага»).
        "objective": "arch",
        "won": won,
        "power_a": round(my_power),
        "power_d": def_power,
        "losses_a": losses_a,
        "saved_a": saved_a,
        "losses_d": losses_d,
        "saved_d": saved_d,
        "turns": tactical["turns"],
    }


def tick_archkurgan(state: ArchkurganState, now: float, server_arch_power: Optional[float] = None) -> ArchkurganState:
    """Тик Архикургана: спавн, неделя покоя, эскалация и сокровищница.

    server_arch_power — готовая мощность орды (compute_arch_power: 40%
    суммарной атаки сервера, минимум 5000); используется при возрождении,
    чтобы новая орда росла вместе с сервером.
    """
    # Если орда еще не spawned — ждем 10 дней после старта сервера.
    # Условие про `alive` важно: у павшей орды дня появления может не быть
    # (запись правили или восстанавливали из неполного JSON), и тогда этот
    # возврат оставлял бы её спать навсегда.
    if state.spawn_time is None and state.alive:
        # spawn_time устанавливается при старте бота или первым тиком
        # Пока возвращаем текущее состояние без изменений
        return state

    # Если Архикурган уже разрушен — возможно возрождение через 10-14 дней.
    # Новая орда масштабируется от текущей мощи сервера (40%), а размер
    # армии — от её мощи: сервер растёт — орда растёт.
    if not state.alive and state.fallen_time:
        # Срок возврата бросается один раз — в миг падения (mark_fallen) или
        # здесь, для записей, сделанных до появления поля. Иначе проверка
        # бросала бы кости каждые пять минут и орда вставала бы всегда на
        # десятый день, сколько бы ей ни выпало.
        if state.respawn_at is None:
            state.respawn_at = roll_respawn_at(state.fallen_time)
        if now >= state.respawn_at:
            # Возрождение!
            state.alive = True
            state.spawn_time = now
            state.respawn_at = None
            state.grace_end = now + ARCHKURGAN_GRACE_DAYS * 86400
            state.arch_power = max(5000, int(server_arch_power or 0))  # масштаб от сервера
            state.remaining_army = generate_army_from_proportions(
                horde_size_for_power(state.arch_power))
            state.escalation = 1.0
            state.last_escalation_update = now
            state.player_attack_cd = {}
            state.player_damage = {}
            state.pool = {}
            state.last_pool_update = now
        return state

    if not state.alive:
        # Пал, но дня падения нет — считать срок не от чего. Разбудить такую
        # орду может только рука: эскалацию мёртвой рати подкручивать незачем.
        return state

    # Живой Архикурган
    if state.spawn_time is not None and state.grace_end is None:
        # Устанавливаем grace week с момента спавна
        state.grace_end = state.spawn_time + ARCHKURGAN_GRACE_DAYS * 86400

    # Обновляем эскалацию раз в день
    if now - state.last_escalation_update >= 86400:
        state.escalation *= 1.06
        state.last_escalation_update = now

    # Дань степей копится в становище, покуда орда жива, — и в неделю покоя
    # тоже: к первому удару после неё сокровищница уже не пуста.
    accrue_pool(state, now)

    return state