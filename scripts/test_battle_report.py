import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

report = resolve_pvp({"melee": 20}, {}, {"ranged": 10}, 0)
assert report["formation_a"] and report["formation_d"]
assert report["turns"]
print("Стратегический отчёт боя: OK")
