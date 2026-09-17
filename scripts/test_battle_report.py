import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from game.battle import (resolve_pvp, format_for_attacker, format_for_defender,
                         battle_card)

# Базовый отчёт: расстановка и ходы на месте.
report = resolve_pvp({"melee": 20}, {}, {"ranged": 10}, 0)
assert report["formation_a"] and report["formation_d"]
assert report["turns"]

# В каждом ходе — сила сторон и состояние их флангов. Проценты перевесов рода
# над родом из хода убраны вместе с самой таблицей: их больше не показывают ни
# в отчёте, ни в карточке боя.
for row in report["turns"]:
    assert "power_a" in row and "power_d" in row, row
    assert "flank_a" in row and "flank_d" in row, row
    assert row["power_a"] > 0 and row["power_d"] > 0, row
    for gone in ("bonus_a", "bonus_d", "counter_a", "counter_d"):
        assert gone not in row, (gone, sorted(row))

# Ход 1 стартует в шкале заголовка: power_a ≈ power_a отчёта.
# Залп стрелков до сближения снимает часть войска уже на 1-м ходу,
# поэтому допуск 20%.
first = report["turns"][0]
assert abs(first["power_a"] - report["power_a"]) <= max(1, report["power_a"] * 0.2), (
    first["power_a"], report["power_a"])

# Стрелки против равной пехоты — просто бой, в котором смотреть больше нечего:
# таблица «род против рода» снята с движка целиком, и в ходах не осталось ни
# прибавок рода к роду, ни счётчиков, из которых они считались.
r = resolve_pvp({"ranged": 60}, {}, {"melee": 60}, 0)

# В отчёте этих правил тоже нет: игроку не пересказывают общеизвестное, а бой
# идёт без прибавок рода к роду — ни в силах, ни в уроне.
atk_text = format_for_attacker(r, "Град", "Враг")
def_text = format_for_defender(r, "Град")
for txt in (atk_text, def_text):
    assert "Род против рода" not in txt, txt
    assert "Перевес в сборке" not in txt, txt
# Разбор боя — не второй экземпляр карточки: исход, причина, силы, потери
# и добыча живут в карточке, а здесь осталось только то, чего в ней нет, —
# условия боя и распорядок ратей. Ни фаз, ни ходов, ни событий.
# Первой строкой — вердикт своей стороны: у обоих он про свой бой.
assert "Град" in atk_text.splitlines()[0], atk_text
assert "Защита городища" in def_text.splitlines()[0], def_text
for txt in (atk_text, def_text):
    assert txt.count("первый залп") == 0, txt
    assert "🧭 Расстановка рати:" in txt, txt
    assert "🧭 Расстановка противника:" in txt, txt
    for gone in ("📊 Сеча по фазам:", "⚑ События боя:", "⚔ Потери:",
                 "⚔ Итог:", "Воины:"):
        assert gone not in txt, (gone, txt)
# И самый разбор короток: он весь — распорядок ратей и то, чем бой был задан.
assert len(atk_text.splitlines()) < len(
    battle_card(r, True, "Град", "Враг").splitlines()) + 6, atk_text

# Итоговая строка «рать уцелела на X% (Y из Z)» — точна по обеим сторонам.
big = resolve_pvp({"melee": 100, "cavalry": 60, "ranged": 80},
                   {"carrier": 200, "healer": 10},
                   {"melee": 150, "cavalry": 50, "ranged": 40}, 3)
for side, text in (("a", format_for_attacker(big, "Град", "Враг")),
                   ("d", format_for_defender(big, "Град"))):
    total = big[f"army_{side}_total"]
    lost = sum(big[f"losses_{side}"].values())
    left = total - lost
    card = battle_card(big, side == "a", "Град", "Враг")
    line = next(ln for ln in card.splitlines() if ln.startswith("⚔ Итог:"))
    assert "рать уцелела на" in line, line
    # Об одной рати — один счёт: числа стоят либо строкой «Рать», либо (когда
    # её нет, как у орды) тут же в итоге, но никогда в двух местах разом.
    if "⚔ Рать:" in card:
        assert "наш {} из {}".format(left, total) in card, card
        assert "(" not in line, line
    else:
        assert f"({left} из {total} воинов)" in line, line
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

# Таблицы перевесов рода над родом в игре больше нет: ни в движке, ни в ходах,
# ни в строке отчёта. Проверяем это по самому бою — у хода нет ни счётчиков,
# ни процентов бонуса, а строка «Род против рода» не появляется вообще.
import game.balance as _balance
assert not hasattr(_balance, "COUNTERS")
_row = resolve_pvp({"melee": 40, "mercenary": 20}, {}, {"cavalry": 40, "ranged": 20}, 0)["turns"][0]
for gone in ("counter_a", "counter_d", "bonus_a", "bonus_d"):
    assert gone not in _row, (gone, sorted(_row))
assert "Род против рода" not in format_for_attacker(
    resolve_pvp({"melee": 40}, {}, {"cavalry": 40}, 0), "Град", "Враг")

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
