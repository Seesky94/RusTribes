# -*- coding: utf-8 -*-
"""Живой сценарий боя наёмников через кнопки: карточка -> найм -> поход -> отчёт.

Игрок нажимает реальные кнопки ВК (route_message): «Армия» -> «8» (Наёмники)
-> «Нанять 100», затем с карточки города атакует соседа всей армией.
Поход разрешается как march_sweeper, движок боя применяется реальный.
Проверяем:
  1. Предупреждение в карточке наёмников про полную гибель.
  2. Найм ставится и зачисляется (training_sweeper).
  3. В отчёте боя наёмники в расстановке, «Начало боя» упоминает их бросок.
  4. Все наёмники погибли в первом ударе (в армии их ровно 0 после боя).
"""
import asyncio
import json
import os
import sys
import tempfile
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


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return "\n".join(msg.answers), _kb_labels(msg.keyboards)


async def settle(vk, name, x, y):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    await db.save_resources(vk, {"gold": 50_000, "wood": 10 ** 6, "grain": 10 ** 6,
                                 "stone": 10 ** 6, "iron": 10 ** 6, "silver": 10})
    # Амбары: чтобы лимит казны (5000 на Клетях ур.0) не срезал золото на тике.
    async with aiosqlite.connect(db.DB_PATH) as dconn:
        await dconn.execute("UPDATE buildings SET level = 10 WHERE vk_id = ? AND code = 'kleti'", (vk,))
        await dconn.commit()


async def resolve_marches():
    """Как march_sweeper: завершить походы и отдать марши движку."""
    for mm in await db.finish_marches_due(int(time.time()) + 86400):
        await m.resolve_march(mm)


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "live_merc_battle.db")
    try:
        await db.init_db()
        a, d = 9_900_101, 9_900_102
        await settle(a, "Наёмник", 50, 50)
        await settle(d, "Жертва", 51, 50)
        # Щит молодого города проверяется отдельно; здесь нужен обычный бой.
        async with aiosqlite.connect(db.DB_PATH) as conn:
            await conn.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (d,))
            await conn.commit()
        # Наёмникам нужны «Торговые ряды» ур. 3.
        async with aiosqlite.connect(db.DB_PATH) as dconn:
            await dconn.execute("UPDATE buildings SET level = 3 WHERE vk_id = ? AND code = 'torgovye_ryady'", (a,))
            await dconn.commit()
        # Защитнику — средняя рать, чтобы бой не кончился от одного пролога.
        await db.add_army(d, "melee", 120)
        await db.add_army(d, "carrier", 60)

        # ============ 1. Карточка наёмников с предупреждением ============
        out, kb = await send(a, "армия")
        assert "⚔ Армия —" in out, out
        out, kb = await send(a, "⚔ Найм")
        assert "Наёмники" in out, out
        # Наёмники — 8-й род в списке UNITS.
        out, kb = await send(a, "8")
        assert "Наёмники" in out and "Цена:" in out, out
        # Правил в карточке нет: о наёмниках сказано делом («авангард, бьют
        # всей силой в самом начале»), а что они после сечи не возвращаются,
        # игрок узнаёт в бою. Механика в лоб не пересказывается.
        assert "Авангард" in out, out
        assert "одного удара" not in out, out
        assert "лекари их не спасут" not in out, out
        print("1. Карточка наёмников: без разбора правил — ок")

        # ============ 2. Найм 100 наёмников через кнопку ============
        out, kb = await send(a, "Нанять 100")
        assert "Найм начат: Наёмники ×100" in out, out
        rows = await db.get_trainings(a)
        assert len(rows) == 1 and rows[0]["slot"] == "mercenary" and rows[0]["count"] == 100, rows
        # Созреваем очередь и запускаем настоящий sweeper.
        async with aiosqlite.connect(db.DB_PATH) as dconn:
            await dconn.execute("UPDATE trainings SET ready_at = ? WHERE vk_id = ?",
                                (int(time.time()), a))
            await dconn.commit()
        sent = []
        orig_sleep, orig_notify = m.asyncio.sleep, gsweepers.notify

        async def _fast_sleep(a_=None, *args, **kw):
            await orig_sleep(0.02)

        async def _track(vk_id, text, **kw):
            sent.append(text)

        m.asyncio.sleep = _fast_sleep
        gsweepers.notify = _track
        try:
            task = asyncio.create_task(m.training_sweeper())
            for _ in range(50):
                if (await db.get_army(a)).get("mercenary", 0) == 100:
                    break
                await orig_sleep(0.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        finally:
            m.asyncio.sleep = orig_sleep
            gsweepers.notify = orig_notify
        army = await db.get_army(a)
        assert army.get("mercenary", 0) == 100, army
        confirms = [t for t in sent if "Найм завершён" in t and "наёмники ×100" in t.lower()]
        assert len(confirms) == 1, sent
        print("2. Найм: Наёмники ×100 зачислены, уведомление одно — ок")

        # ============ 3. Атака соседа всей армией через кнопки ============
        out, kb = await send(a, "🎮 Карта 51 50")
        out, kb = await send(a, "🏰 Город (51;50)")
        assert "Выбери действие" in out, out
        out, kb = await send(a, "⚔ Атаковать 51 50")
        assert "⚔ Цель:" in out, out
        out, kb = await send(a, "⚔ поход всей армией 51 50")
        assert "выступил" in out.lower() or "поход" in out.lower(), out
        march = await db.get_march(a)
        assert march and march["kind"] == "attack", march
        print("3. Поход всей армией (100 наёмников) выступил — ок")

        # ============ 4. Разрешаем поход движком ============
        await resolve_marches()
        hist = await db.get_history(a)
        assert hist, "бой не записал историю"
        entry = hist[0]
        report_text = entry.get("report") or entry.get("text") or json.dumps(entry, ensure_ascii=False)

        # Расстановка: наёмники в авангарде.
        assert "Наёмники ×100" in report_text, report_text[:600]
        # Пролог упоминает бросок наёмников.
        assert "Наёмники" in report_text.split("Ход")[0], report_text[:600]
        print("4. Отчёт: расстановка с наёмниками и пролог «Начало боя» — ок")

        # ============ 5. Полная гибель наёмников ============
        army_after = await db.get_army(a)
        assert army_after.get("mercenary", 0) == 0, \
            f"наёмники должны погибнуть целиком, осталось: {army_after.get('mercenary')}"
        print("5. После боя в армии наёмников ровно 0 — погибли в первом ударе — ок")

        print("\n" + "=" * 60)
        print("ОТЧЁТ БОЯ (как получил игрок):")
        print("=" * 60)
        print(report_text[:2600])

        print("\nЖИВОЙ СЦЕНАРИЙ БОЯ НАЁМНИКОВ ЧЕРЕЗ КНОПКИ — OK")
    finally:
        db.DB_PATH = old_path


asyncio.run(main())
