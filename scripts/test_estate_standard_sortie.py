# -*- coding: utf-8 -*-
"""Стандартный выход на захват владения и бой с дикой ватагой.

1. Карточка владения без гарнизона даёт два прямых дела — «отрядом»
   (десяток пехоты) и «всей армией»; за гарнизоном остаётся выбор состава.
2. Тап «⚔ Захватить отрядом X Y» отправляет поход ровно десятью пехотой
   на слабое становище; на крепкую ватагу отряд больше, но не вся рать.
3. Дикая ватага дерётся: десяток пехоты берёт слабое становище, пара воинов
   отступает и уходит домой обратным маршем, а разбойничье гнездо малым
   отрядом не берут вовсе.
4. Если гарнизон встал, пока экран был открыт, «отрядом» открывает выбор
   состава, а не бросает десяток под стену.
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
    """Подписи кнопок из JSON клавиатуры — словами, а не escape-кодами."""
    out = []
    for row in (json.loads(kb_json) or {}).get("buttons") or []:
        for btn in row:
            out.append((btn.get("action") or {}).get("label") or "")
    return out


async def _fresh():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_sortie.db")
    await db.init_db()
    vk = 998831
    await db.create_player(vk, "Помещик", "polyane")
    await db.set_coords(vk, 60, 60)
    # Стартовая рать не нужна: считаем ровно то, что кладём сами.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(vk, "melee", 40)
    await db.add_army(vk, "carrier", 6)
    return vk


async def check_card_buttons(vk):
    # Владения раскладываем по разным кадрам 10×10: в одном кадре их не больше трёх.
    assert await db.create_wild_estate(70, 70, "vyrubka", 1, int(time.time()) + 86400)
    player = dict(await db.get_player(vk))
    msg = Msg(vk)
    await m.handle_estate_card(msg, player, 70, 70)
    kb = labels(msg.keyboards[-1])
    assert "⚔ Захватить отрядом 70 70" in kb, kb
    assert "⚔ Захватить всей армией 70 70" in kb, kb
    assert "дикая ватага (небольшая)" in msg.answers[-1], msg.answers[-1]
    # Состав виден до нажатия, а не в вести о выступлении.
    assert "Пойдёт отряд" in msg.answers[-1], msg.answers[-1]
    assert "Пехота ×10" in msg.answers[-1], msg.answers[-1]

    # Владение с чужим гарнизоном прямого малого хода не предлагает — только
    # выбор состава: десяток пехоты под стену не бросают.
    assert await db.create_wild_estate(81, 81, "vyrubka", 1, int(time.time()) + 86400)
    await db.add_garrison(998899, 81, 81, {"melee": 50})
    msg = Msg(vk)
    await m.handle_estate_card(msg, player, 81, 81)
    kb = labels(msg.keyboards[-1])
    assert "⚔ Атаковать владение 81 81" in kb, kb
    assert "⚔ Захватить отрядом 81 81" not in kb, kb
    assert "Гарнизон: 50 воинов" in msg.answers[-1], msg.answers[-1]
    print("1. карточка: без гарнизона — «отрядом», с гарнизоном — выбор состава: OK")


async def check_button_sends_ten(vk):
    msg = await send(vk, "⚔ Захватить отрядом 70 70")
    joined = "\n".join(msg.answers)
    assert "выступил на захват" in joined, joined
    marches = [x for x in await db.get_marches(vk) if x["kind"] == "estate_capture"]
    assert marches, "поход на захват не создан"
    assert marches[-1]["army"] == {"melee": 10}, marches[-1]["army"]
    army = await db.get_army(vk)
    assert army.get("melee", 0) == 30, army
    print("2. тап «отрядом» уводит ровно десять пехоты и не больше: OK")


async def _arrive(vk, x, y, squad):
    await db.add_army_multi(vk, {slot: -cnt for slot, cnt in squad.items()})
    await m.handle_estate_capture_arrival(
        {"vk_id": vk, "x": x, "y": y, "army": dict(squad)})


async def check_wild_guard_fights(vk):
    # Слабое становище: десяток пехоты берёт его всегда.
    assert await db.create_wild_estate(92, 92, "vyrubka", 1, int(time.time()) + 86400)
    await _arrive(vk, 92, 92, {"melee": 10})
    estate = await db.get_estate_at(92, 92)
    assert int(estate["vk_id"]) == vk, estate
    assert await db.get_garrisons_at(92, 92), "выжившая рать должна встать гарнизоном"

    # Разбойничье гнездо (3 тир) малым отрядом не берут; уцелевшая рать
    # уходит домой обратным маршем, а владение остаётся ничьим.
    assert await db.create_wild_estate(103, 103, "vyrubka", 3, int(time.time()) + 86400)
    await _arrive(vk, 103, 103, {"melee": 8})
    estate = await db.get_estate_at(103, 103)
    assert int(estate["vk_id"]) == 0, estate
    notes = "\n".join(n["text"] for n in await db.get_notifications(vk))
    assert "Дикая ватага отбилась" in notes, notes
    returns = [x for x in await db.get_marches(vk) if x["kind"] == "return"]
    assert returns, "уцелевшая рать должна идти домой, а не пропасть"
    print("3. дикая ватага дерётся: слабое владение взято, гнездо — нет: OK")


async def check_race_with_garrison(vk):
    assert await db.create_wild_estate(125, 125, "vyrubka", 1, int(time.time()) + 86400)
    await db.add_garrison(998899, 125, 125, {"melee": 50})
    player = dict(await db.get_player(vk))
    msg = Msg(vk)
    await m.handle_estate_capture(msg, player, 125, 125, quick=True)
    joined = "\n".join(msg.answers)
    assert "Захват владения" in joined, joined
    taken = [x for x in await db.get_marches(vk)
             if x["kind"] == "estate_capture" and (x["x"], x["y"]) == (125, 125)]
    assert not taken, "малый отряд ушёл под вставший гарнизон: {}".format(taken)
    print("4. гарнизон встал, пока экран был открыт — открыт выбор состава: OK")


async def check_strong_guard_sortie(vk):
    # На разбойничье гнездо десятка пехоты мало: отряд растёт под ватагу,
    # но город не пустеет.
    await db.add_army(vk, "melee", 60)
    assert await db.create_wild_estate(114, 114, "vyrubka", 3, int(time.time()) + 86400)
    player = dict(await db.get_player(vk))
    # Карточка обещает отряд ещё до нажатия.
    card = Msg(vk)
    await m.handle_estate_card(card, player, 114, 114)
    assert "Пойдёт отряд" in card.answers[-1], card.answers[-1]
    msg = Msg(vk)
    await m.handle_estate_capture(msg, player, 114, 114, quick=True)
    marches = [x for x in await db.get_marches(vk)
               if x["kind"] == "estate_capture" and (x["x"], x["y"]) == (114, 114)]
    assert marches, "\n".join(msg.answers)
    squad = marches[-1]["army"]
    assert squad.get("melee", 0) > 10, squad
    assert sum(squad.values()) < 70, squad
    print("5. на гнездо идёт отряд под ватагу, а не вся рать: OK")


async def check_weak_army_refused():
    # Слабому войску ватага не по силам: отряд не выходит, а карточка говорит
    # это до нажатия.
    weak = 998832
    await db.create_player(weak, "Слабый", "polyane")
    await db.set_coords(weak, 60, 61)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (weak,))
        await d.commit()
    await db.add_army(weak, "melee", 5)
    assert await db.create_wild_estate(106, 106, "vyrubka", 3, int(time.time()) + 86400)
    player = dict(await db.get_player(weak))
    card = Msg(weak)
    await m.handle_estate_card(card, player, 106, 106)
    assert "Ватага сильнее всего войска" in card.answers[-1], card.answers[-1]
    assert "Пойдёт отряд" not in card.answers[-1], card.answers[-1]
    msg = await send(weak, "⚔ Захватить отрядом 106 106")
    joined = "\n".join(msg.answers)
    assert "Ватага сильнее всего войска" in joined, joined
    assert not [x for x in await db.get_marches(weak)], await db.get_marches(weak)
    print("6. слабому войску ватага не по силам — отряд не выходит: OK")


async def main():
    vk = await _fresh()
    await check_card_buttons(vk)
    await check_button_sends_ten(vk)
    await check_wild_guard_fights(vk)
    await check_race_with_garrison(vk)
    await check_strong_guard_sortie(vk)
    await check_weak_army_refused()
    print("\nВСЁ: кнопка захвата и бой с дикой ватагой")


if __name__ == "__main__":
    asyncio.run(main())
