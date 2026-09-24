# -*- coding: utf-8 -*-
"""Найм и роспуск войск после переделки раздела «Армия».

Проверяем живым роутером (route_message):
  * раздел «Армия» — подменю (Найм, Гарнизоны, Витязи);
  * на экране «Найм» кнопки подписаны родами войск, а кнопок роспуска нет;
  * тап по роду («Пехота») открывает карточку рода, «Назад» возвращает в «Найм»;
  * цифра на экране найма по-прежнему открывает карточку рода;
  * роспуск — только командой: «распустить <род> <число>», без числа — вопрос;
  * «распустить все <род>» снимает род целиком, короткие формы («птицы»,
    «обоз») работают;
  * в справке перечислены рода так, как их понимают команды.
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
    await db.set_army(vk, {"melee": 100, "carrier": 50, "flying": 10})

    # 1. Раздел «Армия» — подменю.
    msg = Msg(vk, "армия")
    await m.route_message(msg)
    hub_labels = _kb_labels(msg.keyboards)
    assert "⚔ Найм" in hub_labels and "🏠 Гарнизоны" in hub_labels, hub_labels
    assert "⚔ Витязи" in hub_labels, hub_labels
    print("1. раздел Армии — подменю:", hub_labels)

    # 2. Экран «Найм»: кнопки подписаны родами, кнопок роспуска нет.
    msg1 = Msg(vk, "⚔ Найм")
    await m.route_message(msg1)
    labels = _kb_labels(msg1.keyboards)
    print("Кнопки Найма:", labels)
    for title in ("Пехота", "Конница", "Стрелки", "Ловчие птицы", "Наёмники",
                  "Целители", "Жрецы", "Обозники"):
        assert title in labels, (title, labels)
    assert not any("Распустить" in lb for lb in labels), "кнопки роспуска убраны"
    assert (await db.get_player(vk))["menu"] == "hire"
    text = msg1.answers[-1]
    assert "распустить <род> <число>" in text, text
    assert "распустить все <род>" in text, text
    print("2. кнопки подписаны родами, кнопок роспуска нет — ок")

    # 3. Тап по каждому роду открывает его карточку, «Назад» возвращает в «Найм».
    msg_u = Msg(vk, "⚔ Найм")
    await m.route_message(msg_u)
    for u in m.UNITS:
        tap = Msg(vk, u.title)
        await m.route_message(tap)
        assert (await db.get_player(vk))["menu"] == "unit:{}".format(u.code), u.code
        assert u.title in tap.answers[-1], (u.title, tap.answers[-1])
    msg_b = Msg(vk, "Назад")
    await m.route_message(msg_b)
    assert (await db.get_player(vk))["menu"] == "hire"
    print("3. тап по каждому роду → его карточка, «Назад» → «Найм» — ок")

    # 4. Цифра на экране найма по-прежнему открывает карточку рода.
    msg_n = Msg(vk, "2")
    await m.route_message(msg_n)
    assert (await db.get_player(vk))["menu"] == "unit:melee", "цифра 2 — пехота"
    print("4. цифра на экране найма → карточка рода — ок")

    # 5. Команда без числа спрашивает количество, «Назад» возвращает в «Найм».
    msg2 = Msg(vk, "распустить пехота")
    await m.route_message(msg2)
    assert "Сколько" in msg2.answers[-1], msg2.answers
    assert (await db.get_player(vk))["menu"] == "dismiss:melee"
    msg5 = Msg(vk, "Назад")
    await m.route_message(msg5)
    assert (await db.get_player(vk))["menu"] == "hire"
    print("5. «распустить пехота» — вопрос о количестве и «Назад» — ок")

    # 6. Ввод числа → войско снято, 20% затрат возвращено.
    msg_req = Msg(vk, "распустить пехота")
    await m.route_message(msg_req)
    cost = unit_cost(m.UNIT_BY_CODE["melee"], "polyane")
    refund_20 = {r: int(v * 20 * 0.2) for r, v in cost.items() if int(v * 20 * 0.2) > 0}
    gold_before = (await db.get_player(vk))["gold"]
    msg3 = Msg(vk, "20")
    await m.route_message(msg3)
    army = await db.get_army(vk)
    after = await db.get_player(vk)
    print(f"6. пехота после: {army.get('melee')} (было 100), золото {gold_before} -> "
          f"{after['gold']}, ожидаемый возврат {refund_20}")
    assert army.get("melee", 0) == 80, army
    assert army.get("carrier", 0) == 50, army
    # Казна хранится целым числом + дробным остатком (res_frac), поэтому между
    # чтениями тик может перешагнуть целую границу на ±1 — допускаем это.
    assert abs((after["gold"] - gold_before) - refund_20["gold"]) <= 1, (
        after["gold"], gold_before, refund_20)
    assert after["menu"] == "hire", "после роспуска возвращаемся на экран Найма"
    print("6. роспуск 20 пехоты: -20 воинов, +{} золота — ок".format(refund_20["gold"]))

    # 7. Команда с числом распускает сразу, короткая форма рода работает.
    msg6 = Msg(vk, "распустить обоз 30")
    await m.route_message(msg6)
    army = await db.get_army(vk)
    assert army.get("carrier", 0) == 20, army
    print("7. «распустить обоз 30»: 50 -> 20 (короткая форма «обоз») — ок")

    msg7 = Msg(vk, "распустить птицы 4")
    await m.route_message(msg7)
    army = await db.get_army(vk)
    assert army.get("flying", 0) == 6, army
    print("8. «распустить птицы 4»: 10 -> 6 (короткая форма «птицы») — ок")

    # 8. «распустить все <род>» снимает род целиком.
    msg8 = Msg(vk, "распустить все обозники")
    await m.route_message(msg8)
    army = await db.get_army(vk)
    assert army.get("carrier", 0) == 0, army
    print("9. «распустить все обозники»: род снят целиком — ок")

    # 9. Нет войска — понятный ответ, а не молчание.
    msg9 = Msg(vk, "распустить стрелки 5")
    await m.route_message(msg9)
    assert "нет" in msg9.answers[-1].lower(), msg9.answers
    print("10. «распустить стрелки 5» без стрелков — понятный ответ — ок")

    # 10. Справка: рода перечислены так, как их понимают команды.
    from screens.commands import INFO_SECTIONS
    from game.units import command_names, resolve_unit
    unit_block = next(t for k, _l, t in INFO_SECTIONS if k == "рода")
    assert "Рода войск" in unit_block, unit_block
    for u in m.UNITS:
        names = command_names(u.code)
        assert names[0] in unit_block, names
        for n in names:
            if n != names[0]:
                assert resolve_unit(n) and resolve_unit(n).code == u.code, n
    print("11. справка перечисляет рода, и все формы реально понимаются — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ПРОЙДЕНЫ")


asyncio.run(main())
