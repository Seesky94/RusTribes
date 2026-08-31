import random
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import turn_battle

random.seed(41)
result = turn_battle(
    {"melee": 60, "cavalry": 120, "ranged": 30, "healer": 10, "carrier": 20},
    {"melee": 80, "cavalry": 20, "ranged": 40, "carrier": 15},
    2600,
    2200,
)
assert result["turns"]
for row in result["turns"]:
    assert isinstance(row["sector_losses_a"], dict)
    assert isinstance(row["sector_losses_d"], dict)
    assert "rear_open_a" in row and "rear_open_d" in row
assert len(result["turns"]) <= 30
print("Секторный обмен ударами и доступ к тылу — OK")
