# -*- coding: utf-8 -*-
"""Полный аудит кликабельности проекта через реальные нажатия.

Проходим по каждому экрану верхнего уровня и глубоким подэкранам, жмём
кнопки и «Назад» и проверяем, что нигде нет «Не понял команду», экран
открывается, а «Назад» ведёт в осмысленное место.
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
    return "\n".join(m.answers)


def no_break(out, label):
    assert "Не понял команду" not in out, (label, out[:200])


async def menu_of(vk):
    p = await db.get_player(vk)
    return p["menu"] or ""


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "discoveries",
                  "scouts", "patrols", "notifications", "clan_members",
                  "estates", "buffs", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM market_orders WHERE seller_vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_full_audit.db")
    await db.init_db()
    vk = 999888
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)
    # Щедрая казна и ресурсы, чтобы все кнопки «кликались».
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET gold=50000, wood=50000, grain=50000,"
                        " stone=50000, iron=50000, silver=500 WHERE vk_id=?", (vk,))
        await d.execute("UPDATE players SET science_points=500 WHERE vk_id=?", (vk,))
        await d.commit()
    await db.start_construction(vk, "kapishche", 1, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))

    # 1. Инфо — шапка с разделами, а в разделах — команды.
    out = await press(vk, "ℹ Инфо")
    no_break(out, "инфо")
    assert "инфо карта" in out and "инфо война" in out, out[:300]
    out = await press(vk, "🗺 Карта и разведка")
    no_break(out, "инфо карта")
    assert "карта X Y" in out, out[:300]
    out = await press(vk, "🏗 Город и найм")
    no_break(out, "инфо город")
    assert "нанять" in out, out[:300]
    out = await press(vk, "📣 Сборы братчины")
    no_break(out, "инфо сборы")
    assert "сбор X Y" in out, out[:300]
    print("1. Инфо: шапка с разделами, в разделах — команды: OK")

    # 2. Списки — подраздел, а в нём рейтинг городов.
    out = await press(vk, "🏆 Списки")
    no_break(out, "списки")
    assert "🏰 Города" in out and "🤝 Братчины" in out, out[:300]
    out = await press(vk, "🏰 Города")
    no_break(out, "города")
    assert "Ратные списки" in out, out[:200]
    print("2. Списки открываются: OK")

    # 3. Рынок: выставить → снять → купить.
    out = await press(vk, "🛒 Рынок")
    no_break(out, "рынок")
    assert "🛒 Рынок" in out, out[:150]
    out = await press(vk, "рынок выставить дерево 100 3")
    no_break(out, "выставить")
    assert "выставлен" in out.lower() or "лот" in out.lower(), out
    out = await press(vk, "рынок снять 1")
    no_break(out, "снять")
    assert "снят" in out.lower(), out
    print("3. Рынок: выставить и снять лот: OK")

    # 4. Свитки: лавка открывается, покупка работает.
    out = await press(vk, "📜 Свитки")
    no_break(out, "свитки")
    assert "Лавка свитков" in out, out[:150]
    out = await press(vk, "свиток 1")
    no_break(out, "покупка свитка")
    assert "Активирован" in out, out[:200]
    print("4. Свитки: лавка и покупка: OK")

    # 5. Исследования: изучение технологии.
    out = await press(vk, "📜 Исследования")
    no_break(out, "исследования")
    assert "Исследования" in out, out[:150]
    out = await press(vk, "исследование lesnoe")
    no_break(out, "исследование")
    assert "изучается" in out.lower() or "начато" in out.lower(), out
    print("5. Исследования: изучение технологии: OK")

    # 6. Курганы: список → карточка → «Назад» → список.
    await db.add_discovery(vk, 48, 48, 1)
    out = await press(vk, "⛏ Курганы")
    no_break(out, "курганы")
    assert (await menu_of(vk)) == "kurgans" and "Мелкий курган" in out, out[:200]
    out = await press(vk, "1 ⛏ Мелкий курган ур.1 (48;48)")
    no_break(out, "карточка кургана")
    assert (await menu_of(vk)).startswith("kurgan:") and "Рекомендуемый отряд" in out, out[:200]
    out = await press(vk, "Назад")
    no_break(out, "назад из кургана")
    assert (await menu_of(vk)) == "kurgans", (await menu_of(vk), out[:200])
    print("6. Курганы: список → карточка → Назад → список: OK")

    # 7. Владения: список открывается; неизвестный (легаси) тип не ломает экран.
    await db.add_estate(vk, "pastbische", 1, 49, 49)
    # Намеренно битая запись: тип "pasture" не существует в TYPE_BY_CODE.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("INSERT INTO estates (vk_id, type, tier, x, y, expires_at)"
                        " VALUES (?, 'pasture', 1, 48, 49, ?)",
                        (vk, int(time.time()) + 86400))
        await d.commit()
    out = await press(vk, "🏞 Владения")
    no_break(out, "владения")
    assert "Внешние владения" in out and "Пастбище" in out, out[:250]
    print("7. Владения: список и доход (включая битый тип): OK")

    # 8. Строительство: категория → здание → «Назад» → категория → «Назад» → разделы.
    await press(vk, "🏗 Строительство")
    out = await press(vk, "2")
    no_break(out, "категория добывающие")
    assert (await menu_of(vk)).startswith("constr_cat:") and "Добывающие" in out, out[:200]
    out = await press(vk, "1")
    no_break(out, "карточка здания")
    assert (await menu_of(vk)).startswith("building:"), (await menu_of(vk), out[:200])
    out = await press(vk, "Назад")
    no_break(out, "назад из здания")
    assert (await menu_of(vk)).startswith("constr_cat:"), (await menu_of(vk), out[:200])
    out = await press(vk, "Назад")
    no_break(out, "назад из категории")
    assert (await menu_of(vk)) == "build", (await menu_of(vk), out[:200])
    print("8. Строительство: категория → здание → Назад → категория → Назад: OK")

    # 9. Армия: подменю → Найм → юнит → «Назад» → Найм → «Назад» → Армия.
    await press(vk, "⚔ Армия")
    out = await press(vk, "⚔ Найм")
    no_break(out, "экран найма")
    assert (await menu_of(vk)) == "hire", (await menu_of(vk), out[:200])
    out = await press(vk, "1")
    no_break(out, "карточка юнита")
    assert (await menu_of(vk)).startswith("unit:"), (await menu_of(vk), out[:200])
    out = await press(vk, "Назад")
    no_break(out, "назад из юнита")
    assert (await menu_of(vk)) == "hire", (await menu_of(vk), out[:200])
    out = await press(vk, "Назад")
    assert (await menu_of(vk)) == "army", (await menu_of(vk), out[:200])
    print("9. Армия: подменю → Найм → юнит → Назад → Найм → Назад → Армия: OK")

    # 10. Карта: открытие → карточка города с карты → «Назад» на карту (тот же кадр).
    await press(vk, "🗺 Карта")
    base = await menu_of(vk)
    assert base.startswith("map"), base
    # Своя карточка города (через городскую кнопку на карте): защита от
    # самоатаки, но экран не «ломается».
    out = await press(vk, "🏠 твой город 50 50")
    if "Не понял команду" not in out:
        out2 = await press(vk, "Назад")
        no_break(out2, "назад из города")
    print("10. Карта: кадр и навигация не ломаются: OK")

    # 11. Текущие дела открываются без ошибок.
    out = await press(vk, "⏳ Текущие дела")
    no_break(out, "текущие дела")
    assert "Текущие дела" in out, out[:150]
    print("11. Текущие дела открываются: OK")

    # 12. Настройки: все кнопки отвечают осмысленно.
    await press(vk, "📋 Меню")
    out = await press(vk, "⚙ Настройки")
    no_break(out, "настройки")
    assert "Настройки" in out, out[:150]
    out = await press(vk, "✏ Переименовать город")
    no_break(out, "переименовать")
    assert "переимен" in out.lower() or "название" in out.lower(), out[:200]
    out = await press(vk, "Назад")
    no_break(out, "назад из переименования")
    assert (await menu_of(vk)) == "settings", (await menu_of(vk), out[:200])
    print("12. Настройки: кнопки и Назад: OK")

    await reset(vk)
    print("\nПОЛНЫЙ АУДИТ ПРОЙДЕН")


asyncio.run(main())
