"""Сквозной прогон всех экранов через реальные нажатия кнопок.

Для каждой кнопки клавиатур (главная, Меню, карта, строительство) шлём её
точный текст в route_message и проверяем, что открылся правильный экран:
устойчивый текст-заголовок и/или новое состояние меню игрока.
Это регрессия «кнопка → нужный экран» (не статическая проверка строки)."""
import asyncio
import os
import sys
import tempfile
import time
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


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "discoveries",
                  "scouts", "patrols", "notifications", "scouts_del"):
            if t == "scouts_del":
                continue
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def build_scout_guild(vk):
    await db.start_construction(vk, "scout_guild", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_screen_sweep.db")
    await db.init_db()
    vk = 999666
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)
    await build_scout_guild(vk)

    # --- Главная клавиатура: каждая кнопка открывает свой раздел. ---
    main_checks = [
        ("🏗 Строительство", "build", "Строительство — выбери раздел"),
        ("🏞 Владения", "estates", "Внешние владения"),
        ("⚔ Армия", "army", "⚔ Армия"),
        ("🗺 Карта", "map", "Карта мира"),
        ("📜 Исследования", "research", "Исследования"),
        ("🛒 Рынок", "market", "🛒 Рынок"),
        ("📋 Меню", "menu", "📋 Меню"),
        ("⏳ Текущие дела", None, "Текущие дела"),  # не ставит своё состояние меню
    ]
    for label, state, hdr in main_checks:
        out = await press(vk, label)
        m = await menu_of(vk)
        if label == "🗺 Карта":
            assert m.startswith("map"), (label, m, out)
        elif state is not None:
            assert m == state, (label, m, out)
        assert hdr in out, (label, out[:200])
    print("1. главная клавиатура открывает 8 разделов: OK")

    # --- Меню: подразделы. Каждый раз возвращаемся в «Меню» кнопкой. ---
    await press(vk, "📋 Меню")
    sub_checks = [
        # Справка — шапка и разделы: назад из неё — на главный экран.
        ("ℹ Инфо", "main", "Разделы справки"),
        ("⚙ Настройки", "settings", "Настройки"),
        ("🏆 Списки", "tops", "🏰 Города"),
        ("📜 Свитки", "scrolls", "Лавка свитков"),
        ("🤝 Братчина", "clan:main", "Ты пока не в братчине"),
        ("📜 Вести", "notifications", "Вести — летопись"),
        ("🏅 Достижения", "achievements", "Достижения"),
    ]
    for label, state, hdr in sub_checks:
        out = await press(vk, label)
        m = await menu_of(vk)
        assert m == state, (label, m, out)
        assert hdr in out, (label, out[:200])
        await press(vk, "📋 Меню")
    print("2. меню открывает 7 подразделов: OK")

    # --- Карта: навигация стрелками, «домой», «Исследовать», «Курганы». ---
    await press(vk, "🗺 Карта")
    base = await menu_of(vk)
    assert base.startswith("map"), base

    right = await press(vk, "➡")
    m1 = await menu_of(vk)
    assert m1.startswith("map") and m1 != base, (base, m1, right)
    left = await press(vk, "⬅")
    m0 = await menu_of(vk)
    assert m0 == base, (base, m0)
    up = await press(vk, "⬆")
    m_up = await menu_of(vk)
    assert m_up.startswith("map") and m_up != base, (base, m_up)
    down = await press(vk, "⬇")
    assert (await menu_of(vk)) == base, "после вверх-вниз кадр должен вернуться к исходному"
    print("3. стрелки карты листают кадр 10×10 туда-обратно: OK")

    home = await press(vk, "🏠 домой")
    mhome = await menu_of(vk)
    assert mhome.startswith("map"), mhome
    bx0, by0, _, _ = M.worldmap.frame_bounds(50, 50)
    assert mhome == "map:{}:{}".format(bx0, by0), (mhome, bx0, by0)
    print("4. «🏠 домой» центрирует карту на городе: OK")

    out = await press(vk, "🔍 Исследовать")
    assert "Патруль вышел" in out, out
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM patrols WHERE vk_id=?", (vk,))
        await d.commit()
    out = await press(vk, "⛏ Курганы")
    assert (await menu_of(vk)).startswith("kurgans") and "курганы" in out.lower(), out
    print("5. «Исследовать» и «Курганы» на карте работают: OK")

    # --- Строительство: цифры открывают категорию и карточку здания. ---
    await press(vk, "🏗 Строительство")
    assert (await menu_of(vk)) == "build"
    out = await press(vk, "1")
    assert (await menu_of(vk)).startswith("constr_cat:") and "Городище" in out, out
    prev = await menu_of(vk)
    out = await press(vk, "1")
    assert (await menu_of(vk)).startswith("building:") and (await menu_of(vk)) != prev
    assert "ур" in out.lower() or "Уровень" in out, out
    print("6. строительство: цифра открывает категорию и карточку здания: OK")

    # --- Армия: подменю, затем «Найм» — цифра открывает карточку юнита. ---
    await press(vk, "⚔ Армия")
    assert (await menu_of(vk)) == "army"
    await press(vk, "⚔ Найм")
    assert (await menu_of(vk)) == "hire"
    out = await press(vk, "1")
    assert (await menu_of(vk)).startswith("unit:") and "Цена" in out, out
    print("7. армия: «Найм» и цифра открывают карточку юнита: OK")

    await reset(vk)
    print("\nТЕСТ ПРОГОНА ЭКРАНОВ ПРОЙДЕН")


asyncio.run(main())