"""Подбор отряда под дело на карте: не вся рать, а довольно для задачи.

Залежь не держит охраны, и гнать к ней девять тысяч воинов незачем: груз
везут носильщики. Деревню и засаду берут бойцы с перевесом над охраной,
а обоз идёт при них за добычей. Владение держит дикая ватага — на неё идёт
отряд под её силу, а не всё войско города.
"""

from game.units import UNIT_BY_CODE, army_carry, army_strength

# Порядок добора бойцов: сперва те, кто держит строй, потом ударные.
# Так отряд переживает бой, а не только выигрывает его.
STRIKE_ORDER = ("melee", "ranged", "cavalry", "flying", "mercenary")

# Перевес над охраной: бой идёт ход за ходом, с жребием на попаданиях, и на
# двух кратках малый отряд ещё редко, но ложится. Тройной перевес проверен
# прогонами движка: на всех силах охраны и всех составах рати отряд не
# проиграл ни одного боя из шестидесяти, и это всё равно в разы меньше всей
# рати в городе.
STRIKE_MARGIN = 3.0


def _least(limit: int, enough) -> int:
    """Наименьшее число от 1 до limit, при котором `enough(n)` истинно.

    `enough` только растёт с числом (сила рати, вместимость обоза), поэтому
    годится двоичный поиск. Не хватает и всего запаса — вернётся limit.
    """
    lo, hi = 1, max(1, int(limit))
    while lo < hi:
        mid = (lo + hi) // 2
        if enough(mid):
            hi = mid
        else:
            lo = mid + 1
    return lo


# Обоз при гарнизоне и подмоге: пятёрка носильщиков на довольствие и добро.
SUPPORT_CAP = 5


def half(army: dict) -> dict:
    """Половина строя и до пяти обозников — гарнизон или подмога в один тап.

    Половина — не «сколько получится»: город остаётся с войском, которым
    можно отбиться самому. Число берётся от того, что лежит дома, поэтому
    обещанное в карточке и ушедшее — одно и то же.
    """
    from game.battle import split_army

    combat, support = split_army(army)
    squad = {code: max(1, int(count) // 2) for code, count in combat.items()
             if int(count) > 0}
    if int(support.get("carrier", 0) or 0) > 0:
        squad["carrier"] = min(int(support["carrier"]), SUPPORT_CAP)
    return squad


def left(free: dict, taken: dict) -> dict:
    """Свободное войско за вычетом уже взятых в отряд."""
    out = {}
    for code, count in free.items():
        rest = int(count or 0) - int(taken.get(code, 0) or 0)
        if rest > 0:
            out[code] = rest
    return out


def _with(base: dict, code: str, add: int) -> dict:
    army = dict(base)
    army[code] = int(army.get(code, 0) or 0) + int(add)
    return army


def strike(free: dict, need: float, margin: float = STRIKE_MARGIN,
           order=STRIKE_ORDER, power=None, base: dict | None = None) -> dict:
    """Добрать бойцов, пока отряд с `base` не перекроет `need` с перевесом.

    `free` — свободное войско, из которого берём; `base` — то, что уже в
    отряде (малый отряд владения) и в выборе только учитывается.
    """
    power = power or army_strength
    sent = dict(base or {})
    target = float(need or 0) * float(margin)
    for code in order:
        if power(sent) >= target:
            break
        avail = int(free.get(code, 0) or 0)
        if avail <= 0:
            continue
        taken = int(sent.get(code, 0) or 0)
        take = _least(avail, lambda n: power(_with(sent, code, n)) >= target)
        sent[code] = taken + take
    return sent


def haul(free: dict, cargo: float, learned=None) -> dict:
    """Носильщики под груз: сколько обозников увезёт столько-то добычи.

    Обозник несёт больше всех (120 против десятка у пешего), поэтому за
    грузом идут именно они. Обоза не хватает — догружаем тем, что ещё
    способно нести, но не всей ратью: залежь не стоит пустого города.
    """
    cargo = int(cargo or 0)
    if cargo <= 0:
        return {}
    sent = {}
    avail = int(free.get("carrier", 0) or 0)
    if avail > 0:
        sent["carrier"] = _least(
            avail, lambda n: army_carry({"carrier": n}, learned=learned) >= cargo)
    missing = cargo - army_carry(sent, learned=learned)
    if missing <= 0:
        return sent
    holders = sorted(((code, int(count or 0)) for code, count in free.items()
                      if code != "carrier" and int(count or 0) > 0),
                     key=lambda item: -(UNIT_BY_CODE[item[0]].capacity
                                        if UNIT_BY_CODE.get(item[0]) else 0))
    for code, count in holders:
        if missing <= 0:
            break
        unit = UNIT_BY_CODE.get(code)
        if unit is None or unit.capacity <= 0:
            continue
        take = min(count, -(-missing // unit.capacity))
        sent[code] = sent.get(code, 0) + take
        missing = cargo - army_carry(sent, learned=learned)
    return sent


def pick(free: dict, need_power: float = 0, cargo: float = 0, learned=None,
         margin: float = STRIKE_MARGIN, order=STRIKE_ORDER, power=None,
         floor: dict | None = None) -> dict:
    """Отряд под задачу: бойцы против охраны и носильщики под груз.

    `floor` — что взять в любом случае (малый отряд владения), если это есть
    в городе. Пустое войско на задачу не собирается — вернётся {}.
    """
    power = power or army_strength
    sent = {}
    for code, count in (floor or {}).items():
        take = min(int(free.get(code, 0) or 0), int(count))
        if take > 0:
            sent[code] = take
    if float(need_power or 0) > 0 and power(sent) < float(need_power) * float(margin):
        sent = strike(left(free, sent), need_power, margin=margin, order=order,
                      power=power, base=sent)
    if cargo > 0:
        for code, count in haul(left(free, sent), cargo, learned=learned).items():
            sent[code] = sent.get(code, 0) + count
    return sent


def beat(free: dict, guards: dict, learned=None, margin: float = STRIKE_MARGIN,
         order=STRIKE_ORDER, def_resources: dict | None = None,
         attempts: int = 8, trials: int = 12) -> dict:
    """Отряд, который побеждает охрану в любом раскладе; {} — войска не хватает.

    Перевес в числе — не залог победы: бой идёт ход за ходом, с жребием на
    попаданиях и на равенстве сил, и на полутора кратках малый отряд ещё
    ложится. Поэтому отряд не меряется по числу, а проверяется тем же движком,
    который потом посчитает бой — и не один раз: побеждать он должен каждый
    из двенадцати прогонов. Не побеждает — добираем бойцов и пробуем снова; не хватило
    войска — отряд не выходит вовсе, чтобы рать не гибла заведомо.
    """
    from game.battle import resolve_pvp, split_army
    from game.units import army_strength

    need = army_strength(guards)

    def wins(army: dict) -> bool:
        for _ in range(max(1, int(trials))):
            combat, support = split_army(dict(army))
            report = resolve_pvp(combat, support, dict(guards), 0,
                                 atk_learned=learned,
                                 def_resources=dict(def_resources or {}),
                                 loot_share=1.0, scale_winner_losses=True,
                                 field=True, march_kind="camp")
            if not report.get("won"):
                return False
        return True

    scale = 1.0
    last = None
    for _ in range(max(1, int(attempts))):
        sent = pick(free, need_power=need * scale, learned=learned,
                    margin=margin, order=order)
        if not sent:
            return {}
        if sent == last:
            # Добирать больше нечего: в городе столько и есть.
            return {}
        if wins(sent):
            return sent
        last = sent
        scale *= 1.35
    return {}
