"""Тихие серии однотипных ходов сливаются в одну строку «Ходы N–M» летописи."""
import sys
import random
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import resolve_pvp, format_for_attacker, format_for_defender

random.seed(11)


def _find_merged(report, attacker: bool) -> list[str]:
    text = format_for_attacker(report, "Град", "Враг") if attacker else format_for_defender(report, "Град")
    return [ln for ln in text.splitlines() if ln.startswith("Ходы ")]


# Вялый бой равных ратей без преимуществ: ходы идут подряд без перемен — обязаны слиться.
r = resolve_pvp({"melee": 300, "carrier": 200}, {}, {"melee": 300, "carrier": 200}, 0)
merged = _find_merged(r, True)
assert merged, "тихие ходы должны схлопываться в «Ходы N–M»"
text = format_for_attacker(r, "Град", "Враг")
for ln in merged:
    assert "·" in ln, ln  # художественная строка летописи
assert any("→" in ln for ln in text.splitlines()), "у слияния есть динамика сил X→Y"
assert len(r["turns"]) >= 5, len(r["turns"])  # действительно была длинная серия

# Если каждый ход что-то меняет — слияния не происходит, ходы идут по одному.
r2 = resolve_pvp({"melee": 600, "cavalry": 176, "ranged": 88, "mercenary": 100},
                 {"carrier": 342},
                 {"melee": 256, "cavalry": 184, "ranged": 92, "mercenary": 100,
                  "carrier": 342, "caster": 46}, 5)
text2 = format_for_attacker(r2, "Град", "Враг")
single = [ln for ln in text2.splitlines() if ln.startswith("Ход ")]
assert single, "значимые ходы обязаны оставаться отдельными строками"
for ln in single:
    assert "Ход " in ln and not ln.startswith("Ходы"), ln

# Каждый ход отчёта (одиночный или слияние) покрыт ровно одной строкой заголовка.
def _headers(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.startswith("Ход ") or ln.startswith("Ходы ")]

r3 = resolve_pvp({"melee": 150, "ranged": 80}, {"carrier": 100},
                 {"melee": 150, "ranged": 80, "carrier": 100}, 2)
for side in (True, False):
    text3 = format_for_attacker(r3, "Град", "Враг") if side else format_for_defender(r3, "Град")
    heads = _headers(text3)
    turns = len(r3["turns"])
    # Слитые ходы покрывают весь диапазон: сумма одиночных + диапазоны = все ходы.
    covered = 0
    for h in heads:
        if h.startswith("Ход "):
            covered += 1
        else:
            nums = h.split("·")[0].replace("Ходы", "").strip().replace("–", "-").split("-")
            covered += int(nums[1]) - int(nums[0]) + 1
    assert covered == turns, (side, covered, turns, heads)

print("Летопись боя: тихие серии ходов сливаются в «Ходы N–M» — OK")
