# -*- coding: utf-8 -*-
"""Картина сечи в отчёте о бое: фазы, дистанция и дух по ходам.

Игрок должен видеть не только исход боя, но и как он разворачивался: два хода
перестрелки, два сближения, свалка — с дистанцией в клиометрах и духом обеих
ратей. Проверяем, что картина есть у обеих сторон, что числа в ней совпадают
с ходом боя из движка и что она не появляется там, где боя не было.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.battle as b


def _fight(atk, deff, seed=11, **kw):
    random.seed(seed)
    return b.resolve_pvp(atk_combat=dict(atk), atk_support={}, def_army=dict(deff),
                         chastokol_level=kw.pop("chastokol", 3),
                         def_detinets=kw.pop("detinets", 2), march_kind="attack", **kw)


def _chart(report, attacker):
    text = b.format_for_attacker(report, "Город", "Князь") if attacker \
        else b.format_for_defender(report, "Город")
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith("📊"):
            inside = True
        elif inside and line and not line.startswith(" "):
            break
        if inside:
            lines.append(line)
    return lines


def _phase_heads(chart):
    """Заголовки фаз в картине: строки с отступом в три знака."""
    return [line.strip() for line in chart
            if line.startswith("   ") and not line.startswith("      ")]


def test_chart_present_for_both_sides():
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff)
    for attacker in (True, False):
        chart = _chart(report, attacker)
        assert chart and chart[0].startswith("📊 Сеча по фазам"), chart
        assert "Первый удар" not in chart[0], "фазы должны называться по-игровому"
    print("1. Картина сечи есть и у нападающего, и у защитника: OK")


def test_three_phases_in_order():
    """Стрельба → сближение → свалка: все три фазы на своих местах."""
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff)
    chart = _chart(report, True)
    titles = [head.split(" · ")[0] for head in _phase_heads(chart)]
    assert titles == ["🏹 Стрельба", "⚔ Сближение", "🗡 Свалка"], titles
    print("2. Три фазы по порядку: стрельба → сближение → свалка: OK")


def test_numbers_match_the_battle():
    """Числа в картине — из настоящих ходов боя, а не выдумка."""
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff, seed=5)
    turns = report["turns"]
    chart = _chart(report, True)
    shot = [r for r in turns if b._phase_group(r["phase"]) == "Стрельба"]
    svalka = [r for r in turns if b._phase_group(r["phase"]) == "Свалка"]
    assert shot and svalka
    text = "\n".join(chart)
    dist_span = "дистанция {}→{} кл.".format(shot[0]["distance"], shot[-1]["distance"])
    assert dist_span in text, (dist_span, chart)
    assert "{}→{}".format(shot[0]["morale_a"], shot[-1]["morale_a"]) in text
    assert "{}→{}".format(svalka[0]["morale_d"], svalka[-1]["morale_d"]) in text
    # Ходы фазы названы в самой строке: «ход 3» или «ходы 1–2».
    lo, hi = shot[0]["turn"], shot[-1]["turn"]
    span_txt = "ход {}".format(lo) if lo == hi else "ходы {}–{}".format(lo, hi)
    assert span_txt in text, (span_txt, chart)
    print("3. Дистанция, дух и число ходов совпадают с боем: OK")


def test_morale_is_labelled():
    """Шкала духа подписана: игрок читал «▓▓▓ 79» и не понимал, что это."""
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff)
    chart = _chart(report, True)
    assert "дух — воля рати" in chart[0], chart[0]
    bars = [line for line in chart if "▓" in line]
    assert bars, chart
    for line in bars:
        low = line.strip()
        assert low.startswith("дух:"), line
        assert "мы" in line and "враг" in line, line
    print("7. Шкала духа подписана (мы/враг, «дух»): OK")


def test_no_chart_without_battle():
    """Город без защитников и бой в один ход картины не получают."""
    atk = {"melee": 200, "ranged": 60}
    report = _fight(atk, {}, seed=3, chastokol=0, detinets=0)
    assert not _chart(report, True), _chart(report, True)
    one_turn = {"turns": [{"round": 1, "turn": 1, "phase": "стрельба", "distance": 85,
                           "morale_a": 70, "morale_d": 60}]}
    assert b._phase_picture(one_turn, True) == []
    assert b._phase_picture({"turns": []}, True) == []
    print("4. Без боя картины нет (один ход или пустые ходы): OK")


def test_morale_bar():
    assert b._morale_bar(100) == "▓" * 10
    assert b._morale_bar(0) == "░" * 10
    assert b._morale_bar(50) == "▓" * 5 + "░" * 5
    assert b._morale_bar(-5) == "░" * 10
    assert len(b._morale_bar(37)) == 10
    print("6. Шкала духа: пустеет от 100 к нулю: OK")


if __name__ == "__main__":
    test_chart_present_for_both_sides()
    test_three_phases_in_order()
    test_numbers_match_the_battle()
    test_no_chart_without_battle()
    test_morale_is_labelled()
    test_morale_bar()
    print("\nКартина сечи в отчёте — проверки пройдены.")
