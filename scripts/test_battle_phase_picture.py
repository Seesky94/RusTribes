# -*- coding: utf-8 -*-
"""Картина сечи в отчёте о бое: фазы, дистанция, строй и убыль от стрел.

Игрок должен видеть не только исход боя, но и как он разворачивался: два хода
перестрелки, два сближения, свалка — с дистанцией в клиометрах и цветными
клетками, по которым видно, сколько строя у каждой стороны ещё стоит.
Проверяем, что картина есть у обеих сторон, что числа в ней совпадают с ходом
боя из движка, что клетки считают ту же долю, что стоит рядом числами, и что
она не появляется там, где боя не было.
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
    # Строй стоит на границах фазы: с чего пришли и чем кончили.
    assert "наш строй {}→{}".format(report["combat_a_total"], shot[-1]["attackers"]) in text, chart
    foe_ranks = [ln for ln in chart if ln.strip().startswith("вражеский строй")]
    assert foe_ranks[0].startswith("      вражеский строй {}".format(
        report["combat_d_total"])), foe_ranks
    assert "→{}".format(turns[-1]["defenders"]) in foe_ranks[-1], foe_ranks[-1]
    # Ходы фазы названы в самой строке: «ход 3» или «ходы 1–2».
    lo, hi = shot[0]["turn"], shot[-1]["turn"]
    span_txt = "ход {}".format(lo) if lo == hi else "ходы {}–{}".format(lo, hi)
    assert span_txt in text, (span_txt, chart)
    print("3. Дистанция, строй и число ходов совпадают с боем: OK")


def test_squares_show_what_is_left():
    """У строя видны цветные клетки, и они считают ту же долю, что числа рядом.

    Раньше место в строке занимал дух рати — величина, которой в бою не видно;
    теперь там клетки самого строя: от чего он пришёл и сколько его ещё стоит
    от начала боя. Цвет идёт по той же доле, что видна числами, поэтому картинка
    не спорит с текстом.
    """
    atk = {"melee": 400, "cavalry": 150, "ranged": 200, "flying": 60}
    deff = {"melee": 380, "cavalry": 120, "ranged": 140, "caster": 20}
    report = _fight(atk, deff)
    chart = _chart(report, True)
    assert "дух" not in "\n".join(chart), chart
    ranks = [line for line in chart if " · в строю " in line]
    assert ranks, chart
    for line in ranks:
        assert line.strip().startswith(("наш строй", "вражеский строй")), line
        cells = line.rsplit("в строю ", 1)[1]
        assert len(cells) == 5, line
        assert all(cell in "🟩🟨🟧🟥⬜" for cell in cells), line
    # На каждой фазе — по строке на сторону, и клетки есть у обеих.
    heads = len(_phase_heads(chart))
    for side in ("наш строй", "вражеский строй"):
        assert sum(1 for ln in ranks if ln.strip().startswith(side)) == heads, chart
    # Цвет клеток — по той же доле, что посчитал бы движок.
    sample = dict(report["turns"][-1])
    share = sample["attackers"] / report["combat_a_total"]
    assert b._squares(share) == b._squares(share)
    assert "в строю {}".format(b._squares(share)) in "\n".join(ranks), (share, ranks)
    print("5. Строй показан цветными клетками по своей же доле: OK")


def test_no_chart_without_battle():
    """Без сечи картины нет, а бой в один ход — уже картина.

    Раньше картину отдавали только бою в два хода и больше, а работа стрел
    в коротком бою шла отдельным блоком («🏹 Наши лучники выбили…»). Блока
    больше нет: вклад стрел живёт в строке того строя, который они проредили,
    а значит и один ход должен эту строку показать.
    """
    atk = {"melee": 200, "ranged": 60}
    report = _fight(atk, {}, seed=3, chastokol=0, detinets=0)
    assert not _chart(report, True), _chart(report, True)
    assert b._phase_picture({"turns": []}, True) == []
    one_turn = {"turns": [{"round": 1, "turn": 1, "phase": "стрельба", "distance": 85,
                           "attackers": 280, "defenders": 180}],
                "combat_a_total": 300, "combat_d_total": 200}
    chart = b._phase_picture(one_turn, True)
    assert chart and chart[0] == "📊 Сеча по фазам:", chart
    assert any("Стрельба" in ln for ln in chart), chart
    assert any("в строю" in ln for ln in chart), chart
    print("4. Без боя картины нет; бой в один ход картину получает: OK")


if __name__ == "__main__":
    test_chart_present_for_both_sides()
    test_three_phases_in_order()
    test_numbers_match_the_battle()
    test_no_chart_without_battle()
    test_squares_show_what_is_left()
    print("\nКартина сечи в отчёте — проверки пройдены.")
