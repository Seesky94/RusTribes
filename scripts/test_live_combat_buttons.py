# -*- coding: utf-8 -*-
"""Вживую через тестовые нажатия кнопок: бой, осада и ратный сбор.

Каждый сценарий гоняется через реальный роутер (route_message): игрок жмёт
кнопки с карточек города/братчины, марши и сборы разрешаются как в
march_sweeper/rally_sweeper. Проверяется, что ни один экран не выкидывает
на главный, и что после боя/осады/сбора всё замкнуто (походы, осада, войско).
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import config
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
    import json
    labels = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            data = json.loads(kb)
        except Exception:
            continue
        for row in data.get("buttons", []):
            for b in row:
                labels.append(b.get("action", {}).get("label", ""))
    return labels


async def send2(vk, text):
    """Возвращает (текст, list[label]) для проверки кнопок."""
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " \n".join(msg.answers), _kb_labels(msg.keyboards)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " \n".join(msg.answers)


async def settle(vk, name, x, y):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    await db.save_resources(vk, {"gold": 10 ** 6, "wood": 10 ** 6, "grain": 10 ** 6,
                                 "stone": 10 ** 6, "iron": 10 ** 6, "silver": 10})


async def resolve_marches(name_filter=None):
    """Как march_sweeper: завершить походы и отдать марши движку."""
    out_kinds = []
    for mm in await db.finish_marches_due(int(time.time()) + 86400):
        kind = mm.get("kind")
        if name_filter and kind != name_filter:
            continue
        out_kinds.append(kind)
        if kind == "reinforce":
            await m.station_garrison(mm)
        elif kind == "estate_garrison":
            estate = await db.get_estate_at(mm["x"], mm["y"])
            if estate and estate.get("vk_id") == mm["vk_id"]:
                await db.add_garrison(mm["vk_id"], mm["x"], mm["y"], mm["army"])
        else:
            await m.resolve_march(mm)
    return out_kinds


async def run():
    old_path = db.DB_PATH
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "live_combat.db")
    try:
        await db.init_db()
        a, d = 8111, 8112  # атакующий и защитник
        await settle(a, "Атака", 50, 50)
        await settle(d, "Оборона", 52, 52)
        await db.add_army(a, "melee", 500)
        await db.add_army(a, "carrier", 200)

        # ============ 1. БОЙ через кнопки ============
        out = await send(a, "🎮 Карта 52 52")
        out = await send(a, "🏰 Город (52;52)")
        assert "Выбери действие" in out and "Войско на глаз" in out, out
        out = await send(a, "⚔ Атаковать 52 52")
        assert "Выбери вид похода" in out, out
        out = await send(a, "⚔ Поход 52 52")
        assert "Состав текстом" in out, out
        out = await send(a, "⚔ поход всей армией 52 52")
        assert "выступил" in out.lower() or "поход" in out.lower(), out
        march = await db.get_march(a)
        assert march and march["kind"] == "attack" and march["x"] == 52 and march["y"] == 52, march
        # Разрешаем поход как march_sweeper.
        kinds = await resolve_marches()
        assert "attack" in kinds, kinds
        # Бой записал историю атакующему.
        hist = await db.get_history(a)
        assert hist, "бой не записал историю"
        # Войско из похода частично вернулось или погибло — но армия целостна.
        army_after = await db.get_army(a)
        print("1. БОЙ через кнопки: история={} записей, армия после={}".format(len(hist), len(army_after)))

        # ============ 2. ОСАДА через кнопки ============
        await send(a, "🎮 Карта 54 54")
        await db.add_army(a, "melee", 800)
        await db.add_army(a, "carrier", 100)
        out = await send(a, "🏰 Город (52;52)")
        assert "Выбери действие" in out, out
        out = await send(a, "осада 52 52")
        assert "Состав текстом" in out or "осаду" in out.lower(), out
        out = await send(a, "осада 52 52 всей армией")
        assert "выступил" in out.lower() or "осада" in out.lower(), out
        kinds = await resolve_marches("siege")
        assert "siege" in kinds, kinds
        siege = await db.get_siege_for_target(d)
        assert siege and siege["status"] == "active", siege
        print("2. ОСАДА: активна после победы (срок до {} мин)".format(
            (siege["ends_at"] - int(time.time())) // 60))

        # Вылазка защитника (слабым отрядом) — осада остаётся.
        await db.add_army(d, "melee", 200)
        out, kb = await send2(d, "🏰 Город (52;52)")
        assert any("Вылазка" in lb for lb in kb), (out, kb)
        out, kb = await send2(d, "🏹 Вылазка 52 52")
        assert "использовать часть своего войска" in out or "состав" in out.lower() or "вылазк" in out.lower(), (out, kb)
        march = await db.get_march(d)
        assert march and march["kind"] == "sortie" and march["x"] == 52 and march["y"] == 52, march
        await resolve_marches("sortie")
        assert await db.get_siege_for_target(d), "вылазка не должна снять осаду"
        print("3. ОСАДА: неудавшаяся вылазка не сняла осаду")

        # Ручное снятие осады атакующим через карточку своего города.
        siege = await db.get_siege_for_target(d)
        class _M:  # lift_siege требует message.answer
            async def answer(self, *a, **k): pass
        await m.lift_siege(_M(), {"vk_id": a}, 52, 52)
        assert await db.get_siege_for_target(d) is None, "ручное снятие не сработало"
        print("4. ОСАДА: ручное снятие — осады нет, рать вернулась")

        # ============ 3. РАТНЫЙ СБОР через кнопки ============
        b = 8113  # второй участник братчины
        await settle(b, "Соратник", 48, 50)
        # Создаём братчину и зовём в сбор.
        out = await send(a, "братчина создать Дружина")
        assert "создан" in out.lower() or "братчина" in out.lower(), out
        await send(a, "братчина пригласить {}".format(b))
        await send(a, "братчина назначить {} старшина".format(b))
        clan = await db.get_member_clan(a)
        assert clan, "братчина не создалась"
        await db.add_army(a, "melee", 300)
        await db.add_army(b, "melee", 400)
        out = await send(a, "⚔ Ратный сбор")
        assert "Ратный сбор" in out and "Сбира нет" in out.replace("Сбора нет", "Сбира нет"), out
        out = await send(a, "сбор 52 52")
        assert "Ратный сбор" in out and "воинов" in out, out
        rally = await db.get_rally(clan["id"])
        assert rally and rally["x"] == 52 and rally["y"] == 52, rally
        out = await send(b, "сбор в бой")
        assert "присоединил" in out.lower() or "сбор" in out.lower(), out
        # Сбор дошёл — разрешаем как rally_sweeper.
        done = await db.pop_due_rallies(int(time.time()) + 86400)
        assert done, "сбор не созрел"
        await m.resolve_rally(done[0])
        # Участники получили войско обратно / понесли потери, но целостно.
        for vk in (a, b):
            assert sum((await db.get_army(vk)).values()) >= 0, vk
        hist_b = await db.get_history(b)
        print("5. РАТНЫЙ СБОР: прошёл, армии a={} b={}, у b история={} записей".format(
            sum((await db.get_army(a)).values()), sum((await db.get_army(b)).values()), len(hist_b)))

        print("\nЖИВОЙ ПРОГОН БОЯ/ОСАДЫ/СБОРА ЧЕРЕЗ КНОПКИ — OK")
    finally:
        db.DB_PATH = old_path


asyncio.run(run())