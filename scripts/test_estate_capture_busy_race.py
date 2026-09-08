# -*- coding: utf-8 -*-
"""Захват владения двумя отрядами подряд: свободные бойцы не теряются.

Кейс из жалобы: игрок отправил отряд на захват, затем сразу второй — бот
ответил «Всё войско уже в походе», хотя в городе оставались бойцы.
Причина: проверка «свободных боевых» шла по `sent` до вычитания занятого
войска, и частично занятый род блокировал отправку.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db


class FakeMsg:
    def __init__(self):
        self.texts = []

    async def answer(self, text, keyboard=None):
        self.texts.append(text)


async def main():
    tmpdir = tempfile.mkdtemp()
    db.DB_PATH = os.path.join(tmpdir, "test.db")
    await db.init_db()
    vid = 555001
    await db.create_player(vid, "Тестер", "polyane")
    await db.set_coords(vid, 50, 50)
    for slot, count in {"melee": 135, "carrier": 40}.items():
        await db.add_army(vid, slot, count)

    from screens.estates import handle_estate_capture
    # Владение рядом, дикое (владелец «никто»).
    eid = await db.create_wild_estate(137, 38, "pastbische", 1, int(time.time()) + 86400 * 30)
    assert eid, "владение не создано"

    # Первый отряд: 50 пехоты.
    msg = FakeMsg()
    player = dict(await db.get_player(vid))
    await handle_estate_capture(msg, player, 137, 38, selected={"melee": 50})
    assert any("выступил" in t for t in msg.texts), msg.texts

    # Экран армии обязан показывать, что 50 пехоты сейчас в походе, —
    # иначе игрок видит цифры дома и думает, что войско «потерялось».
    from screens.army import send_army_menu
    msg_army = FakeMsg()
    await send_army_menu(msg_army, player)
    joined_army = "\n".join(msg_army.texts)
    assert "В походах, экспедициях и гарнизонах" in joined_army, joined_army
    assert "Пехота ×50" in joined_army, joined_army

    # Второй отряд: ещё 50 пехоты. Дома 85 — значит уходит ПОЛНЫЕ 50,
    # а не «остатки после вычета занятого» (домашнее войско уже без ушедших).
    player = dict(await db.get_player(vid))
    msg2 = FakeMsg()
    await handle_estate_capture(msg2, player, 137, 38, selected={"melee": 50})
    joined = "\n".join(msg2.texts)
    assert "уже в походе" not in joined, joined
    assert any("выступил" in t for t in msg2.texts), msg2.texts
    assert "Пехота ×50" in joined, joined

    # Третий: дома 40 (стартовая рать +5 пехоты) — уходит всё, что дома,
    # а не ложный отказ «всё в походе».
    player = dict(await db.get_player(vid))
    msg3 = FakeMsg()
    await handle_estate_capture(msg3, player, 137, 38, selected={"melee": 50})
    joined3 = "\n".join(msg3.texts)
    assert "уже в походе" not in joined3, joined3
    assert "Пехота ×40" in joined3, joined3

    print("ТЕСТ ЗАНЯТОГО ВОЙСКА ПРИ ЗАХВАТЕ: OK")


asyncio.run(main())
