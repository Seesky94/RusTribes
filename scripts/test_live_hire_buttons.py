"""Живой сценарий найма через интерфейс: кнопки -> наём 2 пехоты -> ровно +2.

Прогоняем реальный диспетчер route_message (как нажимал бы игрок в ВК) и
настоящий фон. задачник training_sweeper (время ускорено), а не пишем в
armies вручную. Проверяем, что найм НЕ удваивается (нанял 2 -> +2, не +4).
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from game import sweepers as gsweepers
from game.units import UNIT_BY_CODE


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


async def _clear(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def _setup(vk):
    await db.create_player(vk, "Тест", "polyane")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET map_x=10, map_y=10 WHERE vk_id=?", (vk,))
        # Мечному строю нужен «dvor_druzhiny» ур.1 и зажиточная казна на 2 юнитов.
        await d.execute("UPDATE buildings SET level = 1 WHERE vk_id = ? AND code = 'dvor_druzhiny'", (vk,))
        await d.execute("UPDATE players SET gold=10000, wood=10000, grain=10000, iron=10000 WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import tempfile
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_live_hire.db")
    await db.init_db()
    vk = 9_999_021
    await _clear(vk)
    await _setup(vk)
    baseline = await db.get_army(vk)  # новые игроки получают начальное войско
    base_melee = baseline.get("melee", 0)

    # 1. Кнопка «армия» -> раздел-подменю, затем «Найм» -> список родов.
    msg = Msg(vk, "армия")
    await m.route_message(msg)
    last = msg.answers[-1]
    assert "⚔ Армия —" in last and "Выбери раздел" in last, last
    assert "⚔ Найм" in _kb_labels(msg.keyboards), _kb_labels(msg.keyboards)
    msg1 = Msg(vk, "⚔ Найм")
    await m.route_message(msg1)
    last1 = msg1.answers[-1]
    assert "⚔ Найм —" in last1 and "📋 Очереди найма" in last1, last1
    # Роспуск живёт командой (кнопок роспуска на экране нет).
    assert "распустить" in last1, last1
    hire_kb = _kb_labels(msg1.keyboards)
    for title in ("Обозники", "Пехота", "Конница", "Стрелки", "Ловчие птицы",
                  "Целители", "Жрецы", "Наёмники"):
        assert title in hire_kb, (title, hire_kb)
    assert not any("Распустить" in lb for lb in hire_kb), hire_kb
    print("1. кнопка «армия» открыла подменю, «Найм» — роды кнопками, без роспуска — ок")

    # 2. Тап по роду («Пехота») -> карточка, меню=unit:melee. Цифра «2» тоже
    #    открывает карточку Пехоты — этот путь проверяем ниже.
    msg2 = Msg(vk, "2")
    await m.route_message(msg2)
    card = msg2.answers[-1]
    assert "Пехота" in card and "Цена:" in card, card
    assert "Нанять 1" in _kb_labels(msg2.keyboards), _kb_labels(msg2.keyboards)
    print("2. кнопка «2» открыла карточку Пехоты — ок")

    # 3. Найм ровно 2 (кнопок на «2» нет — игрок вводит «Нанять 2»).
    msg3 = Msg(vk, "Нанять 2")
    await m.route_message(msg3)
    hire = msg3.answers[-1]
    assert "Найм начат: Пехота ×2" in hire, hire
    rows = await db.get_trainings(vk)
    assert len(rows) == 1 and rows[0]["slot"] == "melee" and rows[0]["count"] == 2, rows
    assert await db.get_army(vk) == baseline, "войско не должно меняться до готовности"
    print("3. «Нанять 2» поставил очередь Пехота ×2, войско пока на месте — ок")

    # 4. Время созрело (ускоряем готовность), реальный sweeper зачисляет +2.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE trainings SET ready_at = ? WHERE vk_id = ?", (int(time.time()), vk))
        await d.commit()

    sent = []
    orig_sleep = m.asyncio.sleep
    orig_notify = gsweepers.notify

    async def _fast_sleep(a=None, *args, **kw):
        await orig_sleep(0.02)

    async def _track_notify(vk_id, text, **kw):
        sent.append((vk_id, text))

    m.asyncio.sleep = _fast_sleep
    gsweepers.notify = _track_notify
    try:
        task = asyncio.create_task(m.training_sweeper())
        for _ in range(50):
            if (await db.get_army(vk)).get("melee", 0) == base_melee + 2:
                break
            await orig_sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    finally:
        m.asyncio.sleep = orig_sleep
        gsweepers.notify = orig_notify

    army = await db.get_army(vk)
    expected = dict(baseline)
    expected["melee"] = base_melee + 2
    assert army == expected, f"найм удвоился или потерялся: {army}, ждали {expected}"
    confirms = [t for _, t in sent if "Найм завершён" in t and "×2" in t]
    assert len(confirms) == 1, f"уведомлений о завершении должно быть ровно одно: {sent}"
    assert await db.get_trainings(vk) == [], "очередь найма должна освободиться"
    print(f"4. готово: пехота {base_melee}→{expected['melee']} (ровно +2), уведомление одно — ок")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()
    print("\nВСЕ ТЕСТЫ ЖИВОГО НАЙМА ПРОЙДЕНЫ")


asyncio.run(main())