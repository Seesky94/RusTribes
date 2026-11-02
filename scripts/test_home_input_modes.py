# -*- coding: utf-8 -*-
"""«🏠 Главная» выходит из режима ввода, не подставляя себя в значение.

Режимы ввода (переименование города, ник, название братчины, клетка крепости,
цель общего похода, номер записи журнала, роспуск войска) ловят ЛЮБОЙ текст
следующего сообщения. Если бы навигация разбиралась после них, нажатие
«🏠 Главная» записалось бы в название города или в ник.

Проверяется: из каждого режима кнопка возвращает на главный экран, а
сохранённые значения остаются прежними.
"""
import asyncio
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


async def state(vk):
    p = await db.get_player(vk)
    return (p["menu"] or "") if p else ""


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_home_input.db")
    await db.init_db()
    vk = 999650
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)
    await db.set_city_name(vk, "Китеж")

    # Режимы, которые открываются настоящей командой.
    entered = [
        ("переименование города", "переименовать", "input:city_name"),
        ("ник", "ник", "input:nick"),
        ("название братчины", "братчина создать", "input:clan_name"),
        ("номер записи журнала", "журнал вернуть", "input:journal_refund"),
    ]
    for name, command, expected in entered:
        await press(vk, command)
        assert await state(vk) == expected, (name, await state(vk))
        out = await press(vk, "🏠 Главная")
        assert await state(vk) == "main", (name, await state(vk), out[:200])
    print("1. «Главная» выводит из 4 режимов ввода по команде: OK")

    # Режимы, которые ставит сама игра после ответа: клетка крепости, цель
    # общего похода, количество при роспуске.
    placed = [
        ("клетка крепости", "input:keep_found"),
        ("клетка крепости (координаты)", "input:keep_coords:Китеж"),
        ("цель общего похода", "input:campaign_target"),
        ("роспуск войска", "dismiss:melee"),
    ]
    for name, menu in placed:
        await db.set_menu(vk, menu)
        await press(vk, "🏠 Главная")
        assert await state(vk) == "main", (name, await state(vk))
    print("2. «Главная» выводит из 4 режимов, поставленных игрой: OK")

    # Значения не подменились кнопкой.
    player = await db.get_player(vk)
    assert player["city_name"] == "Китеж", player["city_name"]
    assert player["name"] == "Тест", player["name"]
    assert await db.get_member_clan(vk) is None, "братчина не должна создаться"
    assert await db.get_keep(int((await db.get_member_clan(vk) or {"id": 0})["id"])) is None \
        if await db.get_member_clan(vk) else True
    print("3. «🏠 Главная» не попала ни в город, ни в ник, ни в братчину: OK")

    print("\n«ГЛАВНАЯ» В РЕЖИМАХ ВВОДА: OK")


if __name__ == "__main__":
    asyncio.run(main())
