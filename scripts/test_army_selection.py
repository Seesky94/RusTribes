import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import select_army

army = {"melee": 10, "ranged": 4, "carrier": 3}
assert select_army(army, {"melee": 5, "carrier": 2}) == {"melee": 5, "carrier": 2}
assert select_army(army, {"melee": 99, "ranged": 2}) == {"melee": 10, "ranged": 2}
assert select_army(army, {"melee": 2}, include_support=False) == {"melee": 2}
assert select_army(army, {"carrier": 2}, include_support=False) == {}
print("army selection tests passed")
