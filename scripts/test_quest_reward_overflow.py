"""Живой сторож: награда за поручение не пропадает молча при полных амбарах.

Жалоба игрока: «не за все поручения даются награды». Причина — вместимость:
награда идёт тем же путём, что всякая находка (`db.apply_loot`), а тот режет
добро по потолку амбаров и возвращает остаток. Поручение при этом зачитывалось,
а весть обещала полную награду — игрок не получал ничего и не знал почему.

Гоняем настоящий путь: «меню» → тик → поручение. Камень взят потому, что его
в городе никто не добывает: награда не смешивается с приходом тика, и числа
выходят ровные.

1. В амбарах есть место на 50 из 150 — доходит 50, а весть говорит про 100.
2. Амбары полны — не доходит ничего, и весть говорит об этом, а поручение
   всё равно зачтено (цепочка не встаёт).
3. Места хватает — награда доходит целиком, и вести о полных амбарах нет.
"""
import asyncio
import os
import sys
import tempfile
import time

import aiosqlite

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db  # noqa: E402
import main  # noqa: E402
from game import quests  # noqa: E402

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_quest_overflow.db")

# Пятое поручение цепочки: «Проведи первую разведку», награда — камень 150.
SCOUT_STEP = 4


class FakeMsg:
    def __init__(self, vk, text):
        self.sent = []
        self.text = text
        self.from_id = vk

    async def answer(self, text, keyboard=None):
        self.sent.append(text)


async def press(vk, text):
    msg = FakeMsg(vk, text)
    await main.route_message(msg)
    return "\n".join(msg.sent)


async def set_state(vk, stone, step=SCOUT_STEP, scouted=1):
    """Ставит игрока перед нужным поручением с назначенным камнем."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE players SET quest_step = ?, scouts_done = ?, stone = ? WHERE vk_id = ?",
            (step, scouted, stone, vk))
        await d.commit()


async def make_player(vk):
    await db.create_player(vk, "TestQuestOverflow", "polyane")
    await db.set_coords(vk, 50, 50)
    await db.set_menu(vk, "menu")


async def main_async():
    await db.init_db()
    base = 9998300 + int(time.time()) % 100
    try:
        # 1. Места мало: влезает часть награды — весть называет недостачу.
        vk = base
        await make_player(vk)
        cap = 5000                      # потолок амбаров без Клетей
        await set_state(vk, cap - 50)
        out = await press(vk, "меню")
        assert "Поручение выполнено" in out, out
        assert "Проведи первую разведку" in out and "Камень +150" in out, out
        assert "Амбары полны" in out and "Камень +100" in out, out
        player = dict(await db.get_player(vk))
        assert int(player["stone"]) == cap, (player["stone"], cap)
        assert int(player["quest_step"]) == SCOUT_STEP + 1, player["quest_step"]
        print("1. награда влезла частью — весть называет недостачу: OK")

        # 2. Амбары полны: награды нет, но игрок об этом знает, и цепочка идёт.
        vk = base + 1
        await make_player(vk)
        await set_state(vk, cap)
        out = await press(vk, "меню")
        assert "Поручение выполнено" in out, out
        assert "Амбары полны" in out and "Камень +150" in out, out
        player = dict(await db.get_player(vk))
        assert int(player["stone"]) == cap, (player["stone"], cap)
        assert int(player["quest_step"]) == SCOUT_STEP + 1, player["quest_step"]
        print("2. полные амбары — награда не пропала молча, поручение зачтено: OK")

        # 3. Места хватает: награда доходит целиком и лишнего в вести нет.
        vk = base + 2
        await make_player(vk)
        await set_state(vk, 0)
        out = await press(vk, "меню")
        assert "Поручение выполнено" in out, out
        assert "Амбары полны" not in out, out
        player = dict(await db.get_player(vk))
        assert int(player["stone"]) == 150, player["stone"]
        print("3. места хватает — награда целиком и без ложной тревоги: OK")

        # 4. В журнал ресурсов записано ровно то, что легло в амбары.
        rows = await db.get_res_log(vk, limit=50)
        quest_rows = [r for r in rows if dict(r).get("kind") == "quest"]
        assert quest_rows, rows
        assert all(int(dict(r)["amount"]) == 150 for r in quest_rows), quest_rows
        print("4. в журнале — только то, что дошло: OK")

        print("\nТЕСТ ПОЛНЫХ АМБАРОВ ПРИ ПОРУЧЕНИЯХ ПРОЙДЕН")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            for vk in (base, base + 1, base + 2):
                for t in ("players", "buildings", "armies", "notifications", "res_log"):
                    await d.execute("DELETE FROM {} WHERE vk_id=?".format(t), (vk,))
            await d.commit()


asyncio.run(main_async())
