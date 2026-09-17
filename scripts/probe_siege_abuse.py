# -*- coding: utf-8 -*-
"""Зонд: чем можно обойти потери сбора и прислугу тарана.

Меряет не правила, а факт: сколько потерь движок записал рати (`report["losses_a"]`)
и сколько из них реально списано с участников (`contingent_losses_a`). Разница —
это потери, которые не заплатил никто.

Запуск: python scripts/probe_siege_abuse.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

WALL = 6
RUNS = 40


def siege(atk, contingents=None, defenders=None, wall=WALL, ram=10, runs=RUNS):
    """Осадный бой зеркалом и сводка: что записано рати и что списано с людей."""
    charged = {"a": 0, "d": 0}
    total = {"a": 0, "d": 0}
    crew = 0
    breach = 0
    wins = 0
    carrier_charged = 0
    for _ in range(runs):
        report = resolve_pvp(
            {"melee": atk["melee"], "cavalry": atk.get("cavalry", 0),
             "ranged": atk.get("ranged", 0), "flying": atk.get("flying", 0)},
            {"carrier": atk.get("carrier", 0), "healer": atk.get("healer", 0),
             "caster": atk.get("caster", 0)},
            dict(defenders or DEFENDER), wall,
            march_kind="siege", siege_train=True, siege_ram=ram,
            attacker_contingents=contingents(atk) if contingents else None,
            defender_contingents=DEFENDER_CONTINGENTS if defenders is None else None,
        )
        rows_a = report.get("contingent_losses_a") or []
        rows_d = report.get("contingent_losses_d") or []
        # Без контингентов потери списывает сам поход — тогда мерить нечего:
        # считаем, что заплачено всё (так же поступает resolve_march).
        charged["a"] += sum(sum(r["losses"].values()) for r in rows_a) if rows_a \
            else sum(report["losses_a"].values())
        charged["d"] += sum(sum(r["losses"].values()) for r in rows_d)
        total["a"] += sum(report["losses_a"].values())
        total["d"] += sum(report["losses_d"].values())
        carrier_charged += sum(r["losses"].get("carrier", 0) for r in rows_a)
        crew += int(((report.get("wall") or {}).get("ram") or {}).get("fallen", 0))
        breach += 1 if (report.get("wall") or {}).get("breached") else 0
        wins += 1 if report.get("won") else 0
    return {"charged_a": charged["a"], "total_a": total["a"],
            "charged_d": charged["d"], "total_d": total["d"],
            "carrier_charged": carrier_charged, "crew_fallen": crew,
            "breach": breach, "wins": wins, "runs": runs}


DEFENDER = {"melee": 2200, "cavalry": 300, "ranged": 400, "flying": 150,
            "carrier": 500, "healer": 100, "caster": 20}
# Оборона: свой город и два гарнизона без тыла — как в жизни.
DEFENDER_CONTINGENTS = [
    {"owner_vk_id": 1, "army": {"melee": 1800, "cavalry": 300, "ranged": 400, "flying": 150,
                                "carrier": 500, "healer": 100, "caster": 20}},
    {"owner_vk_id": 2, "army": {"melee": 200}},
    {"owner_vk_id": 3, "army": {"melee": 200}},
]

WHALE = {"melee": 2600, "cavalry": 800, "ranged": 900, "flying": 200,
         "carrier": 300, "healer": 40, "caster": 12}


def solo(atk):
    return None


def whale_and_four_one_man(atk):
    """Та же рать, но обоз и тыл — у одного, а четверо зашли по одному воину."""
    return [{"owner_vk_id": 10, "army": dict(atk)},
            {"owner_vk_id": 11, "army": {"melee": 1}},
            {"owner_vk_id": 12, "army": {"melee": 1}},
            {"owner_vk_id": 13, "army": {"melee": 1}},
            {"owner_vk_id": 14, "army": {"melee": 1}}]


def five_equal(atk):
    """Та же рать, но поделенная честно: каждый несёт свою долю."""
    part = {code: max(0, count // 5) for code, count in atk.items()}
    out = [{"owner_vk_id": 20 + i, "army": dict(part)} for i in range(5)]
    for code, count in atk.items():
        rest = count - part[code] * 5
        for i in range(rest):
            out[i]["army"][code] = out[i]["army"].get(code, 0) + 1
    return out


def show(title, data):
    leak_a = data["total_a"] - data["charged_a"]
    leak_d = data["total_d"] - data["charged_d"]
    print("{}\n  рать: записано {} · списано с людей {} · испарилось {} ({:.0f}%)"
          .format(title, data["total_a"], data["charged_a"], leak_a,
                  100.0 * leak_a / max(1, data["total_a"])))
    print("  прислуга тарана: погибло {} · списано обозникам {} · пролом {}/{} · побед {}"
          .format(data["crew_fallen"], data["carrier_charged"],
                  data["breach"], data["runs"], data["wins"]))
    print("  оборона: записано {} · списано с людей {} · испарилось {} ({:.0f}%)"
          .format(data["total_d"], data["charged_d"], leak_d,
                  100.0 * leak_d / max(1, data["total_d"])))


def main():
    random.seed(7)
    print("== осада стены {}, гильдия 10, перевес ≈ ×1.2 ==".format(WALL))
    show("A. один идёт один", siege(WHALE, solo))
    show("B. кит + четверо по одному воину", siege(WHALE, whale_and_four_one_man))
    show("C. пятеро честно поделили рать", siege(WHALE, five_equal))


main()
