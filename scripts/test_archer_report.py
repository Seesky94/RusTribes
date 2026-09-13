# -*- coding: utf-8 -*-
"""Лучники видны в летописи: сколько выбили по фазам боя и у кого.

Игрок держит стрелков, но раньше не видел их вклада: в отчёте были только
общие потери. Теперь движок считает, сколько врагов выбили лучники на
дистанции, на сближении и в свалке, а летопись показывает это обеим сторонам.
"""

import random
import sys

sys.path.insert(0, '.')

from game.battle import resolve_pvp, format_for_attacker, format_for_defender, SHOT_BUCKET_ORDER


def _archer_lines(text: str) -> list[str]:
    """Строки о работе лучников (не путать с фазой «Стрельба» в картине сечи)."""
    return [ln for ln in text.splitlines()
            if ln.startswith("🏹") and "лучники" in ln]


def test_archers_shown_and_split_by_phase():
    """У обеих сторон есть лучники — обе строки на месте, фазы названы."""
    random.seed(5)
    report = resolve_pvp({"melee": 400, "ranged": 250, "cavalry": 120, "carrier": 150},
                         {"healer": 20},
                         {"melee": 420, "ranged": 180, "cavalry": 90, "carrier": 150}, 3)
    for attacker in (True, False):
        txt = (format_for_attacker(report, "Град", "Враг") if attacker
               else format_for_defender(report, "Град"))
        lines = _archer_lines(txt)
        assert len(lines) == 2, f"обе стороны с лучниками — две строки, а не {len(lines)}\n{txt}"
        assert any("Наши лучники" in ln for ln in lines), txt
        assert any("Вражеские лучники" in ln for ln in lines), txt
        for ln in lines:
            assert "дистанция" in ln, "фаза боя обязана быть названа: " + ln
    # Ни одна сторона не могла выбить больше, чем потеряла другая всего.
    assert sum(report["ranged_a"].values()) <= sum(report["losses_d"].values()) + 1
    assert sum(report["ranged_d"].values()) <= sum(report["losses_a"].values()) + 1
    print("test_archers_shown_and_split_by_phase: OK")


def test_no_archers_no_line():
    """Рать без лучников не хвастается пустой строкой."""
    random.seed(9)
    report = resolve_pvp({"melee": 200, "carrier": 50}, {},
                         {"melee": 200, "carrier": 50}, 0)
    for text in (format_for_attacker(report, "Град", "Враг"),
                 format_for_defender(report, "Град")):
        assert not _archer_lines(text), "без лучников строки быть не должно"
    print("test_no_archers_no_line: OK")


def test_one_sided_archers():
    """Лучники только у одной стороны: своя строка есть, чужой нет."""
    random.seed(13)
    mine = resolve_pvp({"melee": 200, "ranged": 100, "carrier": 50}, {},
                       {"melee": 220, "carrier": 50}, 0)
    lines = _archer_lines(format_for_attacker(mine, "Град", "Враг"))
    assert len(lines) == 1 and "Наши лучники" in lines[0], lines

    theirs = resolve_pvp({"melee": 220, "carrier": 50}, {},
                         {"melee": 200, "ranged": 100, "carrier": 50}, 0)
    lines = _archer_lines(format_for_attacker(theirs, "Град", "Враг"))
    assert len(lines) == 1 and "Вражеские лучники" in lines[0], lines
    print("test_one_sided_archers: OK")


def test_phases_follow_battle_order():
    """Фазы в отчёте идут в порядке боя — от дистанции до свалки."""
    random.seed(21)
    report = resolve_pvp({"melee": 300, "ranged": 150, "carrier": 100}, {},
                         {"melee": 300, "cavalry": 80, "ranged": 90, "carrier": 100}, 2)
    order = [b for b in SHOT_BUCKET_ORDER if report["ranged_a"].get(b)]
    assert order, report["ranged_a"]
    seen = list(report["ranged_phases"])
    for bucket in seen:
        assert bucket in SHOT_BUCKET_ORDER, bucket
    txt = format_for_attacker(report, "Град", "Враг")
    line = next(ln for ln in _archer_lines(txt) if "Наши лучники" in ln)
    positions = [line.find(b) for b in SHOT_BUCKET_ORDER if b in line]
    assert positions == sorted(positions), "фазы в строке перепутаны: " + line
    print("test_phases_follow_battle_order: OK")


if __name__ == "__main__":
    test_archers_shown_and_split_by_phase()
    test_no_archers_no_line()
    test_one_sided_archers()
    test_phases_follow_battle_order()
    print("ВСЁ ЗЕЛЁНОЕ")
