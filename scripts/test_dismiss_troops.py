# -*- coding: utf-8 -*-
"""Роспуск войск с экрана «Найм» (подраздел раздела «Армия»).

Проверяем живым роутером (route_message):
  * раздел «Армия» — это подменю (Найм, Гарнизоны, Витязи);
  * на экране «Найм» под родами с войском есть кнопки «💸 Распустить <род>»;
  * нажатие кнопки спрашивает «Сколько распустить?»;
  * ввод числа снимает войско и возвращает 20% затрат на найм;
  * «Назад» из запроса количества возвращает на экран «Найм»;
  * текстовая команда «распустить <род> <n>» распускает сразу.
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
from game.units import unit_cost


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
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_dismiss.db")
    await db.init_db()
    vk = 999501

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        await d.commit()
    await db.set_army(vk, {"melee": 100, "carrier": 50})

    # 1. Раздел «Армия» — подменю; кнопки роспуска живут на экране «Найм».
    msg = Msg(vk)
    msg.text = "армия"
    await m.route_message(msg)
    hub_labels = _kb_labels(msg.keyboards)
    assert "⚔ Найм" in hub_labels and "🏠 Гарнизоны" in hub_labels, hub_labels
    assert "⚔ Витязи" in hub_labels, hub_labels
    print("1. раздел Армии — подменю:", hub_labels)

    msg1 = Msg(vk)
    msg1.text = "⚔ Найм"
    await m.route_message(msg1)
    labels = _kb_labels(msg1.keyboards)
    print("Кнопки Найма:", labels)
    assert any("Распустить пехота" in lb for lb in labels), labels
    assert any("Распустить обозники" in lb for lb in labels), labels
    assert all("Распустить стрелки" not in lb for lb in labels), "нет войска — нет кнопки"
    assert (await db.get_player(vk))["menu"] == "hire"
    print("1a. кнопки роспуска под родами с войском — ок")

    # 2. Нажатие кнопки → запрос количества.
    msg2 = Msg(vk)
    msg2.text = "💸 Распустить пехота"
    await m.route_message(msg2)
    assert "Сколько" in msg2.answers[-1], msg2.answers
    menu = await db.get_player(vk)
    assert menu["menu"] == "dismiss:melee", menu["menu"]
    print("2. кнопка спрашивает «Сколько распустить?» — ок")

    # 3. Ввод числа → войско снято, 20% затрат возвращено.
    cost = unit_cost(m.UNIT_BY_CODE["melee"], "polyane")
    refund_20 = {r: int(v * 20 * 0.2) for r, v in cost.items() if int(v * 20 * 0.2) > 0}
    before = await db.get_player(vk)
    gold_before = before["gold"]
    msg3 = Msg(vk)
    msg3.text = "20"
    await m.route_message(msg3)
    army = await db.get_army(vk)
    after = await db.get_player(vk)
    print(f"3. пехота после: {army.get('melee')} (было 100), золото {gold_before} -> {after['gold']}, "
          f"ожидаемый возврат {refund_20}")
    assert army.get("melee", 0) == 80, army
    assert army.get("carrier", 0) == 50, army
    # Казна хранится целым числом + дробным остатком (res_frac), поэтому между
    # чтениями тик может перешагнуть целую границу на ±1 — допускаем это.
    assert abs((after["gold"] - gold_before) - refund_20["gold"]) <= 1, (
        after["gold"], gold_before, refund_20)
    assert after["menu"] == "hire", "после роспуска возвращаемся на экран Найма"
    print("3. роспуск 20 пехоты: -20 воинов, +{} золота — ок".format(refund_20["gold"]))

    # 4. «Назад» из запроса количества возвращает на экран «Найм».
    msg4 = Msg(vk)
    msg4.text = "💸 Распустить обозники"
    await m.route_message(msg4)
    msg5 = Msg(vk)
    msg5.text = "Назад"
    await m.route_message(msg5)
    labels5 = _kb_labels(msg5.keyboards)
    assert any("Распустить" in lb for lb in labels5), labels5
    print("4. «Назад» из запроса количества -> экран Найма — ок")

    # 5. Текстовая команда распускает сразу.
    msg6 = Msg(vk)
    msg6.text = "распустить обозники 30"
    await m.route_message(msg6)
    army = await db.get_army(vk)
    assert army.get("carrier", 0) == 20, army
    print("5. «распустить обозники 30»: 50 -> 20 — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
