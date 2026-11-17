# -*- coding: utf-8 -*-
"""Выбор игрока в четырёх местах: обоз в походе, витязи, половина гарнизона,
десяток дома при вступлении в сбор.

1. Карточка похода на город говорит про обоз: сколько обозников и сколько
   они увезут; без обозников — что добычу понесут бойцы.
2. «Поход без витязей» уводит рать и оставляет витязей дома (привязки нет).
3. «Вернуть половину» возвращает половину гарнизона, половина остаётся.
4. «Сбор в бой оставив десяток» уводит рать без десятка пехоты.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m

A, B = 700201, 700202
A_POS, B_POS = (30, 30), (40, 40)


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return msg


def labels(keyboards):
    out = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                out.extend(b.get("action", {}).get("label", "") for b in row)
        except Exception:
            continue
    return out


async def fresh():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "choices_extra.db")
    await db.init_db()
    for vk, name, (x, y) in ((A, "Враг", A_POS), (B, "Хозяин", B_POS)):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, x, y)
    # Оба старше щита новичка: иначе поход упирается в защиту цели.
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=?", (old,))
        await d.commit()


async def check_cart_and_heroes():
    await db.set_army(A, {"melee": 40, "carrier": 6})
    card = await send(A, "⚔ поход {} {}".format(*B_POS))
    text = "\n".join(card.answers)
    assert "🧺 Обоз" in text, text
    assert "Обозники ×6" in text, text

    # Без обозников — честная строка: груз несут бойцы.
    await db.set_army(A, {"melee": 40})
    bare = await send(A, "⚔ поход {} {}".format(*B_POS))
    text = "\n".join(bare.answers)
    assert "Обозников нет" in text, text

    # «Без витязей» — сначала замысел, потом рать уходит, привязки витязей нет.
    await db.set_army(A, {"melee": 40, "carrier": 6})
    press = await send(A, "⚔ поход без витязей {} {}".format(*B_POS))
    assert not [x for x in await db.get_marches(A) if x["kind"] == "attack"], \
        "рать ушла без выбора замысла"
    kb = labels(press.keyboards)
    for word in ("Натиском", "Ударом с фланга", "Осадой"):
        assert "⚔ {} {} {} без витязей".format(word, *B_POS) in kb, kb
    press = await send(A, "⚔ Натиском {} {} без витязей".format(*B_POS))
    marches = [x for x in await db.get_marches(A) if x["kind"] == "attack"]
    assert marches, "\n".join(press.answers)
    assert marches[-1]["plan"] == "натиск", marches[-1]
    bound = [h for h in await db.get_heroes(A)
             if h.get("busy_ref") == "march:{}".format(marches[-1]["id"])]
    assert not bound, bound
    print("1. обоз в карточке похода и поход без витязей: OK")


async def check_garrison_half():
    estate_id = await db.create_wild_estate(60, 60, "pastbische", 2,
                                            int(time.time()) + 86400 * 30)
    await db.transfer_estate(estate_id, 0, A)
    await db.add_garrison(A, 60, 60, {"melee": 101, "carrier": 4})

    card = await send(A, "🏞 Владение 60 60")
    kb = labels(card.keyboards)
    assert "🏠 Вернуть половину 60 60" in kb, kb

    press = await send(A, "🏠 Вернуть половину 60 60")
    assert "половина" in press.answers[-1], press.answers
    home = await db.get_army(A)
    assert home.get("melee", 0) == 50 and home.get("carrier", 0) == 2, home
    left = await db.get_garrisons_at(60, 60)
    left_army = {}
    for g in left:
        for slot, count in g["army"].items():
            left_army[slot] = left_army.get(slot, 0) + count
    assert left_army == {"melee": 51, "carrier": 2}, left_army

    # Второй раз — снова половина того, что осталось.
    await send(A, "🏠 Вернуть половину 60 60")
    home = await db.get_army(A)
    assert home.get("melee", 0) == 75 and home.get("carrier", 0) == 3, home
    print("2. «вернуть половину» делит гарнизон и оставляет половину: OK")


async def check_rally_home_guard():
    clan_id = await db.create_clan(A, "Дружина")
    await db.set_army(A, {"melee": 40, "carrier": 4})
    await db.create_rally(int(clan_id), A, 55, 55, int(time.time()) + 3600)
    press = await send(A, "сбор в бой оставив десяток")
    marches = await db.get_rally_marches(int(clan_id), "rally")
    assert marches, "\n".join(press.answers)
    sent = marches[0]["army"]
    assert sent.get("melee", 0) == 30 and sent.get("carrier", 0) == 4, sent
    home = await db.get_army(A)
    assert home.get("melee", 0) == 10, home
    print("3. «сбор в бой оставив десяток» держит десяток дома: OK")


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    await fresh()
    await check_cart_and_heroes()
    await check_garrison_half()
    await check_rally_home_guard()
    print("\nВСЁ: обоз, витязи, половина гарнизона и десяток дома")


asyncio.run(main())
