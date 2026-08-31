"""Регрессии системы знамён."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import banner_bonus, turn_battle

assert banner_bonus({}) == 0
assert banner_bonus({"melee": 100}) > 0
random.seed(3)
result = turn_battle({"melee": 40}, {"melee": 40}, 200, 200)
state = result["state"]
assert hasattr(state, "banner_a") and hasattr(state, "banner_d")
assert hasattr(state, "banner_lost_a") and hasattr(state, "banner_lost_d")
assert all("morale_a" in row and "morale_d" in row for row in result["turns"])
assert len(result["turns"]) <= 30
print("Знамёна: состояние, мораль и предел боя — OK")
