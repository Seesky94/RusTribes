"""Баланс найма по референсу My Lands.

Сила юнита = средняя атака × здоровье/10 (как в game.estates.attack_power).
Полная стоимость = золото + ресурсы по курсам сбыта (game.market.SELL_RATES).

Основные боевые рода (пехота, конница, летуны, наёмники, уникальное) —
примерно равная «сила/золото». Стрелки — стеклянная пушка: намеренно
эффективнее по атаке за золото, но хрупкие (здоровье ≤ 6, защита низкая),
как в My Lands (25–35 атаки против 6 здоровья).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.units import UNITS
from game.market import SELL_RATES

CORE = ("melee", "cavalry", "flying", "mercenary")
RANGED = "ranged"


def power(u) -> float:
    if u.attack is None:
        return 0.0
    return (u.attack[0] + u.attack[1]) / 2 * u.health / 10


def total_cost(u) -> float:
    return sum(v * SELL_RATES.get(r, 1.0) for r, v in u.cost.items())


def main():
    effs = {}
    for u in UNITS:
        if u.code not in CORE + (RANGED,):
            continue
        t = total_cost(u)
        assert t > 0, u.code
        effs[u.code] = power(u) / t
    lo, hi = min(effs[c] for c in CORE), max(effs[c] for c in CORE)
    for code in CORE + (RANGED,):
        print(f"  {code:10s} сила/золото = {effs[code]:.4f}")
    assert hi / lo < 1.25, f"разброс основных родов слишком велик: {lo:.4f}..{hi:.4f}"
    print(f"Основные рода: разброс {hi / lo:.2f}x (порог 1.25x)")

    # Стрелки — стеклянная пушка: атака за золото заметно выше, но хрупкие.
    ranged = next(u for u in UNITS if u.code == RANGED)
    assert effs[RANGED] >= 1.5 * lo, (
        f"стрелки должны быть эффективнее по атаке: {effs[RANGED]:.4f} vs {lo:.4f}")
    assert ranged.health <= 6 and ranged.defense <= 2, (
        f"стрелки должны быть хрупкими: хп {ranged.health}, защита {ranged.defense}")
    print(f"Стрелки — стеклянная пушка: атака/золото {effs[RANGED]/lo:.1f}x от пехоты, "
          f"хп {ranged.health}, защита {ranged.defense}")
    print("Баланс найма в норме (My Lands)")


main()
