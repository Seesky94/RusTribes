# -*- coding: utf-8 -*-
"""Разгром и бегство: обе стороны описывают свой исход.

Три гарантии:
1. Атакующий, разбивший гарнизон, читает победу («взято приступом»), а защитник —
   своё поражение; ни одна сторона не получает чужую колокольню в летопись (погоня
   при этом идёт хвостом строки «Итог», а не отдельным известием).
2. Атакующий, чей строй иссяк и рать оставила поле, ПРОИГРЫВАЕТ даже если его
   обоз числом больше (раньше «won» считался по остатку войск, включая обоз).
3. Преследование и потери залпов до сближения (стрелки, наёмники) зеркальны
   и учитываются полностью: наёмники гибнут все, а не «пропадают» из летописи.
"""
import random
import sys

sys.path.insert(0, ".")
import game.battle as b

# 1) Разгром: атакующий сокрушает гарнизон за несколько ходов.
ATK_ROUT = {"melee": 600, "cavalry": 220, "ranged": 300}
SUP_ROUT = {"carrier": 250, "healer": 40, "caster": 25}
DEF_ROUT = {"melee": 150, "cavalry": 50, "ranged": 70, "healer": 15,
            "caster": 8, "carrier": 120}

# 2) Бегство: атакующий слабее, его рать дрогнула и бежала с поля.
# Обе стороны меряются одной боевой шкалой (живучесть боевых родов), а
# поддержка (обоз, лекари, жрецы) в бой не идёт ни у кого — поэтому перевес
# обороны задаётся именно строем, а не обозом в тылу.
ATK_FLEE = {"melee": 140, "cavalry": 50, "ranged": 30, "mercenary": 30}
SUP_FLEE = {"carrier": 150, "healer": 20, "caster": 10}
DEF_FLEE = {"melee": 200, "cavalry": 80, "ranged": 80, "healer": 8,
            "caster": 5, "carrier": 100}


def report_of(atk, sup, df, seed=None):
    if seed is not None:
        random.seed(seed)
    return b.resolve_pvp(atk_combat=atk, atk_support=sup, def_army=df,
                         chastokol_level=2, def_resources={"gold": 5000, "grain": 3000},
                         march_kind="attack")


def _fight(seed, atk, sup, df):
    """Бой и то, что читает каждая сторона: карточка с исходом, причиной
    и потерями — всё это с переездом из отчёта живёт именно в ней."""
    report = report_of(atk, sup, df, seed=seed)
    return (report, b.battle_card(report, True, "Берестье", "Ратибор"),
            b.battle_card(report, False, "Берестье", "неприятель"))


def test_rout_attacker_win_reads_as_victory():
    report, a_txt, d_txt = _fight(7, ATK_ROUT, SUP_ROUT, DEF_ROUT)
    assert report["won"] is True, report["won"]
    assert report["rounds"] >= 2, f"разгром должен занять несколько ходов, а не 1: {report['rounds']}"
    # Атакующий: победа, свой строй не рушится, чужая колокольня не просачивается.
    assert "взято приступом" in a_txt, a_txt
    for foe_phrase in ("Оборона трещит", "Стены дрогнули", "Ворота под натиском",
                       "Наш строй начал рассыпаться"):
        assert foe_phrase not in a_txt, foe_phrase
    # Защитник: поражение своим голосом, без «взято приступом» и без чужого текста.
    assert "взято приступом" not in d_txt, d_txt
    assert "Защита городища" in d_txt, d_txt
    assert "Центр неприятеля дрогнул" not in d_txt, d_txt
    # Голос обороны: бой читается как защита городища, а не как полевая сеча.
    assert "Защита городища «Берестье»" in d_txt, d_txt
    assert "🏰 Стена ур. 2" in d_txt, d_txt
    assert "поле осталось за" not in d_txt.lower(), d_txt
    assert "Причина:" in d_txt, d_txt
    print("test_rout_attacker_win_reads_as_victory: OK")


def test_fleeing_attacker_loses_despite_carrier_majority():
    report, a_txt, d_txt = _fight(9, ATK_FLEE, SUP_FLEE, DEF_FLEE)
    assert report["won"] is False, f"бежавшая рать не может «выиграть»: {report['won']}"
    assert "завершился неудачей" in a_txt, a_txt
    assert "взято приступом" not in a_txt, a_txt
    # Атакующий читает своё поражение, защитник — свою победу.
    # Точные формулировки зависят от хода боя (строй может иссякнуть, а может
    # остаться без переднего ряда), поэтому проверяем голос отчёта, а не фразу:
    # причина говорит его словами — что ушёл именно он, а не неприятель.
    mine_lost = ("наш строй иссяк" in a_txt or "наш передний строй смяли" in a_txt
                 or "наш строй редел быстрее" in a_txt)
    assert mine_lost, a_txt
    assert "строй неприятеля иссяк" not in a_txt, a_txt
    assert "строй неприятеля редел быстрее" not in a_txt, a_txt
    assert "Причина:" in a_txt, a_txt
    # Чужих победных строк атакующий не видит.
    assert "взято приступом" not in a_txt, a_txt
    assert "Защита городища" not in a_txt, a_txt
    # Оборона читает тот же перелом своей колокольни.
    assert "Защита городища «Берестье» устояла" in d_txt, d_txt
    assert ("строй неприятеля иссяк" in d_txt or "передний строй неприятеля смяли" in d_txt
            or "строй неприятеля редел быстрее" in d_txt), d_txt
    print("test_fleeing_attacker_loses_despite_carrier_majority: OK")


def test_pursuit_mirrored_by_winner():
    # В движке погоню ведёт только победитель; реалистичный случай — бегство
    # атакующего: его преследует конница защитника.
    _, a_lose, d_win = _fight(9, ATK_FLEE, SUP_FLEE, DEF_FLEE)  # защитник победил
    assert report_of(ATK_FLEE, SUP_FLEE, DEF_FLEE, seed=9)["pursuit"] is True
    # Погоня — хвост итоговой строки, а не отдельное известие: концовка у
    # отчёта одна, а преследует всегда победитель.
    assert "вражеская конница бросилась в погоню" in a_lose, a_lose
    assert "наша конница бросилась в погоню" in d_win, d_win
    for text in (a_lose, d_win):
        line = next(ln for ln in text.splitlines() if ln.startswith("⚔ Итог:"))
        assert "конница" in line, line
        assert not [ln for ln in text.splitlines() if ln.startswith("🏇")], text
        # Погоня — хвост итога в карточке; в разборе она названа своим тактом
        # и своим словом, а не повторяет ту же формулировку дважды.
        full = b.format_for_attacker(report_of(ATK_FLEE, SUP_FLEE, DEF_FLEE, seed=9),
                                     "Берестье", "Ратибор")
        assert "бросилась в погоню" not in full, full
        assert "🐎 Погоня:" in full, full
    print("test_pursuit_mirrored_by_winner: OK")


def test_mercenaries_fully_accounted_in_losses():
    report, a_txt, d_txt = _fight(9, ATK_FLEE, SUP_FLEE, DEF_FLEE)
    assert report["losses_a"].get("mercenary", 0) == 30, report["losses_a"]
    assert "наёмники −30" in a_txt, a_txt
    print("test_mercenaries_fully_accounted_in_losses: OK")


def test_carrier_only_defender_ends_quickly():
    # Оборона без боевых родов (один обоз) не может тянуть бой десятками ходов.
    report, a_txt, d_txt = _fight(1, {"melee": 320, "cavalry": 120, "ranged": 180, "mercenary": 60},
                                  {"carrier": 200, "healer": 30, "caster": 20},
                                  {"melee": 25, "cavalry": 8, "ranged": 10, "carrier": 12})
    assert report["won"] is True, report["won"]
    assert report["rounds"] <= 3, f"бой с гарнизоном без бойцов не должен тянуться: {report['rounds']}"
    print("test_carrier_only_defender_ends_quickly: OK")


if __name__ == "__main__":
    test_rout_attacker_win_reads_as_victory()
    test_fleeing_attacker_loses_despite_carrier_majority()
    test_pursuit_mirrored_by_winner()
    test_mercenaries_fully_accounted_in_losses()
    test_carrier_only_defender_ends_quickly()
    print("\nВсе проверки разгрома и зеркальности пройдены.")
