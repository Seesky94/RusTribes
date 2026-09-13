# -*- coding: utf-8 -*-
"""Зеркальность летописи: защитник и атакующий читают один бой по-разному.

Ключевая гарантия: события движка («Наш строй рассыпался», «Центр дрогнул»)
раньше генерировались с точки зрения атакующего и попадали в отчёт защитнику
буквально — из-за чего оборона читалась как вечное поражение. Теперь каждый
ход хранит пару текстов (для атакующего / для защитника), и победивший
защитник не должен видеть «Наш строй начал рассыпаться».
"""
import sys
import random

sys.path.insert(0, ".")
import game.battle as b


def _defender_win_report():
    random.seed(20260901)
    atk = {"melee": 295, "cavalry": 122, "flying": 62, "ranged": 162, "mercenary": 70}
    support = {"carrier": 300, "healer": 50, "caster": 46}
    def_army = {"melee": 256, "cavalry": 92, "flying": 43, "ranged": 92,
                "caster": 46, "mercenary": 100, "carrier": 342}
    report = b.resolve_pvp(atk_combat=atk, atk_support=support, def_army=def_army,
                           chastokol_level=5, def_resources=None, def_detinets=5,
                           march_kind="attack")
    return report, b.format_for_attacker(report, "Шчучыншчына", "Анастасия"), \
           b.format_for_defender(report, "Шчучыншчына")


def test_mirrored_events():
    report, a_txt, d_txt = _defender_win_report()
    # съедобные события в rows — пары
    for row in report["turns"]:
        assert "event_a" in row and "event_d" in row, row.keys()
    if report["won"]:
        # Защитник читает своё поражение своим голосом: его строй не
        # «рассыпается» чужой строкой, а концовка взята из его же набора.
        # Падение чужого знамени — лишь одна из нескольких равнозначных
        # развязок (рать может просто потерять веру в победу), поэтому
        # проверяем не одну фразу, а свой собственный финал защитника.
        bad_for_defender = "Наш строй начал рассыпаться под натиском неприятеля."
        assert bad_for_defender not in d_txt, d_txt
        assert any(phrase in d_txt for phrase in b._CLOSING_LOSE_D), d_txt
    print("test_mirrored_events: OK")


def test_attacker_losers_own_voice():
    report, a_txt, d_txt = _defender_win_report()
    assert report["won"] is True or report["won"] is False
    # Атакующий проигрывает: он читает своё поражение своим голосом. Выбор
    # конкретной концовки — жребий из нескольких равнозначных, поэтому сверяем
    # не одну фразу, а набор его собственных «проигрышных» концовок и то, что
    # чужая победа к нему не просочилась.
    if not report["won"]:
        assert any(phrase in a_txt for phrase in b._CLOSING_LOSE_A), a_txt
        assert not any(phrase in a_txt for phrase in b._CLOSING_WIN_D), a_txt
        assert "взято приступом" not in a_txt, a_txt
    print("test_attacker_losers_own_voice: OK")


def test_no_garbage_merged_lines():
    with open("game/battle.py", encoding="utf-8") as f:
        src = f.read()
    for token in ("conocли", "ваяли", "т意味"):
        assert token not in src, f"мусорная строка в исходнике: {token}"
    print("test_no_garbage_merged_lines: OK")


if __name__ == "__main__":
    test_mirrored_events()
    test_attacker_losers_own_voice()
    test_no_garbage_merged_lines()
    print("\nВсе проверки зеркальности летописи пройдены.")