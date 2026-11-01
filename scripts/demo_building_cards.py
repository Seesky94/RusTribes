# -*- coding: utf-8 -*-
"""Карточки зданий и донесения — как их видит игрок.

Печатает то, что собирается в игре: те же функции, что зовут экраны
(`screens/construction.building_parameter_text`, `game/intel.py`). Нужен для
вычитки текстов после правок — глазами, а не тестами.

Уровни взяты с живого города-испытателя: Городище 5, Стена 7, остальное —
развитый посад.
"""
import os
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game import intel
from game.buildings import BUILDING_BY_CODE, new_level_text
from game.units import UNIT_BY_CODE
from screens.construction import building_parameter_text

NATION = "polyane"
LEVELS = {"gorodishe": 5, "izby": 10, "kleti": 10, "dvor_drovoseka": 10,
          "melnica": 9, "pashni": 10, "kamenolomnya": 8, "torgovye_ryady": 9,
          "chastokol": 7, "antispy_guild": 6, "scout_guild": 4, "spy_guild": 3}
# Население как его считает тик: посад, избы и стены городища.
POPULATION = 120 + 10 * 80 + 5 * 20

CARDS = ["gorodishe", "chastokol", "dvor_drovoseka", "melnica", "pashni",
         "kamenolomnya", "izby", "kleti", "torgovye_ryady", "antispy_guild"]

LEARNED = {"zhitnitsa", "skotovodstvo", "taynaya_strazha", "yasnoglazie"}


def card(code: str) -> str:
    b = BUILDING_BY_CODE[code]
    levels = {c: {"level": lvl} for c, lvl in LEVELS.items()}
    lvl = LEVELS[code]
    target = min(b.max_level, lvl + 1)
    lines = ["{} {}".format(b.emoji, b.title), b.desc, "Уровень: {}/{}".format(lvl, b.max_level)]
    lines.append(building_parameter_text(b, lvl, NATION, levels=levels,
                                         learned=LEARNED, population=POPULATION))
    if target > lvl:
        lines.append(building_parameter_text(
            b, target, NATION, head="📈 При улучшении", levels=levels,
            learned=LEARNED, population=POPULATION, was_level=lvl))
        perk = new_level_text(b, target)
        if perk:
            lines.append("🎁 Новое — {}".format(perk))
    return "\n".join(lines)


def intel_table() -> str:
    """Разброс докладов: от новичка без гильдии до полного развития."""
    rows = []
    cases = [
        ("новичок без Гильдии разведчиков", 0, 0),
        ("гильдия ур. 4", 4, 0),
        ("гильдия ур. 10", 10, 0),
        ("гильдия ур. 10 + «Ясновидение»", 10, 0),
        ("гильдия ур. 10 + чужая Тайная служба ур. 6", 10, 6),
        ("гильдия ур. 10 + чужая служба ур. 10 + «Тайная стража»", 10, 10),
    ]
    for name, guild, anti in cases:
        mine = {"yasnoglazie"} if "Ясновидение" in name else set()
        theirs = {"taynaya_strazha"} if "Тайная стража" in name else set()
        spread = intel.intel_spread(guild, mine, anti, theirs)
        # Проценты остались только здесь, в витрине для разработчика: игроку
        # доклад говорит словами («дозор: счёт на глаз»).
        rows.append("  {:<52} {:<34} {}".format(name, intel.intel_phrase(spread),
                                                intel.intel_tag(spread)))
    return "\n".join(rows)


def march_example() -> str:
    """Строка «Походов»: чужая рать, как её показывает дозор."""
    army = {"melee": 1740, "cavalry": 696, "ranged": 740, "flying": 445,
            "healer": 200, "caster": 20, "carrier": 2283}
    out = []
    for guild, anti, who in ((0, 0, "без гильдии, цель без службы"),
                             (4, 0, "гильдия ур. 4"),
                             (10, 6, "гильдия ур. 10, у цели служба ур. 6")):
        spread = intel.intel_spread(guild, set(), anti, set())
        random.seed(7)
        guess, total = intel.approx_army_lines(army, spread)
        comp = ", ".join(intel.living_units(guess, spread))
        out.append("{} · {}\n   в том числе: {}".format(
            intel.intel_phrase(spread), intel.living_total(total, spread), comp))
    return "\n\n".join(out)


def main() -> None:
    print("=" * 72)
    print("КАРТОЧКИ ЗДАНИЙ")
    print("=" * 72)
    for code in CARDS:
        print("-" * 72)
        print(card(code))
    print("=" * 72)
    print("ДОНЕСЕНИЯ: РАЗБРОС")
    print("=" * 72)
    print(intel_table())
    print()
    print("=" * 72)
    print("«ПОХОДЫ»: ЧУЖАЯ РАТЬ В ДОЗОРЕ (1740 пехоты, 696 конницы, …)")
    print("=" * 72)
    print(march_example())
    print()
    print("random seed зафиксирован (7) — числа дозора в этом прогоне одни и те же.",
          file=sys.stderr if os.environ.get("DEMO_QUIET") else sys.stdout)


if __name__ == "__main__":
    main()
