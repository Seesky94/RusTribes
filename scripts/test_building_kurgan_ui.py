import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.buildings import BUILDINGS
from game.kurgans import TIERS, resolve_expedition

assert all(b.emoji for b in BUILDINGS)
assert all("gold" in tier.loot_res for tier in TIERS)
random.seed(7)
reports = [resolve_expedition(TIERS[-1], {"melee": 20, "carrier": 5}, 0) for _ in range(100)]
assert "gold" in TIERS[-1].loot_res
assert any("gold" in report["resources"] for report in reports)
print("UI зданий и золотая добыча курганов: OK")
