# -*- coding: utf-8 -*-
"""Ник игрока: смена имени в «Настройках».

Игроки заходят в игру без имени (в базе у всех «Игрок»), а имя — это подпись
игрока в боях, братчине, дипломатии и рейтинге, поэтому ник задаётся отдельно
от названия городища и должен быть один на всех.

Проверяем живым роутером (route_message):
  * «настройки» показывают текущее имя и кнопку «👤 Сменить имя», кнопка ведёт
    в пошаговый ввод;
  * «ник Волк» меняет имя, профиль сразу показывает новое;
  * «ник» без имени спрашивает и ждёт ввода, «Назад» возвращает в настройки;
  * отказы: слишком коротко, слишком длинно, без букв — имя не меняется, экран
    ввода остаётся, чтобы можно было сразу написать другое;
  * ник уникален без учёта регистра, а своё же имя не считается занятым;
  * по нику работает поиск «игрок <имя>».
"""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m

A, B, C = 999401, 999402, 999403


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


def kb_labels(message):
    labels = []
    for kb in message.keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                labels.extend(btn.get("action", {}).get("label", "") for btn in row)
        except Exception:
            continue
    return labels


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return msg


async def out(vk, text):
    msg = await send(vk, text)
    return " ".join(msg.answers)


async def menu_of(vk):
    return (await db.get_player(vk))["menu"]


async def name_of(vk):
    return (await db.get_player(vk))["name"]


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_nick.db")
    await db.init_db()
    await db.create_player(A, "Игрок", "polyane")
    await db.create_player(B, "Игрок", "polyane")
    await db.create_player(C, "Игрок", "polyane")
    for vk, city, (x, y) in ((A, "Тестилка", (10, 10)), (B, "Коноха", (70, 70)),
                             (C, "Глушь", (30, 30))):
        await db.set_city_name(vk, city)
        await db.set_coords(vk, x, y)

    # 1. Настройки показывают имя и дают кнопку смены ника.
    msg = await send(A, "настройки")
    text = " ".join(msg.answers)
    assert "Игрок" in text and "ник" in text, text
    assert "👤 Сменить имя" in kb_labels(msg), kb_labels(msg)
    assert m.norm("👤 Сменить имя") == "ник", m.norm("👤 Сменить имя")
    assert await menu_of(A) == "settings", await menu_of(A)
    print("1. настройки: видно текущее имя и кнопку смены ника — ок")

    # 2. «ник Волк» меняет имя, профиль показывает новое.
    text = await out(A, "ник Волк")
    assert "Волк" in text, text
    assert await name_of(A) == "Волк", await name_of(A)
    assert "Волк" in await out(A, "главная"), "профиль не показывает ник"
    print("2. «ник Волк» — имя сменилось и видно в профиле — ок")

    # 3. Кнопка «👤 Сменить имя» спрашивает имя и ждёт ввода.
    msg = await send(A, "👤 Сменить имя")
    assert "Как тебя звать" in msg.answers[-1], msg.answers
    assert await menu_of(A) == "input:nick", await menu_of(A)
    text = await out(A, "Волчица")
    assert await name_of(A) == "Волчица", await name_of(A)
    assert "Волчица" in text, text
    assert await menu_of(A) == "main", await menu_of(A)
    print("3. кнопка «👤 Сменить имя» → ввод имени — ок")

    # 4. «Назад» из ввода имени возвращает в настройки, имя не меняется.
    await out(A, "ник")
    assert await menu_of(A) == "input:nick", await menu_of(A)
    text = await out(A, "назад")
    assert await menu_of(A) == "settings", await menu_of(A)
    assert "Настройки" in text, text
    assert await name_of(A) == "Волчица", await name_of(A)
    print("4. «Назад» из ввода ника — в настройки, имя цело — ок")

    # 5. Отказы: коротко, длинно, без букв. Имя не меняется, ввод не закрывается.
    for cmd, marker in (("ник В", "коротковато"),
                        ("ник " + "Я" * 21, "длинновато"),
                        ("ник 12345", "буква")):
        text = await out(A, cmd)
        assert marker in text, (cmd, text)
        assert await name_of(A) == "Волчица", (cmd, await name_of(A))
        assert await menu_of(A) == "input:nick", (cmd, await menu_of(A))
    print("5. короткий, длинный и цифровой ник — отказ — ок")

    # 6. Ник уникален без учёта регистра; своё же имя занятым не считается.
    text = await out(B, "ник вОлЧиЦа")
    assert "занято" in text, text
    assert await name_of(B) == "Игрок", await name_of(B)
    text = await out(A, "ник волчица")
    assert await name_of(A) == "волчица", await name_of(A)
    print("6. чужой ник занят (и в другом регистре), свой — можно — ок")

    # 7. Ник уникален и для поиска: «игрок <ник>» открывает чужой город.
    await db.set_menu(B, "main")
    await db.set_player_name(B, "Ярополк")
    text = await out(C, "игрок волчица")
    assert "Тестилка" in text, text
    print("7. «игрок <ник>» находит игрока по новому имени — ок")

    print("\nТЕСТЫ НИКА ПРОЙДЕНЫ")


asyncio.run(main())
