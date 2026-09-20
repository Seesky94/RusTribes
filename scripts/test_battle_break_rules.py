# -*- coding: utf-8 -*-
"""Перелом боя без духа: рать уходит по тому, что видно в строю.

Скрытой воли рати в игре больше нет — игроки читали её как лишнюю механику,
которой и в бою-то не видно. Вместо неё осталось то, что стоит на карточке:
сколько строя уцелело и есть ли кому держать передний ряд. Проверки стерегут
каждое звено нового перелома:

* духа нет ни в движке, ни в балансе, ни в отчётах — и слово это в бой не
  возвращается;
* рать иссякла — в строю треть и меньше (ROUT_LOSS_SHARE);
* рать осталась без переднего ряда — уходит через FRONTLESS_ROUNDS ходов;
* разгром кончается раньше срока: чужой строй сохранился на ROUT_KEPT_LEAD
  лучше нашего, и рать оставляет поле целой (ROUT_KEPT_LEAD);
* витязь «Крепит строй» держит рать: без переднего ряда она не уходит;
* целая стена держит гарнизон, а приступ, не осиливший пролом, отходит сам;
* близкий бой решает счёт сохранённого строя, а не чей-то пункт выше.
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import game.balance as bal
import game.battle as b
from game.heroes import MECHANIC_RULES, hero_flags


def _field(atk, deff, seed=4, **kw):
    random.seed(seed)
    combat, support = b.split_army(dict(atk))
    return b.resolve_pvp(combat, support, dict(deff), 0, march_kind="attack",
                         field=True, **kw)


def _both_texts(report):
    """Что читают обе стороны: карточка боя и разбор к ней.

    Исход и причина перелома живут в карточке, а условия боя и распорядок
    ратей — в разборе за кнопкой: проверка смотрит за словами обоих.
    """
    return (b.battle_card(report, True, "Поле", "Князь"),
            b.battle_card(report, False, "Поле", "неприятель"),
            b.format_for_attacker(report, "Поле", "Князь"),
            b.format_for_defender(report, "Поле"))


def test_no_spirit_left():
    """Духа нет ни в движке, ни в балансе, ни в отчётах."""
    leftovers = [name for name in dir(bal) if "MORALE" in name or "HEROISM" in name]
    assert not leftovers, leftovers
    for name in ("_spend_morale", "_morale_floor", "_heroism", "_morale_meter",
                 "_morale_damage_mult", "_morale_cause_lines"):
        assert not hasattr(b, name), name
    for field in ("morale_a", "morale_d", "momentum", "initiative"):
        assert not hasattr(b.BattleState(), field), field
    report = _field({"melee": 600}, {"melee": 300}, seed=3)
    for text in _both_texts(report):
        assert "дух" not in text.lower(), text
        assert "Дух рати" not in text, text
    assert MECHANIC_RULES["spirit"][0] == "«Крепит строй»", MECHANIC_RULES["spirit"]
    print("1. Духа нет ни в движке, ни в балансе, ни в отчёте: OK")


def test_ranks_run_out():
    """Рать иссякла: в строю треть и меньше — и отчёт говорит это словом."""
    report = _field({"melee": 600, "cavalry": 200, "ranged": 300},
                    {"melee": 12, "ranged": 5, "cavalry": 3}, seed=1)
    assert report["won"] is True, report["won"]
    assert report["retreat_why_d"] == "иссяк", report["retreat_why_d"]
    assert report["keep_d"] <= 1 - bal.ROUT_LOSS_SHARE, report["keep_d"]
    assert report["retreat_round"] == 1, report["retreat_round"]
    text = b.battle_card(report, True, "Град", "Князь")
    assert "строй неприятеля иссяк на 1-м ходу" in text, text
    print("2. Строй иссяк — рать ушла, и причина названа словом: OK")


def test_frontless_rout():
    """Без переднего ряда держаться нечем: рать уходит через два хода.

    Строй держится на пехоте, коннице и птицах: одни стрелки стоят в поле
    без прикрытия. Считает это не отчёт, а движок — сам ход без переднего
    ряда, — и уходит такая рать через FRONTLESS_ROUNDS ходов.
    """
    report = _field({"ranged": 60}, {"melee": 500}, seed=4)
    assert report["retreat_why_a"] == "без строя", report["retreat_why_a"]
    assert report["rounds"] == bal.FRONTLESS_ROUNDS, report["rounds"]
    text = b.battle_card(report, True, "Поле", "Князь")
    assert "наш передний строй смяли на {}-м ходу".format(bal.FRONTLESS_ROUNDS) in text, text
    print("3. Рать без переднего строя уходит через два хода: OK")


def test_spirit_hero_holds_the_host():
    """«Крепит строй»: покуда витязь с ратью, передний ряд смятым не считается."""
    flags = hero_flags([{"code": "zareslav", "dead": False, "wounded_until": 0}])
    assert flags == {"spirit"}, flags
    assert not hero_flags([{"code": "zareslav", "dead": True, "wounded_until": 0}])
    plain = _field({"ranged": 60}, {"melee": 500}, seed=4)
    held = _field({"ranged": 60}, {"melee": 500}, seed=4, atk_hero_flags={"spirit"})
    assert plain["retreat_why_a"] == "без строя", plain["retreat_why_a"]
    assert held["retreat_why_a"] != "без строя", held["retreat_why_a"]
    assert held["rounds"] > plain["rounds"], (held["rounds"], plain["rounds"])
    # В живом бою механика названа в «условиях боя», а правила не пересказаны.
    text = b.format_for_attacker(held, "Поле", "Князь")
    assert "«Крепит строй»" in text, text
    assert "не уходит" not in text and "переднего строя" not in text, text
    print("4. Витязь крепит строй, и рать без переднего ряда не уходит: OK")


def test_crush_ends_before_the_last_round():
    """Разгром не идёт до последнего хода: рать видит разницу в рядах."""
    report = _field({"melee": 600}, {"melee": 60}, seed=4)
    assert report["retreat_why_d"] == "перелом", report["retreat_why_d"]
    assert report["rounds"] < b.MAX_ROUNDS, report["rounds"]
    assert report["keep_a"] - report["keep_d"] >= bal.ROUT_KEPT_LEAD, (
        report["keep_a"], report["keep_d"])
    # Победитель при разгроме почти не теряет: бой кончается, покуда чужая
    # рать ещё цела и уходит сама.
    assert report["keep_a"] > 0.9, report["keep_a"]
    text = b.battle_card(report, True, "Поле", "Князь")
    assert "на {}-м ходу строй неприятеля редел быстрее нашего".format(
        report["rounds"]) in text, text
    foe_text = b.battle_card(report, False, "Поле", "неприятель")
    assert "на {}-м ходу наш строй редел быстрее вражеского".format(
        report["rounds"]) in foe_text, foe_text
    # Прежняя формулировка читалась как приговор рати, а не как причина ухода:
    # числа уцелевших и так стоят строкой «⚔ Рать», и причина говорит о деле —
    # чей строй таял быстрее.
    assert "уцелел хуже чужого" not in text and "уцелел хуже чужого" not in foe_text
    print("5. Разгром кончается переломом, а не последним ходом: OK")


def test_wall_holds_the_garrison():
    """Целая стена держит гарнизон, а затянувшийся приступ рать прекращает сама.

    Стена взята VIII уровня, а не VI: после снятия осады у одиночного похода
    больше нет «каменной четверти» в работе сапёров, и средние стены рать
    с перевесом берёт (замер: 1100 против 600 ломают VI к 16-му ходу), а вот
    высокие по-прежнему держат — их берут обозом ратного сбора.
    """
    random.seed(4)
    combat, support = b.split_army({"melee": 900, "ranged": 200})
    report = b.resolve_pvp(combat, support, {"melee": 600}, 8, march_kind="attack")
    assert report["retreat_why_d"] is None, report["retreat_why_d"]
    assert report["retreat_why_a"] == "приступ", report["retreat_why_a"]
    assert report["rounds"] == bal.WALL_ASSAULT_PATIENCE, report["rounds"]
    assert report["won"] is False, report["won"]
    text = b.battle_card(report, True, "Берестье", "Князь")
    assert "приступ захлебнулся на {}-м ходу".format(report["rounds"]) in text, text
    # Гарнизон читает то же событие своим голосом и не видит слова про перелом.
    foe_text = b.battle_card(report, False, "Берестье", "неприятель")
    assert "наша рать иссякла" not in foe_text and "иссяк" not in foe_text, foe_text
    print("6. Стена держит гарнизон, приступ прекращается сам: OK")


def test_equal_hosts_go_by_the_score():
    """У равных ратей разрыв не растёт: исход решает счёт сохранённого строя."""
    for seed in range(4):
        report = _field({"melee": 600}, {"melee": 600}, seed=seed)
        assert report.get("decided_by_score"), seed
        assert report["rounds"] == b.MAX_ROUNDS, (seed, report["rounds"])
        assert report["retreat_why_a"] is None and report["retreat_why_d"] is None, seed
        text = b.battle_card(report, True, "Поле", "Князь")
        assert "никто не сломил соперника" in text, text
        assert "перелом" not in text, text
        # Исход не сдают за бросок монетки: слова «жребий» в отчёте нет.
        assert "жреби" not in text, text
    print("7. Равный бой идёт до конца и решается счётом: OK")


if __name__ == "__main__":
    test_no_spirit_left()
    test_ranks_run_out()
    test_frontless_rout()
    test_spirit_hero_holds_the_host()
    test_crush_ends_before_the_last_round()
    test_wall_holds_the_garrison()
    test_equal_hosts_go_by_the_score()
    print("\nПерелом боя без духа — проверки пройдены.")
