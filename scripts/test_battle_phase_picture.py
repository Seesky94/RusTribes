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
                         siege_train=bool(kw.pop("detinets", 0)), march_kind="attack", **kw)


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
    """Дух подписан в строке своей стороны: число, клетки и ступень словом.

    Раньше дух шёл отдельной строкой «дух: мы … · враг …» с полосой «▓▓░░»,
    по которой видно было только число, стоящее рядом. Теперь он в строке
    самого строя («наш строй … · дух 74→70 🟩🟩🟩🟩⬜ держится»): убыток, доля
    чужих стрел и дух одной стороны читаются вместе. Как устроен дух, в отчёте
    не рассказывают — для этого есть справка «Инфо».
    """
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff)
    chart = _chart(report, True)
    assert chart[0] == "📊 Сеча по фазам:", chart[0]
    assert "воля рати" not in "\n".join(chart), chart
    soul = [line for line in chart if " · дух " in line]
    assert soul, chart
    for line in soul:
        low = line.strip()
        assert low.startswith(("наш строй", "вражеский строй")), line
        # Клетки подкрашены по ступени, и ступень названа словом. У пустого
        # метра (рать бежит, дух в нуле) заливки нет вовсе — это и есть его вид.
        filled = line.count("⬜") != 5
        assert not filled or any(step[1] in line for step in b._MORALE_STEPS), line
        assert any(step[2] in line for step in b._MORALE_STEPS), line
    # На каждой фазе — по строке на сторону, и дух есть у обеих.
    heads = len(_phase_heads(chart))
    for side in ("наш строй", "вражеский строй"):
        assert sum(1 for ln in soul if ln.strip().startswith(side)) == heads, chart
    print("7. Дух подписан (клетки, слово и число в строке своего строя): OK")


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


def test_morale_meter():
    """Метр духа: пять клеток, цвет по ступени, слово — по порогам механики.

    Слова одной мерки, в летописном ладу: твёрд → крепок → зыбок → изнемог →
    сломлен. Проверяем и сам лад: ни одна ступень не выпадает из ряда, иначе
    в отчёте будет и «гнётся», и «держится» рядом. Слабые ступени называют
    и цену: «зыбок» — это −10% удара, «изнемог» и «сломлен» — −20%, а на этих
    числах рать ещё и бежит (RETREAT_MORALE), о чём слово говорит прямо.
    """
    assert b._morale_meter(100) == "🟩🟩🟩🟩🟩 твёрд"
    assert b._morale_meter(85) == "🟩🟩🟩🟩⬜ твёрд"
    assert b._morale_meter(74) == "🟩🟩🟩🟩⬜ крепок"
    # «Зыбок» бьёт ещё в полную силу — цены у этой ступени нет (см. ниже).
    assert b._morale_meter(48) == "🟨🟨⬜⬜⬜ зыбок"
    assert b._morale_meter(30) == "🟧🟧⬜⬜⬜ изнемог, удар −10%"
    assert b._morale_meter(19) == "🟥⬜⬜⬜⬜ надломлен, удар −20%"
    assert b._morale_meter(18) == "🟥⬜⬜⬜⬜ сломлен, удар −20%, бежит"
    assert b._morale_meter(0) == "⬜⬜⬜⬜⬜ сломлен, удар −20%, бежит"
    assert b._morale_meter(-5) == "⬜⬜⬜⬜⬜ сломлен, удар −20%, бежит"
    assert b._morale_meter(999) == "🟩🟩🟩🟩🟩 твёрд"
    words = [step[2] for step in b._MORALE_STEPS]
    assert words == ["твёрд", "крепок", "зыбок", "изнемог", "надломлен",
                     "сломлен"], words
    # Все слова — о духе (мужской род): ряд не должен разъезжаться по родам.
    for word in words:
        assert not word.endswith(("а", "лась", "ась")), word
    print("6. Метр духа: клетки, цвет и летописная ступень словом: OK")


if __name__ == "__main__":
    test_chart_present_for_both_sides()
    test_three_phases_in_order()
    test_numbers_match_the_battle()
    test_no_chart_without_battle()
    test_morale_is_labelled()
    test_morale_meter()
    print("\nКартина сечи в отчёте — проверки пройдены.")
