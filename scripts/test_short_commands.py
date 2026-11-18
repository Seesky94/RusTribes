"""Короткие команды без явной цели работают: карточка здания → улучшить/
снести, свиток N, исследования цифрой, цифровая навигация строительства."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as game_main
from game.buildings import BUILDING_BY_CODE


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


async def reset(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "researches", "buffs"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_short.db")
    await db.init_db()
    vk = 999401
    await reset(vk)
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 60, 60)
    await db.save_resources(vk, {"gold": 50000, "wood": 50000, "grain": 50000,
                                 "stone": 50000, "iron": 50000, "silver": 100})
    for code, lvl in (("dvor_druzhiny", 1), ("kapishche", 1), ("chastokol", 1)):
        await db.start_construction(vk, code, lvl, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))
    await db.save_resources(vk, {"gold": 50000, "wood": 50000, "grain": 50000,
                                 "stone": 50000, "iron": 50000, "silver": 100})

    # 1. Цифровая навигация строительства: раздел → здание.
    out = await send(vk, "Строительство")
    assert "выбери раздел" in out, out
    out = await send(vk, "2")  # добывающие
    assert "Добывающие" in out, out
    out = await send(vk, "1")  # двор дровосека
    assert "Двор дровосека" in out and "Уровень: 0/10" in out, out
    print("1. строительство → раздел → здание цифрой: OK")

    # 2. «Улучшить <название>» из карточки здания строит.
    out = await send(vk, "🏗 Улучшить Двор дровосека")
    assert "стройка до ур. 1" in out, out
    print("2. «🏗 Улучшить Двор дровосека» запускает стройку: OK")

    # 3. Снос зданий убрали: команда отказывает, здание остаётся.
    # Стройку из пункта 2 доводим до конца её же путём: заявка уже взята.
    await db.finish_constructions(vk, int(time.time()) + 10 ** 9)
    out = await send(vk, "🧱 Снести Двор дровосека")
    assert "убрали" in out, out
    levels = await db.get_levels(vk)
    assert levels["dvor_drovoseka"]["level"] == 1, levels["dvor_drovoseka"]
    print("3. Снос зданий убран — команда отказывает, здание цело: OK")

    # 4. «свиток N» покупает свиток по номеру.
    out = await send(vk, "📜 Свитки")
    assert "Лавка свитков" in out, out
    out = await send(vk, "1")
    assert "Активирован" in out, out
    print("4. «свиток 1» активирует первый свиток: OK")

    # 5. Исследования цифрой: раздел → цифра → исследование.
    out = await send(vk, "Исследования")
    assert "Выбери раздел" in out, out
    out = await send(vk, "исследования хозяйство")
    assert "Доступные науки" in out, out
    out = await send(vk, "1")
    assert "исследование" in out.lower(), out
    print("5. исследования → раздел → цифра начинает исследование: OK")

    # 5а. Кнопки разделов с многословными названиями тоже открывают раздел:
    # «Походы и разведка» и «Ратное дело» раньше падали в «Не понял команду».
    out = await send(vk, "🏹 Походы и разведка")
    assert "Доступные науки" in out, out
    out = await send(vk, "Исследования")
    out = await send(vk, "⚔️ Ратное дело")
    assert "Доступные науки" in out, out
    print("5а. кнопки «Походы и разведка» / «Ратное дело» открывают разделы: OK")

    # 6. Вне диапазона — понятный ответ, а не тишина.
    out = await send(vk, "📜 Свитки")
    out = await send(vk, "99")
    assert "от 1 до" in out, out
    print("6. свиток вне диапазона даёт подсказку: OK")

    # 7. «Назад» из разделов строительства ведёт на главный экран (не зацикливается).
    out = await send(vk, "Строительство")
    assert "выбери раздел" in out, out
    out = await send(vk, "Назад")
    assert "выбери раздел" not in out, "«Назад» зациклил строительство: " + out
    assert "новое городище" in out.lower(), "«Назад» не вернул на главный: " + out
    print("7. «Назад» из строительства выходит на главный экран: OK")

    # 8. «Назад» из списка зданий категории ведёт к разделам строительства.
    out = await send(vk, "Строительство")
    out = await send(vk, "2")
    assert "Добывающие" in out, out
    out = await send(vk, "Назад")
    assert "выбери раздел" in out, "«Назад» из категории не вернул к разделам: " + out
    print("8. «Назад» из категории ведёт к разделам строительства: OK")

    # 9. Прыжок по карте: координаты в игре пишут как «(100;100)», и такие же
    # строки должны вести карту к нужному участку — а не в «Не понял команду».
    for jump in ("карта 5 5", "Карта 5;5", "Карта (5;5)", "карта 5:5", "КАРТА 5 5"):
        out = await send(vk, jump)
        assert "участок 0–9 × 0–9" in out, jump + ": " + out[:120]
    out = await send(vk, "карта 5;5")
    assert "Прыжок к другому участку" in out, out[:200]
    out = await send(vk, "Карта 5")
    assert "Куда прыгнуть" in out, out
    print("9. «Карта 5 5» и «Карта 5;5» ведут к участку, а не в «не понял»: OK")

    await reset(vk)
    print("\nТЕСТ КОРОТКИХ КОМАНД ПРОЙДЕН")


asyncio.run(main())
