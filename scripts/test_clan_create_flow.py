"""Создание братчины: кнопка «Создать братчину» → ввод названия отдельным
сообщением (раньше «Тестилка» после подсказки отвечало «Не понял команду»)."""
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
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await M.route_message(msg)
    return " \n".join(msg.answers)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM clans WHERE leader_vk_id=?", (vk,))
        await d.execute("DELETE FROM clan_members WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clan_create.db")
    await db.init_db()
    vk = 999921
    await reset(vk)
    await db.create_player(vk, "Основатель", "polyane")
    await db.set_coords(vk, 50, 50)
    player = dict(await db.get_player(vk))

    out = await send(vk, "Братчина")
    assert "Ты пока не в братчине" in out, out
    print("1. открыли братчину без клана:", out.splitlines()[-1][:40])

    out = await send(vk, "братчина создать")
    assert "Напиши название братчины" in out, out
    p = await db.get_player(vk)
    assert p["menu"] in ("clan:create", "input:clan_name"), p["menu"]
    print("2. после «братчина создать» — ждём имя, меню clan:create: OK")

    out = await send(vk, "Тестилка")
    clan = await db.get_member_clan(vk)
    assert clan and clan["name"] == "Тестилка", clan
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    assert "Братчина «Тестилка»" in out
    print("3. имя «Тестилка» создало братчину, меню clan:main: OK")

    # Кнопка «Назад» из режима ввода имени ведёт обратно в меню братчины.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET menu='clan:create' WHERE vk_id=?", (vk,))
        await d.commit()
    out = await send(vk, "Назад")
    p = await db.get_player(vk)
    assert p["menu"] == "clan:main", p["menu"]
    assert "Братчина «Тестилка»" in out
    print("4. «Назад» из ввода имени ведёт обратно в меню братчины: OK")

    await reset(vk)
    print("\nТЕСТ СОЗДАНИЯ БРАТЧИНЫ ПРОЙДЕН")


asyncio.run(main())