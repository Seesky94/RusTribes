# -*- coding: utf-8 -*-
"""Таран по всему пути игрока: здание, «Поход», ратный сбор — и чем его не обойти.

Движковые проверки (лестница, прислуга, правило перевеса) лежат в
`test_siege_ram.py`. Здесь — живой путь через базу: заявка на постройку и её
завершение, настоящий поход на чужой город и ратный сбор братчины, а вместе
с ними и то, чем механику можно было бы обойти:

* «Поход» возит обоз и таран как свою базовую механику (снаряд задаёт
  `MARCH_TYPES`), а грабёж, рабы и налёт — нет;
* сбор идёт с тараном даже тогда, когда гильдия есть у другого братчика;
* уровень гильдии выше десятого и вовсе отрицательный бой не ломают;
* в поле тарана нет даже с гильдией: стены там не бывает.
"""
import asyncio
import os
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import aiosqlite

import db
import main as game_main
from game.battle import format_for_attacker, resolve_pvp, split_army
from game.buildings import BUILDING_BY_CODE
from game.ram import ram_mult

ARMY = {"melee": 900, "cavalry": 300, "ranged": 350, "flying": 80,
        "carrier": 300, "healer": 30, "caster": 10}


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    message = Msg(vk, text)
    await game_main.route_message(message)
    return " ".join(message.answers)


async def deliver_marches():
    """Доводит наряженные марши до места и разрешает их."""
    from game.sweepers import _process_march
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)


async def finish_buildings():
    """Доводит стройки до конца тем же свипом, что работает в игре."""
    await db.finish_buildings_due(int(time.time()) + 10 ** 9)


async def build(vk, code, level):
    """Ставит здание настоящим путём: заявка на постройку и её завершение."""
    await db.start_construction(vk, code, level, int(time.time()) - 1)
    await finish_buildings()
    levels = await db.get_levels(vk)
    assert levels.get(code, {}).get("level", 0) == level, levels.get(code)


async def news(vk):
    return " ".join(r["text"] for r in await db.get_notifications(vk))


async def strike(va, kind, army):
    """Свой поход на город Защитника: как его отправляет игра."""
    game_main._notification_last_sent.clear()
    await game_main.resolve_march({"vk_id": va, "x": 31, "y": 30, "kind": kind,
                                   "army": dict(army)})
    await deliver_marches()


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "siege_ram_live.db")
    await db.init_db()
    va, vd = 999301, 999302
    await db.create_player(va, "Осаждающий", "polyane")
    await db.create_player(vd, "Защитник", "polyane")
    await db.set_coords(va, 30, 30)
    await db.set_coords(vd, 31, 30)
    # Щит молодого города проверяется отдельно; здесь нужен обычный штурм.
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vd,))
        await conn.commit()
    await db.save_resources(va, {"gold": 40000, "wood": 40000, "grain": 40000,
                                 "stone": 40000, "iron": 40000})
    await db.save_resources(vd, {"gold": 9000, "wood": 9000, "grain": 9000,
                                 "stone": 9000, "iron": 9000})
    for slot, count in (("melee", 400), ("ranged", 150), ("carrier", 150), ("healer", 20)):
        await db.add_army(vd, slot, count)
    await build(vd, "chastokol", 6)

    # 0. Здание «Осадная гильдия» строится как любое другое, и уровень его виден базе.
    b = BUILDING_BY_CODE["siege_guild"]
    out = await send(va, "строить осадная гильдия")
    assert "Осадная гильдия" in out, out
    started = await db.get_levels(va)
    assert started.get("siege_guild", {}).get("target_level") == 1, started.get("siege_guild")
    await finish_buildings()
    levels = await db.get_levels(va)
    assert levels.get("siege_guild", {}).get("level", 0) == 1, levels.get("siege_guild")
    assert b.max_level == 10 and ram_mult(1) == 1.35
    print("0. «построить осадная гильдия» — здание встало, уровень виден базе: OK")

    # Дальше проверяется бой, а не сроки стройки: уровень поднимаем сразу.
    await build(va, "siege_guild", 6)

    # 1. Обоз и таран — базовая механика «Похода»: гильдия у атакующего есть,
    # и он идёт на город со всем снарядом.
    await strike(va, "attack", ARMY)
    text = await news(va)
    assert "🐏" in text or "тараном" in text, text
    print("1. «Поход» идёт с обозом и тараном: весть говорит о таране: OK")

    # 1a. Что снаряд задаёт сам вид похода — проверяет test_military: у грабежа,
    # рабов и налёта `siege_train` выключен, у «Похода» включён.

    # 2. Уровень гильдии за пределами лестницы бой не ломает.
    assert ram_mult(99) == ram_mult(10) and ram_mult(-3) == 1.0
    print("2. уровни вне шкалы: 99 — как 10, отрицательный — как отсутствие тарана: OK")

    # 3. В поле тарана нет вовсе: гильдия — осадный инструмент, а не полевой.
    combat, support = split_army(dict(ARMY))
    report = resolve_pvp(combat, support, dict(ARMY), 0, field=True,
                         march_kind="intercept", siege_train=True, siege_ram=10)
    assert "wall" not in report, report.get("wall")
    field_text = format_for_attacker(report, "Лагерь", "Враг")
    assert "🏰" not in field_text and "тараном" not in field_text, field_text
    print("3. полевой бой с гильдией: стены и тарана в отчёте нет: OK")

    await rally_with_the_guild_of_a_member()

    print("\nЖивой путь тарана пройден.")
    db.DB_PATH = None


async def rally_with_the_guild_of_a_member():
    """Ратный сбор: таран берётся лучший в братчине, а не у объявившего.

    Гильдия есть только у дружинника — сбор всё равно идёт с тараном: сбор
    и так свозит лучшее, что есть у братчины (науки он собирает так же).
    """
    from game.sweepers import _process_march
    vk_glava, vk_drug, vk_vrag = 999303, 999304, 999305
    await db.create_player(vk_glava, "Глава", "polyane")
    await db.create_player(vk_drug, "Дружинник", "polyane")
    await db.create_player(vk_vrag, "Враг", "polyane")
    await db.set_coords(vk_glava, 40, 40)
    await db.set_coords(vk_drug, 41, 40)
    await db.set_coords(vk_vrag, 60, 60)
    # Щит молодого города проверяется отдельно; здесь нужен обычный сбор.
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute("UPDATE players SET created_at=datetime('now','-3 days') WHERE vk_id=?", (vk_vrag,))
        await conn.commit()
    await db.save_resources(vk_vrag, {"gold": 5000, "wood": 5000, "grain": 5000,
                                      "stone": 5000, "iron": 5000})
    for slot, count in (("melee", 200), ("ranged", 80), ("carrier", 120), ("healer", 15)):
        await db.add_army(vk_vrag, slot, count)
    await build(vk_vrag, "chastokol", 6)
    await build(vk_drug, "siege_guild", 8)
    for vk, army in ((vk_glava, {"melee": 700, "cavalry": 200, "carrier": 150}),
                     (vk_drug, {"melee": 500, "ranged": 200, "carrier": 150})):
        for slot, count in army.items():
            await db.add_army(vk, slot, count)
    await send(vk_glava, "братчина создать Дружина")
    await send(vk_glava, "братчина пригласить {}".format(vk_drug))
    await send(vk_drug, "братчина принять приглашение")
    clan = await db.get_member_clan(vk_glava)
    assert clan, "братчина не собралась"
    assert not (await db.get_levels(vk_glava)).get("siege_guild", {}).get("level"), \
        "гильдия должна быть только у дружинника"
    await send(vk_glava, "сбор 60 60")
    await send(vk_drug, "сбор в бой")
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 9):
        await _process_march(march)
    await db.set_rally_arrive_at(clan["id"], int(time.time()) - 1)
    due = await db.pop_due_rallies(int(time.time()))
    assert len(due) == 1, due
    game_main._notification_last_sent.clear()
    await game_main.resolve_rally(due[0])
    text_glava = await news(vk_glava)
    text_vrag = await news(vk_vrag)
    assert "тараном" in text_glava or "🐏" in text_glava, text_glava
    # Пролом виден обеим сторонам, а прислуга тарана — обозники рати.
    assert "тараном" in text_vrag or "🐏" in text_vrag, text_vrag
    lost = [int(n) for n in re.findall(r"обозники −(\d+)", text_glava)]
    carriers = 150 + 150
    assert (not lost) or max(lost) <= carriers, (lost, carriers)
    print("4. ратный сбор: таран в деле у обеих сторон, прислуга в потерях "
          "(обозников списано {} из {}): OK".format(lost or "никого", carriers))


asyncio.run(main())
