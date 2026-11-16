# -*- coding: utf-8 -*-
"""Простой бота: после многoчасовой паузы всё созревшее разрешается ровно один раз.

Бот живёт не круглосуточно: ночью он перезапускается после правок, машина
перезагружается, интернет пропадает. Задачники на старте разбирают всё, что
созрело «за кадром», — и тут важны две вещи: ничего не разрешается дважды и
игроку не сыплется пачка вестей за пропущенные часы.

Проверяется:
  1. поход с добычей, созревший во время простоя, доезжает один раз;
  2. найм, стройка и исследование дозревают один раз (войско не удваивается);
  3. истёкшее владение возвращает гарнизон домой один раз;
  4. экспедиция после паузы разрешается одна, рать возвращается один раз;
  5. догон добычи ограничен 12 часами и не уводит казну в минус;
  6. события после паузы приходят по одному на игрока — пачки нет;
  7. сокровищница Архикургана догоняет простой, но не копит дважды.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import aiosqlite
import db
import game.sweepers as sw
from game import messaging
from game.tick import MAX_OFFLINE_HOURS
from game import tick as tick_mod

HOUR = 3600
GAP = 8 * HOUR          # «бот лежал восемь часов»
NOW = int(time.time())
SENT = []               # (vk_id, text) — всё, что ушло бы игрокам


async def _notify(vk_id, text, **kw):
    SENT.append((vk_id, text))


def _sent_to(vk_id, needle=""):
    return [t for v, t in SENT if v == vk_id and needle in t]


async def _mk(vk, name="Простой", x=40, y=40):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)
    return await db.get_player(vk)


async def _sql(sql, args=()):
    async with aiosqlite.connect(db.DB_PATH) as d:
        await d.execute(sql, args)
        await d.commit()


# --- 1. Поход с добычей, созревший во время простоя ------------------------
async def check_march():
    vk = 900101
    before = await _mk(vk)
    was = await db.get_army(vk)
    await db.schedule_return(vk, 60, 60, {"melee": 12, "carrier": 4},
                            NOW - GAP, loot={"gold": 200, "wood": 150})
    # Задачник ходит каждые 5 секунд: три прохода подряд — как после перезапуска.
    for _ in range(3):
        for march in await db.finish_marches_due(int(time.time())):
            await sw._process_march(march)
    army = await db.get_army(vk)
    after = await db.get_player(vk)
    assert army.get("melee", 0) - was.get("melee", 0) == 12, (was, army)
    assert army.get("carrier", 0) - was.get("carrier", 0) == 4, (was, army)
    assert after["gold"] - before["gold"] == 200, (before["gold"], after["gold"])
    assert after["wood"] - before["wood"] == 150, (before["wood"], after["wood"])
    assert len(_sent_to(vk)) == 1, _sent_to(vk)
    print("1. поход с добычей за время простоя: рать и обоз пришли один раз: OK")


# --- 2. Найм, стройка, исследование ---------------------------------------
async def check_queues():
    from game.buildings import BUILDING_BY_CODE
    from game.sciences import SCIENCE_BY_CODE

    vk = 900102
    await _mk(vk)
    await db.add_army(vk, "melee", 5)
    was = (await db.get_army(vk)).get("melee", 0)

    await db.start_training(vk, "melee", 10, NOW - GAP)
    for _ in range(2):
        for v, slot, count in await db.finish_trainings_due(int(time.time())):
            await sw.notify(v, "⚔ Найм завершён: {} ×{}".format(slot, count))
    army = await db.get_army(vk)
    assert army.get("melee", 0) - was == 10, (was, army)
    assert len(_sent_to(vk, "Найм")) == 1, _sent_to(vk, "Найм")

    code = "dvor_drovoseka" if "dvor_drovoseka" in BUILDING_BY_CODE else next(iter(BUILDING_BY_CODE))
    await db.start_construction(vk, code, 1, NOW - GAP)
    for _ in range(2):
        done = await db.finish_buildings_due(int(time.time()))
        for v, codes in done.items():
            await sw.notify(v, "🏗 Стройка завершена: " + ", ".join(codes))
    levels = await db.get_levels(vk)
    assert levels[code]["level"] == 1, levels
    assert len(_sent_to(vk, "Стройка")) == 1, _sent_to(vk, "Стройка")

    sci = next(iter(SCIENCE_BY_CODE))
    await db.start_research(vk, sci, NOW - GAP)
    for _ in range(2):
        for v, learned in await db.finish_researches_due(int(time.time())):
            await sw.notify(v, "📜 Исследование завершено: " + learned)
    assert list(await db.get_sciences(vk)) == [sci], await db.get_sciences(vk)
    assert len(_sent_to(vk, "Исследование")) == 1, _sent_to(vk, "Исследование")
    print("2. найм, стройка и исследование дозрели один раз: войско и наука не удвоились: OK")


# --- 3. Истёкшее владение ---------------------------------------------------
async def check_estate_expiry():
    vk = 900105
    await _mk(vk, "Землевладелец", x=70, y=70)
    was = await db.get_army(vk)
    eid = await db.create_wild_estate(80, 80, "pastbishche", 1, NOW + 3 * HOUR)
    assert eid and await db.claim_estate(eid, vk), eid
    await db.add_garrison(vk, 80, 80, {"melee": 7, "carrier": 3})
    # Владение истекло, пока бот лежал.
    await _sql("UPDATE estates SET expires_at = ? WHERE id = ?", (NOW - GAP, eid))
    for _ in range(3):
        await db.expire_estates(int(time.time()))
    army = await db.get_army(vk)
    assert army.get("melee", 0) - was.get("melee", 0) == 7, (was, army)
    assert army.get("carrier", 0) - was.get("carrier", 0) == 3, (was, army)
    assert await db.get_garrisons_at(80, 80) == [], await db.get_garrisons_at(80, 80)
    print("3. истёкшее владение вернуло гарнизон домой по одному разу: OK")


# --- 4. Экспедиция ---------------------------------------------------------
async def check_expedition():
    # Тик игрока ещё и раздаёт награды поручений (они тоже дают воинов), поэтому
    # рядом идёт двойник без экспедиции: его рост — фон, всё сверх него — вернувшаяся рать.
    vk = 900106
    twin = 900109
    for v, name in ((vk, "Кладоискатель"), (twin, "Двойник")):
        await _mk(v, name, x=90, y=90)
        await db.add_army(v, "melee", 20)
    base = {v: (await db.get_army(v)).get("melee", 0) for v in (vk, twin)}
    ok = await db.start_expedition(vk, 1, NOW - GAP, army={"melee": 20}, x=95, y=95)
    assert ok, "экспедиция не встала в очередь"

    for _ in range(2):
        for v in (vk, twin):
            await tick_mod.collect(await db.get_player(v))
    assert not await db.get_expeditions(vk), await db.get_expeditions(vk)

    # Домой рать идёт обратным маршем с добычей в обозе — и ровно одним:
    # повторный тик второго марша не заводит, а склад ждёт её прихода.
    back_marches = [m for m in await db.get_marches(vk) if m.get("kind") == "return"]
    assert len(back_marches) == 1, back_marches
    home = (await db.get_army(vk)).get("melee", 0)
    twin_home = (await db.get_army(twin)).get("melee", 0)
    assert home - base[vk] == twin_home - base[twin], \
        "рать пришла раньше обоза: склад должен ждать возвращения"

    from game import sweepers
    for march in await db.finish_marches_due(int(time.time()) + 10 ** 6):
        await sweepers._process_march(march)
    back = ((await db.get_army(vk)).get("melee", 0) - base[vk]
            - ((await db.get_army(twin)).get("melee", 0) - base[twin]))
    assert 0 < back <= 20, (back, base)
    print("4. экспедиция разрешилась одна, рать вернулась обозом один раз: OK")


# --- 5. Догон добычи и потолок простоя ------------------------------------
async def check_production_catchup():
    ids = {}
    for vk, gap in ((900107, GAP), (900108, 30 * HOUR)):
        await _mk(vk, "Хозяин", x=100 + len(ids), y=100)
        await _sql("INSERT OR REPLACE INTO buildings (vk_id, code, level, target_level, ready_at)"
                   " VALUES (?, 'dvor_drovoseka', 6, NULL, NULL)", (vk,))
        await _sql("INSERT OR REPLACE INTO buildings (vk_id, code, level, target_level, ready_at)"
                   " VALUES (?, 'gorodishe', 3, NULL, NULL)", (vk,))
        await db.add_army(vk, "melee", 40)
        await _sql("UPDATE players SET gold = 500, wood = 500, grain = 40, last_tick = ? WHERE vk_id = ?",
                   (NOW - gap, vk))
        ids[vk] = gap

    gains = {}
    for vk, gap in ids.items():
        before = await db.get_player(vk)
        fresh, _ = await tick_mod.collect(before)
        gains[gap] = fresh["wood"] - before["wood"]
        assert fresh["grain"] >= 0 and fresh["gold"] >= 0, dict(fresh)
        for field in ("gold", "wood", "grain", "stone", "iron", "silver"):
            assert fresh[field] >= 0, (field, fresh[field])

    eight, thirty = gains[GAP], gains[30 * HOUR]
    assert eight > 0, gains
    # 30 часов простоя дают не больше 12 часов добычи — потолок держит.
    expect = eight * MAX_OFFLINE_HOURS / 8.0
    assert abs(thirty - expect) <= expect * 0.05, (gains, expect)
    print("5. догон ограничен %d ч (за 30 ч простоя начислено как за 12): OK" % MAX_OFFLINE_HOURS)


# --- 6. События: по одному на игрока, без пачки ---------------------------
async def check_events():
    ids = list(range(900200, 900225))
    for vk in ids:
        await _mk(vk, "Дружинник")
        await _sql("INSERT OR REPLACE INTO event_log (vk_id, next_at) VALUES (?, ?)",
                   (vk, NOW - GAP))

    now = int(time.time())
    for vk in await db.get_event_candidates(now):
        await sw._fire_event(vk, now)
    per_player = {vk: len(_sent_to(vk)) for vk in ids}
    assert set(per_player.values()) == {1}, per_player

    # Второй проход задачника пачки не даёт: расписание уехало в будущее.
    assert not await db.get_event_candidates(now), "события не перепланированы"
    for vk in await db.get_event_candidates(now):
        await sw._fire_event(vk, now)
    assert {vk: len(_sent_to(vk)) for vk in ids} == per_player, "второй проход выдал лишнее"
    print("6. после простоя по одному событию на игрока, пачки нет: OK")


# --- 7. Сокровищница Архикургана после простоя ---------------------------
async def check_archkurgan_pool():
    """Простой не теряет дань орды: пул догоняет срок и второй раз не копит."""
    from dataclasses import asdict
    from game.archkurgan import ARCH_POOL_PER_HOUR, ArchkurganState

    state = ArchkurganState()
    state.spawn_time = NOW - 30 * 86400
    state.grace_end = NOW - 20 * 86400
    state.alive = True
    state.arch_power = 5000
    state.escalation = 1.0
    state.remaining_army = {"melee": 100}
    state.last_escalation_update = NOW
    state.pool = {}
    state.last_pool_update = NOW - 6 * HOUR
    await db.set_arch_kurgan_state(asdict(state))

    real_time = time.time
    try:
        time.time = lambda: NOW
        await sw._arch_kurgan_tick()
        raw = await db.get_arch_kurgan_state()
        assert raw["pool"].get("grain") == ARCH_POOL_PER_HOUR["grain"] * 6, raw["pool"]
        # Второй проход ничего не добавляет: срок уже отработан.
        await sw._arch_kurgan_tick()
        raw2 = await db.get_arch_kurgan_state()
        assert raw2["pool"] == raw["pool"], (raw["pool"], raw2["pool"])
    finally:
        time.time = real_time
    print("7. сокровищница орды догоняет часы простоя один раз: OK")


async def main():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_downtime.db")
    await db.init_db()
    # Часть вестей уходит через `sw.notify`, часть — импортом внутри функций
    # (весть о пробуждении орды), поэтому перехватываем оба входа.
    sw.notify = _notify
    messaging.notify = _notify

    await check_march()
    await check_queues()
    await check_estate_expiry()
    await check_expedition()
    await check_production_catchup()
    await check_events()
    await check_archkurgan_pool()
    print("\nПростой бота: созревшее разрешается ровно один раз, пачки нет.")


if __name__ == "__main__":
    asyncio.run(main())
