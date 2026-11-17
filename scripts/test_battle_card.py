# -*- coding: utf-8 -*-
"""Карточка боя — экран, который игрок читает вместо тридцати шести строк.

Проверяем договор между карточкой и разбором:

  * карточка коротка (перечни в ней столбиком, дают два десятка строк) и не
    рассказывает того, что игрок не решает: ни фаз, ни дистанций, ни расстановки;
  * при этом всё главное в ней есть — исход, причина, силы, стена, работа
    лучников, строй, потери, добыча и итог;
  * ни один факт не потерян: подробный разбор за кнопкой остался прежним;
  * одни и те же слова у сторон, читающих один бой со своей колокольни:
    победитель видит «наш перевес», побеждённый — «перевес врага»;
  * причина называет работу залпов — долей словами, а не парой чисел;
  * карточка собирается для всех сражений — города, поля, Архикургана и
    города, сданного без боя.
"""
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.battle as b
from game.battle import battle_card, format_for_attacker, format_for_defender

MIRROR = {"melee": 700, "ranged": 260, "cavalry": 200, "flying": 60,
          "carrier": 300, "healer": 30, "caster": 15}
# Что в карточке не должно появляться ни в каком виде: это язык разбора.
FORBIDDEN = ("Сеча по фазам", "Ход 1", "дух", "кл.", "Расстановка", "Дух рати",
             "Условия боя", "размен крови", "Воины:")


def _report(seed=1, kind="attack", level=4, train=False, atk_mult=1.0, field=False):
    random.seed(seed)
    atk = {code: int(count * atk_mult) for code, count in MIRROR.items()}
    combat, support = b.split_army(atk)
    return b.resolve_pvp(combat, support, dict(MIRROR), level, march_kind=kind,
                         siege_train=train, field=field, place=(10, 20))


def _lines(card):
    return [ln for ln in card.splitlines() if ln.strip()]


def _block(text, head):
    """Строка-заголовок и её столбик: продолжения идут с отступом в два знака."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    for i, line in enumerate(lines):
        if not line.startswith(head):
            continue
        out = [line]
        for nxt in lines[i + 1:]:
            if not nxt.startswith("  "):
                break
            out.append(nxt)
        return out
    return []


def test_card_is_a_screen_not_a_chronicle():
    report = _report(seed=3, kind="rally", train=True)
    card = battle_card(report, True, "Коноха", "Авернон")
    full = format_for_attacker(report, "Коноха", "Авернон")
    lines = _lines(card)
    # Карточка — не больше двух десятков строк.
    # Перечни в ней стоят столбиком — по роду на строку, — поэтому строк
    # больше прежнего, зато каждая читается с телефона без переносов
    # (до этого четыре рода в строке уезжали вправо и переносились).
    assert len(lines) <= 24, card
    # Разбор длиннее прежнего на столбик залпов (по пункту на дело), но
    # карточку он по-прежнему не пересказывает, а только дополняет её.
    assert len(_lines(full)) <= 22, full
    for word in FORBIDDEN:
        assert word not in card, (word, card)
    # Всё, ради чего карточку читают, на месте: исход, причина, силы, стена,
    # строй цветными клетками, свои и чужие потери, уцелевшие. Работы стрел
    # отдельной строкой нет — она в разборе, долей убыли того строя, который
    # проредили стрелы.
    assert lines[0].startswith("⚔") or lines[0].startswith("🛡"), card
    assert lines[1].startswith("Причина:"), card
    assert "Наши силы:" in card, card
    assert "🏰 Стена" in card, card
    assert "🏹 Лучники" not in card, card
    # Рати — каждая своей строкой: двумя столбцами они уезжали вправо и на
    # телефоне читались кашей.
    ranks = _block(card, "⚔ Рать:")
    assert len(ranks) == 3, ranks
    assert ranks[0] == "⚔ Рать:" and ranks[1].startswith("  • наш"), ranks
    for row in ranks[1:]:
        assert any(cell in row for cell in ("🟩", "🟨", "🟧", "🟥")), ranks
    assert "█" not in card and "░" not in card, card
    assert "⚔ Потери:" in card or "💚" in card, card
    assert "⚔ Итог: рать уцелела на" in card, card
    # Подробности никуда не делись — они в разборе, и разбор короток: это
    # дополнение к карточке, а не второй экран о том же самом.
    assert "Расстановка рати" in full, full
    for gone in ("Сеча по фазам", "События боя", "Ход 1", "⚔ Потери:"):
        assert gone not in full, (gone, full)
    print("1. карточка коротка, а разбор остался дополнением к ней: OK")


def test_field_battle_has_no_siege_words():
    report = _report(seed=5, field=True, kind="meet", level=0)
    card = battle_card(report, True, "поле у (10,20)", "неприятель")
    assert "Встречный бой" in card.splitlines()[0], card
    # Где сошлись — в первой строке: карточка коротка, и координат в ней больше
    # нет нигде, а без них бой не найти.
    assert "у (10,20)" in card.splitlines()[0], card
    for word in ("Стена", "городище", "приступ", "пролом", "вал"):
        assert word not in card, (word, card)
    # В поле у стороны нет обороны города — она читает про рать врага.
    assert "рать врага" in card or "вражеская рать" in card, card
    print("2. полевой бой читается полем, без осадных слов: OK")


def test_card_mirrors_for_two_sides():
    report = _report(seed=7, kind="rally", level=2, train=True, atk_mult=1.5)
    assert report["won"], "для зеркала нужен взятый город"
    mine = battle_card(report, True, "Коноха", "Авернон")
    his = battle_card(report, False, "Коноха", "неприятель")
    # Свой вердикт у каждой стороны: штурмующий взял город, оборона его сдала.
    assert mine.splitlines()[0].startswith("⚔ Городище"), mine
    assert his.splitlines()[0].startswith("🛡 Защита городища"), his
    # Про перевес каждая сторона читает про себя: наш — «наш перевес»,
    # чужой — «перевес врага».
    assert "наш перевес" in mine, mine
    assert "перевес врага" in his, his
    # Строй — одни и те же числа с обеих колоколен: то, что у нас «наш»,
    # у врага «вражий». Разойдись они — и две вести об одном бое читались бы
    # как два разных сражения.
    import re
    my_ranks = _lines(mine)[_lines(mine).index("⚔ Рать:") + 1]
    m = re.search(r"наш (\d+) из (\d+)", my_ranks)
    assert m, mine
    assert "вражий {} из {}".format(m.group(1), m.group(2)) in his, (m.groups(), his)
    assert format_for_defender(report, "Коноха").splitlines()[0] in his, his
    print("3. карточка зеркальна: обе стороны читают свой бой: OK")


def test_undefended_city_and_no_battle():
    random.seed(11)
    report = b.resolve_pvp({"melee": 300}, {}, {}, 0, march_kind="attack")
    assert report["won"] and not report["turns"], report.get("rounds")
    card = battle_card(report, True, "Пустошь", "неприятель")
    lines = _lines(card)
    assert len(lines) <= 4, card
    assert "Пустошь" in card, card
    # Ни причины, ни потерь: боя не было — и придумывать нечего.
    assert not any(ln.startswith("Причина:") for ln in lines), card
    assert "⚔ Рать:" not in card and "⚔ Потери" not in card, card
    print("4. город без защитников: короткая весть без выдуманного боя: OK")


def test_archkurgan_card():
    report = {"objective": "arch", "won": True, "power_a": 9000, "power_d": 4000,
              "losses_a": {"melee": 120, "carrier": 30}, "saved_a": {"melee": 40},
              "army_a_total": 3000}
    card = battle_card(report, True, "Архикурган", "орда")
    assert card.splitlines()[0].startswith("⚔ Архикурган взят"), card
    assert "орда" in card, card
    assert "оборона врага" not in card, card
    assert "⚔ Итог: рать уцелела на" in card, card
    loss = battle_card(dict(report, won=False), True, "Архикурган", "орда")
    assert "Архикурган устоял" in loss, loss
    print("5. орда: у Архикургана свой вердикт и своя подпись сил: OK")


def test_no_counter_table_anywhere():
    """Таблицы перевесов рода над родом в игре больше нет — и в карточке тоже."""
    import game.balance as balance
    assert not hasattr(balance, "COUNTERS"), "таблица счётчиков вернулась"
    report = _report(seed=13, kind="attack", level=3)
    card = battle_card(report, True, "Коноха", "Авернон")
    for word in ("Род против рода", "Сильна против", "Уязвима к", "+20%", "+25%"):
        assert word not in card, (word, card)
    print("6. счётчиков родов нет ни в балансе, ни в карточке: OK")


def test_insurance_does_not_kill_the_winner():
    """Бой без крови: страховка не может выкосить сторону, которой отдали поле.

    Дуэль один на один за тридцать ходов не может никого ранить — потери
    назначает страховка. Доля считалась от строя, и у рати из одного воина она
    округлялась до него самого: победитель терял **всю** рать, а карточка
    писала «поле осталось за нами» рядом с «рать уцелела на 0%» и показывала
    полный строй полосой — три числа об одном бое спорили друг с другом.
    """
    insured = 0
    for seed in range(1, 9):
        random.seed(seed)
        report = b.resolve_pvp({"melee": 1}, {}, {"melee": 1}, 0, field=True,
                               march_kind="meet", place=(12, 30))
        if not report.get("insurance"):
            continue
        insured += 1
        won = report["won"]
        win_loss = report["losses_a"] if won else report["losses_d"]
        lose_loss = report["losses_d"] if won else report["losses_a"]
        # Поле осталось за целой ратью: один воин в строю — и ни один не
        # потерян. Выбита только та сторона, что отступила.
        assert not sum(win_loss.values()), (won, report["losses_a"], report["losses_d"])
        assert sum(lose_loss.values()) <= 1, (won, report["losses_a"], report["losses_d"])
        live = b._live_counts(report)
        assert (live[0] if won else live[1]) >= 1, (live, report["losses_a"], report["losses_d"])
        mine = battle_card(report, True, "поле у (12,30)", "неприятель")
        his = battle_card(report, False, "поле у (12,30)", "неприятель")
        winner = mine if won else his
        loser = his if won else mine
        assert "наш 1 из 1" in winner and "уцелела на 100%" in winner, winner
        assert "наш 0 из" not in winner and "уцелела на 0%" not in winner, winner
        if sum(lose_loss.values()):
            assert "наш 0 из 1" in loser and "уцелела на 0%" in loser, loser
        else:
            # Раскатка никого не взяла — обе рати разошлись целыми, и карточка
            # про это не сочиняет.
            assert "уцелела на 100%" in loser and "наш 1 из 1" in loser, loser
    assert insured, "ни один прогон не дошёл до страховки — проверять нечего"
    print("7. страховка не убивает победителя: карточка и итог сходятся: OK")


def test_slaves_line_reads_clean():
    """Полон в карточке: число и верный падеж, без двоеточия.

    Число полона ставит сам поход (game/resolve.py), а не движок сечи, поэтому
    в вычитке отчётов строка не появлялась вовсе — и её двойной пробел
    («уведено:  96») жил незамеченным до первого живого сообщения. Двоеточие
    ушло вместе с ним: «уведено 96 жителей» читается как дело, а не как
    подпись поля. Малый полон проверяется отдельно — там падеж меняется.
    """
    report = _report(seed=5, kind="slaves", level=2, train=True)
    report["slaves"] = 96
    report["slave_gold"] = 1152
    for attacker in (True, False):
        card = battle_card(report, attacker, "Коноха", "Авернон")
        line = next((ln for ln in card.splitlines() if "В полон" in ln), None)
        assert line, card
        verb = "уведено" if attacker else "угнано"
        assert "{} 96 жителей".format(verb) in line, line
    # 1 житель · 3 жителя · 11 жителей · 21 житель — не «1 жителей».
    for n, word in ((1, "житель"), (3, "жителя"), (11, "жителей"),
                    (21, "житель")):
        report["slaves"] = n
        card = battle_card(report, True, "Коноха", "Авернон")
        line = next((ln for ln in card.splitlines() if "В полон" in ln), None)
        assert "уведено {} {}".format(n, word) in line, line
    print("8. полон в карточке: одно число и верный падеж: OK")


def _enemy_block(text):
    """Строки про потери врага — с продолжениями перечня."""
    return _block(text, "⚔ Потери врага:")


def test_enemy_losses_are_told():
    """Потери врага — и в карточке, и в разборе, у обеих сторон, в каждом бою.

    Раньше о чужом убытке отчёт молчал: игрок видел свою цену боя и цветной
    строй врага, а сколько тот потерял — считал сам по клеткам.
    """
    scenes = ({"kind": "attack", "train": True, "level": 4},
              {"kind": "meet", "field": True, "level": 0},
              {"kind": "camp", "field": True, "level": 0})
    seen = 0
    for scene in scenes:
        report = _report(seed=11, **scene)
        for attacker in (True, False):
            mine = report.get("losses_a" if attacker else "losses_d") or {}
            foe = report.get("losses_d" if attacker else "losses_a") or {}
            card = battle_card(report, attacker, "Коноха", "Авернон")
            full = (format_for_attacker(report, "Коноха", "Авернон") if attacker
                    else format_for_defender(report, "Коноха"))
            block = _enemy_block(card)
            # Чужие потери — в карточке; разбор её не повторяет.
            assert not _enemy_block(full), full
            if not sum(foe.values()):
                # Враг никого не потерял — и строки о нём нет: ноль не счёт.
                assert not block, (block, card)
                continue
            assert block, card
            told = sum(int(n) for n in re.findall(r"−(\d+)", " ".join(block)))
            assert told == sum(foe.values()), (told, foe, block)
            # И это вправду чужие потери: своих чисел в строке нет.
            assert told != sum(mine.values()) or sum(mine.values()) == 0, (block, mine)
            seen += 1
    assert seen, "ни одного боя с чужими потерями — проверять нечего"
    print("9. потери врага названы в карточке: OK")


def test_one_measure_for_one_army():
    """Об одной рати — один счёт: «⚔ Рать» и «⚔ Итог» не могут расходиться.

    Раньше в карточке стояли две меры сразу: строй считался по боевым родам
    и по последнему ходу боя (там раненые ещё числились потерями), а «Итог» —
    по всей рати и только по погибшим. В малом бою выходило «в строю 7 из 10»
    рядом с «уцелела на 91%» — и оба числа были правдой о разном.
    """
    scenes = ({"kind": "attack", "train": True, "level": 4},
              {"kind": "meet", "field": True, "level": 0},
              {"kind": "rally", "train": True, "level": 2, "atk_mult": 1.5},
              {"kind": "camp", "field": True, "level": 0})
    seen = 0
    for scene in scenes:
        report = _report(seed=13, **scene)
        for attacker in (True, False):
            card = battle_card(report, attacker, "Коноха", "Авернон")
            ranks = _block(card, "⚔ Рать:")
            total = report.get("army_a_total" if attacker else "army_d_total")
            if not (ranks and total):
                continue
            seen += 1
            left, all_ = (int(n) for n in re.search(r"наш (\d+) из (\d+)", ranks[1]).groups())
            losses = report.get("losses_a" if attacker else "losses_d") or {}
            assert all_ == total, (ranks, total)
            assert left == max(0, total - sum(losses.values())), (ranks, losses)
            # «Итог» говорит про ту же рать и тем же счётом — только долей,
            # и без повтора чисел.
            итог = next(ln for ln in card.splitlines() if ln.startswith("⚔ Итог"))
            pct = int(re.search(r"уцелела на (\d+)%", итог).group(1))
            assert pct == round(left * 100 / all_), (итог, ranks)
            assert "(" not in итог, итог
    assert seen, "ни одной карточки с числом рати — проверять нечего"
    print("10. рать и итог считаются одной мерой: OK")


def test_reason_names_the_shooting():
    """«Причина» говорит, если залпы снесли больше половины чьих-то потерь.

    Игрок видел свой счёт потерь и не знал, что большую часть сняли стрелы:
    свалка выглядела единственным, что решает бой. Довод считается по журналу
    боя (убитые залпом уже входят в потери), а произносится долей — точные
    числа стоят в «Разборе боя», в карточке они только мешают читать.
    """
    report = _report(seed=17, kind="attack", level=3, train=True)
    seen = 0
    for attacker in (True, False):
        card = battle_card(report, attacker, "Коноха", "Авернон")
        reason = " ".join(_block(card, "Причина:"))
        assert reason, card
        my_side, foe_side = ("a", "d") if attacker else ("d", "a")
        mine_won = report["won"] if attacker else not report["won"]
        # Залпы победителя по потерям проигравшего.
        shooter, victim = (foe_side, my_side) if mine_won else (my_side, foe_side)
        shots = sum((report.get("ranged_" + shooter) or {}).values())
        lost = sum((report.get("losses_" + victim) or {}).values())
        if lost and shots and shots <= lost and shots >= lost / 2:
            seen += 1
            phrase = ("наши залпы снесли свыше половины их потерь" if mine_won
                      else "их залпы снесли свыше половины наших потерь")
            assert phrase in reason, reason
            # Доля — словами: ни процентов, ни самих чисел залпов в карточке.
            assert "%" not in reason, reason
            assert str(shots) not in reason, (shots, reason)
        else:
            assert "залпы снесли" not in reason, reason
    assert seen, "ни одного боя, где залпы решали, — проверять нечего"
    # Мало стрелков: залпы ничего не решили — и «причина» о них молчит.
    thin = {"melee": 900, "cavalry": 400, "ranged": 5, "flying": 2}
    for seed in (3, 8):
        random.seed(seed)
        combat, support = b.split_army(dict(thin))
        quiet = b.resolve_pvp(combat, support, dict(thin), 0, march_kind="meet",
                              field=True, place=(4, 9))
        card = battle_card(quiet, True, "поле у (4,9)", "неприятель")
        assert "залпы снесли" not in card, card
    print("12. причина называет залпы, когда они снесли больше половины потерь: OK")


def test_squares_grow_with_the_ranks():
    """Цветные клетки — одна мера от начала боя: чем больше уцелело, тем зеленее.

    Полосы «▓▓░░» в игре больше нет: игрок читает строй клетками, и цвет
    считает ту же долю, что стоит рядом числом.
    """
    assert b._squares(1.0) == "🟩🟩🟩🟩🟩", b._squares(1.0)
    # От строя осталась пятая часть — одна красная клетка и пустота: не круг
    # спасений, а то, что осталось от рати.
    assert b._squares(0.2) == "🟥⬜⬜⬜⬜", b._squares(0.2)
    assert len(b._squares(0.5)) == 5, b._squares(0.5)
    greens = [b._squares(share).count("🟩") for share in (1.0, 0.75, 0.5, 0.25, 0.0)]
    assert greens == sorted(greens, reverse=True), greens
    print("11. клетки строя считают ту же долю, что и числа: OK")


if __name__ == "__main__":
    test_card_is_a_screen_not_a_chronicle()
    test_field_battle_has_no_siege_words()
    test_card_mirrors_for_two_sides()
    test_undefended_city_and_no_battle()
    test_archkurgan_card()
    test_no_counter_table_anywhere()
    test_insurance_does_not_kill_the_winner()
    test_slaves_line_reads_clean()
    test_enemy_losses_are_told()
    test_one_measure_for_one_army()
    test_reason_names_the_shooting()
    test_squares_grow_with_the_ranks()
    print("Все проверки карточки боя прошли.")
