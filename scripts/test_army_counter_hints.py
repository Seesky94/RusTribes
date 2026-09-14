"""Список «Найма» — только рода и число дома, без таблицы преимуществ.

Эффективность против родов живёт в карточке юнита (тап по строке), где она и
нужна: в списке найма это был шум. Карточка показывает обе стороны таблицы —
«Сильна против» и «Уязвима к»."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_army_hints.db")
    await db.init_db()
    vk = 999901
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM players WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 40, 40)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    await db.add_army(vk, "melee", 10)
    await db.add_army(vk, "carrier", 5)

    out = await send(vk, "Найм")
    assert "⚔ Найм —" in out, out
    assert "1. Обозники ×5\n" in out, out
    assert "2. Пехота ×10\n" in out, out
    # Ненанятые — род без счёта и без подсказок.
    assert "3. Конница\n" in out, out
    assert "4. Стрелки\n" in out, out
    assert "5. Ловчие птицы\n" in out, out
    assert "6. Целители\n" in out, out
    # Таблицы преимуществ в списке найма больше нет — она в карточке рода.
    assert "против конницы" not in out, out
    assert "против стрелков" not in out, out
    assert "против пехоты" not in out, out
    print("Список найма без таблицы преимуществ: OK")

    # Карточка найма: обе стороны таблицы преимуществ.
    assert m.counter_matchup("melee") == "⚔ Сильна против: конница +20%\n🛡 Уязвима к: стрелки +20%"
    assert "ловчие птицы +25%" in m.counter_matchup("ranged"), \
        "стрелки уязвимы к птицам +25%"
    assert m.counter_matchup("healer") == "", "юнит без отношений не даёт строку"
    out_card = await send(vk, "2")
    assert "Сильна против: конница +20%" in out_card, out_card
    assert "Уязвима к: стрелки +20%" in out_card, out_card
    print("Карточка найма: «Сильна против / уязвима к» — обе стороны: OK")
    print("Эффективность против родов: только в карточке, не в списке найма")


asyncio.run(main())
