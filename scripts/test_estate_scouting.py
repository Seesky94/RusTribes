# -*- coding: utf-8 -*-
"""Разведка владения: птицы приносят хозяина и что стоит в гарнизоне.

Владение защищает только гарнизон, поэтому дозор говорит о нём: чьё владение,
сколько в нём воинов и каких родов — живой оценкой, без точных чисел и без
кодов родов. У ничейного владения хозяина нет, и дозор так и говорит.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
from screens.estates import handle_estate_card
from screens.expeditions import build_scout_report, try_scout

SCOUT, OWNER, VIEWER, NEWBIE = 991001, 991002, 991003, 991004
HOLD = 7 * 86400


async def sql(query, params=()):
    """Правка базы напрямую: иначе не подкрутить возраст доклада."""
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(query, params)
        await conn.commit()


class _Msg:
    """Заглушка сообщения: собирает ответы и подписи кнопок."""

    def __init__(self):
        self.answers = []
        self.buttons = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        raw = kwargs.get("keyboard") or {}
        data = json.loads(raw) if isinstance(raw, str) else raw
        self.buttons.append([b["action"]["label"]
                             for row in data.get("buttons", []) for b in row])


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_estate_scouting.db")
    await db.init_db()
    await db.create_player(SCOUT, "Дозорный", "polyane")
    await db.set_coords(SCOUT, 50, 50)
    await db.create_player(OWNER, "Сосед", "polyane")
    await db.set_coords(OWNER, 60, 60)
    await db.add_army(SCOUT, "flying", 1)

    end = int(time.time()) + HOLD
    # Чужое владение с гарнизоном, своё владение и ничейная насыпь.
    await db.add_estate(OWNER, "vyrubka", 1, 55, 55, end)
    await db.add_garrison(OWNER, 55, 55, {"melee": 300, "cavalry": 40})
    await db.add_estate(SCOUT, "kop", 1, 52, 52, end)
    await db.create_wild_estate(70, 70, "pastbische", 2, end)

    # 1. Птицы летят на владение — как и на любую другую клетку.
    msg = _Msg()
    player = dict(await db.get_player(SCOUT))
    await try_scout(msg, player, 55, 55)
    assert msg.answers and "Птицы взлетели" in msg.answers[0], msg.answers
    print("1. разведку можно послать на владение: OK")

    # 2. Доклад называет хозяина и гарнизон — живой оценкой, по-русски.
    report = await build_scout_report(SCOUT, 55, 55)
    assert "Владение «Вырубка»" in report, report
    assert "«Сосед»" in report, report
    assert "Гарнизон" in report and "пехотин" in report and "всадник" in report, report
    for eng in ("melee", "cavalry", "ranged", "carrier"):
        assert eng not in report, report
    print("2. доклад: хозяин и гарнизон на глаз:\n{}".format(report))

    # 3. Своё владение дозор узнаёт своим.
    own = await build_scout_report(SCOUT, 52, 52)
    assert "Владение «Копи»" in own and "Хозяин: ты" in own, own
    print("3. своё владение подписано «ты»: OK")

    # 4. Ничейное: хозяина нет, держит его дикая ватага.
    wild = await build_scout_report(SCOUT, 70, 70)
    assert "Хозяина нет" in wild and "ватага" in wild, wild
    assert "Гарнизон" not in wild, wild
    print("4. ничейное владение: хозяина нет, ватага словом: OK")

    # 5. В карточке чужого владения есть ход «Разведка», в своей — нет.
    card = _Msg()
    await handle_estate_card(card, player, 55, 55)
    assert "👁 Разведка 55 55" in card.buttons[-1], card.buttons[-1]
    own_card = _Msg()
    await handle_estate_card(own_card, player, 52, 52)
    assert not any("Разведка" in label for label in own_card.buttons[-1]), \
        own_card.buttons[-1]
    print("5. в карточке чужого владения есть «Разведка»: OK")

    # 6. Доклад помнится: карточка владения называет хозяина, а до дозора
    #    чужой игрок безлик.
    await db.create_player(VIEWER, "Гонец", "polyane")
    await db.set_coords(VIEWER, 61, 61)
    viewer = dict(await db.get_player(VIEWER))
    blind = _Msg()
    await handle_estate_card(blind, viewer, 55, 55)
    assert "👑 Владелец: другой игрок" in blind.answers[-1], blind.answers[-1]
    await build_scout_report(VIEWER, 55, 55)
    seen = _Msg()
    await handle_estate_card(seen, viewer, 55, 55)
    assert "👑 Владелец: «Сосед» из «Новое городище» · дозор только что" in seen.answers[-1], \
        seen.answers[-1]
    print("6. карточка называет хозяина из доклада: OK")

    # 7. Доклад стареет: срок стоит рядом с именем, а не прячется.
    await sql(
        "UPDATE intel_notes SET seen_at = seen_at - 7200"
        " WHERE vk_id = ? AND x = ? AND y = ?", (VIEWER, 55, 55))
    old = _Msg()
    await handle_estate_card(old, viewer, 55, 55)
    assert "· дозор 2 ч назад" in old.answers[-1], old.answers[-1]
    # Срок без пустых частей: «2 ч», а не «2 ч 0 мин».
    assert "0 мин" not in old.answers[-1], old.answers[-1]
    print("7. у старого доклада виден срок без пустых частей: OK")

    # 8. Владение сменило хозяина — старая запись не выдаётся за правду.
    await db.create_player(NEWBIE, "Новик", "polyane")
    await db.set_coords(NEWBIE, 62, 62)
    await sql("UPDATE estates SET vk_id = ? WHERE x = ? AND y = ?",
              (NEWBIE, 55, 55))
    moved = _Msg()
    await handle_estate_card(moved, viewer, 55, 55)
    assert "👑 Владелец: сменился после дозора" in moved.answers[-1], \
        moved.answers[-1]
    print("8. смена хозяина видна: OK")

    print("ТЕСТ «РАЗВЕДКА ВЛАДЕНИЯ» ПРОЙДЕН")


asyncio.run(main())
