# -*- coding: utf-8 -*-
"""Выбор отряда там, где раньше уходила вся рать: лагерь, гарнизон, курган.

1. Карточка лагеря называет отряд до нажатия, а кнопка «Разорить лагерь»
   ведёт отряд под ватагу — город остаётся с войском.
2. Этот отряд ватагу действительно берёт: лагерь исчезает.
3. Слабому войску лагерь не по силам — «Ватага сильнее всего войска»,
   отряд не выходит.
4. Карточка своего владения называет гарнизон до нажатия; «Гарнизон отрядом»
   уводит половину строя и до пяти обозников.
5. «Другим отрядом» у владения открывает выбор состава.
6. У кургана есть «🚩 Другим отрядом»: экран состава и возврат «Назад».
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m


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


def labels(kb_json):
    out = []
    for row in (json.loads(kb_json) or {}).get("buttons") or []:
        for btn in row:
            out.append((btn.get("action") or {}).get("label") or "")
    return out


def joined(msg):
    return "\n".join(msg.answers)


async def check_camp(vk):
    card = await send(vk, "🔥 Лагерь 52 52")
    text = joined(card)
    assert "Пойдёт отряд" in text, text
    kb = labels(card.keyboards[-1])
    assert "⚔ Разорить лагерь 52 52" in kb, kb
    assert "⚔ Вся армия: лагерь 52 52" in kb, kb
    assert "⚔ Выбрать войско 52 52" in kb, kb

    before = dict(await db.get_army(vk))
    msg = await send(vk, "⚔ Разорить лагерь 52 52")
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "camp_destroy"]
    assert marches, joined(msg)
    squad = marches[-1]["army"]
    assert squad, marches[-1]
    assert sum(squad.values()) < sum(before.values()), (squad, before)
    left = await db.get_army(vk)
    assert sum(left.values()) > 0, "город остался без войска"

    # Отряд доходит и ватагу берёт.
    await m.resolve_camp_destroy(marches[-1])
    assert await db.get_camp_at(52, 52) is None, "отряд не разорил лагерь"
    notes = " ".join(n["text"] for n in await db.get_notifications(vk))
    assert "разорён" in notes, notes
    print("1. лагерь: отряд под ватагу вместо всей рати и лагерь взят: OK")


async def check_weak_camp():
    weak = 999702
    await db.create_player(weak, "Слабый", "polyane")
    await db.set_coords(weak, 50, 51)
    await db.set_army(weak, {"melee": 5})
    await db.spawn_camp(56, 56, 300)
    card = await send(weak, "🔥 Лагерь 56 56")
    assert "Ватага сильнее всего войска" in joined(card), joined(card)
    msg = await send(weak, "⚔ Разорить лагерь 56 56")
    assert "Ватага сильнее всего войска" in joined(msg), joined(msg)
    assert not await db.get_marches(weak), await db.get_marches(weak)
    print("2. слабое войско на лагерь не выходит: OK")


async def check_garrison(vk):
    estate_id = await db.create_wild_estate(60, 60, "pastbische", 2,
                                            int(time.time()) + 86400 * 30)
    await db.transfer_estate(estate_id, 0, vk)
    await db.set_army(vk, {"melee": 200, "carrier": 40})

    card = await send(vk, "🏞 Владение 60 60")
    text = joined(card)
    assert "Пойдёт гарнизон" in text, text
    kb = labels(card.keyboards[-1])
    assert "🛡 Гарнизон отрядом 60 60" in kb, kb
    assert "🛡 Другим отрядом 60 60" in kb, kb
    assert "🛡 Гарнизон всей армией 60 60" in kb, kb

    msg = await send(vk, "🛡 Гарнизон отрядом 60 60")
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "estate_garrison"]
    assert marches, joined(msg)
    squad = marches[-1]["army"]
    assert squad == {"melee": 100, "carrier": 5}, squad
    print("3. гарнизон владения: половина строя и до пяти обозников: OK")

    compose = await send(vk, "🛡 Другим отрядом 60 60")
    text = joined(compose)
    assert "Формат:" in text and "гарнизон 60 60" in text, text
    assert "Доступно войска" in text, text
    print("4. «другим отрядом» у владения открывает выбор состава: OK")


async def check_kurgan(vk):
    await db.add_discovery(vk, 70, 70, 1)
    card = await send(vk, "курган 70 70")
    kb = labels(card.keyboards[-1])
    assert "🚩 Другим отрядом 70 70" in kb, kb
    compose = await send(vk, "🚩 Другим отрядом 70 70")
    text = joined(compose)
    assert "состав" in text, text
    assert "Формат: «отправить отряд 70 70" in text, text
    player = dict(await db.get_player(vk))
    assert (player.get("menu") or "").startswith("kurgancompose:"), player.get("menu")
    back = await send(vk, "Назад")
    assert "⛏" in joined(back), joined(back)
    print("5. курган: свой отряд и возврат к карточке: OK")


async def check_reinforce(vk):
    mate = 999703
    await db.create_player(mate, "Сосед", "polyane")
    await db.set_coords(mate, 52, 52)
    await db.set_army(vk, {"melee": 200, "carrier": 40})
    card = await send(vk, "подмога 52 52")
    text = joined(card)
    assert "Пойдёт подмога" in text, text
    kb = labels(card.keyboards[-1])
    assert "🛡 Подмога отрядом 52 52" in kb, kb
    assert "🛡 Подмога всей армией 52 52" in kb, kb
    msg = await send(vk, "🛡 Подмога отрядом 52 52")
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "reinforce"]
    assert marches, joined(msg)
    assert marches[-1]["army"] == {"melee": 100, "carrier": 5}, marches[-1]["army"]
    print("6. подмога: половина строя и до пяти обозников: OK")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "sortie_choices.db")
    await db.init_db()
    vk = 999701
    await db.create_player(vk, "Помещик", "polyane")
    await db.set_coords(vk, 50, 50)
    await db.set_army(vk, {"melee": 200, "carrier": 40})
    await db.spawn_camp(52, 52, 100)

    await check_camp(vk)
    await check_weak_camp()
    await check_garrison(vk)
    await check_kurgan(vk)
    await check_reinforce(vk)
    print("\nВСЁ: отряд идёт под дело у лагеря, гарнизона, кургана и подмоги")


if __name__ == "__main__":
    asyncio.run(main())
