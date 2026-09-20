# -*- coding: utf-8 -*-
"""Сверка «потери из движка = потери в базе» по каждому боевому пути.

Все боевые пути списывают исход одним помощником (game/outcome), и он же
возвращает опись. Но обещание проверяется не описью, а базой: до боя и после
считается ВСЁ войско участников (город, походы, гарнизоны, караваны,
сборы), и разница обязана сойтись с потерями отчёта движка — ни воином больше,
ни воином меньше.

Пути, где у противника нет рати в базе (охрана лагеря ватаги), сверяются по
своей стороне: у стражи лагеря нет ни города, ни строки в armies, поэтому
списывать там нечего. Захват владения — то же: движок потерь защитника не
распределяет, владение держит только гарнизон, и он либо уходит домой целым,
либо сдаётся (см. game/resolve.handle_estate_capture_arrival).

Второй сторож — структ＋урный: каждая боевая функция обязана звать помощника.
Иначе новый бой однажды снова посчитает потери сам, и «бессмертные» защитники
вернутся тихо, как это уже было у сбора.
"""
import asyncio
import contextlib
import inspect
import os
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import db
import main as game_main

# --- общее -----------------------------------------------------------------

@contextlib.contextmanager
def capture(mod, name):
    """Ловит отчёт, который вернул движок: по нему и сверяем списанное."""
    real = getattr(mod, name)
    box = {}

    def spy(*args, **kwargs):
        report = real(*args, **kwargs)
        box["report"] = report
        return report

    setattr(mod, name, spy)
    try:
        yield box
    finally:
        setattr(mod, name, real)


async def fresh(name):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()


async def mk(vk, name, x=40, y=40, army=None):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    if army:
        await db.set_army(vk, army)
    return await db.get_player(vk)


async def force(vk_ids, clan_id=None):
    """Всё войско участников: город, походы, гарнизоны, караваны, сборы."""
    total = {}

    def add(army):
        for slot, count in (army or {}).items():
            total[slot] = total.get(slot, 0) + int(count or 0)

    for vk in vk_ids:
        add(await db.get_army(vk))
        add(await db.get_army_busy(vk))
    if clan_id:
        for getter in (getattr(db, "get_rally", None), getattr(db, "get_arch_rally", None)):
            if getter is None:
                continue
            row = await getter(clan_id)
            for c in (row or {}).get("contributions", []):
                add(c.get("army"))
    return {s: c for s, c in total.items() if c}


def total(army):
    return sum(int(c or 0) for c in (army or {}).values())


def sum_losses(report, key):
    return sum(int(c or 0) for c in (report.get(key) or {}).values())


async def cases():
    """Каждый путь: (имя, отчёт движка, списано у нас, у обороны [, у орды])."""
    yield await path_attack()
    yield await path_walled_city()
    yield await path_rally()
    yield await path_camp()
    yield await path_intercept()
    yield await path_meet()
    yield await path_estate()
    yield await path_kurgan()
    yield await path_raid()
    yield await path_archkurgan()



# --- 1. Обычный поход на город ---------------------------------------------

async def path_attack():
    await fresh("parity_attack.db")
    atk, city, ally = 997101, 997102, 997103
    await mk(atk, "Погромщик", 40, 40, {"melee": 400, "healer": 20, "carrier": 30})
    await mk(city, "Город", 42, 42, {"melee": 300, "healer": 10})
    await mk(ally, "Подмога", 44, 44)
    await db.add_garrison(ally, 42, 42, {"melee": 200})
    await db.save_resources(city, {"gold": 5000, "wood": 5000, "grain": 5000,
                                  "stone": 5000, "iron": 5000})
    army = await db.get_army(atk)
    march = await db.start_march(atk, 42, 42, army, int(time.time()) - 1, kind="attack")
    await db.set_army(atk, {})
    # Считаем войско, пока поход ещё в очереди: в нём и стоит рать.
    before_a, before_d = await force([atk]), await force([city, ally])
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])

    import game.battle as battle
    with capture(battle, "resolve_pvp") as box:
        random.seed(101)
        await game_main.resolve_march(march)
    after_a, after_d = await force([atk]), await force([city, ally])
    return ("поход на город", box["report"],
            total(before_a) - total(after_a), total(before_d) - total(after_d))


# --- 2. Приступ города со стеной --------------------------------------------

async def path_walled_city():
    await fresh("parity_walled.db")
    atk, city = 997111, 997112
    await mk(atk, "Приступник", 50, 50, {"melee": 600, "healer": 20, "carrier": 60})
    await mk(city, "Крепость", 52, 52, {"melee": 200, "ranged": 100})
    await db.start_construction(city, "chastokol", 3, int(time.time()) - 1)
    await db.finish_constructions(city, int(time.time()))
    await db.save_resources(city, {"gold": 9000, "wood": 9000, "grain": 9000,
                                   "stone": 9000, "iron": 9000})
    army = await db.get_army(atk)
    march = await db.start_march(atk, 52, 52, army, int(time.time()) - 1, kind="attack")
    await db.set_army(atk, {})
    before_a, before_d = await force([atk]), await force([city])
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])

    import game.battle as battle
    with capture(battle, "resolve_pvp") as box:
        random.seed(102)
        await game_main.resolve_march(march)
    after_a, after_d = await force([atk]), await force([city])
    return ("приступ города со стеной", box["report"],
            total(before_a) - total(after_a), total(before_d) - total(after_d))


# --- 3. Ратный сбор братчины ------------------------------------------------

async def path_rally():
    await fresh("parity_rally.db")
    lead, mate, city, ally = 997121, 997122, 997123, 997124
    await mk(lead, "Вождь", 20, 20)
    await mk(mate, "Дружинник", 20, 20)
    await mk(city, "Цель", 25, 25, {"melee": 300, "healer": 10})
    await mk(ally, "Союзник", 22, 22)
    await db.add_garrison(ally, 25, 25, {"melee": 200})
    await db.save_resources(city, {"gold": 4000, "wood": 4000, "grain": 4000,
                                   "stone": 4000, "iron": 4000})
    clan_id = await db.create_clan(lead, "Дружина")
    await db.join_clan(mate, clan_id)
    await db.create_rally(clan_id, lead, 25, 25, int(time.time()) - 1, {"melee": 400})
    await db.join_rally(clan_id, mate, {"melee": 400})
    # Войско сбора — в самой строке сбора: считаем до того, как её заберут.
    before_a = await force([lead, mate], clan_id)
    before_d = await force([city, ally])
    due = await db.pop_due_rallies(int(time.time()))

    import game.battle as battle
    from game import resolve as resolve_mod
    with capture(battle, "resolve_pvp") as box:
        random.seed(103)
        await resolve_mod.resolve_rally(due[0])
    after_a = await force([lead, mate])
    after_d = await force([city, ally])
    return ("ратный сбор", box["report"],
            total(before_a) - total(after_a), total(before_d) - total(after_d))


# --- 4. Лагерь ватаги -------------------------------------------------------

async def path_camp():
    await fresh("parity_camp.db")
    atk = 997131
    await mk(atk, "Разоритель", 90, 90, {"melee": 300, "healer": 20, "carrier": 40})
    await db.spawn_camp(92, 92, 3000)
    camp = (await db.get_camps())[0]
    army = await db.get_army(atk)
    march = await db.start_march(atk, 92, 92, army, int(time.time()) - 1, kind="camp_destroy")
    await db.set_army(atk, {})
    before = await force([atk])
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])

    import game.battle as battle
    with capture(battle, "resolve_pvp") as box:
        random.seed(104)
        await game_main.resolve_march(march)
    after = await force([atk])
    # У стражи лагеря нет ни города, ни строки в базе — сверяем свою сторону.
    return ("лагерь ватаги", box["report"], total(before) - total(after), None)


# --- 7. Перехват чужой рати в пути ------------------------------------------

async def path_intercept():
    await fresh("parity_intercept.db")
    victim, raider = 997151, 997152
    await mk(victim, "Купец", 30, 30)
    await mk(raider, "Дозорный", 30, 35, {"cavalry": 300, "melee": 100})
    target = await db.start_march(victim, 60, 60, {"melee": 200, "carrier": 20},
                                  int(time.time()) + 4000, kind="attack")
    await db.set_army(victim, {})
    raider_army = await db.get_army(raider)
    march = await db.start_march(raider, 30, 30, raider_army, int(time.time()) - 1,
                                 kind="intercept", target_kind="march",
                                 target_id=int(target["id"]))
    await db.set_army(raider, {})
    before_a, before_d = await force([raider]), await force([victim])
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])

    import game.battle as battle
    from game import resolve as resolve_mod
    with capture(battle, "resolve_pvp") as box:
        random.seed(107)
        await resolve_mod.resolve_march(march)
    after_a, after_d = await force([raider]), await force([victim])
    return ("перехват в пути", box["report"],
            total(before_a) - total(after_a), total(before_d) - total(after_d))


# --- 8. Встречный бой -------------------------------------------------------

async def path_meet():
    await fresh("parity_meet.db")
    home_vk, foe, ally = 997161, 997162, 997163
    await mk(home_vk, "Оборонец", 40, 40, {"melee": 400, "carrier": 20})
    await mk(foe, "Налётчик", 43, 43, {"melee": 400, "carrier": 20})
    await mk(ally, "Союзник", 60, 60)
    await db.add_garrison(ally, 40, 40, {"melee": 150})
    atk = await db.start_march(foe, 40, 40, await db.get_army(foe),
                               int(time.time()) + 3600, kind="attack")
    await db.set_army(foe, {})
    meet = await db.start_march(home_vk, 45, 45, await db.get_army(home_vk),
                                int(time.time()) + 3600, kind="meet",
                                target_kind="march", target_id=int(atk["id"]))
    await db.set_army(home_vk, {})

    rows = {m["id"]: m for m in await db.get_marches(foe)}
    atk_row = rows[int(atk["id"])]
    rows = {m["id"]: m for m in await db.get_marches(home_vk)}
    meet_row = rows[int(meet["id"])]

    before_a, before_d = await force([foe]), await force([home_vk, ally])
    import game.battle as battle
    from game import meet as meet_mod
    with capture(battle, "resolve_pvp") as box:
        random.seed(108)
        await meet_mod._fight_meet(meet_row, atk_row, 42, 42, int(time.time()))
    after_a, after_d = await force([foe]), await force([home_vk, ally])
    return ("встречный бой", box["report"],
            total(before_a) - total(after_a), total(before_d) - total(after_d))


# --- 9. Захват владения -----------------------------------------------------

async def path_estate():
    await fresh("parity_estate.db")
    atk, holder = 997171, 997172
    await mk(atk, "Помещик", 100, 100, {"melee": 200, "healer": 10, "carrier": 20})
    await mk(holder, "Хозяин", 110, 110)
    await db.add_estate(holder, "vyrubka", 1, x=102, y=102,
                       expires_at=int(time.time()) + 86400)
    await db.add_garrison(holder, 102, 102, {"melee": 100})
    army = {"melee": 200, "healer": 10, "carrier": 20}
    march = await db.start_march(atk, 102, 102, army, int(time.time()) - 1,
                                 kind="estate_capture")
    await db.set_army(atk, {})
    before = await force([atk])
    got = await db.finish_marches_due(int(time.time()))
    march = next(m for m in got if m["id"] == march["id"])

    import game.estates as estates_mod
    with capture(estates_mod, "resolve_player_capture") as box:
        random.seed(109)
        await game_main.handle_estate_capture_arrival(march)
    after = await force([atk])
    return ("захват владения", box["report"], total(before) - total(after), None)


# --- 10. Курган (экспедиция) ------------------------------------------------

async def path_kurgan():
    """Курган — PvE-жребий: потери выпадают не всегда, поэтому берём тир,
    где они есть почти всегда, и чистым расчётом ищем зерно с потерями.
    Без потерь эта сверка ничего не проверяет. """
    await fresh("parity_kurgan.db")
    vk = 997181
    await mk(vk, "Кладоискатель", 70, 70, {"melee": 5, "carrier": 20})
    import game.tick as tick_mod
    import game.kurgans as kurgan_mod
    from game.kurgans import TIERS
    army = {"melee": 5, "carrier": 20}
    tier = next(t for t in TIERS if t.tier == 3)
    seed = None
    for s in range(40):
        random.seed(s)
        if (kurgan_mod.resolve_expedition(tier, dict(army), 3).get("losses") or {}):
            seed = s
            break
    assert seed is not None, "жребий кургана ни разу не дал потерь — сверять нечего"
    await db.start_expedition(vk, tier.tier, int(time.time()) - 1, dict(army), 75, 75)
    await db.set_army(vk, {})
    player = await db.get_player(vk)

    before = await force([vk])
    holder = tick_mod if hasattr(tick_mod, "resolve_expedition") else kurgan_mod
    with capture(holder, "resolve_expedition") as box:
        random.seed(seed)
        await tick_mod.collect(dict(player))
    after = await force([vk])
    assert box["report"].get("losses"), "жребий кургана сменился — сверка без потерь"
    return ("курган", box["report"], total(before) - total(after), None)


# --- 11. Набег ватаги на город ----------------------------------------------

async def path_raid():
    await fresh("parity_raid.db")
    vk = 997191
    await mk(vk, "Оборонец", 80, 80, {"melee": 200, "healer": 20, "carrier": 10})
    from game import raids as raids_mod
    report = raids_mod.resolve_raid(900.0, 1200.0)
    before = await force([vk])
    random.seed(111)
    await db.apply_raid_result(vk, report)
    after = await force([vk])
    return ("набег ватаги", report, total(before) - total(after), None)


# --- 12. Архикурган ---------------------------------------------------------

async def path_archkurgan():
    await fresh("parity_arch.db")
    lead, mate = 997201, 997202
    await mk(lead, "Глава", 50, 50, {"melee": 800, "carrier": 20})
    await mk(mate, "Дружинник", 51, 51, {"melee": 800, "carrier": 20})
    clan_id = await db.create_clan(lead, "Дружина")
    await db.join_clan(mate, clan_id)
    from dataclasses import asdict
    from game.archkurgan import ArchkurganState
    state = ArchkurganState()
    state.alive = True
    state.spawn_time = time.time() - 86400
    state.grace_end = time.time() - 100
    state.remaining_army = {"arch_inf": 400, "arch_rid": 100}
    state.arch_power = 9000
    state.escalation = 1.0
    await db.set_arch_kurgan_state(asdict(state))
    await db.create_arch_rally(clan_id, lead, int(time.time()) - 1, {"melee": 800, "carrier": 20})
    await db.join_arch_rally(clan_id, mate, {"melee": 800, "carrier": 20})
    horde_before = total(dict(await db.get_arch_kurgan_state())["remaining_army"])
    before = await force([lead, mate], clan_id)
    due = await db.pop_due_arch_rallies(int(time.time()))
    from game import sweepers, archkurgan
    with capture(archkurgan, "resolve_archkurgan_battle") as box:
        random.seed(112)
        await sweepers._resolve_arch_rally(due[0])
    after = await force([lead, mate])
    horde_after = total(dict(await db.get_arch_kurgan_state())["remaining_army"])
    report = box["report"]
    # У орды нет города: её потери сверяются с остатком армии Архикургана.
    return ("архикурган", report, total(before) - total(after),
            horde_before - horde_after, sum_losses(report, "losses_d"))


# --- сам сторож -------------------------------------------------------------

# Боевые пути, которые обязаны звать общий помощник, а не считать потери сами.
MUST_USE = [
    ("game/resolve.py", "resolve_march"),
    ("game/resolve.py", "resolve_rally"),
    ("game/resolve.py", "resolve_camp_destroy"),
    ("game/resolve.py", "handle_estate_capture_arrival"),
    ("game/intercept.py", "resolve_intercept"),
    ("game/meet.py", "_fight_meet"),
    ("game/sweepers.py", "_resolve_arch_rally"),
    ("game/tick.py", "collect"),
    ("db_queries.py", "apply_raid_result"),
]


def check_single_helper():
    for path, func in MUST_USE:
        mod = __import__(path[:-3].replace("/", "."), fromlist=[func])
        src = inspect.getsource(getattr(mod, func))
        assert "apply_battle_outcome" in src, \
            "{}:{} считает потери сам — исход боя идёт через game/outcome".format(path, func)
    print("1. исход боя применяет один помощник на всех путях: OK")


async def check_parity():
    fails = []
    seen = 0
    async for case in cases():
        name, report = case[0], case[1]
        engine_a = sum_losses(report, "losses_a") or sum_losses(report, "losses")
        engine_d = sum_losses(report, "losses_d")
        applied_a, applied_d = case[2], case[3]
        horde = case[4] if len(case) > 4 else None
        seen += 1
        if applied_a != engine_a:
            fails.append("{}: наша сторона — движок {}, в базе {} ({})".format(
                name, engine_a, applied_a, report.get("losses_a") or report.get("losses")))
        elif horde is not None and applied_d != horde:
            fails.append("{}: орда — движок {}, в базе {}".format(name, horde, applied_d))
        elif horde is None and applied_d is not None and engine_d and applied_d != engine_d:
            fails.append("{}: оборона — движок {}, в базе {} ({})".format(
                name, engine_d, applied_d, report.get("losses_d")))
        else:
            print("   {:>16}: наша сторона {} · оборона {} по движку, в базе {}: OK".format(
                name, engine_a, horde if horde is not None else engine_d,
                applied_d if applied_d is not None else "—"))
    if fails:
        raise AssertionError("потери движка не сошлись с базой:\n  " + "\n  ".join(fails))
    print("2. потери движка и базы сходятся на всех {} путях: OK".format(seen))


async def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    check_single_helper()
    await check_parity()
    print("\nСВЕРКА ПОТЕРЬ БОЯ «ДВИЖОК = БАЗА» — OK")


if __name__ == "__main__":
    asyncio.run(main())
