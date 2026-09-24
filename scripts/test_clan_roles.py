# -*- coding: utf-8 -*-
"""Чины братчины: кто что ведёт и что это меняет на экранах.

Что стережём:

1. Чина держит один человек и раздаёт её только глава: старшина назначить не
   может, а новый держатель снимает чин с прежнего.
2. Пока чин пуст, дело ведут глава и старшины — малая братчина работает как
   работала; назначенный чин передаёт дело конкретному человеку.
3. Воевода ведёт сборы, казначей — казну, дипломат — союз и войну. Дипломатия
   старшинам не достаётся и впустую: без чина её ведёт только глава.
4. Разведчик получает весть о чужой рати, идущей на город братчины; без чина
   та же весть идёт главе.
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
import main as game_main


class Msg:
    def __init__(self, vk_id, text):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


async def reset():
    """База у теста своя и свежая — чистим её целиком."""
    async with aiosqlite.connect(db.DB_PATH) as d:
        for t in ("players", "armies", "sciences", "clan_members", "clan_pending",
                  "rallies", "marches", "notifications", "buildings",
                  "clan_diplomacy", "clans"):
            await d.execute(f"DELETE FROM {t}")
        await d.commit()


async def send(vk, text):
    m = Msg(vk, text)
    await game_main.route_message(m)
    return " ".join(m.answers)


def labels(keyboards):
    out = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                out.extend(btn.get("action", {}).get("label", "") for btn in row)
        except Exception:
            continue
    return out


async def _done():
    return None


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_clan_roles.db")
    await db.init_db()
    # va — глава, vb — старшина, vc/vd/ve — дружинники, vf — сосед из другой
    # братчины (для дипломатии и для рати, что идёт на город братчины).
    va, vb, vc, vd, ve, vf = (999081, 999082, 999083, 999084, 999085, 999086)
    await reset()
    for vk, name in ((va, "Глава"), (vb, "Старшина"), (vc, "Воин"),
                     (vd, "Казначей"), (ve, "Разведчик"), (vf, "Недруг")):
        await db.create_player(vk, name, "polyane")
    await db.set_coords(va, 20, 20)
    await db.set_coords(vc, 24, 24)
    await db.set_coords(vf, 27, 24)
    for vk in (vb, vc):
        await db.add_army(vk, "melee", 80)

    # 1. Братчина и роли: глава, старшина, дружинники.
    await send(va, "братчина создать Хоругвь")
    for vk in (vb, vc, vd, ve):
        await send(va, f"братчина пригласить {vk}")
        await send(vk, "братчина принять приглашение")
    await send(va, f"братчина назначить {vb} старшина")
    clan = await db.get_member_clan(va)
    assert clan and (await db.get_member_clan(vb))["member_role"] == "officer", "старшина не назначен"
    print("1. братчина, старшина и дружинники на месте: OK")

    # 2. Чины пусты: у каждого дела свой чин, и все свободны.
    out = await send(vc, "братчина чины")
    assert "Чины братчины" in out and out.count("пусто") == 4, out
    assert "Твой чин: нет" in out, out
    assert "воевода — пусто" in out and "дипломат — пусто" in out, out
    print("2. экран «🧭 Чины»: четыре чина, все пусты, свой чин назван: OK")

    # 3. Чины раздаёт только глава.
    out = await send(vb, f"братчина чин {vc} воевода")
    assert "раздаёт глава" in out, out
    out = await send(va, f"братчина чин {vc} воевода")
    assert "раздаёт глава" not in out, out
    holders = await db.clan_posts(clan["id"])
    assert holders.get("voivode") == "Воин", holders
    out = await send(va, "братчина чины")
    assert "воевода — Воин" in out, out
    print("3. чин раздаёт глава; воевода — Воин: OK")

    # 4. Воевода ведёт сборы, старшина без чина воеводы — уже нет.
    out = await send(vc, "сбор 30 30")
    assert await db.get_rally(clan["id"]) is not None, "воевода не собрал сбор: " + out
    out = await send(vb, "сбор 31 31")
    assert "ведёт чин" in out, out
    out = await send(va, "🚫 Отменить сбор")
    assert await db.get_rally(clan["id"]) is None, "сбор не отменён: " + out
    print("4. воевода собирает дружину, старшина без чина — нет: OK")

    # 5. Казначей. Пока чина нет, казной ведает и старшина...
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE players SET wood = 900 WHERE vk_id = ?", (va,))
        await d.commit()
    assert await db.donate_to_clan(va, clan["id"], {"wood": 500}), "взнос не прошёл"
    out = await send(vb, f"братчина выдать {vc} дерево 100")
    fresh = await db.get_clan(clan["id"])
    assert int(fresh["wood"]) == 400, (out, fresh["wood"])
    # ...а назначенный казначей забирает дело себе: у старшины его больше нет.
    await send(va, f"братчина чин {vd} казначей")
    out = await send(vb, f"братчина выдать {vc} дерево 50")
    assert "ведёт чин" in out, out
    fresh = await db.get_clan(clan["id"])
    assert int(fresh["wood"]) == 400, "старшина всё-таки выдал: " + str(fresh["wood"])
    out = await send(vd, f"братчина выдать {vb} дерево 50")
    fresh = await db.get_clan(clan["id"])
    assert int(fresh["wood"]) == 350, (out, fresh["wood"])
    print("5. казначей: старшина передаёт казну чину и теряет её сам: OK")

    # 6. Один чин на человека: вторая должность снимает первую.
    await send(va, f"братчина чин {vd} дипломат")
    holders = await db.clan_posts(clan["id"])
    assert holders.get("envoy") == "Казначей" and "treasurer" not in holders, holders
    out = await send(va, "братчина чины")
    assert "казначей — пусто" in out and "дипломат — Казначей" in out, out
    print("6. чина одна на человека: казначей стал дипломатом: OK")

    # 7. Дипломатия: чина пуста — её ведёт только глава, старшина не берётся.
    await send(vf, "братчина создать Соседи")
    out = await send(vb, "братчина война Соседи")
    assert "глава или дипломат" in out, out
    out = await send(vd, "братчина война Соседи")
    other = await db.get_member_clan(vf)
    war = await db.get_diplomacy(clan["id"], other["id"])
    assert war and war["kind"] == "war", (out, war)
    print("7. войну объявил дипломат, старшине она недоступна: OK")

    # 8. Разведчик: чужая рать на город братчины — его весть.
    await db.start_construction(vc, "scout_guild", 1, 1)
    await db.finish_constructions(vc, 2)
    await send(va, f"братчина чин {ve} разведчик")
    from game import meet, messaging
    caught = []
    original = messaging.notify
    messaging.notify = lambda vk_id, text, **kw: caught.append((int(vk_id), text)) or _done()
    try:
        await db.start_march(vf, 24, 24, {"melee": 300}, int(time.time()) + 600,
                             kind="attack")
        sent = await meet.alert_incoming()
        assert sent >= 1, sent
        watch = next((text for vk_id, text in caught if vk_id == ve), "")
        assert "Дозор братчины" in watch and "идёт на" in watch, caught
        assert "Глава" not in watch or "Дозор братчины" in watch, watch
        # Город получает свою весть как раньше — разведчик её не подменяет.
        own = next((text for vk_id, text in caught if vk_id == vc), "")
        assert "идёт рать" in own, caught
        # Снять чин — та же весть уходит главе (чина нет, дело на нём).
        caught.clear()
        await send(va, f"братчина чин {ve} снять")
        await db.start_march(vf, 24, 24, {"melee": 300}, int(time.time()) + 900,
                             kind="attack")
        await meet.alert_incoming()
        to_leader = next((text for vk_id, text in caught
                          if vk_id == va and "Дозор братчины" in text), "")
        assert to_leader, caught
        assert not any(vk_id == ve and "Дозор братчины" in text
                       for vk_id, text in caught), caught
    finally:
        messaging.notify = original
    print("8. весть о чужой рати: у разведчика, а без чина — у главы: OK")

    # 9. Чин виден в списке участников и на главном экране братчины.
    out = await send(vd, "братчина участники")
    assert "дипломат" in out, out
    out = await send(vd, "братчина")
    assert "твой чин: дипломат" in out, out
    print("9. чин видно в участниках и на главном экране: OK")

    await reset()
    print("\nТЕСТЫ ЧИНОВ БРАТЧИНЫ ПРОЙДЕНЫ")


asyncio.run(main())
