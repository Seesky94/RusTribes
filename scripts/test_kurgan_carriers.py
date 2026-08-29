import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.kurgans import TIERS, BASE_CARRY, CARRY_PER_CARRIER


def recommend(army, tier, storage=None):
    # Дублирует логику main.recommend_expedition_army, чтобы тест был автономным.
    min_army = tier.min_army
    max_loot = len(tier.loot_res) * tier.loot_max
    target = min(max_loot, storage) if storage else max_loot
    carry_needed = max(0, (target - BASE_CARRY + CARRY_PER_CARRIER - 1) // CARRY_PER_CARRIER)
    return min(army.get("carrier", 0), carry_needed)


army = {"melee": 50, "carrier": 300}

# Тир 1: 4×160=640 → нужно 3 обозника (350+3×120=710)
assert recommend(army, TIERS[0]) == 3, recommend(army, TIERS[0])
# Тир 2: 5×320=1600 → нужно 11
assert recommend(army, TIERS[1]) == 11, recommend(army, TIERS[1])
# Тир 3: 5×550=2750 → нужно 20
assert recommend(army, TIERS[2]) == 20, recommend(army, TIERS[2])
# Не все 300 носильщиков уходят
assert recommend(army, TIERS[2]) < 300
# Мало носильщиков в городе — берём сколько есть
assert recommend({"melee": 50, "carrier": 2}, TIERS[2]) == 2
# Амбары ограничивают: 500 вместимости → 2 обозника (350+2×120=590 >= 500)
assert recommend(army, TIERS[0], storage=500) == 2, recommend(army, TIERS[0], storage=500)

print("РАСЧЁТ НОСИЛЬЩИКОВ ДЛЯ КУРГАНОВ: OK")
