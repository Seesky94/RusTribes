"""Массовая проверка инвариантов Battle Engine."""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp, MAX_ROUNDS, START_MORALE

armies = [
    ({"melee": 30}, {"melee": 30}),
    ({"melee": 50, "cavalry": 20}, {"melee": 30, "ranged": 40}),
    ({"ranged": 60, "flying": 10}, {"melee": 70, "cavalry": 15}),
    ({"mercenary": 80, "carrier": 40, "healer": 5}, {"melee": 60, "ranged": 20}),
]
for seed in range(1000):
    random.seed(seed)
    attacker, defender = armies[seed % len(armies)]
    result = resolve_pvp(attacker, {}, defender, 0)
    assert 0 <= len(result["turns"]) <= MAX_ROUNDS
    state = result["battle_state"]
    assert 0 <= state["morale_a"] <= 100
    assert 0 <= state["morale_d"] <= 100
    assert -100 <= state["momentum"] <= 100
    assert state["objective"] == "attack"
    assert "turns" in result and "battle_state" in result
    # Книга причин честна: каждая убыль и каждая прибавка духа записана, и сумма
    # причин в точности равна тому, на сколько дух уехал за бой. Иначе отчёт
    # «Дух рати — из-за чего» объяснял бы не то, что случилось.
    for key in ("a", "d"):
        book = state.get("morale_cause_" + key) or {}
        drift = state["morale_" + key] - START_MORALE
        assert abs(sum(book.values()) - drift) < 1e-6, (seed, key, book, drift)
print("1000 боёв: предел раундов, мораль, momentum и книга причин духа — OK")
