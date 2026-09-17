"""Массовая проверка инвариантов Battle Engine."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.balance import ROUT_KEPT_LEAD, ROUT_LOSS_SHARE
from game.battle import MAX_ROUNDS, resolve_pvp

armies = [
    ({"melee": 30}, {"melee": 30}),
    ({"melee": 50, "cavalry": 20}, {"melee": 30, "ranged": 40}),
    ({"ranged": 60, "flying": 10}, {"melee": 70, "cavalry": 15}),
    ({"mercenary": 80, "carrier": 40, "healer": 5}, {"melee": 60, "ranged": 20}),
]
WHY = {"иссяк", "без строя", "перелом", "приступ"}
for seed in range(1000):
    random.seed(seed)
    attacker, defender = armies[seed % len(armies)]
    result = resolve_pvp(attacker, {}, defender, 0)
    assert 0 <= len(result["turns"]) <= MAX_ROUNDS
    state = result["battle_state"]
    assert state["objective"] == "attack"
    assert "turns" in result and "battle_state" in result
    # Перелом называет повод, и повод этот — из тех, что и вправду видны
    # в строю: строй иссяк, передний ряд смят, чужой строй сохранён лучше
    # или приступ захлебнулся у целой стены.
    for side in ("a", "d"):
        why = result["retreat_why_" + side]
        assert why is None or why in WHY, (seed, side, why)
    # Ушедшая рать не может сохранить больше, чем чужой сохранённый строй
    # плюс ROUT_KEPT_LEAD: иначе перелом не был бы переломом.
    for side, mine, foe in (("a", "keep_a", "keep_d"), ("d", "keep_d", "keep_a")):
        if result["retreat_why_" + side] == "перелом":
            assert result[mine] < result[foe], (seed, side, result[mine], result[foe])
    # Рать, потерявшая строй и вышедшая из боя сама, не может выиграть.
    for side in ("a", "d"):
        if result["retreat_why_" + side] and result["retreat_why_" + ("d" if side == "a" else "a")] is None:
            assert result["won"] is (side == "d"), (seed, side, result["won"])
    # Ходы боя непустые и не выходят за предел.
    for row in result["turns"]:
        assert row["turn"] >= 1 and row["dead_a"] >= 0 and row["dead_d"] >= 0
    # Строй иссяк — значит его и вправду осталось не больше трети.
    for side, key in (("a", "keep_a"), ("d", "keep_d")):
        if result["retreat_why_" + side] == "иссяк":
            assert result[key] <= 1 - ROUT_LOSS_SHARE + 1e-9, (seed, side, result[key])
print("1000 боёв: предел раундов, поводы перелома и счёт сохранённого строя — OK")
