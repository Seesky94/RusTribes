"""Живой сценарий: найм через кнопки сразу двух родов войск (две очереди).

Прогоняем реальный диспетчер route_message (как нажимал бы игрок в ВК):
армия -> «2» (Пехота) -> «Нанять 2», затем армия -> «1» (Обозники) -> «Нанять 3».
Обе очереди идут параллельно; настоящий training_sweeper (время ускорено)
зачисляет каждую ровно один раз, с отдельным уведомлением на каждую очередь.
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
        await d.execute("UPDATE players SET gold=50000, wood=50000, grain=50000, iron=50000 WHERE vk_id=?", (vk,))
        # Пехоте нужен «Дружинный двор» ур.1 (обозникам ничего строить не надо).
        await d.execute("UPDATE buildings SET level = 1 WHERE vk_id = ? AND code = 'dvor_druzhiny'", (vk,))
        await d.commit()


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import tempfile
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_live_two_q.db")
    await db.init_db()
    vk = 9_999_022
    await _clear(vk)
    await _setup(vk)
    # Наука «Войсковая выучка» I — открывает вторую очередь найма.
    await db.learn_science(vk, "voysko1")
    assert await m.training_queue_limit(vk) == 2

    baseline = await db.get_army(vk)  # новые игроки получают начальное войско
    base_melee = baseline.get("melee", 0)
    base_carrier = baseline.get("carrier", 0)

    # 1. Кнопка «армия» -> подменю, «Найм» -> список родов.
    msg = Msg(vk, "армия")
    await m.route_message(msg)
    assert "⚔ Армия —" in msg.answers[-1], msg.answers[-1]
    msg_hire = Msg(vk, "⚔ Найм")
    await m.route_message(msg_hire)
    assert "Коснись рода кнопкой" in msg_hire.answers[-1], msg_hire.answers[-1]
    print("1. кнопка «армия» -> «Найм» открыла список родов — ок")

    # 2. Кнопка «2» (Пехота) -> карточка, затем «Нанять 2».
    msg2 = Msg(vk, "2")
    await m.route_message(msg2)
    assert "Пехота" in msg2.answers[-1] and "Цена:" in msg2.answers[-1], msg2.answers[-1]
    msg3 = Msg(vk, "Нанять 2")
    await m.route_message(msg3)
    assert "Найм начат: Пехота ×2" in msg3.answers[-1], msg3.answers[-1]
    print("2. Пехота ×2 поставлена в очередь — ок")

    # 3. Вторая очередь: кнопка «1» (Обозники) -> карточка, «Нанять 3».
    msg4 = Msg(vk, "армия")
    await m.route_message(msg4)
    await m.route_message(Msg(vk, "⚔ Найм"))
    msg5 = Msg(vk, "1")
    await m.route_message(msg5)
    assert "Обозники" in msg5.answers[-1] and "Цена:" in msg5.answers[-1], msg5.answers[-1]
    msg6 = Msg(vk, "Нанять 3")
    await m.route_message(msg6)
    assert "Найм начат: Обозники ×3" in msg6.answers[-1], msg6.answers[-1]
    rows = await db.get_trainings(vk)
    assert len(rows) == 2, rows
    slots = {r["slot"]: r["count"] for r in rows}
    assert slots == {"melee": 2, "carrier": 3}, slots
    assert await db.get_army(vk) == baseline, "войско не должно меняться до готовности"
    print("3. Обозники ×3 поставлены второй очередью: обе в работе, войско на месте — ок")

    # 4. Время созрело, реальный sweeper зачисляет обе очереди.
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
            army = await db.get_army(vk)
            if (army.get("melee", 0) >= base_melee + 2
                    and army.get("carrier", 0) >= base_carrier + 3):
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
    expected["carrier"] = base_carrier + 3
    assert army == expected, f"найм удвоился или потерялся: {army}, ждали {expected}"
    confirm_melee = [t for _, t in sent if "Найм завершён" in t and "пехота ×2" in t.lower()]
    confirm_carrier = [t for _, t in sent if "Найм завершён" in t and "обозники ×3" in t.lower()]
    assert len(confirm_melee) == 1, f"уведомление Пехота ×2 должно быть ровно одно: {sent}"
    assert len(confirm_carrier) == 1, f"уведомление Обозники ×3 должно быть ровно одно: {sent}"
    assert await db.get_trainings(vk) == [], "обе очереди должны освободиться"
    print(f"4. готово: пехота +2 ({base_melee}→{expected['melee']}), обозники +3 "
          f"({base_carrier}→{expected['carrier']}), по одному уведомлению на каждую — ок")

    await _clear(vk)
    print("\nТЕСТ ДВУХ ОЧЕРЕДЕЙ НАЙМА ПРОЙДЕН")


asyncio.run(main())
