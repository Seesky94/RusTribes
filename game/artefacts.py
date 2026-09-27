"""Артефакты: редкие находки, каждая даёт небольшой бонус.

Баланс артефактов (решение владельца, 13.09): находки должны быть очень
редкими, а собранная коллекция — не превращать игрока в непобедимую машину.
Поэтому здесь три ограничителя сразу:

1. Шанс находки мал (первые проценты, и то на лучших курганах).
2. Бонус каждой вещи скромный, а сверх ``max_useful`` копии вообще не считаются:
   десятый меч не сильнее шестого.
3. Есть общий потолок на все артефакты сразу (``ARTEFACT_CAPS``) — страховка на
   случай, если родов находок станет больше.

Без этих потолков игрок «обмазанный» артефактами сносил бы чужую рать одним
отрядом, и вся боёвка теряла бы смысл.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Artefact:
    code: str
    title: str
    desc: str
    prod_bonus: float = 0.0
    attack_bonus: float = 0.0
    defense_bonus: float = 0.0
    carry_bonus: float = 0.0
    max_useful: int = 3


# Общий потолок бонусов: даже со всей коллекцией игрок получает не больше
# этого. Значения подобраны так, чтобы артефакты были приятной добавкой,
# а не заменой войску.
ARTEFACT_CAPS = {
    "prod": 0.20,     # +20% к добыче
    "attack": 0.25,   # +25% к атаке
    "defense": 0.25,  # +25% к обороне
    "carry": 0.60,    # +60% к вместимости обоза
}


def _desc(per_item: float, what: str) -> str:
    """Подпись эффекта: числа берутся из бонуса, чтобы текст не разъезжался.

    Потолок полезных штук игроку не называют: это механика находки, а не её
    свойство — сколько штук считается, видно по самой коллекции.
    """
    return "+{:.0f}% {} за штуку".format(per_item * 100, what)


ARTEFACTS = [
    Artefact("obereg_rod", "Оберег рода",
             _desc(0.02, "ко всей добыче"),
             prod_bonus=0.02, max_useful=3),
    Artefact("obereg_okhoty", "Оберег охотника",
             _desc(0.10, "к вместимости обоза"),
             carry_bonus=0.10, max_useful=3),
    Artefact("mech_askolda", "Меч Аскольда",
             _desc(0.03, "к атаке войска"),
             attack_bonus=0.03, max_useful=5),
    Artefact("kolchuga_ratibora", "Кольчуга Ратибора",
             _desc(0.03, "к обороне"),
             defense_bonus=0.03, max_useful=5),
]

ARTEFACT_BY_CODE = {a.code: a for a in ARTEFACTS}


# Шанс находки по тиру кургана. Раньше было 4/9/15% — артефакты копились
# десятками, и коллекция переставала быть редкостью. Теперь находка на
# лучшем кургане — это примерно один раз из семнадцати.
DROP_CHANCE = (0.01, 0.025, 0.06)


def drop_artefact(tier: int) -> str | None:
    """Жребий находки для кургана тира 1-3."""
    import random

    chance = DROP_CHANCE[min(len(DROP_CHANCE), max(1, tier)) - 1]
    if random.random() > chance:
        return None
    pool = ["obereg_rod"] * 3 + ["obereg_okhoty"] * 2 + ["mech_askolda"] * 2 + ["kolchuga_ratibora"] * 2
    if tier >= 2:
        pool += ["mech_askolda", "kolchuga_ratibora"]
    return random.choice(pool)


def artefact_bonuses(artefacts: dict) -> dict:
    """Множители бонусов: копии сверх max_useful не считаются, есть потолок."""
    out = {"prod": 1.0, "attack": 1.0, "defense": 1.0, "carry": 1.0}
    for code, count in artefacts.items():
        a = ARTEFACT_BY_CODE.get(code)
        if a is None or count <= 0:
            continue
        count = min(count, a.max_useful)
        for key, per_item in (("prod", a.prod_bonus), ("attack", a.attack_bonus),
                              ("defense", a.defense_bonus), ("carry", a.carry_bonus)):
            if per_item:
                out[key] = min(out[key] + per_item * count, 1.0 + ARTEFACT_CAPS[key])
    return out
