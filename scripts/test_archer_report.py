# -*- coding: utf-8 -*-
"""Лучники видны в летописи: сколько сняли со строя и у кого.

Раньше работа лучников шла отдельной строкой («наши лучники выбили 170 врагов»)
и читалась новостью о себе: непонятно было, чей это убыток и входит ли он
в «потери» ниже. Теперь она стоит в строке того самого строя, который проредила:
«наш строй 2120→1898, из них 191 — от вражеских стрел». Проверяем, что числа
в отчёте — из настоящего боя, а не выдумка.
"""

import random
import re
import sys

sys.path.insert(0, '.')

import game.battle as b


def _arrow_lines(text: str) -> list:
    """Строки, где назван вклад стрел, — по одной на сторону в каждой фазе."""
    return [ln.strip() for ln in text.splitlines()
            if " от вражеских стрел" in ln or " от наших стрел" in ln]


def _sum_matches(lines, pattern: str) -> int:
    total = 0
    for line in lines:
        for match in re.finditer(pattern, line):
            total += int(match.group(1))
    return total


def _own_kills(lines) -> int:
    """Сколько врагов сняли со строя наши стрелы — по всем фазам вместе."""
    return _sum_matches(lines, r"из них (\d+) — от наших стрел")


def _foe_kills(lines) -> int:
    """Сколько наших сняли вражеские стрелы — по всем фазам вместе."""
    return _sum_matches(lines, r"из них (\d+) — от вражеских стрел")


def test_archers_shown_by_phase_and_match_engine():
    """У обеих сторон работа стрел — в картине фаз, числа сходятся с движком."""
    random.seed(5)
    report = b.resolve_pvp({"melee": 400, "ranged": 250, "cavalry": 120, "carrier": 150},
                           {"healer": 20},
                           {"melee": 420, "ranged": 180, "cavalry": 90, "carrier": 150}, 3)
    for attacker in (True, False):
        txt = (b.format_for_attacker(report, "Град", "Враг") if attacker
               else b.format_for_defender(report, "Град"))
        lines = _arrow_lines(txt)
        assert lines, "работа стрел должна быть видна\n" + txt
        assert "Сеча по фазам" in txt, "вклад стрел стоит в картине фаз\n" + txt
        own = sum((report["ranged_a"] if attacker else report["ranged_d"]).values())
        foe = sum((report["ranged_d"] if attacker else report["ranged_a"]).values())
        assert _own_kills(lines) == own, (own, lines)
        assert _foe_kills(lines) == foe, (foe, lines)
        # Стрелы названы долей убыли, а не отдельным счётом: их не может быть
        # больше, чем всего выбыло у того строя.
        for line in lines:
            drop = re.findall(r"(\d+)→(\d+)", line)
            if not drop:
                continue
            start, end = (int(n) for n in drop[0])
            arrows = int(re.search(r"из них (\d+)", line).group(1))
            assert arrows <= start - end, line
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
        assert not _arrow_lines(text), "без стрел упоминания стрел быть не должно"
    print("test_no_archers_no_line: OK")


def test_one_sided_archers():
    """Лучники только у одной стороны: у прореженного строя и стоит убыток."""
    random.seed(13)
    mine = b.resolve_pvp({"melee": 200, "ranged": 100, "carrier": 50}, {},
                         {"melee": 220, "carrier": 50}, 0)
    lines = _arrow_lines(b.format_for_attacker(mine, "Град", "Враг"))
    assert _own_kills(lines) > 0, lines
    assert _foe_kills(lines) == 0, lines
    # Наши стрелы снимают вражеский строй — строка про него и говорит.
    ours = [ln for ln in lines if "от наших стрел" in ln]
    theirs = [ln for ln in lines if "от вражеских стрел" in ln]
    assert all(ln.startswith("вражеский строй") for ln in ours), ours
    assert all(ln.startswith("наш строй") for ln in theirs), theirs

    theirs_side = b.resolve_pvp({"melee": 220, "carrier": 50}, {},
                                {"melee": 200, "ranged": 100, "carrier": 50}, 0)
    lines = _arrow_lines(b.format_for_attacker(theirs_side, "Град", "Враг"))
    assert _own_kills(lines) == 0, lines
    assert _foe_kills(lines) > 0, lines
    print("test_one_sided_archers: OK")


def test_phases_follow_battle_order():
    """Вклад стрел идёт по фазам боя: дистанция → сближение → свалка."""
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
        elif " от наших стрел" in line or " от вражеских стрел" in line:
            assert seen, "строка про стрелы должна стоять под своей фазой\n" + txt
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
