# -*- coding: utf-8 -*-
"""Кнопка «⚔ Встретить» на экране «🗺 Походы».

Раньше вылазку можно было вывести только командой или кнопкой из уведомления:
пролистал сообщение — и врага приходилось встречать вслепую. Теперь у каждой
чужой рати, идущей именно на твой город, в «Походах» есть кнопка, а её номер
написан и в тексте строки.

Проверяем живьём (route_message):
  * рать идёт на мой город → в тексте есть строка про встречу, в клавиатуре —
    кнопка «⚔ Встретить N»;
  * нажатие кнопки выводит рать ровно на ЭТУ рать, даже если ратей несколько;
  * рать идёт не на мой город → кнопки нет;
  * своя/союзная рать → кнопки нет (своих не встречают);
  * без Гильдии разведчиков дозор молчит и кнопок нет;
  * кнопка от старого сообщения (рати уже нет) отвечает понятно и никого не
    отправляет в поход.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m

A, B = 700101, 700102          # враг и оборона
A2 = 700103                    # второй враг
A_POS, B_POS = (30, 35), (40, 40)


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


def labels(keyboards):
    out = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                out.extend(b.get("action", {}).get("label", "") for b in row)
        except Exception:
            continue
    return out


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return msg


async def fresh(guild=3):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_hunts_meet.db")
    await db.init_db()
    # Оба врага стартуют в зоне дозора обороны (обзор 15 клеток на ур.3),
    # иначе их рати в «Походах» просто не видны.
    for vk, name, (x, y) in ((A, "Враг", A_POS), (A2, "Второй враг", (50, 45)),
                             (B, "Оборона", B_POS)):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, x, y)
    await db.set_city_name(B, "Тестилка")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=? WHERE vk_id=? AND code='scout_guild'",
                        (guild, B))
        await d.commit()


async def attack(vk, target, army, duration=600):
    await db.set_army(vk, army)
    moved = await db.get_army(vk)
    await db.add_army_multi(vk, {s: -c for s, c in moved.items()})
    return await db.start_march(vk, target[0], target[1], moved,
                                int(time.time()) + duration, kind="attack")


async def test_button_and_press():
    await fresh()
    march = await attack(A, B_POS, {"melee": 200, "ranged": 50})
    msg = await send(B, "🗺 Походы")
    text = " ".join(msg.answers)
    # Рать названа тем, на кого идёт, а выход навстречу — кнопкой при ней,
    # а не строкой-подсказкой (тексты не разжёвывают пути кнопок).
    assert "Тестилка" in text, text
    button = "⚔ Встретить {}".format(march["id"])
    # Кнопка живёт в клавиатуре, а не строкой в тексте экрана.
    assert button in labels(msg.keyboards), labels(msg.keyboards)

    # Нажатие кнопки выводит рать именно на эту рать.
    await db.set_army(B, {"melee": 60})
    press = await send(B, button)
    assert "вышла навстречу" in press.answers[-1], press.answers
    meets = await db.get_active_marches(int(time.time()) + 10)
    meet = next((x for x in meets if x["kind"] == "meet"), None)
    assert meet is not None, meets
    assert int(meet["target_id"]) == int(march["id"]), meet
    print("1. кнопка «⚔ Встретить N» в «Походах» выводит рать на эту рать — ок")


async def test_two_raids_pick_exact():
    await fresh()
    first = await attack(A, B_POS, {"melee": 100})
    second = await attack(A2, B_POS, {"melee": 80})
    msg = await send(B, "🗺 Походы")
    text = " ".join(msg.answers)
    assert "Тестилка" in text, text
    # У каждой рати своя кнопка встречи всей ратью — в клавиатуре (рядом
    # стоят кнопки «отрядом», их в этот счёт не берём).
    meets_all = [x for x in labels(msg.keyboards)
                 if x.startswith("⚔ Встретить") and "отрядом" not in x]
    assert len(meets_all) == 2, labels(msg.keyboards)
    assert len([x for x in labels(msg.keyboards) if "отрядом" in x]) == 2, \
        labels(msg.keyboards)

    # Жмём кнопку второй рати: вылазка должна пойти за ней, а не за первой.
    await db.set_army(B, {"melee": 60})
    await send(B, "⚔ Встретить {}".format(second["id"]))
    meet = next((x for x in await db.get_active_marches(int(time.time()) + 10)
                 if x["kind"] == "meet"), None)
    assert meet is not None and int(meet["target_id"]) == int(second["id"]), meet
    print("2. две рати на город: кнопка бьёт точно по своей — ок")


async def test_only_my_city():
    await fresh()
    # Рать идёт мимо — её цель не наш город: встречать нельзя, кнопки нет.
    await attack(A, (42, 42), {"melee": 120})
    msg = await send(B, "🗺 Походы")
    assert not [x for x in labels(msg.keyboards) if x.startswith("⚔ Встретить")], \
        labels(msg.keyboards)
    assert "навстречу" not in " ".join(msg.answers), msg.answers
    print("3. рать идёт не на мой город — кнопки встречи нет — ок")


async def test_friendly_not_offered():
    await fresh()
    clan = await db.create_clan(A, "Братчина")
    await db.join_clan(B, clan)
    await attack(A, B_POS, {"melee": 120})
    msg = await send(B, "🗺 Походы")
    assert not [x for x in labels(msg.keyboards) if x.startswith("⚔ Встретить")], \
        labels(msg.keyboards)
    print("4. рать братчины встрече не предлагается — ок")


async def test_no_guild_no_button():
    await fresh(guild=0)
    await attack(A, B_POS, {"melee": 120})
    msg = await send(B, "🗺 Походы")
    assert not [x for x in labels(msg.keyboards) if x.startswith("⚔ Встретить")], \
        labels(msg.keyboards)
    print("5. без Гильдии разведчиков дозор молчит — кнопок нет — ок")


async def test_stale_button():
    await fresh()
    march = await attack(A, B_POS, {"melee": 120})
    await db.delete_march_by_id(march["id"])
    await db.set_army(B, {"melee": 60})
    press = await send(B, "⚔ Встретить {}".format(march["id"]))
    assert "не видно" in press.answers[-1], press.answers
    meets = [x for x in await db.get_active_marches(int(time.time()) + 10)
             if x["kind"] == "meet"]
    assert not meets, meets
    assert await db.get_army(B), "войско должно остаться дома"
    print("6. кнопка от старого сообщения: рать никуда не ушла — ок")


async def test_half_meet():
    """«⚔ Встретить отрядом N» — навстречу идёт половина рати."""
    await fresh()
    march = await attack(A, B_POS, {"melee": 200})
    await db.set_army(B, {"melee": 60, "carrier": 4})
    await send(B, "⚔ Встретить отрядом {}".format(march["id"]))
    meet = next((x for x in await db.get_active_marches(int(time.time()) + 10)
                 if x["kind"] == "meet"), None)
    assert meet is not None
    assert meet["army"] == {"melee": 30, "carrier": 4}, meet["army"]
    left = await db.get_army(B)
    assert left.get("melee", 0) == 30, left
    print("7. «встретить отрядом» ведёт половину рати — ок")


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    await test_button_and_press()
    await test_two_raids_pick_exact()
    await test_only_my_city()
    await test_friendly_not_offered()
    await test_no_guild_no_button()
    await test_stale_button()
    await test_half_meet()
    print("\nТЕСТЫ КНОПКИ ВСТРЕЧИ ПРОЙДЕНЫ")


asyncio.run(main())
