"""Фланги и тыл доступны в каждом раунде летописи."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from game.battle import resolve_pvp

report = resolve_pvp({"melee": 40, "cavalry": 30}, {}, {"melee": 40, "ranged": 30}, 0)
assert report["turns"]
for row in report["turns"]:
    assert set(row["flank_a"]) >= {"left", "right", "rear"}
    assert set(row["flank_d"]) >= {"left", "right", "rear"}
text = __import__("game.battle", fromlist=["format_for_attacker"]).format_for_attacker(report, "Град", "Враг")
# Крылья видны секторами расстановки (конница на флангах), а состояние их
# за каждый ход лежит числами в самом отчёте: ходов в тексте больше нет —
# о ходе сечи игроку не рассказывают.
assert "Левое крыло" in text and "Правое крыло" in text, text
assert "Ход 1 ·" not in text, text
print("Летопись боя: крылья в расстановке, ходы — числами в отчёте — OK")
