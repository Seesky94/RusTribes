# -*- coding: utf-8 -*-
"""Лучники видны в летописи: сколько выбили по фазам боя и у кого.

Игрок держит стрелков, но раньше не видел их вклада: в отчёте были только
общие потери, а строка «(дистанция: 365 · сближение: 89)» шла отдельно от
самой сечи и читалась загадкой. Теперь вклад лучников стоит в той фазе
картины сечи, где они и били, — рядом с дистанцией и духом. Проверяем, что
числа в отчёте — из настоящего боя, а не выдумка.
"""

import random
import re
import sys

sys.path.insert(0, '.')

import game.battle as b


def _archer_lines(text: str) -> list:
    """Строки о работе лучников (не путать с заголовком фазы «🏹 Стрельба»)."""
    return [ln.strip() for ln in text.splitlines()
            if "🏹" in ln and "лучник" in ln]


def _numbers(lines, word: str) -> list:
    """Числа, что стоят в строках перед словом (например, «выбили»)."""
    out = []
    for line in lines:
        for match in re.finditer(r"(\d+)", line):
            out.append(int(match.group(1)))
    return out


def _own_kills(lines) -> int:
    """Сколько врагов выбили наши лучники — по всем фазам вместе."""
    total = 0
    for line in lines:
        for match in re.finditer(r"наши лучники выбили (\d+)", line):
            total += int(match.group(1))
    return total


def _foe_kills(lines) -> int:
    """Сколько наших выбили вражеские лучники — по всем фазам вместе."""
    total = 0
    for line in lines:
        for match in re.finditer(r"вражеские лучники выбили (\d+)", line):
            total += int(match.group(1))
    return total


def test_archers_shown_by_phase_and_match_engine():
    """У обеих сторон лучники — в картине фаз видны обе работы, числа сходятся."""
    random.seed(5)
    report = b.resolve_pvp({"melee": 400, "ranged": 250, "cavalry": 120, "carrier": 150},
                           {"healer": 20},
                           {"melee": 420, "ranged": 180, "cavalry": 90, "carrier": 150}, 3)
    for attacker in (True, False):
        txt = (b.format_for_attacker(report, "Град", "Враг") if attacker
               else b.format_for_defender(report, "Град"))
        lines = _archer_lines(txt)
        assert lines, "работа лучников должна быть видна\n" + txt
        assert "Сеча по фазам" in txt, "вклад лучников стоит в картине фаз\n" + txt
        own = sum((report["ranged_a"] if attacker else report["ranged_d"]).values())
        foe = sum((report["ranged_d"] if attacker else report["ranged_a"]).values())
        assert _own_kills(lines) == own, (own, lines)
        assert _foe_kills(lines) == foe, (foe, lines)
    # Ни одна сторона не могла выбить больше, чем потеряла другая всего.
    assert sum(report["ranged_a"].values()) <= sum(report["losses_d"].values()) + 1
    assert sum(report["ranged_d"].values()) <= sum(report["losses_a"].values()) + 1
    print("test_archers_shown_by_phase_and_match_engine: OK")


def test_no_archers_no_line():
    """Рать без лучников не хвастается пустой строкой."""
    random.seed(9)
    report = b.resolve_pvp({"melee": 200, "carrier": 50}, {},
                           {"melee": 200, "carrier": 50}, 0)
    for text in (b.format_for_attacker(report, "Град", "Враг"),
                 b.format_for_defender(report, "Град")):
        assert not _archer_lines(text), "без лучников строки быть не должно"
    print("test_no_archers_no_line: OK")


def test_one_sided_archers():
    """Лучники только у одной стороны: названа именно та сторона."""
    random.seed(13)
    mine = b.resolve_pvp({"melee": 200, "ranged": 100, "carrier": 50}, {},
                         {"melee": 220, "carrier": 50}, 0)
    lines = _archer_lines(b.format_for_attacker(mine, "Град", "Враг"))
    assert _own_kills(lines) > 0, lines
    assert _foe_kills(lines) == 0, lines

    theirs = b.resolve_pvp({"melee": 220, "carrier": 50}, {},
                           {"melee": 200, "ranged": 100, "carrier": 50}, 0)
    lines = _archer_lines(b.format_for_attacker(theirs, "Град", "Враг"))
    assert _own_kills(lines) == 0, lines
    assert _foe_kills(lines) > 0, lines
    print("test_one_sided_archers: OK")


def test_phases_follow_battle_order():
    """Вклад лучников идёт по фазам боя: дистанция → сближение → свалка."""
    random.seed(21)
    report = b.resolve_pvp({"melee": 300, "ranged": 150, "carrier": 100}, {},
                           {"melee": 300, "cavalry": 80, "ranged": 90, "carrier": 100}, 2)
    assert report["ranged_a"], report["ranged_a"]
    txt = b.format_for_attacker(report, "Град", "Враг")
    order = ["🏹 Стрельба", "⚔ Сближение", "🗡 Свалка"]
    seen = []
    for line in txt.splitlines():
        if line.startswith("   ") and not line.startswith("      "):
            seen.append(line.strip().split(" · ")[0])
        elif "🏹" in line and "лучник" in line:
            assert seen, "строка о лучниках должна стоять под своей фазой\n" + txt
            assert seen[-1] in order, seen
    positions = [order.index(title) for title in seen if title in order]
    assert positions == sorted(positions), seen
    print("test_phases_follow_battle_order: OK")


def test_totals_when_no_chart():
    """Бой в один ход картины не имеет — работа лучников остаётся итогом."""
    random.seed(31)
    report = b.resolve_pvp({"melee": 60, "ranged": 40}, {},
                           {"melee": 400, "ranged": 30}, 0)
    assert len(report["turns"]) < 2 or b._phase_picture(report, True), report["turns"]
    totals = b._archer_totals(report, True)
    if report["ranged_a"]:
        assert any("лучники" in ln.lower() for ln in totals), totals
        assert str(sum(report["ranged_a"].values())) in totals[0], (totals, report["ranged_a"])
        # Фазы названы словами, а не одним словом «дистанция».
        assert "на дистанции" in totals[0] or "на сближении" in totals[0] \
            or "в свалке" in totals[0], totals
    print("test_totals_when_no_chart: OK")


if __name__ == "__main__":
    test_archers_shown_by_phase_and_match_engine()
    test_no_archers_no_line()
    test_one_sided_archers()
    test_phases_follow_battle_order()
    test_totals_when_no_chart()
    print("ВСЁ ЗЕЛЁНОЕ")
