# -*- coding: utf-8 -*-
"""Дозор «Походы»: видимость целей, перехват конницей, догон ратей, таймеры."""

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import main as m
from game import worldmap


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)


async def send(vk, text):
    msg = Msg(vk, text)
    await m.route_message(msg)
    return " ".join(msg.answers)


async def build(vk, code, level):
    await db.start_construction(vk, code, level, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


async def due_intercept():
    """Созревший перехват из очереди, не трогая марш-цель.

    Перехват «дозревает» в прошлое, а цель (караван/марш) остаётся в пути.
    """
    import aiosqlite
    now = int(time.time())
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE marches SET ready_at = ? WHERE kind = 'intercept'", (now - 1,))
        await d.commit()
    marches = await db.finish_marches_due(now)
    return next(m for m in marches if m["kind"] == "intercept")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_intercept.db")
    await db.init_db()
    va, vb, vc = 999301, 999302, 999303  # va шлёт караваны/рати, vc — дозорный
    for vk, name, xy in ((va, "Купец", (30, 30)), (vb, "Получатель", (30, 40)),
                         (vc, "Дозорный", (30, 35))):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, *xy)
    await db.add_army(vc, "cavalry", 200)
    await db.add_army(vc, "melee", 100)  # пехота в набег не ходит

    # 1. Без гильдии и разведки — тракты не видны, набег запрещён.
    out = await send(vc, "походы")
    assert "тихо" in out, out
    await db.schedule_transfer(va, 30, 40, {"wood": 600}, int(time.time()) + 3600)
    out = await send(vc, "перехват 30 30")
    assert "нет целей" in out, out
    print("1. без гильдии и разведки — целей не видно, набег запрещён: OK")

    # 2. Гильдия ур.1 (радиус 5): караван в зоне виден с остатком пути и
    # таймером, а груз его дозор называет оценкой — точных мешков не выдаёт.
    await build(vc, "scout_guild", 1)
    out = await send(vc, "походы")
    assert "Купец" in out and "дерева" in out, out
    assert "дозор:" in out and "около" in out, out
    # Точных мешков дозор не выдаёт: груз назван только живой оценкой, а не
    # накладной «дерево ×600». Сама цифра оценки может совпасть с правдой
    # (около 600 дерева) — потому и сторожим формат, а не число.
    assert "×" not in out, out
    assert "в зоне ещё" in out, out
    assert "перехват 30 30" in out, out
    print("2. гильдия открывает обзор: караван виден с грузом-оценкой и таймером: OK")

    # 3. Перехват — только конница; добыча 30% груза (600 → 180).
    army_before = await db.get_army(vc)
    cavalry_before = army_before.get("cavalry", 0)
    melee_before = army_before.get("melee", 0)
    wood_before = dict(await db.get_player(vc))["wood"]
    out = await send(vc, "перехват 30 30")
    assert "Конница ×200" in out, out
    a = await db.get_army(vc)
    assert a.get("cavalry", 0) == cavalry_before - 200, a
    assert a.get("melee", 0) == melee_before, "пехота не должна уходить в набег"
    march = await due_intercept()
    assert march["target_kind"] == "caravan", march
    from game.resolve import resolve_march
    await resolve_march(march)
    p = dict(await db.get_player(vc))
    gained = p["wood"] - wood_before
    assert gained == 180, gained
    assert len(await db.get_active_transfers()) == 0
    n = await db.get_notifications(va)
    assert any("разграблен" in (x.get("text") or "") for x in n), n
    print("3. конница ×200 ушла, пехота дома, добыча +180 дерева (30%): OK")

    # 4. Догон вражеской рати: марш va виден и может быть разбит в поле.
    await db.add_army(va, "melee", 60)
    await db.add_army(va, "carrier", 10)
    mch = await db.start_march(va, 60, 60, {"melee": 60, "carrier": 10},
                               int(time.time()) + 4000, kind="attack")
    out = await send(vc, "походы")
    assert "Рать" in out and "Купец" in out, out
    await db.add_army(vc, "cavalry", 200)
    out = await send(vc, "перехват 31 30")
    assert "Конница" in out, out
    march = await due_intercept()
    assert march["target_kind"] == "march", march
    await resolve_march(march)
    assert await db.get_march_by_id(mch["id"]) is None, "вражеский марш должен быть разбит"
    returns = [mm for mm in await db.get_active_marches() if mm["kind"] == "return" and mm["vk_id"] == va]
    assert returns, "остатки рати должны вернуться владельцу"
    n = await db.get_notifications(va)
    assert any("разбита в поле" in (x.get("text") or "") for x in n), n
    print("4. вражеская рать догнана и разбита, остатки возвращаются владельцу: OK")

    # 5. Таймер зоны: караван, идущий мимо, уходит из досягаемости раньше прибытия.
    # Караван (30,30)→(90,30), зона обзора x∈[25,35]: в зоне ~5 из 60 минут пути.
    from game.scouting import time_left_in_zone, _enrich, position_of
    now = int(time.time())
    await db.schedule_transfer(va, 90, 30, {"iron": 300}, now + 3600)
    tr = (await _enrich(await db.get_active_transfers(now)))[0]
    cx, cy = position_of(tr, now)
    assert (cx, cy) == (30, 30), (cx, cy)
    zone_left = time_left_in_zone(tr, [(25, 25, 35, 45)], now)
    assert 200 < zone_left < 600, zone_left  # ~300 с до выхода из зоны
    assert zone_left < 3600 - 3000, zone_left
    print("5. таймер зоны: караван уйдёт из досягаемости через ~{} с (путь 3600 с): OK".format(zone_left))

    # 6. Караван своей братчины не трогается.
    clan_id = await db.create_clan(va, "Торговый дом")
    await db.join_clan(vc, clan_id)
    await db.schedule_transfer(va, 30, 40, {"gold": 100}, int(time.time()) + 3600)
    out = await send(vc, "перехват 30 30")
    assert "нет целей" in out, out
    assert len(await db.get_active_transfers()) >= 1, "караван братчины должен уцелеть"
    print("6. караван своей братчины не виден как цель: OK")

    # 7. Лимит набегов в сутки (цель — караван vb, не из братчины).
    import config
    await db.schedule_transfer(vb, 30, 20, {"stone": 200}, int(time.time()) + 3600)
    for _ in range(config.INTERCEPT_MAX_PER_DAY):
        await db.add_army(vc, "cavalry", 50)
        out = await send(vc, "перехват 30 40")
        assert "Конница" in out, out
    await db.add_army(vc, "cavalry", 50)
    out = await send(vc, "перехват 30 40")
    assert "набегов за сутки" in out, out
    print("7. лимит {} набегов в сутки: OK".format(config.INTERCEPT_MAX_PER_DAY))

    # 8. Добыча не влезла в амбары — весть о перехвате говорит об этом сама,
    # а не только журнал ресурсов. Лимит набегов сбрасываем: он тут ни при чём.
    import aiosqlite
    from game.buildings import city_storage_cap
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM marches WHERE vk_id=? AND kind='intercept'", (vc,))
        await d.commit()
    cap = city_storage_cap(await db.get_levels(vc), await db.get_sciences(vc))
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET stone=? WHERE vk_id=?", (cap, vc))
        await d.execute("DELETE FROM notifications WHERE vk_id=?", (vc,))
        await d.commit()
    await db.schedule_transfer(vb, 30, 20, {"stone": 200}, int(time.time()) + 3600)
    await db.add_army(vc, "cavalry", 50)
    out = await send(vc, "перехват 30 40")
    assert "Конница" in out, out
    march = await due_intercept()
    await resolve_march(march)
    news = "\n".join((x.get("text") or "") for x in await db.get_notifications(vc))
    assert "Добыча сдана на склад" in news, news
    assert "📦 Амбары полны" in news, news
    print("8. перехват на полные амбары: весть говорит об остатке: OK")

    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "buildings", "armies", "marches", "transfers",
                  "notifications", "clans", "clan_members", "scouted_locations"):
            await d.execute(f"DELETE FROM {t}")
        await d.commit()
    print("\nТЕСТ ДОЗОРА «ПОХОДЫ» ПРОЙДЕН")


asyncio.run(main())