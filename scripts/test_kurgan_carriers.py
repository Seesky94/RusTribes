import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.kurgans import TIERS, recommend_expedition_army
from game.units import army_carry


def recommend_carriers(army, tier, storage=None):
    # Смотрим на настоящую рекомендацию движка: сколько обозников она берёт.
    rec = recommend_expedition_army(army, tier, storage)
    return rec.get("carrier", 0)


army = {"melee": 50, "carrier": 300}

# Тир 1: максимум добычи 4×160=640. Три бойца несут 30, обоз добирает остальное:
# 6 обозников (30 + 6×120 = 750 ≥ 640).
rec = recommend_expedition_army(army, TIERS[0])
assert rec == {"melee": 3, "carrier": 6}, rec
assert army_carry(rec) >= 4 * 160, army_carry(rec)
# Тир 2: 5×320=1600 → 6 бойцов и 13 обозников.
assert recommend_carriers(army, TIERS[1]) == 13
# Тир 3: 5×550=2750 → 10 бойцов и 23 обозника.
assert recommend_carriers(army, TIERS[2]) == 23
# Не все 300 носильщиков уходят
assert recommend_carriers(army, TIERS[2]) < 300
# Мало носильщиков в городе — берём сколько есть, но не выдумываем новых
assert recommend_expedition_army({"melee": 50, "carrier": 2}, TIERS[2]) == {"melee": 10, "carrier": 2}
# Амбары ограничивают: 500 вместимости → обоз добирает ровно до неё
rec = recommend_expedition_army(army, TIERS[0], storage=500)
assert rec == {"melee": 3, "carrier": 4}, rec
assert army_carry(rec) >= 500

print("РАСЧЁТ НОСИЛЬЩИКОВ ДЛЯ КУРГАНОВ: OK")
