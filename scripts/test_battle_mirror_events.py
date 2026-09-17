# -*- coding: utf-8 -*-
"""Зеркальность отчёта: защитник и атакующий читают один бой по-разному.

Ключевая гарантия: события движка («Наш строй рассыпался», «Центр дрогнул»)
хранятся парой текстов (для атакующего / для защитника), поэтому победивший
защитник не читает чужую колокольню, а строка «Причина» говорит об одних и тех
же фактах его собственными словами: победитель видит «наш перевес», побеждённый
— «перевес врага».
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
                           chastokol_level=5, def_resources=None, siege_train=True,
                           march_kind="attack")
    return report, b.format_for_attacker(report, "Шчучыншчына", "Анастасия"), \
           b.format_for_defender(report, "Шчучыншчына")


def test_mirrored_events():
    report, a_txt, d_txt = _defender_win_report()
    # События хода — пара текстов, а не одна строка на обе стороны.
    for row in report["turns"]:
        assert "event_a" in row and "event_d" in row, row.keys()
    if report["won"]:
        # Защитник не читает чужое «наш строй рассыпается»: у него на то же
        # событие своя строка.
        bad_for_defender = "Наш строй начал рассыпаться под натиском неприятеля."
        assert bad_for_defender not in d_txt, d_txt
    # Причина исхода есть у обеих сторон, и она зеркальна: один и тот же
    # перевес для победителя — «наш», для побеждённого — «врага».
    assert "Причина:" in a_txt and "Причина:" in d_txt, (a_txt, d_txt)
    if "перевес врага" in a_txt:
        assert "наш перевес" in d_txt, d_txt
    if "наш перевес" in a_txt:
        assert "перевес врага" in d_txt, d_txt
    for mine, foe in (("наша рать дрогнула", "неприятель дрогнул"),
                      ("наш строй был прорван", "строй неприятеля был прорван")):
        if mine in a_txt:
            assert foe in d_txt, d_txt
        if mine in d_txt:
            assert foe in a_txt, a_txt
    print("test_mirrored_events: OK")


def test_attacker_losers_own_voice():
    report, a_txt, d_txt = _defender_win_report()
    if not report["won"]:
        # Атакующий проиграл: вердикт и причина — его собственные, чужая победа
        # к нему не просочилась.
        assert "завершился неудачей" in a_txt, a_txt
        assert "взято приступом" not in a_txt, a_txt
        assert "Защита городища" not in a_txt, a_txt
        # Проигравший читает свою беду своим голосом: либо его строй иссяк,
        # либо остался без переднего ряда, либо бой решил счёт (тогда перелома
        # не было вовсе, и причина говорит о счёте), либо на приступе никто
        # не дрогнул и дело решил перевес живого строя. Чужая победа к нему
        # не просочилась.
        assert ("наш строй иссяк" in a_txt or "наш передний строй смяли" in a_txt
                or "счётом потерь: наш строй сохранён хуже" in a_txt
                or "воинов в строю у нас не хватило" in a_txt), a_txt
    print("test_attacker_losers_own_voice: OK")


def test_event_log_quotes_the_readers_side():
    """События боя — из строк своего читателя, и каждое названо один раз.

    Кроме событий хода в списке стоят доблести рати («конница смяла вражеское
    крыло»): они тоже приходят из ходов, но из копилки доблестей своей стороны.
    """
    report, a_txt, d_txt = _defender_win_report()
    for side, text, key, deed_key in (("атакующий", a_txt, "event_a", "hero_a"),
                                      ("защитник", d_txt, "event_d", "hero_d")):
        events = [row.get(key) for row in report["turns"] if row.get(key)]
        if not events:
            continue
        own = {event for event in (row.get(key) for row in report["turns"]) if event}
        for row in report["turns"]:
            own |= set(row.get(deed_key) or ())
        listed = {line.split(" · ", 1)[1] for line in text.splitlines()
                  if line.strip().startswith("Ход ") and " · " in line}
        assert listed and listed <= own, (side, listed - own)
        assert len(listed) == len([ln for ln in text.splitlines()
                                   if ln.strip().startswith("Ход ")])
        # Чужих доблестей читатель не видит: это были чужие дела.
        foe_key = "hero_d" if deed_key == "hero_a" else "hero_a"
        foe = set()
        for row in report["turns"]:
            foe |= set(row.get(foe_key) or ())
        assert not (listed & (foe - own)), (side, listed & foe)
    print("test_event_log_quotes_the_readers_side: OK")


def test_no_garbage_merged_lines():
    with open("game/battle.py", encoding="utf-8") as f:
        src = f.read()
    for token in ("conocли", "ваяли", "т意味"):
        assert token not in src, f"мусорная строка в исходнике: {token}"
    print("test_no_garbage_merged_lines: OK")


if __name__ == "__main__":
    test_mirrored_events()
    test_attacker_losers_own_voice()
    test_event_log_quotes_the_readers_side()
    test_no_garbage_merged_lines()
    print("\nВсе проверки зеркальности отчёта пройдены.")
