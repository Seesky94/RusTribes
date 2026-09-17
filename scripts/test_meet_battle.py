# -*- coding: utf-8 -*-
"""Встречный бой: предупреждение о подходе рати и столкновение в поле.

Проверяем живьём (без задержек — время подставляем руками):
  1. Дозор предупреждает город о рати, вошедшей в радиус Гильдии разведчиков,
     и делает это ровно один раз; без Гильдии предупреждения нет вовсе.
  2. «встреча» выводит рать только против того, кто идёт именно на твой город,
     и только одну вылазку за раз.
  3. Слабая вылазка не спасает город: атакующий продолжает поход (но позже —
     поле боя отняло время).
  4. Сильная вылазка ломает поход: рати атакующего больше нет, остатки идут домой.
  5. Один пехотинец не может задержать целую рать — это правило и есть ответ
     на «игрок отбивается 1 пехотинцем от целой армии».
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
from game.meet import alert_incoming, process_meetings, try_meet

A, B = 700001, 700002          # враг (атакующий) и оборона
A_POS, B_POS = (30, 35), (40, 40)


class Msg:
    def __init__(self, vk_id, text=""):
        self.from_id = str(vk_id)
        self.text = text
        self.answers = []
        self.keyboards = []

    async def answer(self, text, **kwargs):
        self.answers.append(text)
        self.keyboards.append(kwargs.get("keyboard") or "")


async def fresh(guild=3):
    """Чистая игра: враг с ратью уже в пути на город обороны."""
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_meet.db")
    await db.init_db()
    for vk, name, (x, y) in ((A, "Враг", A_POS), (B, "Оборона", B_POS)):
        await db.create_player(vk, name, "polyane")
        await db.set_coords(vk, x, y)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=? WHERE vk_id=? AND code='scout_guild'",
                        (guild, B))
        await d.commit()


async def send_attacker(army, target=(B_POS), duration=600):
    await db.set_army(A, army)
    moved = await db.get_army(A)
    await db.add_army_multi(A, {s: -c for s, c in moved.items()})
    now = int(time.time())
    march = await db.start_march(A, target[0], target[1], moved, now + duration, kind="attack")
    return march, now


async def send_defender(army):
    await db.set_army(B, army)


def labels(keyboards):
    out = []
    for kb in keyboards:
        if not kb:
            continue
        try:
            for row in json.loads(kb).get("buttons", []):
                out.extend(b.get("action", {}).get("label", "") for b in row)
        except Exception:
            continue
    return out


async def clash_time(now, limit=900):
    """Прогоняем свип по 5 секунд, пока рати не сойдутся. Возвращаем секунду."""
    for t in range(0, limit, 5):
        if await process_meetings(now + t):
            return t
    return None


async def test_alert():
    await fresh()
    await send_attacker({"melee": 300, "ranged": 200})
    now = int(time.time())
    first = await alert_incoming(now)
    second = await alert_incoming(now)
    assert first == 1 and second == 0, (first, second)
    notes = [r["text"] for r in await db.get_notifications(B)]
    alert = next((t for t in notes if "идёт рать" in t), None)
    assert alert, notes
    # Состав идущей рати дозор считает на глаз (game/intel.py): точных
    # количеств в вести о рати не бывает — доклад говорит живой оценкой
    # («около 400 воинов»), а проценты игроку не показывают вовсе.
    assert "Враг" in alert and "мин" in alert, alert
    assert "ведёт рать — около" in alert and "дозор: счёт" in alert, alert
    assert "300" not in alert and "200" not in alert, alert
    assert "~" not in alert and "%" not in alert, alert
    kb = [kb for kb in await db.get_notifications(B) if "идёт рать" in kb["text"]]
    assert kb, "нет записи уведомления"
    print("1. предупреждение о идущей рати пришло один раз и с примерным составом — ок")

    # Без Гильдии разведчиков город врага не видит и предупреждения не получает.
    await fresh(guild=0)
    await send_attacker({"melee": 300})
    n = await alert_incoming(int(time.time()))
    assert n == 0, n
    assert not [r for r in await db.get_notifications(B) if "идёт рать" in r["text"]]
    print("1а. без Гильдии разведчиков предупреждения нет — ок")


async def test_sortie_rules():
    await fresh()
    await send_attacker({"melee": 300, "ranged": 200})
    now = int(time.time())

    # Рать идёт не на наш город — встречать её нельзя.
    other = 700003
    await db.create_player(other, "Сосед", "polyane")
    await db.set_coords(other, 60, 60)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("UPDATE buildings SET level=3 WHERE vk_id=? AND code='scout_guild'",
                        (other,))
        await d.commit()
    foreign = Msg(other)
    await try_meet(foreign, dict(await db.get_player(other)))
    assert "никто не идёт" in foreign.answers[-1], foreign.answers

    # Наш город — можно, и рать уходит из дома в марш kind="meet".
    await send_defender({"melee": 50})
    msg = Msg(B)
    await try_meet(msg, dict(await db.get_player(B)))
    assert "вышла навстречу" in msg.answers[-1], msg.answers
    meets = [x for x in await db.get_active_marches(now) if x["kind"] == "meet"]
    assert len(meets) == 1 and int(meets[0]["vk_id"]) == B, meets
    assert meets[0]["target_kind"] == "march" and meets[0]["target_id"], meets[0]
    assert not await db.get_army(B), "рать должна была уйти из города"

    # Вторую вылазку отправить нельзя, пока первая в поле.
    again = Msg(B)
    await try_meet(again, dict(await db.get_player(B)))
    assert "уже вышла навстречу" in again.answers[-1], again.answers
    print("2. встреча только против идущего на нас и только одна — ок")


async def test_weak_sortie_does_not_save_city():
    await fresh()
    await send_attacker({"melee": 300, "ranged": 200})
    await send_defender({"melee": 40})
    now = int(time.time())
    before = [x for x in await db.get_active_marches(now) if x["kind"] == "attack"][0]
    await try_meet(Msg(B), dict(await db.get_player(B)))
    hit = await clash_time(now)
    assert hit is not None, "рати так и не сошлись"
    marches = await db.get_active_marches(now + hit)
    attack = next((x for x in marches if x["kind"] == "attack"), None)
    assert attack is not None, "поход должен продолжаться: " + repr(marches)
    assert sum(attack["army"].values()) > 0, attack
    assert attack["ready_at"] > before["ready_at"], "поле боя должно задержать рать"
    assert not [x for x in marches if x["kind"] == "meet"], marches
    notes = "\n".join(r["text"] for r in await db.get_notifications(B))
    assert "идёт дальше" in notes, notes
    print("3. слабая вылазка не спасает город: поход продолжается — ок")


async def test_token_force_cannot_stall():
    await fresh()
    await send_attacker({"melee": 300, "ranged": 200})
    await send_defender({"melee": 1})
    now = int(time.time())
    await try_meet(Msg(B), dict(await db.get_player(B)))
    hit = await clash_time(now)
    assert hit is not None
    attack = next((x for x in await db.get_active_marches(now + hit) if x["kind"] == "attack"), None)
    assert attack is not None, "один пехотинец не должен останавливать поход"
    print("4. один пехотинец не задерживает целую рать — ок")


async def test_strong_sortie_breaks_march():
    await fresh()
    await send_attacker({"melee": 30})
    await send_defender({"melee": 500, "ranged": 300})
    now = int(time.time())
    await try_meet(Msg(B), dict(await db.get_player(B)))
    hit = await clash_time(now)
    assert hit is not None
    marches = await db.get_active_marches(now + hit)
    assert not [x for x in marches if x["kind"] == "attack"], \
        "поход должен быть сорван: " + repr(marches)
    assert not [x for x in marches if x["kind"] == "meet"], marches
    notes = "\n".join(r["text"] for r in await db.get_notifications(B))
    assert "сорван" in notes, notes
    a_notes = "\n".join(r["text"] for r in await db.get_notifications(A))
    assert "провален" in a_notes, a_notes
    print("5. сильная вылазка ломает поход, остатки бегут домой — ок")


async def test_router_command():
    """Команда «встреча» и кнопка «⚔ Встретить» доходят до роутера."""
    await fresh()
    await send_attacker({"melee": 100})
    await send_defender({"melee": 60})
    now = int(time.time())
    await alert_incoming(now)
    msg = Msg(B, "встреча")
    await m.route_message(msg)
    assert "вышла навстречу" in msg.answers[-1], msg.answers
    assert [x for x in await db.get_active_marches(now) if x["kind"] == "meet"]
    print("6. команда «встреча» из роутера выводит рать — ок")


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    await test_alert()
    await test_sortie_rules()
    await test_weak_sortie_does_not_save_city()
    await test_token_force_cannot_stall()
    await test_strong_sortie_breaks_march()
    await test_router_command()
    print("\nТЕСТЫ ВСТРЕЧНОГО БОЯ ПРОЙДЕНЫ")


asyncio.run(main())
