# -*- coding: utf-8 -*-
"""Живая демонстрация штурма города: стена, пролом и осадный обоз.

Берём две РАВНЫЕ по силе рати (одна и та же рать с обеих сторон) и гоняем один
и тот же штурм в трёх видах:

  A. у города стена II уровня, рать идёт «Походом» (без обоза) — приступ отбит;
  B. тот же город и те же рати, но идёт «Осада» (с осадным обозом) — пролом;
  C. у города стена V уровня, «Осада» — даже с обозом равной рати не пробить;
  D. стена V, «Осада» и рать в полтора раза больше — вот тут стена падает.

Запуск:

    PYTHONIOENCODING=utf-8 python scripts/demo_wall_battle.py [seed] [полный]
"""

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import (battle_card, format_for_attacker, format_for_defender,
                         resolve_pvp, split_army)
from game.units import ru_name
from game.wall import wall_hp, wall_title

# Две равные рати: одна и та же рать с обеих сторон — так честнее всего видно,
# что делает стена.
ARMY = {"melee": 1200, "cavalry": 300, "ranged": 500, "flying": 120,
        "carrier": 400, "healer": 40, "caster": 20}

CASES = (
    ("A", 2, "attack", 0.0, 0, "стена II · «Поход» — без осадного обоза"),
    ("B", 2, "siege", 0.0, 0, "стена II · «Осада» — с осадным обозом"),
    ("C", 5, "siege", 0.0, 0, "стена V · «Осада» — равная рать"),
    ("D", 5, "siege", 0.5, 0, "стена V · «Осада» — рать в полтора раза больше"),
    ("E", 6, "siege", 0.5, 0, "стена VI · рать в полтора раза больше, без гильдии"),
    ("F", 6, "siege", 0.5, 3, "стена VI · то же с тараном III уровня"),
    ("G", 10, "siege", 1.0, 10, "стена X · двойной перевес и таран X уровня"),
)


def fmt_army(army: dict) -> str:
    return " · ".join("{} ×{}".format(ru_name(c), n) for c, n in army.items() if n)


def run_case(seed: int, level: int, kind: str, extra: float, ram: int = 0):
    """Один штурм: атакующий — та же рать, при extra>0 — умноженная.

    ram — уровень Осадной гильдии: таран идёт только с обозом (kind «siege»).
    """
    atk = {code: int(count * (1 + extra)) for code, count in ARMY.items()}
    random.seed(seed)
    combat, support = split_army(dict(atk))
    report = resolve_pvp(combat, support, dict(ARMY), level, march_kind=kind,
                         siege_train=(kind == "siege"),
                         siege_ram=ram,
                         atk_power_mult=1.15 if kind == "siege" else 1.0)
    return atk, report


def wall_line(report: dict) -> str:
    """Строка отчёта про стену — то, что игрок и читает."""
    for line in format_for_attacker(report, "Демо-град", "Соперник").splitlines():
        if "🏰" in line:
            return line.strip()
    return "(стены не было)"


def main() -> None:
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 6
    full = len(sys.argv) > 2

    print("=" * 74)
    print("ДВЕ РАВНЫЕ РАТИ · бой №{}".format(seed))
    print("=" * 74)
    print("Рати одинаковые:", fmt_army(ARMY))
    print("Воинов: {} · в строю: {}".format(
        sum(ARMY.values()), sum(split_army(dict(ARMY))[0].values())))
    print()

    reports = {}
    for name, level, kind, extra, ram, title in CASES:
        atk, report = run_case(seed, level, kind, extra, ram)
        reports[name] = (level, kind, extra, atk, report)
        wall = report.get("wall") or {}
        losses_a = sum(report["losses_a"].values())
        losses_d = sum(report["losses_d"].values())
        print("-" * 74)
        print("{} · {} · {}".format(name, title, wall_title(level)))
        print("   войск у атакующего: {} · прочность стены: {} · был обоз: {}".format(
            sum(atk.values()), wall.get("hp", 0), "да" if wall.get("train") else "нет"))
        print("   ИСХОД: {} · ходов {} · потери атаки {} ({:.0%}) · обороны {} ({:.0%})".format(
            "город взят" if report["won"] else "приступ отбит", report["rounds"],
            losses_a, losses_a / max(1, sum(atk.values())),
            losses_d, losses_d / max(1, sum(ARMY.values()))))
        state = wall.get("ram") or {}
        if state:
            print("   ТАРАН: ур.{} · расчёт {} → {} (погибло {}) · бил: {}".format(
                state["level"], state["crew"], state["left"], state["fallen"],
                "да" if state["used"] else "нет"))
        print("   СТЕНА: пролом {} · осталось прочности {} из {}".format(
            report["wall"]["breach_round"] if wall.get("breached") else "не сделан",
            wall.get("hp_left"), wall.get("hp")))
        print("   в отчёте:  {}".format(wall_line(report)))
        print()

    # Карточка боя и полный разбор — как их видит игрок: карточка приходит
    # вестью, разбор лежит за кнопкой «Разбор боя».
    for name in ("A", "B", "C"):
        level, kind, extra, atk, report = reports[name]
        print("=" * 74)
        print("КАРТОЧКА БОЯ (случай {}: {})".format(name, wall_title(level)))
        print("=" * 74)
        print(battle_card(report, True, "Демо-град", "Соперник"))
        print()

    for name in ("A", "B"):
        level, kind, extra, atk, report = reports[name]
        print("=" * 74)
        print("ПОЛНЫЙ ОТЧЁТ АТАКУЮЩЕМУ (случай {}: {})".format(name, wall_title(level)))
        print("=" * 74)
        print(format_for_attacker(report, "Демо-град", "Соперник"))
        print()
        if full:
            print("─" * 74)
            print("ОТЧЁТ ЗАЩИТНИКУ")
            print("─" * 74)
            print(format_for_defender(report, "Демо-град"))
            print()


if __name__ == "__main__":
    main()
