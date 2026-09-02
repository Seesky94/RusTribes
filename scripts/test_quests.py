"""Live regression test for the поручения (quests) system.

Drives the REAL VK button flow through route_message — exactly what a player
would press:
1. «📚 Поручения» opens the quest screen (current task = build Двор дровосека).
2. «строительство» → category «2» (Добывающие) → «1» (Двор дровосека) →
   «🏗 Улучшить Двор дровосека» starts construction.
3. After the construction finishes (background), the next button press
   («меню») fires the completion notification + the next-task hint.
4. «📚 Поручения» shows the next quest (Возведи Клети-амбары).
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
    """Завершает все созревшие стройки — как build_sweeper в фоне."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE buildings SET ready_at = 1 WHERE vk_id = ? AND ready_at IS NOT NULL",
            (vk,),
        )
        await d.commit()


async def main_async():
    await db.init_db()
    vk = 9997000 + int(time.time()) % 1000
    try:
        await db.create_player(vk, "TestQuest", "polyane")
        await db.set_menu(vk, "menu")

        # 1. «📚 Поручения» открывает экран поручений: этап 1 — Двор дровосека.
        out = await press(vk, "📚 Поручения")
        assert any("Поручения воеводы" in s for s in out), out
        joined = "\n".join(out)
        assert "Построй Двор дровосека" in joined, joined
        print("1. «📚 Поручения» открывает экран поручений (этап 1): OK")

        # 2. Стройка через реальные кнопки: строительство → 2 (Добывающие) →
        #    1 (Двор дровосека) → «🏗 Улучшить Двор дровосека».
        out = await press(vk, "строительство")
        assert any("Строительство" in s for s in out), out
        out = await press(vk, "2")
        assert any("Добывающие" in s for s in out), out
        out = await press(vk, "1")
        assert any("Двор дровосека" in s for s in out), out
        out = await press(vk, "🏗 Улучшить Двор дровосека")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        print("2. Стройка Двора дровосека через кнопки: OK")

        # 3. Стройка завершилась в фоне; следующая кнопка — уведомление.
        await finish_all_constructions(vk)
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert "Поручение выполнено" in joined, joined
        assert "Построй Двор дровосека" in joined, joined
        assert "Следующее" in joined, joined
        step = await db.get_player(vk)
        assert int(dict(step)["quest_step"]) >= 1
        print("3. Завершённое поручение уведомляет и показывает следующее: OK")

        # 4. Экран поручений показывает следующее задание (Клети).
        out = await press(vk, "📚 Поручения")
        joined = "\n".join(out)
        assert "Возведи Клети-амбары" in joined, joined
        print("4. Экран поручений показывает текущее задание (Клети): OK")

        # 5. Достраиваем Клети через кнопки — квест №2 выполняется.
        out = await press(vk, "строительство")
        out = await press(vk, "3")  # Общие
        assert any("Клети" in s for s in out), out
        out = await press(vk, "2")  # Клети
        out = await press(vk, "🏗 Улучшить Клети")
        joined = "\n".join(out)
        assert "строится до ур. 1" in joined, joined
        await finish_all_constructions(vk)
        out = await press(vk, "меню")
        joined = "\n".join(out)
        assert "Поручение выполнено" in joined and "Возведи Клети-амбары" in joined, joined
        step = await db.get_player(vk)
        assert int(dict(step)["quest_step"]) >= 2
        print("5. Клети через кнопки — квест №2 выполнен: OK")

        print("\nТЕСТ ПОРУЧЕНИЙ ПРОЙДЕН")
    finally:
        async with aiosqlite.connect(db.DB_PATH) as d:
            await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM buildings WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
            await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk,))
            await d.commit()


if __name__ == "__main__":
    asyncio.run(main_async())
