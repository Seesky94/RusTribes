# -*- coding: utf-8 -*-
"""Предпросмотр улучшения здания: что игрок увидит до стройки.

Раньше этот тест сверял исходный текст `screens/construction.py` на подстроки и
разошёлся с живым экраном, как только строка «при улучшении» перестала быть
однострочной и в вызове появился `head=`. Теперь проверяем то, что реально
приходит игроку: открываем карточку Стены и избы и читаем ответ.

Что стережём:
- усиления идут столбиком («• »), а не одной длинной строкой;
- «🎁 Новое: …» — перк СЛЕДУЮЩЕГО уровня и только у того здания, у которого
  перки есть: раньше карточка звала перк стены для дома, пшни и Капища;
- строка уровня («📈 Улучшение: 0 → 1»), стоимость и время на месте.
"""
import asyncio
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
from game.buildings import BUILDING_BY_CODE, new_level_text
from screens.construction import send_building_detail


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def card(vk, player, code):
    """Открывает карточку здания и возвращает её текст."""
    msg = Msg(vk)
    await send_building_detail(msg, player, code)
    return "\n".join(msg.answers)


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_upgrade_preview.db")
    await db.init_db()
    vk = 999601
    await db.create_player(vk, "Зодчий", "polyane")
    player = await db.get_player(vk)

    # 1. Стена: усиления — пунктами, перк уровня — отдельной строкой.
    wall = await card(vk, player, "chastokol")
    assert "📈 При улучшении:" in wall, wall
    assert "• " in wall, wall
    assert "📈 Улучшение: 0 → 1" in wall, wall
    assert "Стоимость:" in wall and "Время:" in wall, wall
    perk = new_level_text(BUILDING_BY_CODE["chastokol"], 1)
    assert perk, "у первого уровня стены должен быть перк"
    assert "🎁 Новое — {}".format(perk) in wall, wall
    # Усиления стены стоят столбиком: одной строкой они уезжали далеко вправо.
    block = wall.split("📈 При улучшении:", 1)[1].split("🎁 Новое", 1)[0]
    assert block.count("\n  • ") >= 1, block
    print("1. карточка стены: пункты, перк уровня, стоимость и время: OK")

    # 2. Обычное здание не обещает перков стены и печатает строку одной записью.
    izba = await card(vk, player, "izby")
    assert "📈 При улучшении:" in izba, izba
    assert "🎁 Новое —" not in izba, izba
    assert "Земляной вал" not in izba and "Бойницы" not in izba, izba
    print("2. изба не приписывает себе перки стены: OK")

    # 3. Городище — не стена: тоже без перков.
    gorodishe = await card(vk, player, "gorodishe")
    assert "🎁 Новое —" not in gorodishe, gorodishe
    print("3. городище без перков уровня: OK")

    # 4. Неизвестный код не роняет экран.
    empty = await card(vk, player, "нет-такого")
    assert "Нет такого здания." in empty, empty
    print("4. неизвестное здание — вежливый отказ, а не падение: OK")


if __name__ == "__main__":
    asyncio.run(main())
    print("\nТЕСТЫ ПРЕДПРОСМОТРА УЛУЧШЕНИЯ: OK")
