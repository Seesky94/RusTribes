"""Live regression test: quest completed in the background lands in «Вести».

Drives the REAL VK flow:
1. Player builds Двор дровосека through the actual buttons
   (строительство → 2 → 1 → «🏗 Улучшить Двор дровосека»).
2. The construction finishes in the background (build_sweeper path).
3. The background ticker (`main._bg_tick_player` — the same function
   `expedition_sweeper` calls for every player) advances the quest chain and
   writes the completed quest into the «Вести» notices with an unread count.
4. Opening «Вести» («вести» button) shows the notice and clears unread.
"""
import asyncio
import os
import sys
import time

import aiosqlite

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db  # noqa: E402
import main  # noqa: E402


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
    return msg.sent


async def finish_all_constructions(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE buildings SET ready_at = 1 WHERE vk_id = ? AND ready_at IS NOT NULL",
            (vk,),
        )
        await d.commit()


async def main_async():
    await db.init_db()
    vk = 9997100 + int(time.time()) % 1000
    try:
        await db.create_player(vk, "TestQuestBg", "polyane")
        await db.set_menu(vk, "menu")

        # 1. Стройка Двора дровосека через реальные кнопки.
        out = await press(vk, "строительство")
        out = await press(vk, "2")  # Добывающие
        out = await press(vk, "1")  # Двор дровосека
        out = await press(vk, "🏗 Улучшить Двор дровосека")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        print("1. Стройка Двора дровосека через кнопки: OK")

        # 2. Стройка завершилась в фоне — игрок НЕ пишет сообщений.
        await finish_all_constructions(vk)

        # 3. Фоновый тик (тот же путь, что expedition_sweeper для всех игроков).
        await main._bg_tick_player(vk)
        rows = await db.get_notifications(vk)
        assert any("Поручение выполнено" in r["text"] for r in rows), rows
        unread = await db.unread_notifications_count(vk)
        assert unread >= 1, unread
        print("2. Поручение в фоне попадает в известия Вестей (непрочитанное): OK")

        # 4. Игрок открыл «Вести» — уведомление видно, счётчик обнулён.
        out = await press(vk, "вести")
        joined = "\n".join(out)
        assert "Поручение выполнено" in joined, joined
        assert "Построй Двор дровосека" in joined, joined
        # «Вести» сбрасывают непрочитанные при открытии (в БД, а не в тексте).
        assert await db.unread_notifications_count(vk) == 0
        print("3. «Вести» показывают поручение, счётчик непрочитанных обнулён: OK")

        print("\nТЕСТ ФОНОВЫХ УВЕДОМЛЕНИЙ ПОРУЧЕНИЙ ПРОЙДЕН")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
            await d.commit()


if __name__ == "__main__":
    asyncio.run(main_async())
