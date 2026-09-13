# -*- coding: utf-8 -*-
"""Симуляции: стоят ли жрецы своих денег в реальном бою.

Сравниваем рати:
  A) боевые рода + жрецы
  B) те же боевые рода (без жрецов)
  C) боевые рода, усиленные пехотой «на деньги жрецов»

Смотрим, как часто A выигрывает, и считаем «цену процента силы» для
жрецов против простой покупки пехоты.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.battle import resolve_pvp, caster_bonus_for
from game.units import UNIT_BY_CODE, unit_durability


def battle_won(atk: dict, dfn: dict, seed: int) -> bool:
    """True — атакующий победил."""
    random.seed(seed)
    # Только боевые рода идут в бой; поддержка (жрецы) — в atk_support.
    atk_combat = {c: n for c, n in atk.items()
                  if c not in ("carrier", "healer", "caster") and n > 0}
    atk_support = {"caster": atk.get("caster", 0), "healer": atk.get("healer", 0)}
    res = resolve_pvp(atk_combat, atk_support, dict(dfn),
                      chastokol_level=0, march_kind="attack", field=True)
    return bool(res.get("won"))


def wins_of(atk: dict, dfn: dict, rounds: int = 60) -> int:
    return sum(1 for s in range(rounds) if battle_won(atk, dfn, 1000 + s))


def main() -> None:
    base = {"melee": 400, "cavalry": 150, "ranged": 150}
    variants = {
        "без жрецов": base,
        "+10 жрецов": {**base, "caster": 10},
        "+25 жрецов": {**base, "caster": 25},
        "+50 жрецов": {**base, "caster": 50},
        "+100 жрецов": {**base, "caster": 100},
        "+100 пехоты (≈ цена 94 жрецов)": {**base, "melee": 500},
        "+45 конницы (≈ цена 100 жрецов)": {**base, "cavalry": 195},
    }
    print("Сила рати (мера) и победы против чистого базового строя (60 боёв):")
    print("-" * 74)
    for name, army in variants.items():
        combat = {c: n for c, n in army.items()
                  if c not in ("carrier", "healer", "caster")}
        might = sum(unit_durability(UNIT_BY_CODE[c]) * n for c, n in combat.items())
        bonus = caster_bonus_for(army.get("caster", 0))
        wins = wins_of(army, base)
        print("{:<34} сила {:>7.0f} (+{:>4.1f}%)  побед {:>2}/60".format(
            name, might * (1 + bonus), bonus * 100, wins))
    print()

    # Зеркало: жрецы у обеих сторон — проверка симметрии.
    print("Зеркальный бой 400+150+150+50жр против такого же строя (60 боёв):")
    mirror = {**base, "caster": 50}
    wa = wins_of(mirror, mirror)
    print("  атаки побеждают: {}/60 (симметрия ≈ 30)".format(wa))
    print()

    # Осада: не ломает ли жрецы оборону.
    print("Осада: 500 атакующих (без жрецов) vs 400+150+150 обороны:")
    for label, casters in (("без жрецов", 0), ("50 жрецов", 50), ("100 жрецов", 100)):
        dfn = {**base, "caster": casters}
        w = wins_of({"melee": 500}, dfn, 40)
        print("  оборона с {:>10}: атакующих побед {:>2}/40".format(label, w))


if __name__ == "__main__":
    main()
