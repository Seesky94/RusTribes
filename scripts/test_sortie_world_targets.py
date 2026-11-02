# -*- coding: utf-8 -*-
"""Команды с координатами на кургане, владении, лагере и Архикургане.

Раньше «отряд», «атака», «грабёж» и «подмога» знали только город, лагерь и
крепость: на насыпи, даче и у орды игрок читал «Там глушь» или «Там никого
нет» при живой цели под ногами. Теперь у каждой цели своя дорога, а не тупик.

1. «атака» на кургане открывает карточку кургана.
2. «отряд» на кургане уходит экспедицией, насыпь исчезает из разведанных.
3. «атака», «грабёж», «подмога» и «отправить отряд» на владении называют
   захват и гарнизон, а «отряд» уходит на захват.
4. «атака» на лагере открывает карточку лагеря, «грабёж» называет разорение.
5. «атака» на Архикургане открывает его карточку, остальные команды
   называют штурм, а не «Там глушь».
6. Пустая клетка по-прежнему отвечает «Там глушь».
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return "\n".join(msg.answers)


async def _fresh():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_sortie_targets.db")
    await db.init_db()
    vk = 998832
    await db.create_player(vk, "Помещик", "polyane")
    await db.set_coords(vk, 60, 60)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(vk, "melee", 10)
    return vk


async def check_kurgan_screens(vk):
    await db.add_discovery(vk, 70, 70, 1)
    out = await send(vk, "атака 70 70")
    assert "Там глушь" not in out, out
    assert "Рекомендуемый отряд" in out, out
    print("1. «атака» на кургане открывает карточку кургана: OK")


async def check_kurgan_sortie(vk):
    out = await send(vk, "отряд 70 70 пехота 10")
    assert "Там глушь" not in out, out
    assert "Отряд выступил к кургану" in out, out
    expeditions = await db.get_expeditions(vk)
    assert any((e["x"], e["y"]) == (70, 70) for e in expeditions), expeditions
    assert (await db.get_army(vk)).get("melee", 0) == 0, await db.get_army(vk)
    assert not await db.get_discoveries(vk), "насыпь должна уйти из разведанных"
    print("2. «отряд» на кургане уходит экспедицией: OK")


async def check_estate_routes(vk):
    assert await db.create_wild_estate(80, 80, "vyrubka", 1,
                                       int(time.time()) + 86400)
    out = await send(vk, "атака 80 80")
    assert "Там глушь" not in out and "Захват владения" in out, out
    out = await send(vk, "грабёж 80 80")
    assert "Там глушь" not in out and "владение захват" in out, out
    out = await send(vk, "подмога 80 80")
    assert "Там никого нет" not in out and "владение гарнизон" in out, out
    out = await send(vk, "отправить отряд 80 80")
    assert "Это владение, а не курган" in out, out

    await db.add_army(vk, "melee", 10)
    out = await send(vk, "отряд 80 80 пехота 10")
    assert "Там глушь" not in out, out
    assert "выступил на захват владения" in out, out
    marches = await db.get_marches(vk)
    assert any(x["kind"] == "estate_capture" and (x["x"], x["y"]) == (80, 80)
               for x in marches), marches
    print("3. владение: «атака»/«грабёж»/«подмога»/«отряд» ведут куда надо: OK")


async def check_camp_routes(vk):
    await db.spawn_camp(90, 90, 100)
    out = await send(vk, "атака 90 90")
    assert "Там глушь" not in out and "Лагерь ватаги" in out, out
    out = await send(vk, "грабёж 90 90")
    assert "Там глушь" not in out and "разорить лагерь" in out, out
    print("4. лагерь: «атака» — карточка, «грабёж» — разорение: OK")


async def check_archkurgan_routes(vk):
    out = await send(vk, "атака 100 100")
    assert "Там глушь" not in out and "Архикурган" in out, out
    out = await send(vk, "грабёж 100 100")
    assert "Там глушь" not in out and "Архикурган" in out, out
    out = await send(vk, "подмога 100 100")
    assert "Там никого нет" not in out and "Архикурган" in out, out
    out = await send(vk, "отправить отряд 100 100")
    assert "Это Архикурган" in out, out
    out = await send(vk, "отряд 100 100 пехота 5")
    assert "Там глушь" not in out and "Архикурган" in out, out
    print("5. Архикурган: «атака» — карточка, остальные называют штурм: OK")


async def check_empty_cell(vk):
    out = await send(vk, "отряд 55 55 пехота 5")
    assert "Там глушь" in out, out
    print("6. пустая клетка по-прежнему «Там глушь»: OK")


async def main():
    vk = await _fresh()
    await check_kurgan_screens(vk)
    await check_kurgan_sortie(vk)
    await check_estate_routes(vk)
    await check_camp_routes(vk)
    await check_archkurgan_routes(vk)
    await check_empty_cell(vk)
    print("\nВСЁ: команды знают курганы, владения, лагеря и Архикурган")


if __name__ == "__main__":
    asyncio.run(main())
