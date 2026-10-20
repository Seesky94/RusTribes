# -*- coding: utf-8 -*-
"""«Сначала проверил, потом записал» — везде заявка, и это под сторожем.

Общий класс ошибок: код читает состояние отдельным запросом, решает по нему —
и только потом пишет. Сообщения ВК приходят каждое своей задачей, между чтением
и записью проходит десяток `await`, поэтому два нажатия разом (или два прохода
задачника, или два экземпляра бота) успевают прочитать одно и то же и выдать
одно и то же дважды: очередь найма, стройку, клан, членство, уровень здания.

Каждая такая точка здесь гоняется в гонке (`asyncio.gather`) — обещание одно
на всех: второй вызов ничего не дублирует. Свободные от гонок места (мягкие
лимиты, повторная запись того же значения, где дубль ничего не даёт игроку)
сюда не попали: сторож должен падать на настоящем обмане, а не на косметике.

Сценарии разложены по функциям: так их по одному прогоняет и проверка «снятие
правки» — `scripts/probe_old_guard.py` подменяет заявки старым кодом и
убеждается, что сторож на них падает.
"""
import asyncio
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

import aiosqlite

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db

VK = 961001
VK2 = 961002
VK3 = 961003


async def _fresh(name: str):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()


async def _mk(vk: int, name: str):
    await db.create_player(vk, name, "polyane")


async def _build(vk: int, code: str, level: int):
    """Ставит здание нужного уровня, не трогая правила стройки."""
    await db.start_construction(vk, code, level, int(time.time()) - 1)
    await db.finish_constructions(vk, int(time.time()))


async def race_hire():
    """Лимит очередей найма: два нажатия разом не открывают лишнюю очередь."""
    now = int(time.time())
    await _fresh("race_hire.db")
    await _mk(VK, "Наниматель")
    hired = await asyncio.gather(
        db.start_training(VK, "melee", 50, now + 60, limit=1),
        db.start_training(VK, "melee", 50, now + 60, limit=1),
    )
    assert sum(1 for h in hired if h) == 1, ("лимит очередей перешагнули", hired)
    queues = await db.get_trainings(VK)
    assert len(queues) == 1 and sum(q["count"] for q in queues) == 50, queues
    # Очередь свободна — второй найм берётся: отказ был не навсегда.
    assert await db.start_training(VK, "melee", 50, now + 60, limit=2)
    assert len(await db.get_trainings(VK)) == 2


async def race_build():
    """Стройка: второе нажатие не начинает ту же стройку и не сдвигает срок."""
    now = int(time.time())
    await _fresh("race_build.db")
    await _mk(VK, "Строитель")
    first = now + 300
    built = await asyncio.gather(
        db.start_construction(VK, "dvor_drovoseka", 1, first),
        db.start_construction(VK, "dvor_drovoseka", 1, first),
    )
    assert sum(1 for b in built if b) == 1, ("стройку начали дважды", built)
    row = (await db.get_levels(VK))["dvor_drovoseka"]
    assert row["target_level"] == 1 and row["level"] == 0, row
    # Занятую строку не перебивает и второй путь с другим сроком.
    assert not await db.start_construction(VK, "dvor_drovoseka", 1, first + 9999)
    row = (await db.get_levels(VK))["dvor_drovoseka"]
    assert row["ready_at"] == first, ("срок стройки перезаписали", row)


async def race_build_release():
    """Отпущенная заявка на стройку снова свободна: здание не «висит»."""
    now = int(time.time())
    await _fresh("race_build_release.db")
    await _mk(VK, "Бедняк")
    assert await db.start_construction(VK, "dvor_drovoseka", 1, now + 300)
    await db.release_construction(VK, "dvor_drovoseka")
    row = (await db.get_levels(VK))["dvor_drovoseka"]
    assert row["target_level"] is None and row["ready_at"] is None, row
    assert await db.start_construction(VK, "dvor_drovoseka", 1, now + 300), (
        "после отказа стройка не берётся снова")


async def race_clan_create():
    """Братчина: два одновременных «создать» от одного игрока — один клан."""
    await _fresh("race_clan.db")
    await _mk(VK, "Глава")
    made = await asyncio.gather(
        db.create_clan(VK, "Первая"),
        db.create_clan(VK, "Вторая"),
    )
    ids = [c for c in made if c is not None]
    assert len(ids) == 1, ("один игрок завёл два клана", made)
    member = await db.get_member_clan(VK)
    assert member and int(member["id"]) == int(ids[0]), member
    with sqlite3.connect(db.DB_PATH) as c:
        total = c.execute("SELECT COUNT(*) FROM clans").fetchone()[0]
    assert total == 1, ("в базе остался клан без участников", total)


async def race_clan_name_unique():
    """Имя братчины по-прежнему уникально: заявка не отменила проверку схемы."""
    await _fresh("race_clan_name.db")
    await _mk(VK, "Первый")
    await db.create_clan(VK, "Первая")
    await _mk(VK2, "Второй")
    dup = None
    try:
        await db.create_clan(VK2, "Первая")
    except Exception as e:
        dup = type(e).__name__
    assert dup == "IntegrityError", dup
    assert await db.get_member_clan(VK2) is None, "проигравший остался в клане"


async def race_clan_join():
    """Членство: повтор в ту же братчину — «уже здесь», в чужую — отказ."""
    await _fresh("race_join.db")
    await _mk(VK, "Глава")
    clan_id = await db.create_clan(VK, "Дружина")
    await _mk(VK2, "Рядовой")
    assert await db.join_clan(VK2, clan_id)
    assert await db.join_clan(VK2, clan_id), "повторный вход в ту же братчину сломан"
    assert (await db.clan_member_ids(clan_id)).count(VK2) == 1, "членство задвоилось"
    # Глава не «переезжает» в чужую братчину и не теряет роль.
    other = await db.create_clan(970001, "Соседи")
    assert not await db.join_clan(VK, other), "главу увели в чужой клан"
    assert (await db.get_member_clan(VK))["id"] == clan_id, "глава потерял клан"
    assert await db.get_clan_role(VK) == "leader", "глава потерял роль"


async def race_clan_leave():
    """Выход из братчины дважды: clan_id возвращается один раз."""
    await _fresh("race_leave.db")
    await _mk(VK, "Уходящий")
    clan_id = await db.create_clan(VK, "Уходят все")
    await _mk(VK2, "Гость")
    await db.join_clan(VK2, clan_id)
    gone = await asyncio.gather(
        db.leave_clan(VK2), db.leave_clan(VK2), db.leave_clan(VK2))
    assert sorted(gone, key=lambda g: (g is None)) == [clan_id, None, None], (
        "о выходе доложили дважды", gone)
    assert await db.clan_member_ids(clan_id) == [VK], "в братчине остался след"


async def race_clan_pending():
    """Заявка/приглашение: повтор не создаёт вторую."""
    await _fresh("race_pending.db")
    await _mk(VK, "Глава")
    clan_id = await db.create_clan(VK, "Ждут заявки")
    await _mk(VK2, "Просящийся")
    made = await asyncio.gather(
        db.add_clan_pending(clan_id, VK2, "apply"),
        db.add_clan_pending(clan_id, VK2, "apply"),
    )
    assert sum(1 for m in made if m) == 1, ("заявка легла дважды", made)
    assert len(await db.get_clan_pending(clan_id, "apply")) == 1


async def race_city_cell():
    """Одна клетка, два игрока: город и серебро получает ровно один."""
    await _fresh("race_city_cell.db")
    await _mk(VK, "Первый")
    await _mk(VK2, "Второй")
    await db.save_resources(VK, {"silver": 100})
    await db.save_resources(VK2, {"silver": 100})

    results = await asyncio.gather(
        db.claim_city_coords(VK, 35, 35, silver_cost=15),
        db.claim_city_coords(VK2, 35, 35, silver_cost=15),
    )
    assert sorted(results) == ["city", "ok"], results
    owners = [vk for vk in (VK, VK2)
              if (await db.get_player(vk))["map_x"] == 35]
    assert len(owners) == 1, owners
    balances = [(await db.get_player(vk))["silver"] for vk in (VK, VK2)]
    assert sorted(balances) == [85, 100], balances

    # Создание с уже занятой клеткой не оставляет полусозданного игрока.
    assert not await db.create_player(970099, "Третий", "polyane", x=35, y=35)
    assert await db.get_player(970099) is None
    # Условный уникальный индекс держит запись, если он установлен.
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_players_unique_coords"
            " ON players(map_x, map_y)"
            " WHERE map_x IS NOT NULL AND map_y IS NOT NULL")
        await conn.commit()
    assert await db.claim_city_coords(owners[0], 35, 35) == "ok"
    assert await db.claim_city_coords(owners[0], 35, 36) == "ok"
    assert await db.claim_city_coords(owners[0], 35, 35) == "ok"


async def race_ransom():
    """Выкуп павшего витязя дважды: серебро уходит за одного витязя один раз."""
    await _fresh("race_ransom.db")
    await _mk(VK, "Выкупщик")
    await db.save_resources(VK, {"silver": 120})
    await db.unlock_hero(VK, "mikula")
    await db.execute_update(
        "UPDATE heroes SET dead = 1 WHERE vk_id = ? AND code = 'mikula'", (VK,))

    results = await asyncio.gather(
        db.ransom_hero(VK, "mikula", 60),
        db.ransom_hero(VK, "mikula", 60),
    )
    assert sorted(results) == ["alive", "ok"], results
    assert (await db.get_player(VK))["silver"] == 60, "за выкуп взяли дважды"
    hero = await db.get_hero(VK, "mikula")
    assert hero["dead"] == 0 and hero["state"] == "home", dict(hero)

    # Витязь в строю — выкуп не берёт серебро.
    assert await db.ransom_hero(VK, "mikula", 60) == "alive"
    assert (await db.get_player(VK))["silver"] == 60
    # Серебра не хватает — витязь остаётся павшим, а серебро на месте.
    await db.execute_update(
        "UPDATE heroes SET dead = 1 WHERE vk_id = ? AND code = 'mikula'", (VK,))
    assert await db.ransom_hero(VK, "mikula", 500) == "poor"
    assert (await db.get_hero(VK, "mikula"))["dead"] == 1
    assert (await db.get_player(VK))["silver"] == 60


async def race_degrade():
    """Снос здания: запущенные разом события не уводят уровень в минус."""
    await _fresh("race_degrade.db")
    await _mk(VK, "Разорённый")
    for code in ("dvor_drovoseka", "melnica", "kamenolomnya"):
        await _build(VK, code, 1)
    before = await db.get_levels(VK)
    candidates = [c for c, d in before.items()
                  if c != "gorodishe" and d["level"] >= 1]
    assert len(candidates) >= 3, candidates
    # Заявок больше, чем зданий: лишние обязаны выйти с отказом.
    ruined = await asyncio.gather(
        *[db.degrade_random_building(VK) for _ in range(len(candidates) + 1)])
    taken = [r for r in ruined if r]
    assert len(taken) == len(candidates), ("снесли не по разу на здание", taken, ruined)
    assert len({c for c, _lvl in taken}) == len(taken), ("одно здание снесли дважды", taken)
    levels = await db.get_levels(VK)
    lowest = min(d["level"] for code, d in levels.items() if code != "gorodishe")
    assert lowest == 0, ("уровень ушёл в минус",
                         {c: d["level"] for c, d in levels.items()})
    # Городище не трогают вовсе.
    assert levels["gorodishe"]["level"] == before["gorodishe"]["level"], levels["gorodishe"]


async def race_scroll_buy():
    """Свиток: серебро списывают ровно по числу выданных сроков, впрок — до недели.

    Раньше второй нажим оплачивал тот же срок дважды; теперь сроки складываются,
    и сторож считает не отказ, а счёт: сколько раз списали — столько часов и дали,
    а сверх недели запас не растёт даже в гонках.
    """
    await _fresh("race_scroll.db")
    await _mk(VK, "Набожный")
    await db.execute_update("UPDATE players SET silver = 400 WHERE vk_id = ?", (VK,))
    now = int(time.time())
    res = await asyncio.gather(
        db.buy_buff(VK, "harvest", 15, 24, now, max_hours=7 * 24),
        db.buy_buff(VK, "harvest", 15, 24, now, max_hours=7 * 24),
    )
    bought = sum(1 for r in res if r == "ok")
    assert bought >= 1, res
    silver = (await db.get_player(VK))["silver"]
    assert silver == 400 - 15 * bought, ("серебро списали не по числу купленных сроков", silver, res)
    assert await db.get_buff_until(VK, "harvest") == now + 24 * 3600 * bought, res
    # Впрок: сроки ложатся друг к другу, а сверх недели запас не растёт.
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM buffs WHERE vk_id = ?", (VK,))
        await d.commit()
    for i in range(7):
        assert await db.buy_buff(VK, "harvest", 15, 24, now, max_hours=7 * 24) == "ok", i
    assert await db.get_buff_until(VK, "harvest") == now + 7 * 24 * 3600
    assert await db.buy_buff(VK, "harvest", 15, 24, now, max_hours=7 * 24) == "full"
    # Серебра нет — отказ (и потолок тут уже не мешает: он равен неделе).
    assert await db.buy_buff(VK, "harvest", 10 ** 6, 24, now + 10 ** 9,
                             max_hours=7 * 24) == "poor"


async def race_research():
    """Исследование: два нажатия разом не оплачивают две науки за одну."""
    from game.sciences import SCIENCE_BY_CODE

    a = SCIENCE_BY_CODE["voysko1"]   # 200 очков и 800 золота
    b = SCIENCE_BY_CODE["voysko2"]   # 300 очков и 1500 золота
    await _fresh("race_research.db")
    for vk in (VK, VK2, VK3):
        await _mk(vk, "Книжник {}".format(vk % 1000))
        await db.save_resources(vk, {"gold": 3000, "wood": 1000})
        await db.execute_update(
            "UPDATE players SET science_points = 1000 WHERE vk_id = ?", (vk,))

    now = int(time.time()) + 600
    got = await asyncio.gather(
        db.begin_research(VK, a.code, a.sp, a.cost, now),
        db.begin_research(VK, b.code, b.sp, b.cost, now),
    )
    assert sorted(got) == ["busy", "ok"], ("две науки оплатили разом", got)
    winner = a if got[0] == "ok" else b
    row = await db.get_research(VK)
    assert row["code"] == winner.code, row
    p = await db.get_player(VK)
    assert round(p["science_points"], 1) == 1000 - winner.sp, p["science_points"]
    for res, need in winner.cost.items():
        assert p[res] == 3000 - need, (res, p[res])

    # Та же наука дважды: очередь занимает один, платит тоже один.
    same = await asyncio.gather(
        db.begin_research(VK2, a.code, a.sp, a.cost, now),
        db.begin_research(VK2, a.code, a.sp, a.cost, now),
    )
    assert sorted(same) == ["busy", "ok"], ("одну науку оплатили дважды", same)
    p2 = await db.get_player(VK2)
    assert round(p2["science_points"], 1) == 1000 - a.sp, p2["science_points"]
    assert p2["gold"] == 3000 - a.cost.get("gold", 0), p2["gold"]

    # Не хватило добра — очки возвращаются, очередь свободна.
    assert await db.begin_research(VK3, a.code, a.sp, {"gold": 10 ** 7}, now) == "poor_resources"
    assert await db.get_research(VK3) is None, "заявка осталась в очереди"
    p3 = await db.get_player(VK3)
    assert round(p3["science_points"], 1) == 1000, "очки не вернулись"
    assert p3["gold"] == 3000, p3["gold"]
    # Не хватило очков — очередь тоже не занимается.
    assert await db.begin_research(VK3, a.code, 10 ** 6, None, now) == "poor_points"
    assert await db.get_research(VK3) is None
    # Изученную науку заново не берут.
    await db.learn_science(VK3, a.code)
    assert await db.begin_research(VK3, a.code, a.sp, None, now) == "learned"
    assert await db.get_research(VK3) is None
    # После отказов очередь свободна — наука берётся.
    assert await db.begin_research(VK3, b.code, b.sp, b.cost, now) == "ok"


SCENARIOS = [
    ("лимит очередей найма", race_hire),
    ("покупка свитка дважды", race_scroll_buy),
    ("стройка в гонке", race_build),
    ("отпущенная заявка на стройку", race_build_release),
    ("два «создать» разом", race_clan_create),
    ("повтор имени братчины", race_clan_name_unique),
    ("членство в братчине", race_clan_join),
    ("выход из братчины дважды", race_clan_leave),
    ("заявка в братчину дважды", race_clan_pending),
    ("занятие клетки города в гонке", race_city_cell),
    ("выкуп витязя дважды", race_ransom),
    ("исследование в гонке", race_research),
    ("снос зданий в гонке", race_degrade),
]


async def main():
    for title, fn in SCENARIOS:
        await fn()
        print("{}: OK".format(title))
    print("\n«Проверил — записал»: везде заявка — OK")


if __name__ == "__main__":
    asyncio.run(main())
