"""Контингенты ратного сбора не смешивают потери участников."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

random.seed(4)
participants = [
    {"owner_vk_id": 101, "army": {"melee": 40}},
    {"owner_vk_id": 202, "army": {"cavalry": 20}},
]
report = resolve_pvp(
    {"melee": 40, "cavalry": 20}, {}, {"melee": 200}, 0,
    attacker_contingents=participants,
)
rows = report["contingent_losses_a"]
assert {row["owner_vk_id"] for row in rows} == {101, 202}
for row in rows:
    for code, count in row.get("losses", {}).items():
        assert 0 <= count <= row["army"].get(code, 0)
print("Контингенты ратного сбора: владельцы и границы потерь — OK")
