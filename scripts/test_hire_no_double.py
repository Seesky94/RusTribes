"""Регрессия: найм не должен удваиваться.

Баг: training_sweeper вызывал finish_trainings_due (который сам уже
зачисляет войско в armies) и ещё раз add_army с тем же count -> нанял 2,
получил 4.

Проверяем реальное тело training_sweeper (sleep подменён на ноль):
войско приходит РОВНО из finish_trainings_due, повторного add_army нет.
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db


async def _clear(vk):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "armies", "trainings"):
            await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.commit()


async def main():
    import main as m
    from game import sweepers as gsweepers
    from game.units import UNIT_BY_CODE

    vk = 9_999_002
    await _clear(vk)
    u = UNIT_BY_CODE["melee"]

    # Старт найма 2 пехоты, время уже наступило.
    await db.get_player(vk)
    await db.start_training(vk, u.code, 2, int(time.time()) - 1)

    # Считаем повторные зачисления в armies и уведомления.
    calls = {"add_army": 0}
    sent = []
    original_sleep = m.asyncio.sleep
    original_add_army = db.add_army
    original_notify = gsweepers.notify

    def _track_add_army(*a, **kw):
        calls["add_army"] += 1
        return original_add_army(*a, **kw)

    async def _fast_sleep(a=None, *args, **kw):
        # Отдаём управление циклу (чтоб sweeper успел стартовать), но не ждём 5с.
        await original_sleep(0.02)

    async def _track_notify(vk_id, text, **kw):
        sent.append((vk_id, text))

    db.add_army = _track_add_army
    m.asyncio.sleep = _fast_sleep
    gsweepers.notify = _track_notify
    try:
        task = asyncio.create_task(m.training_sweeper())
        # Ждём, пока войско зачислится (не пачкая спин патченным sleep —
        # держим реальные паузы оригинальным циклом).
        for _ in range(50):
            if await db.get_army(vk):
                break
            await original_sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    finally:
        db.add_army = original_add_army
        m.asyncio.sleep = original_sleep
        gsweepers.notify = original_notify

    army = await db.get_army(vk)
    assert army == {"melee": 2}, f"найм удвоился: {army}"
    assert calls["add_army"] == 0, (
        f"training_sweeper повторно вызвал add_army ({calls['add_army']} раз) — "
        "finish_trainings_due уже зачислил войско, это и есть удвоение"
    )
    assert len(sent) == 1 and "Найм завершён" in sent[0][1] and "×2" in sent[0][1], sent
    print(f"OK: нанято 2 → в войске {army}; add_army вызывался 0 раз; уведомление: {sent[0][1]}")
    print("ВСЕ ТЕСТЫ НАЙМА БЕЗ УДВОЕНИЯ ПРОЙДЕНЫ")


asyncio.run(main())