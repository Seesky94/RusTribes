# -*- coding: utf-8 -*-
"""«Назад» из каждого экрана верхнего уровня ведёт куда положено.

Прогон через реальные нажатия кнопок (route_message): открываем экран,
жмём «Назад» и проверяем состояние меню и заголовок ответа.

Ожидаемые маршруты:
- Настройки, Меню, Армия, Исследования, Рынок, Владения, Текущие дела → главный экран
- Карта → главный экран
- Братчина (главное меню братчины) → «📋 Меню»
- Подменю братчины (казна) → главное меню братчины
- Настройки → Подтверждение перезапуска → «Назад» → Настройки
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as M


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def press(vk, text):
    m = Msg(vk, text)
    await M.route_message(m)
    return " \n".join(m.answers)


async def menu_of(vk):
    p = await db.get_player(vk)
    return p["menu"] or ""


async def _press_city(vk):
    out = await press(vk, "🏰 Город")
    return out, await menu_of(vk)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "discoveries",
                  "scouts", "patrols", "notifications", "clan_members"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_back_screens.db")
    await db.init_db()
    vk = 999777
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)

    # Верхний уровень: каждый экран → «Назад» → главный экран (menu=main).
    screens = [
        ("⚙ Настройки", "settings"),
        ("📋 Меню", "menu"),
        ("⚔ Армия", "army"),
        ("📜 Исследования", "research"),
        ("🛒 Рынок", "market"),
        ("🏞 Владения", "estates"),
        ("⏳ Текущие дела", "tasks"),
        ("🗺 Карта", None),  # map:50:40
    ]
    for label, state in screens:
        await press(vk, label)
        m = await menu_of(vk)
        if state is not None:
            assert m == state, (label, m)
        else:
            assert m.startswith("map"), (label, m)
        out = await press(vk, "Назад")
        m = await menu_of(vk)
        assert m == "main", (label, "назад ведёт в", m, out[:200])
    print("1. Назад из 8 верхних экранов → главный: OK")

    # Настройки → «Назад» → главный (регрессия бага «Назад из Настроек»).
    await press(vk, "📋 Меню")
    out = await press(vk, "⚙ Настройки")
    assert (await menu_of(vk)) == "settings" and "Настройки" in out, out
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "main", await menu_of(vk)
    print("2. Назад из Настроек → главный экран (регрессия): OK")

    # Братчина: игрок без членства видит «Ты пока не в братчине» → «Назад» → «📋 Меню».
    out = await press(vk, "🤝 Братчина")
    assert (await menu_of(vk)) == "clan:main", await menu_of(vk)
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "menu" and "📋 Меню" in out, (await menu_of(vk), out[:200])
    print("3. Назад из Братчины → Меню: OK")

    # Вступим в братчину, чтобы проверить подменю: Казна → «Назад» → главное меню братчины.
    await press(vk, "🤝 Братчина")
    out = await press(vk, "✍️ Создать братчину")
    await press(vk, "братчина создать Дружина")
    await press(vk, "🤝 Братчина")
    out = await press(vk, "💰 Казна")
    assert (await menu_of(vk)).startswith("clan:"), await menu_of(vk)
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "clan:main", await menu_of(vk)
    print("4. Назад из Казны → меню Братчины: OK")

    # Настройки → Начать заново (подтверждение) → «Назад» → Настройки.
    await press(vk, "⚙ Настройки")
    out = await press(vk, "💥 Начать заново")
    assert (await menu_of(vk)) == "restart:confirm" and "Начать игру заново" in out, out
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "settings" and "Настройки" in out, (await menu_of(vk), out[:200])
    print("5. Назад из подтверждения перезапуска → Настройки: OK")

    # «🏰 Город» из любого экрана обновляет главный экран (menu=main).
    for label in ("⚙ Настройки", "🗺 Карта", "📋 Меню"):
        await press(vk, label)
        out, m = await _press_city(vk)
        assert m == "main", (label, m, out[:120])
    print("6. «🏰 Город» из любого экрана обновляет главный: OK")

    # Подраздел «Списки» открыт из «📋 Меню»: назад ведёт в меню, а не в себя.
    await press(vk, "📋 Меню")
    out = await press(vk, "🏆 Списки")
    assert (await menu_of(vk)) == "tops" and "🏆 Списки" in out, out
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "menu", (await menu_of(vk), out[:200])
    assert "📋 Меню" in out, out[:200]
    print("7. Назад из подраздела «Списки» → Меню: OK")

    await reset(vk)
    print("\nТЕСТ «НАЗАД» ИЗ ВСЕХ ЭКРАНОВ ПРОЙДЕН")


asyncio.run(main())
