"""Город и гарнизоны получают общую равную долю потерь обороны."""
import random
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

random.seed(7)
contingents = [
    {"owner_vk_id": 10, "army": {"melee": 100}},
    {"owner_vk_id": 20, "army": {"melee": 100}},
    {"owner_vk_id": 30, "army": {"melee": 100}},
]
report = resolve_pvp(
    {"melee": 300}, {}, {"melee": 300}, 1,
    defender_contingents=contingents,
)
rows = report["contingent_losses_d"]
assert len(rows) == 3
losses = [sum(row["losses"].values()) for row in rows]
assert max(losses) - min(losses) <= 1, losses
# Оборона платит всю записанную долю: иначе пустышки-гарнизоны
# растаскивали бы по себе чужие потери, и город выходил бы из боя целым.
assert sum(losses) == sum(report["losses_d"].values()), (losses, report["losses_d"])
print("Равные потери общей обороны — OK")
