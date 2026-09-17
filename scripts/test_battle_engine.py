"""Фокусные проверки нового пошагового Battle Engine."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import MAX_ROUNDS, turn_battle, resolve_pvp

random.seed(11)

for attacker, defender in [
    ({"melee": 100}, {"melee": 100}),
    ({"ranged": 80, "melee": 40}, {"cavalry": 70, "melee": 50}),
    ({"cavalry": 40, "flying": 20}, {"ranged": 80, "caster": 10}),
    ({"mercenary": 100, "carrier": 100}, {"melee": 100}),
]:
    result = turn_battle(attacker, defender, 500, 500)
    assert 1 <= len(result["turns"]) <= MAX_ROUNDS
    assert result["state"].round <= MAX_ROUNDS
    assert all("phase" in row and "dead_a" in row and "formation_state_a" in row
               for row in result["turns"])

empty = resolve_pvp({"melee": 10}, {}, {}, 0, defender_alive=False)
assert empty["won"] is True
assert empty["turns"] == []

raid = resolve_pvp({"melee": 100}, {}, {"melee": 100}, 0, march_kind="raid")
assert raid["objective"] == "raid"
assert raid["rounds"] <= 8

# Специальные цели сохраняются в отчёте и не обходят общий движок.
for kind in ("rob", "slaves", "siege", "rally"):
    report = resolve_pvp({"melee": 40}, {}, {"melee": 20}, 0, march_kind=kind)
    assert report["objective"] == kind
    assert report["rounds"] <= (8 if kind == "rob" else MAX_ROUNDS)
    assert "battle_state" in report
    # Текстов событий хода в отчёте больше нет: ход хранит числа, а не рассказ.
    assert "events" not in report

print("Battle Engine: 30 раундов, цели походов, фазы, строй и крайние случаи — OK")
