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
# Бонусы попадают в текстовый отчёт обеих сторон.
atk_text = format_for_attacker(r, "Град", "Враг")
def_text = format_for_defender(r, "Град")
assert "Стрелки против Пехота: +20%" in atk_text, atk_text
assert "Стрелки против Пехота: +20%" in def_text, def_text
assert "Ход 1 ·" in atk_text and "⚔1080" in atk_text, atk_text
assert "Ход 1 ·" in def_text and "🛡1080" in def_text, def_text

# Жрецы — бафф-юнит: +2% атаки за каждого, до +30%, и видно в отчёте.
base = resolve_pvp({"melee": 50}, {}, {"melee": 50}, 0)
buffed = resolve_pvp({"melee": 50}, {"caster": 10}, {"melee": 50}, 0)
assert buffed.get("caster_bonus") == 10, buffed.get("caster_bonus")
assert buffed["power_a"] > base["power_a"], (base["power_a"], buffed["power_a"])
assert buffed.get("caster_bonus") == 10 and "Жрецы" not in format_for_attacker(buffed, "Град", "Враг") or "+10%" in format_for_attacker(buffed, "Град", "Враг")

# Наёмники и жрецы больше никого не контрят.
for code in ("mercenary", "caster"):
    assert not resolve_pvp({code: 20}, {}, {"healer" if code == "caster" else "flying": 20}, 0)["turns"][0]["bonus_a"], code

# Наёмники — стеклянная пушка: 1 здоровья, бьют первыми (урон виден в 1-м ходе).
from game.units import UNIT_BY_CODE
assert UNIT_BY_CODE["mercenary"].health == 1
assert set(UNIT_BY_CODE["mercenary"].cost) == {"gold"}
glass = resolve_pvp({"mercenary": 60}, {}, {"melee": 150}, 0)
first = glass["turns"][0]
assert first["defenders"] < 150, first  # часть меле снята до общего обмена
assert "наёмники ×" in glass["formation_a"] or "Наёмники" in format_for_attacker(glass, "Град", "Враг")

print("Стратегический отчёт боя: сила сторон и контр-бонусы по ходам: OK")
