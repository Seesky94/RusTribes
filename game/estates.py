import random
from dataclasses import dataclass
from math import ceil

from game.units import UNIT_BY_CODE


@dataclass(frozen=True)
class EstateType:
    code: str
    title: str
    resource: str
    prod_per_tier: float
    desc: str


ESTATE_TYPES = [
    EstateType("kop", "Копи", "gold", 32.0, "Старые копи. Золото увозят в главный город."),
    EstateType("vyrubka", "Вырубка", "wood", 42.0, "Делянка в лесу. Брёвна — в город."),
    EstateType("pastbische", "Пастбище", "grain", 48.0, "Стада у реки. Еда — в город."),
    EstateType("kamenolomnya", "Каменоломня", "stone", 38.0, "Склон вскрыт плитами. Камень режут и свозят."),
    EstateType("shtolnya", "Штольня", "iron", 30.0, "Узкий лаз в рудную жилу. Железо поднимают наверх."),
    EstateType("varnitsa", "Варница", "silver", 0.8, "Соль выпаривают на огне. Серебро — в город."),
    # «Соляная варница» — старое имя того же промысла: доход тот же, разнятся
    # только текст и код в базе (переименовывать живые владения незачем).
    EstateType("solyanaya_varnitsa", "Соляная варница", "silver", 0.8, "Старый соляной промысел. Серебро — в город."),
]

TYPE_BY_CODE = {e.code: e for e in ESTATE_TYPES}

# Множитель дохода за уровень владения: старшие уровни — настоящий приз,
# ради которого стоит драться с сильной охраной и соседями.
TIER_MULT = {1: 1.0, 2: 2.3, 3: 3.9}

# Серебряного промысла в мире всего горсть (`SILVER_ESTATE_CAP`), и тир у него
# значит не достаток, а крепость охраны (`CAPTURE_TIERS`): третий тир берут
# вдвое большим войском. Поэтому доход варниц тиром не умножается — иначе
# четыре варницы одного игрока закрывали бы всю добычу серебра в мире.
SILVER_TIER_FLAT = True

# Владение можно продлить за серебро — один из немногих его стоков.
HOLD_EXTEND_SEC = 7 * 86400
HOLD_EXTEND_COST = 4

# Сколько серебряных владений бывает в мире — считая и занятые, и ничейные.
SILVER_ESTATE_CAP = 5


def estate_tier_income(typ: EstateType | str | None, tier: int) -> float:
    """Часовой доход владения с учётом уровня. Единая точка расчёта."""
    if isinstance(typ, str):
        typ = TYPE_BY_CODE.get(typ)
    if typ is None:
        return 0.0
    if typ.resource == "silver" and SILVER_TIER_FLAT:
        return round(typ.prod_per_tier, 2)
    tier = max(1, min(3, int(tier or 1)))
    return round(typ.prod_per_tier * TIER_MULT.get(tier, float(tier)), 2)


@dataclass(frozen=True)
class CaptureTier:
    tier: int
    title: str
    sec: int
    min_army: int
    guard: tuple
    win_loss: tuple
    fail_loss: tuple


# Ничейное владение держит дикая ватага: её сила — тот же жребий `guard`,
# а не рать из базы. Пороги поставлены под малый отряд: слабое становище
# берёт десяток пехоты (25 силы), острог и гнездо — настоящая рать.
CAPTURE_TIERS = [
    CaptureTier(1, "Дикое становище", 240, 4, (10, 24), (1, 2), (2, 3)),
    CaptureTier(2, "Племенной острог", 420, 8, (40, 70), (1, 3), (3, 5)),
    CaptureTier(3, "Разбойничье гнездо", 600, 14, (70, 140), (2, 4), (4, 7)),
]

# Как ватага зовётся в дозоре: точного числа не называем никому (см. `game/intel`),
# а сила её растёт с тиром — слово это и говорит.
WILD_GUARD_WORDS = {1: "небольшая", 2: "крепкая", 3: "несметная"}


def wild_guard_power(tier: CaptureTier) -> int:
    """Сила дикой ватаги на ничейном владении — жребий в порогах тира."""
    return random.randint(*tier.guard)


def wild_guard_word(tier) -> str:
    """Слово о ватаге для карточки владения: точного числа игрок не видит."""
    return WILD_GUARD_WORDS[max(1, min(3, int(tier or 1)))]


def attack_power(army: dict, learned: set | None = None, artefact_attack: float = 1.0,
                 banner_attack: float = 1.0, hero_mult: dict | None = None) -> float:
    from game.sciences import attack_multiplier, cavalry_attack_multiplier, health_multiplier

    power = 0.0
    cav_power = 0.0
    for code, cnt in army.items():
        u = UNIT_BY_CODE.get(code)
        if u is None or u.attack is None or cnt <= 0:
            continue
        avg = (u.attack[0] + u.attack[1]) / 2
        p = avg * cnt * (u.health / 10)
        # Именной витязь рода усиливает именно свой род (+8% пехоте и т.д.).
        p *= (hero_mult or {}).get(code, 1.0)
        power += p
        if code == "cavalry":
            cav_power += p
    if learned:
        base = attack_multiplier(learned)
        # «Коневодство» усиливает конницу сверх общей прибавки.
        power = power * base + cav_power * base * (cavalry_attack_multiplier(learned) - 1.0)
        # «Воинство» — здоровье воинов. Здоровье входит в боевую меру обоих
        # направлений, поэтому наука усиливает и нападение: в обороне это
        # делает defense_power, и без этой строки она молча работала в одну
        # сторону — защитник получал +10%, а тот же игрок в атаке нет.
        power *= health_multiplier(learned)
    power *= artefact_attack
    power *= banner_attack
    return round(power)


def attack_measure(army: dict, learned: set | None = None, artefact_attack: float = 1.0,
                   banner_attack: float = 1.0, hero_mult: dict | None = None) -> float:
    """Сила нападения в той же боевой мере, что и оборона.

    Повторяет структуру attack_power (науки, конское дело, артефакты, знамёна),
    но складывает живучесть боевых родов — ту же меру, по которой считается
    оборона (game.units.army_strength). Благодаря этому рядом в карточке стоят
    сравнимые числа, а движок меряет обе стороны одним весом — зеркальные рати
    больше не проигрывают атакой «по умолчанию».
    """
    from game.sciences import attack_multiplier, cavalry_attack_multiplier, health_multiplier
    from game.units import COMBAT_CODES, unit_durability

    measure = 0.0
    cav_measure = 0.0
    for code, cnt in army.items():
        u = UNIT_BY_CODE.get(code)
        if u is None or code not in COMBAT_CODES or cnt <= 0:
            continue
        p = unit_durability(u) * cnt * (hero_mult or {}).get(code, 1.0)
        measure += p
        if code == "cavalry":
            cav_measure += p
    if learned:
        base = attack_multiplier(learned)
        # «Коневодство» усиливает конницу сверх общей прибавки.
        measure = measure * base + cav_measure * base * (cavalry_attack_multiplier(learned) - 1.0)
        # «Воинство» — та же прибавка к здоровью, что defense_power даёт обороне.
        measure *= health_multiplier(learned)
    measure *= artefact_attack
    measure *= banner_attack
    return round(measure)


def max_estates(gorodishe_level: int) -> int:
    return max(0, gorodishe_level - 1)


def overflow_estate_ids(rows, cap: int = 3) -> list[int]:
    """Кого снять из переполненной локации 10×10.

    ``rows`` — пары ``(id, vk_id, x, y)`` в порядке появления. Владения игроков
    не удаляются никогда: иначе захваченная варница могла исчезнуть при чистке,
    а на её клетке появиться другое владение. Сверх трёх снимаются только
    дикие, начиная с самых новых.
    """
    by_location: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for row in rows:
        estate_id, owner = int(row[0]), int(row[1] or 0)
        x, y = int(row[2]), int(row[3])
        key = ((x // 10) * 10, (y // 10) * 10)
        by_location.setdefault(key, []).append((estate_id, owner))
    remove: list[int] = []
    for entries in by_location.values():
        if len(entries) <= cap:
            continue
        owned = [estate_id for estate_id, owner in entries if owner]
        wild = [estate_id for estate_id, owner in entries if not owner]
        slots = max(0, cap - len(owned))
        remove.extend(wild[slots:])
    return remove


def resolve_player_capture(tier: CaptureTier, army: dict, defender: dict, learned: set | None = None,
                           artefact_attack: float = 1.0, buff_mult: float = 1.0,
                           def_health_mult: float = 1.0, def_armor: int = 0,
                           hero_attack: dict | None = None,
                           hero_defense: dict | None = None,
                           def_learned: set | None = None,
                           def_art_defense: float = 1.0,
                           def_banner_mult: float = 1.0,
                           extra_guard: float = 0.0) -> dict:
    """Рассчитывает бой атакующего с гарнизоном/владельцем.

    Обе стороны считаются одинаково: у защитника тоже учитываются его науки,
    кольчуги и оборонное знамя. Раньше он входил в расчёт голым — только с
    бафами волхвов, — и усиленный атакующий брал владения легче, чем должен.
    ``extra_guard`` — сила, которой нет в базе: дикая ватага на ничейном
    владении (`wild_guard_power`). Гарнизон хозяина идёт в `defender`.
    """
    power = attack_power(army, learned, artefact_attack=artefact_attack,
                         hero_mult=hero_attack) * buff_mult
    guard = (attack_power(defender, def_learned, artefact_attack=def_art_defense,
                          banner_attack=def_banner_mult, hero_mult=hero_defense)
             * def_health_mult + def_armor * max(0, sum(defender.values())))
    guard += extra_guard
    won = power >= max(1, guard)
    loss_range = tier.win_loss if won else tier.fail_loss
    budget = random.randint(*loss_range)
    losses = {}
    for code, count in army.items():
        if budget <= 0:
            break
        if code in UNIT_BY_CODE and UNIT_BY_CODE[code].attack and count > 0:
            lost = min(count, budget)
            losses[code] = lost
            budget -= lost
    return {"won": won, "power": power, "guard": guard, "losses": losses}


def format_capture(report: dict, estate_title: str | None, is_wild: bool = True) -> str:
    """Итог боя за владение — словами: с ватагой дерутся, гарнизон ломают."""
    title = estate_title or "владение"
    guard, power = ceil(report["guard"]), ceil(report["power"])
    if report["won"]:
        who = "Ватага разбита" if is_wild else "Гарнизон сломлен"
        verdict = f"⚔ {who}! «{title}» теперь работает на тебя."
    elif is_wild:
        verdict = f"⚔ Дикая ватага отбилась (их сила {guard} против твоих {power}). Отряд отступил."
    else:
        verdict = f"⚔ Владелец отбил атаку (его сила {guard} против твоих {power}). Отряд отступил."
    lines = [f"Поход на «{title}»:", f"  {verdict}"]
    if report["losses"]:
        from game.textfmt import headed
        from game.units import ru_name

        order = sorted(report["losses"].items(),
                       key=lambda item: (-item[1], ru_name(item[0])))
        lines += headed("⚔ Потери:",
                        [f"{ru_name(code)} −{count}" for code, count in order]).splitlines()
    return "\n".join(lines)


def estate_income(estates: list, garrison_cells: set | None = None) -> dict:
    """Часовой доход владений.

    ``garrison_cells`` — клетки, где стоит свой гарнизон. Варница без гарнизона
    даёт половину: серебро — добыча, которую надо стеречь, а не подарок за
    захват клетки. Без аргумента (там, где гарнизон неведом) считается полный
    доход — как и раньше.
    """
    out = {}
    for estate in estates:
        e = TYPE_BY_CODE.get(estate["type"])
        if e is None:
            # Легаси/битый тип владения не должен ломать тик и экран.
            continue
        per_hour = estate_tier_income(e, estate["tier"])
        if (e.resource == "silver" and garrison_cells is not None
                and (estate.get("x"), estate.get("y")) not in garrison_cells):
            per_hour = round(per_hour / 2, 2)
        out[e.resource] = round(out.get(e.resource, 0) + per_hour, 2)
    return out
