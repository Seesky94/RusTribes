# -*- coding: utf-8 -*-
"""Караван другому игроку: кнопка на карточке, охрана, перехват и возврат обоза.

Караван идёт походом, а не летит мгновенно: груз несут обозники, при них можно
послать охрану, и весь отряд уходит из города по-настоящему. Стережём ровно то,
что из этого следует:

1. Кнопка «📦 Караван X Y» стоит на карточке чужого города и открывает сбор:
   видно, сколько обозников в городе и сколько они унесут.
2. Отправка: отряд уходит из города, груз списывается, а в пути караван несёт
   с собой охрану — её видит дозор и с ней считается набег.
3. Доставка: груз доходит адресату, а обоз и охрана возвращаются домой своим
   ходом, а не оказываются дома вместе с вестью.
4. Свой набег отбит: обоз идёт дальше, потери охраны записываются в дорогу, а
   хозяин каравана читает карточку боя — раньше он о таком бое не узнавал вовсе.
5. Набег удался: конница берёт свою долю, уцелевший обоз поворачивает домой с
   остатком груза.
6. Крепость братчины принимает караван в казну, а обоз уходит домой.
7. Не назвал возчиков — движок берёт их из города сам: так же ходит и короткая
   «дань X Y дерево 100», и «караван» без состава. Одно правило на всю дорогу.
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
from game import sweepers
from game.keep_war import KEEP_GIFT


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        if kwargs.get("keyboard"):
            self.keyboards.append(kwargs["keyboard"])


async def press(vk, text):
    """Команда или кнопка: (ответ, подписи кнопок ответа одной строкой).

    Клавиатура приходит JSON-строкой с экранированными символами, поэтому
    подписи собираем разбором, а не поиском подстроки.
    """
    msg = Msg(vk, text)
    await m.route_message(msg)
    labels = []
    for kb in msg.keyboards:
        for row in json.loads(kb).get("buttons", []):
            for btn in row:
                labels.append(btn["action"]["label"])
    return " ".join(msg.answers), " | ".join(labels)


async def send(vk, text):
    out, _kb = await press(vk, text)
    return out


async def mail(vk, limit=30):
    rows = await db.get_notifications(vk, limit)
    return " | ".join(r["text"] for r in rows)


async def build(vk, code, level):
    await db.start_construction(vk, code, level, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


async def deliver():
    """Доставляет созревшие караваны так, как это делает задачник."""
    items = await db.finish_transfers_due(int(time.time()) + 10 ** 6)
    for item in items:
        await sweepers._deliver_transfer(item)
    return items


async def hold_in_transit(tid, extra=3600):
    """Держит караван в пути: иначе он доедет и снимется из transfers."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE transfers SET ready_at = ? WHERE id = ?",
                        (int(time.time()) + extra, int(tid)))
        await d.commit()


async def arrive(marches):
    """Доводит названные марши до места так, как это делает задачник."""
    for march in marches:
        await sweepers._process_march(march)


async def due_marches():
    now = int(time.time())
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE marches SET ready_at = ?", (now - 1,))
        await d.commit()
    return await db.finish_marches_due(now)


async def due_raids():
    """Созревшие набеги из очереди, не трогая цель в пути."""
    now = int(time.time())
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE marches SET ready_at = ? WHERE kind = 'intercept'",
                        (now - 1,))
        await d.commit()
    marches = await db.finish_marches_due(now)
    return [mm for mm in marches if mm["kind"] == "intercept"]


async def set_army(vk, army):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id = ?", (vk,))
        await d.commit()
    for slot, count in army.items():
        await db.add_army(vk, slot, count)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_caravan_escort.db")
    await db.init_db()
    va, vb, vc = 999401, 999402, 999403   # отправитель, получатель, дозорный
    for vk, name, xy in ((va, "Отправитель", (30, 30)), (vb, "Получатель", (34, 34)),
                         (vc, "Дозорный", (30, 35))):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, *xy)
    await db.set_city_name(vb, "Городок")
    await set_army(va, {"carrier": 8, "melee": 100})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 2000 WHERE vk_id = ?", (va,))
        await d.commit()

    # 1. Карточка чужого города несёт кнопку, а кнопка — сбор каравана.
    out, kb = await press(va, "игрок Городок")
    assert "Городок" in out and "(34,34)" in out, out
    assert "📦 Караван 34 34" in kb, kb
    out, _kb = await press(va, "📦 Караван 34 34")
    assert "📦 Караван в «Городок» (34,34)" in out, out
    # Обозник несёт 120 единиц: восемь возчиков — 960.
    assert "Обозников в городе: 8 — унесут 960" in out, out
    assert "караван 34 34 дерево 500 обозники 6 пехота 20" in out, out
    # «Назад» со сбора возвращает к карточке, а не на карту.
    back, back_kb = await press(va, "Назад")
    assert "«Городок» (34,34)" in back and "📦 Караван 34 34" in back_kb, back
    print("1. кнопка города открывает сбор: возчики и их ноша названы: OK")

    # 2. Отправка: отряд ушёл, груз списан, охрана едет с обозом.
    out = await send(va, "караван 34 34 дерево 500 обозники 5 пехота 20")
    assert "📦 Караван в «Городок» (34,34)" in out and "Дерево +500" in out, out
    army = await db.get_army(va)
    assert army.get("carrier", 0) == 3, army      # 5 возчиков ушли с грузом
    assert army.get("melee", 0) == 80, army       # 20 ушли охраной
    assert int(dict(await db.get_player(va))["wood"]) == 1500, "груз не списан"
    tr = (await db.get_active_transfers())[0]
    assert tr["kind"] == "caravan", tr
    assert tr["army"].get("melee") == 20 and tr["army"].get("carrier") == 5, tr
    b_mail = await mail(vb)
    assert "К тебе идёт караван" in b_mail and "Дерево +500" in b_mail, b_mail
    print("2. караван вышел: 5 возчиков и 20 охраны ушли из города: OK")

    # 3. Доставка: груз дошёл, а обоз возвращается домой своим маршем.
    b_wood = int(dict(await db.get_player(vb))["wood"])
    awaits = await deliver()
    assert [x["kind"] for x in awaits] == ["caravan"], awaits
    assert int(dict(await db.get_player(vb))["wood"]) == b_wood + 500
    assert not await db.get_active_transfers(), "караван не снят с дороги"
    b_mail = await mail(vb)
    assert "Караван из «Новое городище» прибыл" in b_mail, b_mail
    returns = [mm for mm in await db.get_active_marches() if mm["kind"] == "caravan_return"]
    assert len(returns) == 1, returns
    assert returns[0]["army"] == {"carrier": 5, "melee": 20}, returns[0]
    await arrive(await due_marches())
    army = await db.get_army(va)
    assert army.get("carrier", 0) == 8 and army.get("melee", 0) == 100, army
    a_mail = await mail(va)
    assert "Обоз вернулся из каравана" in a_mail, a_mail
    print("3. груз дошёл, обоз и охрана вернулись домой своим ходом: OK")

    # 4. Набег на караван с охраной: охрана бьётся, обоз идёт дальше.
    await set_army(va, {"carrier": 20, "melee": 600})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 2000 WHERE vk_id = ?", (va,))
        await d.execute("DELETE FROM marches WHERE vk_id IN (?, ?)", (va, vc))
        await d.commit()
    await db.add_army(vc, "cavalry", 150)
    await build(vc, "scout_guild", 1)
    out = await send(va, "караван 34 34 дерево 300 обозники 5 пехота 500")
    assert "📦 Караван" in out, out
    tr = (await db.get_active_transfers())[0]
    await hold_in_transit(tr["id"])
    out = await send(vc, "перехват 30 30")
    assert "Конница ×150" in out, out
    raids = await due_raids()
    assert len(raids) == 1 and raids[0]["target_kind"] == "caravan", raids
    from game.resolve import resolve_march

    await resolve_march(raids[0])
    left = await db.get_active_transfers()
    assert len(left) == 1, "отбитый набег не должен разорять караван"
    guards = left[0]["army"]
    assert guards.get("melee", 0) < 500, "потери охраны не записались в дорогу"
    assert not any(mm["kind"] == "caravan_return"
                   for mm in await db.get_active_marches()), "обоз уехал домой вместо груза"
    victim = await mail(va)
    assert "Набег на твой караван отбит" in victim, victim
    # Отбитый караван доезжает своим ходом: охрана поредела, а груз цел.
    items = await deliver()
    assert [x["kind"] for x in items] == ["caravan"], items
    assert int(dict(await db.get_player(vb))["wood"]) == b_wood + 500 + 300
    print("4. охрана отбила набег: обоз идёт дальше, хозяин знает о бое: OK")

    # 5. Набег удался: доля конницы взята, остаток груза поворачивает домой.
    await set_army(va, {"carrier": 20, "melee": 50})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 1000, stone = 0 WHERE vk_id = ?", (va,))
        await d.execute("DELETE FROM marches WHERE vk_id = ?", (va,))
        await d.commit()
    await db.add_army(vc, "cavalry", 400)
    wood_before = int(dict(await db.get_player(vc))["wood"])
    out = await send(va, "караван 34 34 дерево 400 обозники 5 пехота 30")
    assert "📦 Караван" in out, out
    tr = (await db.get_active_transfers())[0]
    await hold_in_transit(tr["id"], extra=600)
    out = await send(vc, "перехват 30 30")
    assert "Конница" in out, out
    raids = await due_raids()
    await resolve_march(raids[0])
    assert not await db.get_active_transfers(), "разграбленный караван остался в пути"
    gained = int(dict(await db.get_player(vc))["wood"]) - wood_before
    assert gained == 120, gained                 # 30% от 400 дерева
    spoils = [mm for mm in await db.get_active_marches() if mm["kind"] == "caravan_return"]
    assert len(spoils) == 1, spoils
    assert (spoils[0].get("loot") or {}).get("wood") == 280, spoils[0]
    victim = await mail(va)
    assert "Караван разграблен в пути" in victim, victim
    await arrive(await due_marches())
    assert int(dict(await db.get_player(va))["wood"]) == 1000 - 400 + 280, "не всё вернулось"
    print("5. набег удался: конница взяла 120, остаток 280 вернулся домой: OK")

    # 6. Чужая крепость: караван несёт дар в казну братчины, обоз идёт домой.
    clan_id = await db.create_clan(vc, "Сторожевые")
    assert await db.create_keep(clan_id, "Застава", 60, 60, int(time.time()))
    out, kb = await press(va, "крепость осмотреть 60 60")
    assert "📦 Караван 60 60" in kb, kb
    out, _kb = await press(va, "📦 Караван 60 60")
    assert "крепость «Застава»" in out, out
    await set_army(va, {"carrier": 4, "melee": 0})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 900, grain = 0 WHERE vk_id = ?", (va,))
        await d.commit()
    clan_wood = int(dict(await db.get_clan(clan_id))["wood"])
    out = await send(va, "караван 60 60 дерево 300 обозники 3")
    assert "📦 Караван к крепости «Застава» (60,60)" in out, out
    items = await deliver()
    assert [x["kind"] for x in items] == [KEEP_GIFT], items
    assert int(dict(await db.get_clan(clan_id))["wood"]) == clan_wood + 300
    assert not await db.get_active_transfers()
    returns = [mm for mm in await db.get_active_marches() if mm["kind"] == "caravan_return"]
    assert len(returns) == 1 and returns[0]["army"] == {"carrier": 3}, returns
    await arrive(await due_marches())
    assert (await db.get_army(va)).get("carrier", 0) == 4, await db.get_army(va)
    print("6. дар дошёл в казну крепости, обоз вернулся домой: OK")

    # 7. Обоз под груз берётся из города сам — там же, где его называют текстом.
    await set_army(va, {"carrier": 3, "melee": 0})
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 700 WHERE vk_id = ?", (va,))
        await d.commit()
    out = await send(va, "караван 34 34 дерево 240")
    assert "Обозники ×2" in out and "Дерево +240" in out, out
    road = (await db.get_active_transfers())[0]
    assert road["army"] == {"carrier": 2}, road
    assert (await db.get_army(va)).get("carrier", 0) == 1, await db.get_army(va)
    out = await send(va, "дань 34 34 дерево 5000")
    assert "Груз 5000 унесут 42 обозников — в городе 1." in out, out
    await deliver()
    await arrive(await due_marches())
    assert (await db.get_army(va)).get("carrier", 0) == 3, await db.get_army(va)
    print("7. обоз под груз движок берёт из города — и в «караване», и в «дани»: OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "armies", "marches", "transfers", "notifications",
                  "clans", "clan_members", "buildings", "keeps"):
            try:
                await d.execute("DELETE FROM {}".format(t))
            except Exception:
                pass
        await d.commit()
    print("\nТЕСТ КАРАВАНА С ОХРАНОЙ ПРОЙДЕН")


asyncio.run(main())
