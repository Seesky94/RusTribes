"""Равное распределение потерь в ратном сборе."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

random.seed(12)
contingents = [
    {"owner_vk_id": 1, "army": {"melee": 100}},
    {"owner_vk_id": 2, "army": {"melee": 100}},
    {"owner_vk_id": 3, "army": {"melee": 100}},
]
report = resolve_pvp(
    {"melee": 300}, {}, {"melee": 500}, 1,
    attacker_contingents=contingents,
)
rows = report["contingent_losses_a"]
assert len(rows) == 3
losses = [sum(row["losses"].values()) for row in rows]
assert max(losses) - min(losses) <= 1, losses
# Ни одна потеря не испаряется: что движок записал рати, то и списано людям.
assert sum(losses) == sum(report["losses_a"].values()), (
    losses, report["losses_a"])
print("Равные потери контингентов — OK")
