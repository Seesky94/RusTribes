# -*- coding: utf-8 -*-
"""Таран по всему пути игрока: здание, «Осада», «Поход» — и чем его не обойти.

Движковые проверки (лестница, прислуга, правило перевеса) лежат в
`test_siege_ram.py`. Здесь — живой путь через базу: заявка на постройку и её
завершение, настоящие походы на чужой город, а вместе с ними и то, чем механику
можно было бы обойти:

* «Поход» без осадного обоза тарана не получает вовсе;
* рать из одних обозников тараном стену не бьёт — таран идёт за живым строем;
* гибель расчёта не превышает числа обозников, которых привели в поход;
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

    # 1. «Поход» без осадного обоза: тарана нет, хотя гильдия есть.
    await strike(va, "attack", ARMY)
    text = await news(va)
    assert "тараном" not in text and "🐏" not in text, text
    print("1. «Поход» без обоза: тарана в вести нет — гильдия правила обоза не отменяет: OK")

    # 2. Рать из одних обозников: тарану не за кем идти — живого строя нет.
    await strike(va, "siege", {"carrier": 300})
    text = await news(va)
    assert "тараном" not in text and "простоял без дела" in text, text
    assert await db.get_siege_for_target(vd) is None, "город взят одними обозниками?"
    print("2. одни обозники: таран простоял без дела, города нет — он идёт только за строем: OK")

    # 3. «Осада» с гильдией: таран в деле, пролом виден обеим сторонам.
    await strike(va, "siege", ARMY)
    text_a = await news(va)
    text_d = await news(vd)
    assert "тараном" in text_a, text_a
    assert "тараном" in text_d, text_d
    siege = await db.get_siege_for_target(vd)
    assert siege and siege["status"] == "active", siege
    print("3. «Осада»: пролом тараном виден и осаждающему, и защитнику, город обложен: OK")

    # 4. Гибель расчёта — настоящие потери, и их не больше, чем привели обозников.
    breach = [r["text"] for r in await db.get_notifications(va) if "тараном" in r["text"]]
    assert breach, "нет вести с проломом тараном"
    lost = [int(n) for n in re.findall(r"обозники −(\d+)", breach[-1])]
    assert (not lost) or max(lost) <= 300, (lost, breach[-1])
    print("4. прислуга в потерях: обозников списано {} (привели 300): OK".format(lost or "никого"))

    # 5. Уровень гильдии за пределами лестницы бой не ломает.
    assert ram_mult(99) == ram_mult(10) and ram_mult(-3) == 1.0
    print("5. уровни вне шкалы: 99 — как 10, отрицательный — как отсутствие тарана: OK")

    # 6. В поле тарана нет вовсе: гильдия — осадный инструмент, а не полевой.
    combat, support = split_army(dict(ARMY))
    report = resolve_pvp(combat, support, dict(ARMY), 0, field=True,
                         march_kind="intercept", siege_train=True, siege_ram=10)
    assert "wall" not in report, report.get("wall")
    field_text = format_for_attacker(report, "Лагерь", "Враг")
    assert "🏰" not in field_text and "тараном" not in field_text, field_text
    print("6. полевой бой с гильдией: стены и тарана в отчёте нет: OK")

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
    text = await news(vk_glava)
    assert "тараном" in text or "🐏" in text, text
    print("7. ратный сбор: гильдия у дружинника — таран всё равно в деле (сбор свозит лучший): OK")


asyncio.run(main())
