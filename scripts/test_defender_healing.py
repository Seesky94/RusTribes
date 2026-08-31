"""Лечение общей обороны не смешивает контингенты."""
import random
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

random.seed(3)
contingents = [
    {"owner_vk_id": 1, "army": {"melee": 100, "healer": 10}},
    {"owner_vk_id": 2, "army": {"melee": 100, "healer": 0}},
]
report = resolve_pvp(
    {"melee": 300}, {}, {"melee": 200}, 1,
    defender_contingents=contingents,
)
rows = report["contingent_losses_d"]
assert all("saved" in row for row in rows)
assert sum(sum(row["saved"].values()) for row in rows) == sum(report["saved_d"].values())
assert rows[0]["saved"] != rows[1]["saved"] or not rows[0]["saved"], rows
print("Отдельное лечение оборонительных контингентов — OK")
