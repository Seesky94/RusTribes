"""Баланс найма: «сила/золото» боевых юнитов примерно одинаковая.

Сила юнита = средняя атака × здоровье/10 (как в game.estates.attack_power).
Полная стоимость = золото + ресурсы по курсам сбыта (game.market.SELL_RATES).
Поддержка (обозники/целители/жрецы) оценивается утилитарно и сюда не входит.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.units import UNITS
from game.market import SELL_RATES

COMBAT = ("melee", "cavalry", "ranged", "flying", "mercenary", "unique")


def power(u) -> float:
    if u.attack is None:
        return 0.0
    return (u.attack[0] + u.attack[1]) / 2 * u.health / 10


def total_cost(u) -> float:
    return sum(v * SELL_RATES.get(r, 1.0) for r, v in u.cost.items())


def main():
    effs = {}
    for u in UNITS:
        if u.code not in COMBAT:
            continue
        t = total_cost(u)
        assert t > 0, u.code
        effs[u.code] = power(u) / t
    lo, hi = min(effs.values()), max(effs.values())
    for code, e in sorted(effs.items()):
        print(f"  {code:10s} сила/золото = {e:.4f}")
    assert hi / lo < 1.2, f"разброс эффективности слишком велик: {lo:.4f}..{hi:.4f}"
    print(f"Баланс найма в норме: разброс {hi / lo:.2f}x (порог 1.2x)")


main()
