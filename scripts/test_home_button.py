# -*- coding: utf-8 -*-
"""Кнопка «🏠 Главная» есть везде и ведёт на главный экран.

Проверяет две вещи:
  * каждая общая клавиатура несёт кнопку «🏠 Главная» рядом с «Назад»;
  * из любого раздела и подменю нажатие «🏠 Главная» открывает главный экран
    (состояние меню `main`), а не возвращает на шаг назад.

Кнопка обязана работать поверх состояния: игрок может стоять в казне
братчины, в карточке здания или в списке городов — везде она ведёт домой.
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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
    return (p["menu"] or "") if p else ""


def labels_of(keyboard_json):
    """Подписи кнопок клавиатуры в порядке строк."""
    kb = json.loads(keyboard_json) if isinstance(keyboard_json, str) else keyboard_json
    return [btn.get("action", {}).get("label", "")
            for row in kb.get("buttons", []) for btn in row]


def check_common_keyboards():
    from screens.common import (
        kb_army_hub, kb_dismiss, kb_garrisons, kb_hire, kb_hire_menu, kb_info,
        kb_map_nav, kb_menu, kb_numbers, kb_settings, kb_tops,
    )
    boards = {
        "Меню": kb_menu(), "Списки": kb_tops(), "Инфо": kb_info(),
        "Карта": kb_map_nav(), "Настройки": kb_settings(),
        "Армия": kb_army_hub(), "Найм": kb_hire_menu(),
        "Гарнизоны": kb_garrisons([]), "Роспуск": kb_dismiss(),
        "Найм 1/5/10": kb_hire(), "Списки цифрами": kb_numbers(3),
    }
    for name, kb in boards.items():
        labels = labels_of(kb)
        assert "🏠 Главная" in labels, (name, labels)
        assert "Назад" in labels, (name, labels)
    print("1. «🏠 Главная» есть на 11 общих клавиатурах: OK")


async def check_sections(vk):
    # Верхний уровень и «📋 Меню»: каждый раздел → «🏠 Главная» → главный экран.
    sections = [
        "🏗 Строительство", "🏞 Владения", "⚔ Армия", "🗺 Карта",
        "📜 Исследования", "🛒 Рынок", "🤝 Братчина", "📋 Меню",
        "🏰 Город", "⏳ Текущие дела", "ℹ Инфо", "⚙ Настройки",
        "🏆 Списки", "📜 Свитки", "📜 Вести", "🏅 Достижения",
        "📚 Поручения", "🏳 Знамёна", "⚡ Бонусы",
    ]
    for label in sections:
        await press(vk, label)
        out = await press(vk, "🏠 Главная")
        m = await menu_of(vk)
        assert m == "main", (label, m, out[:200])
        assert "🏰" in out, (label, out[:200])
    print("2. «🏠 Главная» возвращает домой из 19 разделов: OK")


async def check_nested(vk):
    # Подменю: кнопка ведёт домой, а не на шаг назад.
    paths = [
        ("⚔ Армия", "⚔ Найм"),
        ("⚔ Армия", "🏠 Гарнизоны"),
        ("🏗 Строительство", "1"),
        ("📋 Меню", "🏆 Списки"),
        ("📋 Меню", "🏆 Списки", "🏰 Города"),
    ]
    for path in paths:
        for step in path:
            await press(vk, step)
        out = await press(vk, "🏠 Главная")
        m = await menu_of(vk)
        assert m == "main", (path, m, out[:200])
        assert "🏰" in out, (path, out[:200])
    print("3. «🏠 Главная» возвращает домой из 5 подменю: OK")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_home_button.db")
    await db.init_db()
    vk = 999640
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)

    check_common_keyboards()
    await check_sections(vk)
    await check_nested(vk)
    print("\nКНОПКА «ГЛАВНАЯ»: ВСЁ ЗЕЛЕНОЕ")


if __name__ == "__main__":
    asyncio.run(main())
