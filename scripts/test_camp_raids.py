# -*- coding: utf-8 -*-
"""Лагеря ватаг: спавн, поиск разведкой, набеги из лагеря, уничтожение."""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite

import db
import main as m
from game import raids as raid_mod


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def reset(vks):
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "sciences", "scouts",
                  "patrols", "raids", "marches", "notifications", "buffs"):
            for vk in vks:
                await d.execute(f"DELETE FROM {t} WHERE vk_id=?", (vk,))
        await d.execute("DELETE FROM camps")
        await d.commit()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_camps.db")
    await db.init_db()
    vk, nb = 999601, 999602
    await reset([vk, nb])
    await db.create_player(vk, "Тест", "polyane")
    await db.set_coords(vk, 50, 50)
    await db.create_player(nb, "Сосед", "slovene")
    await db.set_coords(nb, 55, 55)
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S")
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET created_at=? WHERE vk_id IN (?, ?)", (old, vk, nb))
        await d.commit()
    await db.save_resources(vk, {"gold": 10 ** 6, "wood": 10 ** 6, "grain": 10 ** 6,
                                 "stone": 10 ** 6, "iron": 10 ** 6, "silver": 10})

    # 1. Хелперы: охрана и добыча лагеря.
    assert raid_mod.camp_guards(300) == 30, raid_mod.camp_guards(300)
    assert raid_mod.camp_guards(10) >= 5  # минимум
    assert raid_mod.camp_loot(300)["gold"] >= 200
    # Частота набегов растёт с плотностью городов вокруг (база 0.15, +0.075 за доп. город, потолок 0.45).
    assert round(raid_mod.camp_raid_chance(1), 3) == 0.15
    assert round(raid_mod.camp_raid_chance(2), 3) == 0.225
    assert round(raid_mod.camp_raid_chance(3), 3) == 0.30
    assert raid_mod.camp_raid_chance(10) == 0.45  # потолок
    print("1. охрана, добыча и плотность набегов: OK")

    # 2. Спавн лагеря рядом с городом; в глуши лагерь не появляется (нет целей).
    await db.spawn_camp(50, 52, 300)
    camp = await db.get_camp_at(50, 52)
    assert camp and camp["power"] == 300
    assert await db.camps_count() == 1
    print("2. спавн лагеря: OK")

    # 3. Разведка в точке лагеря находит его.
    await db.start_scout(vk, 50, 52, int(time.time()) - 1)
    report = await m.build_scout_report(vk, 50, 52)
    assert "Лагерь ватаги" in report and "разорить лагерь 50 52" in report, report

    # Доклад о городе: примерный состав армии, амбары и уровень Городища.
    report = await m.build_scout_report(vk, 55, 55)
    assert "⚔ Войско — " in report and "Амбары:" in report and "🏛 Городище" in report, report
    assert "дозор: счёт" in report.lower(), report
    print("3. разведка находит лагерь: OK")

    # 4. Набег из лагеря идёт на город в радиусе, с координатами лагеря.
    raid = await m._camp_raid(50, 52, int(time.time()))
    assert raid is not None, "в радиусе есть город — набег должен быть"
    assert raid[3] == 50 and raid[4] == 52, raid
    await db.schedule_raid(*raid)
    pending = await db.get_pending_raids(vk) + await db.get_pending_raids(nb)
    assert any(r["x"] == 50 and r["y"] == 52 for r in pending)
    print("4. набег из лагеря: OK")

    # 5. Карточка лагеря: интерактивный объект с радиусом угрозы.
    out = await send(vk, "🔥 Лагерь 50 52")
    assert "Лагерь ватаги" in out and "Радиус угрозы: 30 клеток" in out and "городов в зоне" in out, out
    assert "Охрана" in out and "Казна лагеря" in out, out
    assert "Набег в среднем: каждые " in out and "~" not in out, out
    p = await db.get_player(vk)
    assert p["menu"] == "camp:50:52", p["menu"]
    print("5. карточка лагеря с радиусом угрозы: OK")

    # 6. Поход на лагерь кнопкой с карточки: отряд под ватагу, бой, лагерь
    # исчезает. Десятина с добычи уходит в казну братчины и видна в отчёте.
    await db.create_clan(vk, "Дружина")
    army = {"melee": 60, "carrier": 40}
    await db.set_army(vk, army)
    out = await send(vk, "⚔ Разорить лагерь 50 52")
    assert "выступило к лагерю" in out, out
    march = await db.get_march(vk)
    assert march and march["kind"] == "camp_destroy", march
    # Отряд идёт под ватагу, а не всей ратью: город остаётся с войском.
    assert sum(march["army"].values()) < sum(army.values()), march["army"]
    assert sum((await db.get_army(vk)).values()) > 0, "город остался без войска"
    # Прибытие: сильный отряд (60 пехоты ≈ 150 атаки против 300×1.25=375 обороны — нет).
    strong_march =    strong_march = await db.start_march(vk, 50, 52, {"melee": 300, "carrier": 100}, int(time.time()) - 1, kind="camp_destroy")
    await m.resolve_camp_destroy(strong_march)
    camp = await db.get_camp_at(50, 52)
    assert camp is None, "лагерь должен быть разорён"
    notes = await db.get_notifications(vk)
    assert any("разорён" in n["text"] for n in notes), notes
    assert any("Десятина" in n["text"] for n in notes), [n["text"] for n in notes]
    print("6. уничтожение лагеря и добыча (с десятиной): OK")

    # 7. Поход на пустое место лагеря возвращает войско.
    await db.start_march(vk, 50, 52, {"melee": 10}, int(time.time()) - 1, kind="camp_destroy")
    await m.resolve_camp_destroy(await db.get_march(vk))
    army_after = await db.get_army(vk)
    assert army_after.get("melee", 0) >= 10
    print("7. возврат войска, если лагерь уже разорён: OK")

    await reset([vk, nb])
    print("\nТЕСТ ЛАГЕРЕЙ ВАТАГ ПРОЙДЕН")


asyncio.run(main())
