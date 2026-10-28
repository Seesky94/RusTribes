# -*- coding: utf-8 -*-
"""Улучшение Городища через кнопки и команды.

Баг: в роутере проверка «Городище нельзя снести» стояла раньше ветки
улучшения, поэтому «🏗 Улучшить Городище» отвечало «Городище нельзя снести».
"""
import asyncio
import json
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
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


def _kb_labels(keyboards):
    labels = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                labels.extend(btn.get("action", {}).get("label", "") for btn in row)
        except Exception:
            continue
    return labels


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_gorodishe.db")
    await db.init_db()
    vk = 999801

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()

    # 1. Карточка Городища: есть «Улучшить», кнопки сноса нет ни у одного здания.
    for step in ("строительство", "1", "1"):
        msg = Msg(vk)
        msg.text = step
        await m.route_message(msg)
    labels = _kb_labels(msg.keyboards)
    print("Кнопки карточки:", labels)
    assert any("Улучшить Городище" in lb for lb in labels), labels
    assert not any("Снести" in lb for lb in labels), "кнопки сноса быть не должно"

    # 2. Кнопка «🏗 Улучшить Городище» начинает стройку (не снос).
    msg2 = Msg(vk)
    msg2.text = "🏗 Улучшить Городище"
    await m.route_message(msg2)
    out = msg2.answers[-1]
    print("2. ответ на улучшение:", out)
    assert "стройка до ур. 2" in out.lower(), out
    assert "нельзя снести" not in out.lower(), out
    levels = await db.get_levels(vk)
    assert levels["gorodishe"].get("target_level") == 2, levels["gorodishe"]

    # 3. Текстовая команда «улучшить городище» тоже работает.
    await db.finish_constructions(vk, int(__import__("time").time()) + 10 ** 6)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET gold=5000, wood=5000, stone=5000, grain=5000, iron=5000 WHERE vk_id=?", (vk,))
        await d.commit()
    msg3 = Msg(vk)
    msg3.text = "улучшить городище"
    await m.route_message(msg3)
    assert "стройка" in msg3.answers[-1].lower(), msg3.answers[-1]

    # 4. «Снести Городище» (и любого здания) — снос убран, отказ без изменений в базе.
    msg4 = Msg(vk)
    msg4.text = "🧱 Снести Городище"
    await m.route_message(msg4)
    assert "убрали" in msg4.answers[-1], msg4.answers[-1]
    levels4 = await db.get_levels(vk)
    assert levels4["gorodishe"]["level"] >= 1, levels4["gorodishe"]
    print("3-4. команда «улучшить городище» и отказ сноса — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
