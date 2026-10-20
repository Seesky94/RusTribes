# -*- coding: utf-8 -*-
"""Снятие правки: старый код обязан падать на стороже.

Сторож без этого — просто набор зелёных галочек: он может проходить и до
правки, и тогда он ничего не стережёт. Здесь каждый сценарий из
`scripts/test_check_then_write_race.py` прогоняется ДВАЖДЫ: на нынешнем коде
(должен пройти) и на старом — заявки подменяются прежними запросами, которые
сначала читали, а потом писали.

Сценарии, где старый код справлялся сам (повтор имени держит схема, заявку —
уникальность `clan_pending`, выход ловится временем), помечены как известные:
там правка — укрепление, а не починка, и падения от них не ждём.
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import random

import db
import test_check_then_write_race as suite


# --- прежний код: те самые запросы, что были до правки -------------------

async def old_start_construction(vk_id, code, target_level, ready_at):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO buildings (vk_id, code, level, target_level, ready_at)"
            " VALUES (?, ?, 0, ?, ?)"
            " ON CONFLICT(vk_id, code) DO UPDATE SET target_level = ?, ready_at = ?",
            (vk_id, code, target_level, ready_at, target_level, ready_at),
        )
        await d.commit()


async def old_start_training(vk_id, slot, count, ready_at, limit=None):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO trainings (vk_id, slot, count, ready_at) VALUES (?, ?, ?, ?)",
            (vk_id, slot, count, ready_at),
        )
        await d.commit()


async def old_create_clan(leader_vk_id, name):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM clan_members WHERE vk_id = ?", (leader_vk_id,))
        cur = await d.execute(
            "INSERT INTO clans (name, leader_vk_id) VALUES (?, ?)", (name, leader_vk_id))
        await d.execute(
            "INSERT INTO clan_members (vk_id, clan_id, role) VALUES (?, ?, 'leader')",
            (leader_vk_id, cur.lastrowid),
        )
        await d.commit()
        return cur.lastrowid


async def old_join_clan(vk_id, clan_id):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT OR REPLACE INTO clan_members (vk_id, clan_id) VALUES (?, ?)",
            (vk_id, clan_id),
        )
        await d.commit()


async def old_leave_clan(vk_id):
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(
            "SELECT clan_id FROM clan_members WHERE vk_id = ?", (vk_id,))
        row = await cur.fetchone()
        if row is None:
            return None
        await d.execute("DELETE FROM clan_members WHERE vk_id = ?", (vk_id,))
        await d.commit()
        return row[0]


async def old_add_clan_pending(clan_id, vk_id, kind):
    async with aiosqlite.connect(db.DB_PATH) as d:
        try:
            await d.execute(
                "INSERT INTO clan_pending (clan_id, vk_id, kind, created_at)"
                " VALUES (?, ?, ?, ?)",
                (clan_id, vk_id, kind, int(time.time())),
            )
            await d.commit()
            return True
        except Exception:
            return False


async def old_degrade_random_building(vk_id):
    levels = await db.get_levels(vk_id)
    candidates = [
        code for code, d in levels.items()
        if code != "gorodishe" and d["level"] >= 1 and d.get("ready_at") is None
    ]
    if not candidates:
        return None
    code = random.choice(candidates)
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "UPDATE buildings SET level = level - 1 WHERE vk_id = ? AND code = ?",
            (vk_id, code),
        )
        await d.commit()
    new_levels = await db.get_levels(vk_id)
    return code, new_levels[code]["level"]


async def old_claim_city_coords(vk_id, x, y, silver_cost=0):
    """Так перенос города и работал: проверки отдельно, запись — после.

    Между проверкой и записью проходило несколько `await`, поэтому два игрока
    успевали оба прочитать «клетка свободна» и стать на одну клетку.
    """
    if await db.get_city_at(x, y):
        return "city"
    if await db.get_estate_at(x, y):
        return "estate"
    if await db.get_camp_at(x, y):
        return "camp"
    if silver_cost and not await db.spend_resources(
            vk_id, {"silver": silver_cost}, kind="city", note="перенос городища"):
        return "poor"
    await db.set_coords(vk_id, x, y)
    return "ok"


async def old_ransom_hero(vk_id, code, cost):
    """Так выкуп и работал: серебро списывалось до того, пал ли витязь.

    Условие «пал ли» стояло в экране, а не в заявке, поэтому два нажатия
    подряд платили за одного витязя дважды.
    """
    async with aiosqlite.connect(db.DB_PATH) as d:
        cur = await d.execute(
            "UPDATE players SET silver = silver - ? WHERE vk_id = ? AND silver >= ?",
            (cost, vk_id, cost),
        )
        if cur.rowcount == 0:
            await d.rollback()
            return "poor"
        await d.execute(
            "UPDATE heroes SET dead = 0, wounded_until = NULL, state = 'home', busy_ref = NULL"
            " WHERE vk_id = ? AND code = ?",
            (vk_id, code),
        )
        await d.commit()
    return "ok"


async def old_buy_buff(vk_id, code, cost, hours, now, max_hours=None):
    """Так лавка свитков и считала: проверка — списание — выдача.

    Действующий свиток брать не давала (впрок не закупались) и потолка запаса
    не знала — `max_hours` тут принимается только чтобы старый код доходил до
    своих утверждений и падал на них, а не на вызове.
    """
    until = await db.get_buff_until(vk_id, code)
    if until and until > now:
        return "active"
    if not await db.spend_resources(vk_id, {"silver": cost}):
        return "poor"
    await db.set_buff(vk_id, code, now + hours * 3600)
    return "ok"


async def old_begin_research(vk_id, code, sp, cost=None, ready_at=0):
    """Так исследование и начиналось: проверка в экране, оплата, запись.

    Очередь читали отдельным запросом и решали по нему, а `ON CONFLICT … DO UPDATE`
    переписывал уже идущую науку: два нажатия разом платили дважды, а
    изучение получалось одно.
    """
    if sp and not await db.spend_science_points(vk_id, sp):
        return "poor_points"
    if cost and not await db.spend_resources(vk_id, cost, kind="science"):
        await db.add_science_points(vk_id, sp)
        return "poor_resources"
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(
            "INSERT INTO researches (vk_id, code, ready_at) VALUES (?, ?, ?)"
            " ON CONFLICT(vk_id) DO UPDATE SET code = ?, ready_at = ?",
            (vk_id, code, int(ready_at), code, int(ready_at)),
        )
        await d.commit()
    return "ok"


OLD = {
    "buy_buff": old_buy_buff,
    "start_construction": old_start_construction,
    "start_training": old_start_training,
    "create_clan": old_create_clan,
    "join_clan": old_join_clan,
    "leave_clan": old_leave_clan,
    "add_clan_pending": old_add_clan_pending,
    "degrade_random_building": old_degrade_random_building,
    "ransom_hero": old_ransom_hero,
    "begin_research": old_begin_research,
    "claim_city_coords": old_claim_city_coords,
}

# Где старый код справлялся и сам: тут сторож держит уже взятое, а не ловит починку.
# Уникальность имени держит схема, заявку — уникальность `clan_pending`, а два
# выхода ловятся временем: состязаться нечем, дубль не воспроизводится.
KNOWN_GREEN_BEFORE = {
    "повтор имени братчины",
    "заявка в братчину дважды",
}

# Ловится временем: два выхода должны успеть прочитать строку до удаления.
# То поймается, то нет — и это честно; заявка делает исход независимым от времени.
EITHER_WAY_BEFORE = {"выход из братчины дважды"}

# Где старый код обязан падать — иначе сторожа нет.
MUST_FAIL_BEFORE = {
    "стройка в гонке",
    "лимит очередей найма",
    "покупка свитка дважды",
    "два «создать» разом",
    "членство в братчине",
    "снос зданий в гонке",
    "занятие клетки города в гонке",
    "выкуп витязя дважды",
    "исследование в гонке",
}

# Места, где старому коду ловить нечего: он либо не умеет возвращать исход
# (`start_construction`), либо просто переписывал запись. Тут падение не улика.
ALLOWED_FAIL_BEFORE = {"отпущенная заявка на стройку"}


async def _run(title, fn):
    """True — сценарий прошёл."""
    try:
        await fn()
        return True
    except AssertionError as e:
        return False, str(e)[:120]


async def main():
    print("=== нынешний код ===")
    for title, fn in suite.SCENARIOS:
        res = await _run(title, fn)
        assert res is True, ("сторож падает на нынешнем коде", title, res)
        print("  {}: прошёл".format(title))

    print("\n=== старый код (заявки сняты) ===")
    fresh = {name: getattr(db, name) for name in OLD}
    for name, fn in OLD.items():
        setattr(db, name, fn)
    broken, kept = [], []
    try:
        for title, fn in suite.SCENARIOS:
            res = await _run(title, fn)
            if res is True:
                kept.append(title)
                print("  {}: прошёл и на старом".format(title))
            else:
                broken.append(title)
                print("  {}: упал — {}".format(title, res[1]))
    finally:
        for name, fn in fresh.items():
            setattr(db, name, fn)

    missing = MUST_FAIL_BEFORE - set(broken)
    assert not missing, ("сторож не ловит старый код", sorted(missing))
    unexpected = set(broken) - MUST_FAIL_BEFORE - ALLOWED_FAIL_BEFORE - EITHER_WAY_BEFORE
    assert not unexpected, ("сценарий падает на старом коде неожиданно", sorted(unexpected))
    unexpected_kept = set(kept) - KNOWN_GREEN_BEFORE - EITHER_WAY_BEFORE
    assert not unexpected_kept, ("старый код проходит сценарий, который должен ловиться",
                                sorted(unexpected_kept))
    print("\nстарый код поймали {} из {} сценариев; держат и так: {}".format(
        len(broken), len(suite.SCENARIOS), ", ".join(sorted(kept))))
    print("сторож на месте — OK")


if __name__ == "__main__":
    asyncio.run(main())
