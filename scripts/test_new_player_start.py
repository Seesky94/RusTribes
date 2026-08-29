"""Старт нового игрока и «начать заново» из Настроек — реальными командами.

Новый игрок: «старт» → выбрать координаты «X Y» или «дальше» → город
появляется. «Начать заново» в Настройках стирает прогресс и позволяет начать
с нуля."""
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
    return p["menu"] if p else None


async def player_rows_alone(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute("SELECT COUNT(*) FROM players WHERE vk_id=?", (vk,))
        players = (await cur.fetchone())[0]
        cur = await d.execute("SELECT COUNT(*) FROM armies WHERE vk_id=?", (vk,))
        armies = (await cur.fetchone())[0]
        cur = await d.execute("SELECT COUNT(*) FROM buildings WHERE vk_id=?", (vk,))
        buildings = (await cur.fetchone())[0]
        return players, armies, buildings


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_new_player_start.db")
    await db.init_db()
    vk = 999777
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()

    # 1. Не-игрок → подсказка «старт».
    out = await press(vk, "привет")
    assert "Ты ещё не начал игру" in out, out
    assert await db.get_player(vk) is None
    print("1. не-игрок получает «напиши старт»: OK")

    # 2. «старт» → спрашивает координаты.
    out = await press(vk, "старт")
    assert "Выбери место" in out and "дальше" in out, out
    assert await menu_of(vk) == "start"
    print("2. «старт» предлагает выбрать место: OK")

    # 3. Некорректное сообщение — остаёмся в ожидании места.
    out = await press(vk, "как?)")
    assert "Выбери место" in out, out
    print("3. неверный ввод не сбивает старт: OK")

    # 4. «X Y» → город основан именно там.
    out = await press(vk, "67 69")
    assert "ты основал городище в (67;69)" in out.lower() or "основал городище в (67;69)" in out, out
    p = await db.get_player(vk)
    assert p["map_x"] == 67 and p["map_y"] == 69, (p["map_x"], p["map_y"])
    assert await menu_of(vk) == "main"
    print("4. координаты «67 69» — город основан на месте: OK")

    # 5. Прогресс накопился — потом его сотрём через «начать заново».
    await db.add_army(vk, "melee", 90)
    await db.save_resources(vk, {"gold": 5000})
    plc, armc, blc = await player_rows_alone(vk)
    assert armc > 0 and blc > 0
    print(f"5. накоплено: армий={armc}, зданий={blc}: OK")

    # 6. Настройки → «Начать заново» → подтверждение.
    out = await press(vk, "настройки")
    assert "Настройки" in out, out
    assert M.norm("💥 Начать заново") == "начать заново", "кнопка перезапуска не маршрутизируется"
    out = await press(vk, "💥 Начать заново")
    assert "безвозвратно" in out and "Начать игру заново" in out, out
    assert await menu_of(vk) == "restart:confirm"
    print("6. Настройки → «Начать заново» просит подтверждение: OK")

    # 7. Подтверждение стирает аккаунт и создаёт заново (с новым авто-местом).
    out = await press(vk, "✅ Да, начать заново")
    assert "основал городище" in out.lower(), out
    p = await db.get_player(vk)
    assert p is not None and p["gold"] < 5000, "прогресс должен стереться"
    assert p["map_x"] is not None
    assert await menu_of(vk) == "main"
    print("7. «начать заново» стёр прогресс и создал новый город: OK")

    print("\nТЕСТ СТАРТА НОВОГО ИГРОКА ПРОЙДЕН")


asyncio.run(main())