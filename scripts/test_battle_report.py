import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import resolve_pvp, format_for_attacker, format_for_defender

# Базовый отчёт: расстановка и ходы на месте.
report = resolve_pvp({"melee": 20}, {}, {"ranged": 10}, 0)
assert report["formation_a"] and report["formation_d"]
assert report["turns"]

# В каждом ходе — сила сторон и контр-бонусы (новая колонка отчёта).
for row in report["turns"]:
    assert "power_a" in row and "power_d" in row, row
    assert "bonus_a" in row and "bonus_d" in row, row
    assert row["power_a"] > 0 and row["power_d"] > 0, row

# Ход 1 стартует в шкале заголовка: power_a ≈ power_a отчёта.
first = report["turns"][0]
assert abs(first["power_a"] - report["power_a"]) <= max(1, report["power_a"] * 0.1), (
    first["power_a"], report["power_a"])

# Контр-система: стрелки контрят пехоту (+20% при равных силах).
r = resolve_pvp({"ranged": 60}, {}, {"melee": 60}, 0)
assert r["turns"][0]["bonus_a"] >= 20, r["turns"][0]
assert r["turns"][0]["bonus_d"] == 0, r["turns"][0]

# Дополнительные связи: жрецы контрят целителей, наёмники — птиц.
extra = resolve_pvp({"caster": 20}, {}, {"healer": 20}, 0)
assert extra["turns"][0]["bonus_a"] >= 25, extra["turns"][0]
extra = resolve_pvp({"mercenary": 20}, {}, {"flying": 20}, 0)
assert extra["turns"][0]["bonus_a"] >= 20, extra["turns"][0]

# Бонусы попадают в текстовый отчёт обеих сторон.
atk_text = format_for_attacker(r, "Град", "Враг")
def_text = format_for_defender(r, "Град")
assert "Стрелки против Пехота: +20%" in atk_text, atk_text
assert "Стрелки против Пехота: +20%" in def_text, def_text
assert "Ход 1: наши ⚔" in atk_text, atk_text
assert "Ход 1: наши 🛡" in def_text, def_text

print("Стратегический отчёт боя: сила сторон и контр-бонусы по ходам: OK")
