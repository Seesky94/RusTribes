# -*- coding: utf-8 -*-
"""Доставка каравана игроку: добро не пропадает и оба знают, сколько дошло.

Что стережём:

1. Получатель узнаёт о караване: весть приходит **ему**, с именем города
   отправителя и с числом («Караван из «Город» прибыл: Дерево +500»). Раньше
   письмо получал только отправитель, и в нём даже не было чисел — игрок честно
   не мог сказать, дошло ли.
2. Полные амбары не съедают добро: что влезло — доставляется, что нет —
   возвращается отправителю, и обе стороны читают правду, а не «доставлен».
3. Если города на клетке больше нет, груз тоже возвращается, а не исчезает.
4. Дары в казну братчины и обозы с рынка идут теми же правилами.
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
import main as game_main
from game import sweepers


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def mail(vk, limit=20):
    """Весь текст вестей игрока одной строкой — по нему и сверяем."""
    rows = await db.get_notifications(vk, limit)
    return " | ".join(r["text"] for r in rows)


async def deliver_all(now_offset=10 ** 6):
    """Доставляет все созревшие караваны так, как это делает задачник."""
    items = await db.finish_transfers_due(int(time.time()) + now_offset)
    for item in items:
        await sweepers._deliver_transfer(item)
    return items


async def set_res(vk, res):
    async with aiosqlite.connect(db.DB_PATH) as d:
        sets = ", ".join("{0} = ?".format(r) for r in res)
        await d.execute("UPDATE players SET {} WHERE vk_id = ?".format(sets),
                        [*res.values(), vk])
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_transfer_delivery.db")
    await db.init_db()
    # 999091 — отправитель, 999092 — новичок с тесными амбарами (клети 0).
    vk_a, vk_b = 999091, 999092
    await db.create_player(vk_a, "Отправитель", "polyane")
    await db.create_player(vk_b, "Новичок", "slovene")
    await db.set_coords(vk_a, 20, 20)
    await db.set_coords(vk_b, 22, 22)
    await set_res(vk_a, {"wood": 2000, "grain": 0, "stone": 0, "iron": 0})
    # Груз несут обозники — их берёт из города сама короткая «дань».
    await db.add_army(vk_a, "carrier", 20)

    # 1. Обычная дань: дошло всё, и оба получили весть с числами.
    before = int((await db.get_player(vk_b))["wood"])   # стартовые ресурсы новичка
    out = await send(vk_a, "дань 22 22 дерево 500")
    assert "📦 Караван в «Новое городище» (22,22): Дерево +500" in out, out
    assert "Обозники ×5" in out, out           # 500 груза несут пятеро
    assert await db.get_transfers(vk_a), "караван не заведён"
    # Получатель знает о караване ещё в пути: иначе он молчит, а амбары полны.
    b_mail = await mail(vk_b)
    assert "К тебе идёт караван от «Новое городище»" in b_mail, b_mail
    assert "Дерево +500" in b_mail, b_mail
    await deliver_all()
    p = await db.get_player(vk_b)
    assert int(p["wood"]) == before + 500, p["wood"]
    b_mail = await mail(vk_b)
    assert "Караван из «Новое городище» прибыл" in b_mail and "+500" in b_mail, b_mail
    a_mail = await mail(vk_a)
    assert "дошёл до «Новое городище»" in a_mail and "+500" in a_mail, a_mail
    print("1. дань дошла: весть с числом и получателю, и отправителю: OK")

    # 2. Амбары получателя почти полны: дошло что влезло, остаток вернулся.
    await set_res(vk_b, {"wood": 4900})       # вместимость клетей 0 — 5000
    await set_res(vk_a, {"wood": 1500})
    await send(vk_a, "дань 22 22 дерево 500")
    await deliver_all()
    p = await db.get_player(vk_b)
    assert int(p["wood"]) == 5000, p["wood"]            # влезло ровно 100
    a = await db.get_player(vk_a)
    assert int(a["wood"]) == 1400, a["wood"]            # 1500 − 500 + 400 назад
    a_mail = await mail(vk_a)
    assert "вернулось на склад" in a_mail and "+400" in a_mail, a_mail
    b_mail = await mail(vk_b)
    assert "+100" in b_mail and "Амбары полны" in b_mail, b_mail
    print("2. тесные амбары: 100 дошло, 400 вернулось, оба знают: OK")

    # 3. Совсем нет места: караван возвращается домой целиком, ничего не пропало.
    await set_res(vk_b, {"wood": 5000})
    await set_res(vk_a, {"wood": 1400})
    await send(vk_a, "дань 22 22 дерево 300")
    await deliver_all()
    a = await db.get_player(vk_a)
    assert int(a["wood"]) == 1400, a["wood"]
    a_mail = await mail(vk_a)
    assert "полны — караван вернулся домой" in a_mail and "+300" in a_mail, a_mail
    print("3. амбары полны: караван вернулся, добро при отправителе: OK")

    # 4. Города на клетке больше нет: груз возвращается, а не исчезает молча.
    # 1000 дерева — это то, что осталось у отправителя после отправки.
    await set_res(vk_a, {"wood": 1000})
    await db.schedule_transfer(vk_a, 60, 60, {"wood": 200}, int(time.time()) - 1)
    await deliver_all()
    a = await db.get_player(vk_a)
    assert int(a["wood"]) == 1200, a["wood"]
    a_mail = await mail(vk_a)
    assert "больше нет — добро вернулось на склад" in a_mail, a_mail
    print("4. пустая клетка: груз вернулся отправителю: OK")

    # 5. Обоз с покупкой с рынка: о нехватке места говорит прямо.
    await set_res(vk_b, {"wood": 4950})
    await db.schedule_market_transport(vk_b, 22, 22, {"wood": 200}, {}, int(time.time()) - 1)
    await deliver_all()
    b = await db.get_player(vk_b)
    assert int(b["wood"]) == 5000, b["wood"]
    b_mail = await mail(vk_b)
    assert "не влезло и пропало: Дерево +150" in b_mail, b_mail
    print("5. обоз с рынка: о потере сказано прямо: OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "transfers", "notifications"):
            await d.execute(f"DELETE FROM {t}")
        await d.commit()
    print("\nТЕСТЫ ДОСТАВКИ КАРАВАНОВ ПРОЙДЕНЫ")


asyncio.run(main())
