"""Старт нового игрока и «начать заново» из Настроек — реальными командами.

Принудительный онбординг: первое сообщение сразу создаёт игрока, назначает
авто-координаты и выдаёт стартовый пакет. «Начать заново» в Настройках
стирает прогресс и создаёт город заново (с новым авто-местом)."""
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

    # 1. Не-игрок → принудительный онбординг: город создаётся сразу,
    #    координаты назначаются, а имя городища вводится следующим сообщением.
    out = await press(vk, "привет")
    assert "Добро пожаловать в «Племена Руси»" in out, out
    p = await db.get_player(vk)
    assert p is not None, "первое сообщение должно создать игрока"
    assert p["map_x"] is not None and p["map_y"] is not None, "координаты назначаются автоматически"
    assert await menu_of(vk) == "input:city_name"
    out = await press(vk, "Китеж")
    assert "названо" in out, out
    assert await menu_of(vk) == "main"
    print(f"1. онбординг: город создан на авто-месте ({p['map_x']};{p['map_y']}), имя введено: OK")

    # 2. Стартовый пакет на месте.
    plc, armc, blc = await player_rows_alone(vk)
    assert plc == 1 and armc > 0 and blc > 0, (plc, armc, blc)
    print(f"2. стартовый пакет: армий={armc}, зданий={blc}: OK")

    # 3. Накопим прогресс — потом сотрём через «начать заново».
    await db.add_army(vk, "melee", 90)
    await db.save_resources(vk, {"gold": 5000})
    print("3. прогресс накоплен (армия, золото): OK")

    # 4. Настройки → «Начать заново» → подтверждение.
    out = await press(vk, "настройки")
    assert "Настройки" in out, out
    assert M.norm("💥 Начать заново") == "начать заново", "кнопка перезапуска не маршрутизируется"
    out = await press(vk, "💥 Начать заново")
    assert "безвозвратно" in out and "Начать игру заново" in out, out
    assert await menu_of(vk) == "restart:confirm"
    print("4. Настройки → «Начать заново» просит подтверждение: OK")

    # 5. Подтверждение стирает аккаунт и создаёт заново (с новым авто-местом).
    out = await press(vk, "✅ Да, начать заново")
    assert "основал городище" in out.lower(), out
    p = await db.get_player(vk)
    assert p is not None and p["gold"] < 5000, "прогресс должен стереться"
    assert p["map_x"] is not None
    assert await menu_of(vk) == "main"
    print("5. «начать заново» стёр прогресс и создал новый город: OK")

    print("\nТЕСТ СТАРТА НОВОГО ИГРОКА ПРОЙДЕН")


asyncio.run(main())
