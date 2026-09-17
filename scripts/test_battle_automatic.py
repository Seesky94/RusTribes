"""Регрессии автоматической последовательности боя."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import MAX_ROUNDS, turn_battle

random.seed(23)
result = turn_battle(
    {"mercenary": 25, "ranged": 60, "melee": 120, "cavalry": 40, "flying": 10},
    {"melee": 160, "cavalry": 80, "ranged": 50},
    1800,
    1700,
)
rows = result["turns"]
assert rows
assert len(rows) <= MAX_ROUNDS
assert all(row["dead_a"] >= 0 and row["dead_d"] >= 0 for row in rows)
assert all(row["formation_state_a"] in {"крепок", "разрежен", "прорван"} for row in rows)
assert all(row["phase"] in {"первый удар", "стрельба", "сближение", "столкновение"} for row in rows)
# Событий с текстом у движка больше нет: рассказ о ходе сечи ушёл вместе
# с фазами и списком событий — игрок читает исход, потери и разбор ратей.
assert not hasattr(result["state"], "events")
assert all("event_a" not in row and "event_d" not in row for row in rows)
print("Автоматическая летопись боя и ограничение раундов — OK")
