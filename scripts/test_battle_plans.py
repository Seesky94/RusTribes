# -*- coding: utf-8 -*-
"""Замысел боя: выбор игрока до сечи меняет её ход.

1. Замысел назван в отчёте и в карточке боя — обеим сторонам, и только он.
2. Бой без замысла остаётся прежним: пустой или незнакомый замысел ничего
   не меняет и строки в карточке не оставляет.
3. «Натиском» рати сходятся скорее: чужой залп достаёт нас меньше, а сеча
   злее — своих теряем больше.
4. «Удар с фланга» ведёт в обход всю переднюю рать: пеших, всадников и птиц.
   Пешая рать с этим замыслом бьёт чужой строй крепче, чем без него, а центр
   у нас остаётся открытым — своего удара достаётся больше.
5. «Осадой» своих берут меньше, а обоз у стены работает старательнее.
6. Замысел едет с ратью: марш хранит его до самого боя, а на экране состава
   он называется своим именем — без пояснений.
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ["MY_RPG_SILENT"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import game.battle as b
from game import plans

CAVALRY = {"melee": 500, "ranged": 120, "cavalry": 400, "flying": 80}
FOOT = {"melee": 900}
HORSE = {"cavalry": 400}
FOE = {"melee": 700, "ranged": 200, "cavalry": 150, "flying": 20}


def _fight(atk, plan="", seeds=range(1, 13), foe=None, **kw):
    """Итог серии боёв: (наши потери, их потери, сколько сняли их залпы)."""
    cost = killed = shot = 0
    for seed in seeds:
        import random
        random.seed(seed)
        report = b.resolve_pvp(dict(atk), {}, dict(foe or FOE), 0,
                               march_kind="meet", field=True, plan=plan, **kw)
        cost += sum(report["losses_a"].values())
        killed += sum(report["losses_d"].values())
        shot += sum((report.get("ranged_d") or {}).values())
    return cost, killed, shot


def test_plan_is_told():
    """Замысел виден обеим сторонам — одной строкой, без объяснений."""
    report = b.resolve_pvp(dict(CAVALRY), {}, dict(FOE), 0, march_kind="meet",
                           field=True, plan="фланг")
    assert report["plan"] == "фланг", report.get("plan")
    mine = b.battle_card(report, True, "поле", "неприятель")
    his = b.battle_card(report, False, "поле", "неприятель")
    assert "⚔ Замысел боя: удар с фланга." in mine, mine
    assert "⚔ Замысел врага: удар с фланга." in his, his
    line = next(ln for ln in mine.splitlines() if "Замысел боя" in ln)
    assert "%" not in line and len(line) <= 60, line
    print("1. замысел назван обеим сторонам: {}".format(line))
    # Обычный бой и незнакомый замысел — без строки и без множителей.
    plain = b.resolve_pvp(dict(CAVALRY), {}, dict(FOE), 0, march_kind="meet",
                          field=True)
    assert plain["plan"] == "", plain.get("plan")
    assert "Замысел" not in b.battle_card(plain, True, "поле", "неприятель")
    odd = b.resolve_pvp(dict(CAVALRY), {}, dict(FOE), 0, march_kind="meet",
                        field=True, plan="кавалерийская атака")
    assert odd["plan"] == "", odd.get("plan")
    print("2. без замысла и с незнакомым словом — прежний бой: OK")


def test_onslaught_closes_faster():
    """«Натиском» меньше перестрелки и злее рубка — для обеих сторон."""
    base_cost, base_killed, base_shot = _fight(CAVALRY)
    cost, killed, shot = _fight(CAVALRY, "натиск")
    assert shot < base_shot, ("чужой залп не ослаб", shot, base_shot)
    assert cost > base_cost, ("своих потерь не прибавилось", cost, base_cost)
    assert killed > base_killed, ("чужой строй не поредел сильнее", killed, base_killed)
    print("3. натиск: чужой залп {} против {}, наши потери {} против {}: OK".format(
        shot, base_shot, cost, base_cost))


def test_flank_takes_the_whole_front():
    """«Удар с фланга» идёт в обход пешими, всадниками и птицами."""
    # Кто вообще считается в обходе: без замысла — конница и птицы,
    # с замыслом — ещё и пехота.
    assert b._flank_strength({"cavalry": 10, "flying": 5, "melee": 100}) == 15
    assert b._flank_strength({"cavalry": 10, "flying": 5, "melee": 100}, "фланг") == 115
    # Пешая рать: в обход идут пешие — чужой строй ломается крепче.
    plain_foot = _fight(FOOT)
    flank_foot = _fight(FOOT, "фланг")
    assert flank_foot[1] > plain_foot[1] * 1.3, ("пехота не пошла в обход",
                                                flank_foot, plain_foot)
    # Конная рать — тем же замыслом бьёт крылом, а центр у нас открыт:
    # своего удара тоже достаётся больше.
    plain_horse = _fight(HORSE)
    flank_horse = _fight(HORSE, "фланг")
    assert flank_horse[1] > plain_horse[1] * 1.3, ("конница не ударила",
                                                  flank_horse, plain_horse)
    assert flank_horse[0] > plain_horse[0], ("центра открыли, а платы нет",
                                            flank_horse, plain_horse)
    print("4. фланг: пешие — чужие потери {} против {}; конные — {} против {}: OK".format(
        flank_foot[1], plain_foot[1], flank_horse[1], plain_horse[1]))


def test_siege_spares_own():
    """«Осадой» своих теряем меньше, а обоз у стены работает старательнее."""
    # Без стрелков: тогда отличие одно — бережём людей.
    atk = {"melee": 700, "cavalry": 200}
    foe = {"melee": 600, "cavalry": 100}
    plain, _, _ = _fight(atk, "", foe=foe)
    siege, _, _ = _fight(atk, "осада", foe=foe)
    assert siege < plain, ("своих не сберегли", siege, plain)
    # Работа обоза по стене при замысле «осада» больше, чем без него.
    wall = {"train": True}
    plain_work = b._wall_train_mult(wall, {}, 0, 1.0, "")
    siege_work = b._wall_train_mult(wall, {}, 0, 1.0, "осада")
    assert siege_work > plain_work, (siege_work, plain_work)
    print("5. осада: свои потери {} против {}; работа обоза {:.2f} против {:.2f}: OK".format(
        siege, plain, siege_work, plain_work))


async def test_march_keeps_plan():
    """Замысел едет с ратью: марш хранит его до самой сечи."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_plans.db")
    await db.init_db()
    march = await db.start_march(991001, 10, 20, {"melee": 10}, 0, kind="attack",
                                 plan="осада")
    assert march["plan"] == "осада", march
    due = await db.finish_marches_due(10 ** 12)
    assert len(due) == 1 and due[0]["plan"] == "осада", due
    # Старый марш без замысла (и старая база) — пустая строка, а не падение.
    await db.start_march(991001, 11, 21, {"melee": 5}, 0, kind="attack")
    due = await db.finish_marches_due(10 ** 12)
    assert len(due) == 1 and due[0]["plan"] == "", due
    assert plans.key_of("осадой") == "осада"
    assert plans.key_of("ударом с фланга") == "фланг"
    assert plans.key_of("") == "" and plans.key_of(None) == ""
    print("6. марш везёт замысел до боя, старый марш — без него: OK")


class _Msg:
    """Заглушка сообщения: собирает текст ответа и подписи кнопок."""

    def __init__(self, vk=0, text=""):
        self.from_id = str(vk)
        self.text = text
        self.answers = []
        self.buttons = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        raw = kwargs.get("keyboard") or {}
        data = json.loads(raw) if isinstance(raw, str) else raw
        self.buttons.append([b["action"]["label"]
                             for row in data.get("buttons", []) for b in row])


async def _sql(query, params=()):
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(query, params)
        await conn.commit()


async def test_buttons_carry_plan():
    """Замысел выбирают на экране состава, и кнопка доводит его до марша."""
    import main as m
    from screens.attacks import show_attack_compose

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_plans_ui.db")
    await db.init_db()
    me, foe = 992001, 992002
    await db.create_player(me, "Воевода", "polyane")
    await db.set_coords(me, 50, 50)
    await db.set_army(me, {"melee": 30, "carrier": 10})
    await db.create_player(foe, "Сосед", "slovene", x=55, y=55)
    # Цель не под щитом молодого города: бьём взрослый город.
    await _sql("UPDATE players SET created_at = 0 WHERE vk_id = ?", (foe,))
    player = dict(await db.get_player(me))

    msg = _Msg(me)
    await show_attack_compose(msg, player, 55, 55, "attack")
    labels = set(msg.buttons[-1])
    for word in ("Натиском", "Ударом с фланга", "Осадой"):
        assert "⚔ {} 55 55".format(word) in labels, (word, labels)
    text = "\n".join(msg.answers)
    assert "Замысел боя:" in text, text
    for word in ("• Натиск", "• Удар с фланга", "• Осада"):
        assert word in text, text
    # Только названия: ни объяснений, ни чисел, ни процентов.
    assert "%" not in text and "—" not in text.split("Замысел боя:")[1], text
    print("7. экран состава предлагает три замысла — одними названиями: OK")

    # Кнопка -> команда -> поход: замысел едет с ратью.
    msg = _Msg(me, "⚔ Ударом с фланга 55 55")
    await m.route_message(msg)
    march = await db.get_march(me)
    assert march and march["plan"] == "фланг", march
    said = "\n".join(msg.answers)
    assert "Замысел боя: удар с фланга" in said, said
    print("8. кнопка «Ударом с фланга» уводит рать с замыслом: OK")

    # Состав текстом тоже несёт замысел — и с составом, и без него.
    await db.finish_marches_due(10 ** 12)
    await db.set_army(me, {"melee": 30, "carrier": 10})
    msg = _Msg(me, "поход 55 55 натиском пехота 10 обозники 2")
    await m.route_message(msg)
    march = await db.get_march(me)
    assert march and march["plan"] == "натиск", march
    assert march["army"] == {"melee": 10, "carrier": 2}, march
    print("9. «поход X Y натиском пехота 10»: замысел и состав вместе: OK")

    await db.finish_marches_due(10 ** 12)
    await db.set_army(me, {"melee": 30, "carrier": 10})
    msg = _Msg(me, "поход 55 55 осадой")
    await m.route_message(msg)
    march = await db.get_march(me)
    assert march and march["plan"] == "осада", march
    assert march["army"].get("melee") == 30, march
    print("10. «поход X Y осадой» без состава — всей ратью: OK")

    assert "«поход 55 55 натиском пехота 10 обозники 2»" in text, text
    print("11. экран состава подсказывает состав с замыслом: OK")


async def test_no_heroes_keeps_plan():
    """«Без витязей» не обходит выбор замысла: сначала замысел, потом выход."""
    import main as m

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_plans_noh.db")
    await db.init_db()
    me, foe = 993001, 993002
    await db.create_player(me, "Воевода", "polyane")
    await db.set_coords(me, 60, 60)
    await db.set_army(me, {"melee": 30, "carrier": 10})
    await db.create_player(foe, "Сосед", "slovene", x=65, y=65)
    await _sql("UPDATE players SET created_at = 0 WHERE vk_id = ?", (foe,))

    msg = _Msg(me, "⚔ Поход без витязей 65 65")
    await m.route_message(msg)
    assert not await db.get_march(me), "рать ушла без выбора замысла"
    labels = set(msg.buttons[-1])
    for word in ("Натиском", "Ударом с фланга", "Осадой"):
        assert "⚔ {} 65 65 без витязей".format(word) in labels, (word, labels)
    assert "Витязи останутся дома" in msg.answers[-1], msg.answers[-1]
    print("12. «Без витязей» спрашивает замысел отдельным экраном: OK")

    msg = _Msg(me, "⚔ Ударом с фланга 65 65 без витязей")
    await m.route_message(msg)
    march = await db.get_march(me)
    assert march and march["plan"] == "фланг", (march, msg.answers)
    assert march["army"].get("melee") == 30, march
    print("13. замысел с этого экрана доводит рать до похода: OK")


def main():
    test_plan_is_told()
    test_onslaught_closes_faster()
    test_flank_takes_the_whole_front()
    test_siege_spares_own()
    asyncio.run(test_march_keeps_plan())
    asyncio.run(test_buttons_carry_plan())
    # Экран выбора: три названия, без пояснений и чисел.
    lines = plans.lines()
    assert lines == ["  • Натиск", "  • Удар с фланга", "  • Осада"], lines
    asyncio.run(test_no_heroes_keeps_plan())
    print("14. экран выбора — одни названия: {}".format(" / ".join(l.strip() for l in lines)))
    print("\nТЕСТ «ЗАМЫСЕЛ БОЯ» ПРОЙДЕН")


main()
