# -*- coding: utf-8 -*-
"""Заявка на чужую строку в пути (`game/claim`) — один владелец исхода.

Боевые пути (перехват и встречный бой) бьют по чужим ратям
и обозам, и у всех один порядок: ЗАНЯТЬ строку на время боя, ПРОВЕРИТЬ исход
своей записи и ОТПУСТИТЬ, если боя не было. Без заявки строка созревала под
боем и уезжала своим ходом, а исход боя записывался в неё вторым рейсом:
войско приходило домой дважды, добыча падала дважды.

Здесь проверяется сам помощник и последний путь, что правит чужую строку без
боя: отмена ратного сбора. Рать, идущая к точке сбора, видна в «Походах» и
может быть перехвачена, поэтому отмена не имеет права отнять её у боя.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
import db
import game.sweepers as sw
from game import claim
from game import resolve as resolve_mod


async def _fresh(name: str):
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), name)
    await db.init_db()


async def _make_march(vk_id: int, kind: str, target_kind: str, target_id: int,
                      army: dict, ready_at: int) -> dict:
    created = await db.start_march(vk_id, 30, 30, dict(army), ready_at,
                                   kind=kind, target_kind=target_kind,
                                   target_id=target_id)
    mid = created["id"] if isinstance(created, dict) else int(created)
    for m in await db.get_marches(vk_id):
        if int(m["id"]) == int(mid):
            return m
    raise AssertionError("поход не нашёлся в базе")


async def main():
    await _fresh("test_claim_row_race.db")
    now = int(time.time())
    await db.create_player(970001, "Ходок", "polyane")
    await db.set_coords(970001, 30, 30)
    await db.set_army(970001, {"melee": 100})

    # 1. Заявку на строку получает ровно один: право боя (`held_until`) —
    #    отдельный столбик, поэтому второй бой не вступит, даже если собственный
    #    срок строки случайно совпал с заявочным, и срок этот не трогается.
    march = await _make_march(970001, "rally", "rally", 555, {"melee": 100}, now + 1800)
    first = await claim.take("march", int(march["id"]), int(march["ready_at"]),
                             vk_id=970001, now=now)
    assert first is not None, "первая заявка не взята"
    second = await claim.take("march", int(march["id"]), int(march["ready_at"]),
                              vk_id=970001, now=now)
    assert second is None, "строку заняли дважды"
    held = (await db.get_marches(970001))[0]
    assert int(held["held_until"]) == int(first.until), (
        "право боя на строке не встало", held)
    assert int(held["ready_at"]) == int(march["ready_at"]), (
        "заявка сдвинула срок строки без нужды", held)
    print("1. одну строку занимает ровно одна заявка: OK")

    # 2. Отпустить — право снимается, срок остаётся прежним; повторно отпустить
    #    нечего, а освободившуюся строку может занять новый бой.
    assert await claim.release(first), "заявку не отпустить"
    back = (await db.get_marches(970001))[0]
    assert int(back["held_until"]) == 0, ("право боя осталось на строке", back)
    assert int(back["ready_at"]) == int(march["ready_at"]), (
        "строке не вернули её срок", back)
    assert not await claim.release(first), "отпустили уже отпущенную заявку"
    enemy = await claim.take("march", int(march["id"]), int(march["ready_at"]),
                             vk_id=970001, now=now)
    assert enemy is not None, "отпущенную строку не смог занять новый бой"
    print("2. отпущенная заявка снимает право и возвращает строку в оборот: OK")

    # 3. Исход: разбитый поход строка снимается — и ровно один раз.
    assert await claim.settle(enemy), "исход не записан"
    assert not await claim.settle(enemy), "исход записан дважды"
    assert not await claim.release(enemy), "запись исхода отпущена как заявка"
    assert await db.get_marches(970001) == [], "снятый поход остался в базе"
    print("3. исход пишется один раз, отпускать после него нечего: OK")

    # 4. Уцелевшая рать ложится в поход со сдвинутым сроком, а обоз при удаче
    #    снимается целиком — у каравана исхода на будущее нет.
    march = await _make_march(970001, "attack", "city", 1, {"melee": 100}, now + 600)
    taken = await claim.take("march", int(march["id"]), int(march["ready_at"]),
                             vk_id=970001, now=now)
    assert await claim.settle(taken, {"melee": 60}, delay_sec=45), "остатки не записаны"
    kept = (await db.get_marches(970001))[0]
    assert kept["army"] == {"melee": 60}, ("рать в походе не поредела", kept)
    assert int(kept["ready_at"]) >= int(now) + 45, ("поход не задержался", kept)
    tid = await db.schedule_transfer(970002, 40, 40, {"gold": 300}, now + 600)
    caravan = [t for t in await db.get_active_transfers(now) if int(t["id"]) == int(tid)][0]
    taken = await claim.take("transfer", int(caravan["id"]), int(caravan["ready_at"]),
                             vk_id=970002, now=now)
    assert taken is not None, "караван не занят"
    assert await claim.settle(taken), "караван не разграблен"
    assert not await claim.settle(taken), "караван разграблен дважды"
    assert await db.get_transfers(970002) == [], "разграбленный караван остался в пути"
    print("4. поход везёт уцелевших, караван снимается целиком: OK")

    # 5. Отмена сбора не отнимает рать у боя: строка под заявкой остаётся в пути,
    #    а когда заявка сходит — рать доходит до точки и поворачивает домой,
    #    потому что сбора уже нет.
    await _fresh("test_claim_rally_cancel.db")
    now = int(time.time())
    await db.create_player(970003, "Сборщик", "polyane")
    await db.set_coords(970003, 30, 30)
    await db.set_army(970003, {"melee": 100})
    clan_id = await db.create_clan(970003, "Рать")
    await db.create_rally(clan_id, 970003, 40, 40, now + 3600)

    # Срок строки нарочно равен заявочному: раньше именно такой случай
    # (,совпало‘) не давал отличить занятую строку от свободной.
    march = await _make_march(970003, "rally", "rally", clan_id, {"melee": 100},
                              now + config.CLAIM_HOLD_SEC)
    await db.set_army(970003, {})          # рать ушла из города маршем
    held = await claim.take("march", int(march["id"]), int(march["ready_at"]),
                            vk_id=970003, now=now)
    assert held is not None, "рать сбора не занята"

    taken = await db.take_rally_marches(clan_id)
    assert taken == [], ("отмена сбора отняла рать у боя", taken)
    left = await db.get_marches(970003)
    assert len(left) == 1 and int(left[0]["id"]) == int(march["id"]), (
        "строка под заявкой пропала из базы", left)
    assert int(left[0]["held_until"]) == int(held.until), (
        "право боя сняли с занятой строки", left)

    # Бой прошёл (заявку отпускаем), сбор отменён — рать дома ещё не была.
    assert await claim.release(held), "заявку не отпустить после боя"
    assert await db.cancel_rally_refund(clan_id), "сбор не отменён"

    sent = []
    real_notify = resolve_mod.notify

    async def quiet_notify(vk_id, text, **kw):
        sent.append((int(vk_id), text))

    resolve_mod.notify = quiet_notify
    sw.notify = quiet_notify
    try:
        for row in await db.finish_marches_due(int(held.until) + 1):
            await sw._process_march(row)
    finally:
        resolve_mod.notify = real_notify

    assert await db.get_army(970003) == {}, (
        "рать сбора вернулась в город напрямую, а не обратным маршем",
        await db.get_army(970003))
    going_home = await db.get_marches(970003)
    assert len(going_home) == 1 and going_home[0]["kind"] == "return", (
        "рать не пошла домой обратным маршем", going_home)
    assert going_home[0]["army"] == {"melee": 100}, (
        "войско вернулось не целиком", going_home)
    assert any("сбор" in t.lower() for _, t in sent), (sent,)
    print("5. отмена сбора не тронула рать под боем; дойдя, она пошла домой: OK")

    # 6. Свободную рать сбора отмена снимает как и прежде — и тоже один раз.
    await _fresh("test_claim_rally_free.db")
    now = int(time.time())
    await db.create_player(970004, "Сборщик2", "polyane")
    await db.set_coords(970004, 30, 30)
    await db.set_army(970004, {"melee": 80})
    clan_id = await db.create_clan(970004, "Рать2")
    await db.create_rally(clan_id, 970004, 40, 40, now + 3600)
    await _make_march(970004, "rally", "rally", clan_id, {"melee": 80}, now + 600)
    taken = await db.take_rally_marches(clan_id)
    assert len(taken) == 1 and taken[0]["army"] == {"melee": 80}, (
        "свободную рать сбора отмена не сняла", taken)
    assert await db.get_marches(970004) == [], "снятая рать осталась в пути"
    assert await db.take_rally_marches(clan_id) == [], (
        "одну и ту же рать сняли дважды")
    print("6. свободная рать сбора снимается отменой ровно один раз: OK")

    print("\nЗаявка на чужую строку: один владелец исхода — OK")


if __name__ == "__main__":
    asyncio.run(main())
