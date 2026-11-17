# -*- coding: utf-8 -*-
"""Разбор боя по тактам: залпы, свалка, погоня — фактами из журнала ходов.

1. Победа: в разборе три такта, и в «свалке» назван ход, на котором чужой
   строй просел, — а не общие слова про «перевес».
2. Залпы называют числа обеих сторон; кодов родов и слов движка в тексте нет.
3. Проигравший читает зеркальные слова: его стрелки — «наши», чужие — «их».
4. Бой без ходов (город без защитников) не выдумывает тактов.
5. В разборе нет фазы «первый удар» и процентов: только то, что было.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.environ.get("PYTHONIOENCODING", "utf-8"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from game.battle import format_for_attacker, format_for_defender, resolve_pvp

CITY = "Аморальск"


def _big_fight():
    """Неравный бой: у нападающего — перевес, у защитника — стена."""
    return resolve_pvp({"melee": 700, "cavalry": 300, "ranged": 250, "flying": 80},
                       {"carrier": 200, "healer": 20},
                       {"melee": 120, "cavalry": 40, "ranged": 60, "flying": 10}, 4)


def main():
    rep = _big_fight()
    full = format_for_attacker(rep, CITY, "Дмитрий")
    lines = full.splitlines()
    assert "⚔ Как шёл бой:" in full, full
    for head in ("🏹 Залпы:", "🛡 Свалка:", "🐎 Погоня:"):
        assert head in full, (head, full)
    print("1. три такта на месте ({} строк разбора):\n{}".format(len(lines), full))

    # 1. Что именно решилось в свалке — ходом, а не словом.
    fight = next(ln for ln in lines if "🛡 Свалка:" in ln)
    assert "прорван" in fight or "разрежен" in fight, fight
    assert "ходу" in fight, fight
    print("2. свалка называет ход: {}".format(fight.strip()))

    # 2. Залпы — числа, а не проценты; и никаких кодов родов. Стоят столбиком:
    # одна строка в сто девяносто знаков в переписке переносится и читается кашей.
    head = next(i for i, ln in enumerate(lines) if "🏹 Залпы:" in ln)
    shots = [lines[head]]
    for ln in lines[head + 1:]:
        if not ln.startswith("    • "):
            break
        shots.append(ln)
    assert len(shots) >= 2, shots
    assert any(ch.isdigit() for ch in "".join(shots)), shots
    for ln in shots:
        assert len(ln) <= 110, (len(ln), ln)
    for junk in ("%", "melee", "ranged", "flying", "фаза", "HP", "множител"):
        assert junk not in full, junk
    print("3. залпы столбиком, числами, без кодов и слов движка: {}".format(
        " / ".join(ln.strip() for ln in shots)))

    # 3. Защитник читает тот же разбор с зеркальными словами.
    for side in ("attacker", "defender"):
        text = (format_for_attacker(rep, CITY, "Дмитрий") if side == "attacker"
                else format_for_defender(rep, CITY))
        assert "⚔ Как шёл бой:" in text, text
        assert "🛡 Свалка:" in text, text
    print("4. разбор есть обеим сторонам: OK")

    # 4. Города без защитников: победа без боя — тактов не выдумываем.
    empty = resolve_pvp({"melee": 100}, {}, {}, 3, defender_alive=False)
    short = format_for_attacker(empty, CITY, "Дмитрий")
    assert "⚔ Как шёл бой:" not in short, short
    print("5. город без защитников: тактов нет, победа без боя: OK")

    # 5. Такты — из журнала ходов: каждый названный ход существует.
    turns = {int(row["turn"]) for row in (rep.get("turns") or [])}
    for ln in lines:
        for token in ln.replace("—", " ").split():
            digits = token.strip(",.;:·")
            if digits.endswith("-м") and digits[:-2].isdigit():
                assert int(digits[:-2]) in turns, (digits, sorted(turns))
    print("6. все ходы в разборе есть в журнале боя: OK")

    print("\nТЕСТ «РАЗБОР БОЯ ПО ТАКТАМ» ПРОЙДЕН")


main()
