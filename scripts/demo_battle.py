# -*- coding: utf-8 -*-
"""Живая демонстрация боя: случайные рати равного размера и работа лучников.

Генерирует две случайные армии (по составу — как повезёт, по числу — примерно
равные), проводит бой и показывает отчёт обеим сторонам. Запуск:

    PYTHONIOENCODING=utf-8 python scripts/demo_battle.py [seed] [размер]
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.balance import UNIT_TIER
from game.battle import (SHOT_BUCKET_ORDER, _combat_weight, deployment,
                         format_for_attacker, format_for_defender, resolve_pvp)
from game.units import UNIT_BY_CODE, ru_name

# Какие рода вообще попадут в случайную рать и в каком диапазоне штук.
ROSTER = ("melee", "cavalry", "ranged", "flying", "mercenary", "carrier", "healer", "caster")


def random_army(total: int, rng: random.Random, allow_support: bool = True) -> dict:
    """Случайный состав: каждый род получает случайную долю, остаток — пехоте."""
    weights = {}
    for code in ROSTER:
        if code in ("carrier", "healer", "caster") and not allow_support:
            continue
        weights[code] = rng.uniform(0.2, 1.0)
    # Обоз и тыл — по природе вещи редкие, душим их веса.
    for code in ("carrier", "healer", "caster"):
        if code in weights:
            weights[code] *= 0.25
    s = sum(weights.values())
    army = {code: max(1, round(total * w / s)) for code, w in weights.items()}
    army = {code: n for code, n in army.items() if n > 0}
    # Подгоняем к желаемой численности (разброс ±5% — жизни проще).
    diff = total - sum(army.values())
    if diff and "melee" in army:
        army["melee"] = max(1, army["melee"] + diff)
    return army


def fmt_army(army: dict) -> str:
    return " · ".join(f"{ru_name(c)} ×{n}" for c, n in army.items() if n)


def deploy_block(army: dict) -> str:
    dep = deployment(army)
    order = ("левое крыло", "центр", "правое крыло", "второй эшелон",
             "тыл", "глубокий тыл", "передовая ударная линия")
    parts = []
    for sector in order:
        units = {c: n for c, n in (dep.get(sector) or {}).items() if n}
        if units:
            inner = " ".join(f"{ru_name(c)[:4]}×{n}" for c, n in units.items())
            parts.append(f"{sector}: {inner}")
    return "\n".join("      " + p for p in parts)


def phase_table(report: dict) -> str:
    """Таблица работы лучников: кого и где выбили, по фазам боя."""
    own, foe = report["ranged_a"], report["ranged_d"]
    loss_a, loss_d = sum(report["losses_a"].values()), sum(report["losses_d"].values())
    own_total, foe_total = sum(own.values()), sum(foe.values())
    if not own_total and not foe_total:
        return "  (лучников в бою не было — стрелы не летали)"
    lines = []
    for bucket in SHOT_BUCKET_ORDER:
        a, d = own.get(bucket, 0), foe.get(bucket, 0)
        if a or d:
            lines.append(f"  {bucket:<10} атака выбила {a:>4} · оборона выбила {d:>4}")
    lines.append(f"  {'ИТОГО':<10} атака выбила {own_total:>4} ({own_total * 100 // max(1, loss_d)}% всех потерь обороны)"
                 f" · оборона выбила {foe_total:>4} ({foe_total * 100 // max(1, loss_a)}% всех потерь атаки)")
    return "\n".join(lines)


def main() -> None:
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else random.randint(1, 10_000)
    size = int(sys.argv[2]) if len(sys.argv) > 2 else 900
    rng = random.Random(seed)

    atk = random_army(size, rng)
    deff = random_army(size, rng)
    pa, pd = _combat_weight(atk), _combat_weight(deff)

    print("=" * 64)
    print(f"Бой №{seed} · рати по {size} воинов (сила атаки {round(pa)} против обороны {round(pd)})")
    print("=" * 64)
    print("НАПАДАЮЩИЙ:", fmt_army(atk))
    print(deploy_block(atk))
    print("ЗАЩИТНИК:  ", fmt_army(deff))
    print(deploy_block(deff))
    print()

    report = resolve_pvp(atk, {c: n for c, n in atk.items() if c in ("healer", "caster")},
                         {**{c: n for c, n in deff.items() if c not in ("healer", "caster")}},
                         3, field=False)

    print("──── Отчёт атакующему ────")
    print(format_for_attacker(report, "Демо-град", "Соперник"))
    print()
    print("──── Отчёт защитнику ────")
    print(format_for_defender(report, "Демо-град"))
    print()
    print("──── Работа лучников по фазам ────")
    print(phase_table(report))
    print()
    print("──── Хроника боя ────")
    for row in report["turns"]:
        print(f"  ход {row['turn']:>2} · {row['phase']:<11} · {row['distance']:>3} кл. · "
              f"сила {row['power_a']:>6} / {row['power_d']:<6} · "
              f"строй {row['attackers']:>5}/{row['defenders']:<5} · "
              f"выбыло {row['dead_a']:>4}/{row['dead_d']:<4}")


if __name__ == "__main__":
    main()
