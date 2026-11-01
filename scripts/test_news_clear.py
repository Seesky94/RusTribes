# -*- coding: utf-8 -*-
"""Кнопка «🧹 Очистить известия» стирает и известия, и летопись.

Раньше из Вестей уходили только уведомления, а записи летописи об
экспедициях/походах оставались на экране навсегда.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import screens.news as news

db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_news_clear.db")


async def _wipe(vk_id):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vk_id,))
        await d.execute("DELETE FROM battle_history WHERE vk_id=?", (vk_id,))
        await d.commit()


async def main():
    await db.init_db()
    vk = 999777
    await _wipe(vk)
    await db.create_player(vk, "Летописец", "polyane")

    # Известие + три записи летописи (экспедиции, как в жалобе).
    await db.add_notification(vk, "🔔 Тестовое известие")
    for i in range(3):
        await db.add_history(vk, "expedition", "⛏",
                             f"Экспедиция «Мелкий курган» #{i}",
                             "добыча: дерево +100")

    # Обе таблицы до очистки непустые.
    nots = await db.get_notifications(vk)
    hist = await db.get_history(vk)
    assert len(nots) == 1, nots
    assert len(hist) == 3, hist

    # Очистка, как по кнопке: известия + летопись.
    await db.clear_notifications(vk)
    await db.clear_history(vk)
    assert await db.get_notifications(vk) == [], "известия должны стереться"
    assert await db.get_history(vk) == [], "летопись должна стереться"

    # Экран «Вести» после очистки не показывает ни одного пункта.
    class Msg:
        def __init__(self):
            self.from_id = str(vk)
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    m = Msg()
    p = await db.get_player(vk)
    await news.send_notifications_menu(m, dict(p))
    text = " ".join(m.answers)
    assert "Экспедиция" not in text, "экспедиции не должны остаться в Вестях: " + text
    assert "Тестовое известие" not in text, "известия не должны остаться: " + text
    assert "Пока пусто" in text, text

    # Заголовок перед полной вестью не дублируется, а второе тире в летописи
    # не лепится к первому: «город взят — наш перевес» читалось как обрыв.
    await db.add_history(vk, "expedition", "⛏", "Экспедиция «Мелкий курган»",
                         "добыча: дерево +100",
                         full="⛏ Отряд вернулся с «Мелкий курган» — добыча сдана на склад:")
    await db.add_history(vk, "attack", "⚔", "Бой за «Авернон» — город взят",
                         "наш перевес")
    m2 = Msg()
    p2 = await db.get_player(vk)
    await news.send_notifications_menu(m2, dict(p2))
    text2 = "\n".join(m2.answers)
    assert "⛏ Экспедиция «Мелкий курган»" not in text2, text2
    assert "⛏ Отряд вернулся" in text2, text2
    assert "город взят · наш перевес" in text2, text2
    assert "город взят — наш перевес" not in text2, text2

    await _wipe(vk)
    print("очистка Вестей: известия и летопись стираются вместе, экран пуст: OK")
    print("\nТЕСТ ОЧИСТКИ ВЕСТЕЙ ПРОЙДЕН")


asyncio.run(main())