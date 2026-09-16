import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import resolve_pvp, format_for_attacker, format_for_defender

# Базовый отчёт: расстановка и ходы на месте.
report = resolve_pvp({"melee": 20}, {}, {"ranged": 10}, 0)
assert report["formation_a"] and report["formation_d"]
assert report["turns"]

# В каждом ходе — сила сторон и бонусы против родов (новая колонка отчёта).
for row in report["turns"]:
    assert "power_a" in row and "power_d" in row, row
    assert "bonus_a" in row and "bonus_d" in row, row
    assert row["power_a"] > 0 and row["power_d"] > 0, row

# Ход 1 стартует в шкале заголовка: power_a ≈ power_a отчёта.
# Залп стрелков до сближения снимает часть войска уже на 1-м ходу,
# поэтому допуск 20%.
first = report["turns"][0]
assert abs(first["power_a"] - report["power_a"]) <= max(1, report["power_a"] * 0.2), (
    first["power_a"], report["power_a"])

# Система преимуществ: стрелки эффективны против пехоты (+20% при равных силах).
r = resolve_pvp({"ranged": 60}, {}, {"melee": 60}, 0)
assert r["turns"][0]["bonus_a"] >= 20, r["turns"][0]
assert r["turns"][0]["bonus_d"] == 0, r["turns"][0]

# Таблицы «род против рода» в отчёте больше нет: перевес родов и так учтён в
# силах (bonus_a/bonus_d), а печатать игроку общеизвестные правила незачем.
# Бонус остаётся в движке — проверяем его, а не текст.
atk_text = format_for_attacker(r, "Град", "Враг")
def_text = format_for_defender(r, "Град")
for txt in (atk_text, def_text):
    assert "Род против рода" not in txt, txt
    assert "Перевес в сборке" not in txt, txt
# Открывающий залп теперь не событие, а сама фаза «Стрельба»: отдельной
# строкой он не повторяется. Отчёт при этом остаётся отчётом — с картиной
# фаз и вердиктом своей стороны.
assert "📊 Сеча по фазам:" in atk_text and "⚔" in atk_text, atk_text
assert "📊 Сеча по фазам:" in def_text and "🛡" in def_text, def_text
for txt in (atk_text, def_text):
    assert txt.count("первый залп") == 0, txt

# Итоговая строка «рать уцелела на X% (Y из Z)» — точна по обеим сторонам.
big = resolve_pvp({"melee": 100, "cavalry": 60, "ranged": 80},
                   {"carrier": 200, "healer": 10},
                   {"melee": 150, "cavalry": 50, "ranged": 40}, 3)
for side, text in (("a", format_for_attacker(big, "Град", "Враг")),
                   ("d", format_for_defender(big, "Град"))):
    total = big[f"army_{side}_total"]
    lost = sum(big[f"losses_{side}"].values())
    left = total - lost
    line = next(ln for ln in text.splitlines() if ln.startswith("⚔ Итог:"))
    assert f"({left} из {total} воинов)" in line, line
    assert "рать уцелела на" in line, line
assert big["army_a_total"] == 450, big["army_a_total"]
assert big["army_d_total"] == 240, big["army_d_total"]
assert sum(big["losses_a"].values()) < 450 and sum(big["losses_d"].values()) < 240

# Жрецы — бафф-юнит: +2% атаки за каждого, до +30%, и видно в отчёте.
base = resolve_pvp({"melee": 50}, {}, {"melee": 50}, 0)
buffed = resolve_pvp({"melee": 50}, {"caster": 10}, {"melee": 50}, 0)
assert buffed.get("caster_bonus") == 10, buffed.get("caster_bonus")
assert buffed["power_a"] > base["power_a"], (base["power_a"], buffed["power_a"])
assert buffed.get("caster_bonus") == 10
assert "Жрецы" in format_for_attacker(buffed, "Град", "Враг")  # поддержка видна в расстановке

# Наёмники и жрецы больше ни против кого не эффективны (и в таблице, и в бою).
from game.battle import counter_details
for code in ("mercenary", "caster"):
    assert not counter_details({code: 20}, {"melee": 50, "cavalry": 30, "ranged": 20, "flying": 10}), code
# Наёмники (боевой род) в бою против летунов не получают бонуса против рода.
assert resolve_pvp({"mercenary": 20}, {}, {"flying": 20}, 0)["turns"][0]["bonus_a"] == 0

# Наёмники — стеклянная пушка: 1 здоровья, бьют первыми (урон виден в 1-м ходе).
from game.units import UNIT_BY_CODE
assert UNIT_BY_CODE["mercenary"].health == 1
assert set(UNIT_BY_CODE["mercenary"].cost) == {"gold"}
glass = resolve_pvp({"mercenary": 60}, {}, {"melee": 150}, 0)
first = glass["turns"][0]
assert first["defenders"] < 150, first  # часть меле снята до общего обмена
assert "наёмники ×" in glass["formation_a"] or "Наёмники" in format_for_attacker(glass, "Град", "Враг")
# Стеклянная пушка: наёмники гибнут ВСЕ в первом ударе и не воскресают лекарями.
assert glass["losses_a"].get("mercenary", 0) == 60, glass["losses_a"]
assert "mercenary" not in glass.get("saved_a", {}), glass.get("saved_a")
mixed = resolve_pvp({"mercenary": 40, "melee": 80}, {"healer": 5}, {"melee": 200}, 2)
assert mixed["losses_a"].get("mercenary", 0) == 40, mixed["losses_a"]
assert "mercenary" not in mixed.get("saved_a", {}), mixed.get("saved_a")
assert mixed["losses_a"].get("melee", 0) < 80, mixed["losses_a"]  # остальная рать — по ранам, не вся

print("Стратегический отчёт боя: сила сторон и бонусы против родов по ходам: OK")
