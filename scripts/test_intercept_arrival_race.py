# -*- coding: utf-8 -*-
"""Перехват и заявка на цель: одно разрешение на двоих.

Перехват читает чужую строку в пути, берёт на неё заявку (`game.claim`: срок
строки уходит вперёд) и только потом считает бой. Без заявки бой шёл бы с
призраком: пока конница рубится, цель могла созреть и уехать домой своим ходом
(`march_sweeper`) — и тогда побеждённая рать уезжала домой ВТОРЫМ рейсом, обоз
отдавался и доставкой, и грабежом, а игрок получал весть о бое, которого у него
не было. Прежний код заявлял права только ПОСЛЕ боя — исход заявки при этом не
проверялся.

Момент гонки здесь воспроизводится не по времени, а по событию: как только
перехват прочитал цель, её тут же разрешает задачник; как только взял заявку и
пошёл считать бой — задачник прогоняет свой проход при сдвинутых часах (заявка
должна строку удержать), а в сценарии «строка ушла» её снимает кто-то другой.
"""
import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db
import game.sweepers as sw
from game import messaging
from game import intercept as intercept_mod

VICTIM, RAIDER = 995001, 995002


async def _scenario(mode: str) -> dict:
    """Перехват рати, идущей домой с добычей.

    mode: "early"  — цель успевает дойти между чтением и заявкой;
          "hold"   — цель созревает, пока идёт бой: заявка держит её;
          "gone"   — строку забирает кто-то другой, пока идёт бой;
          "lost"   — перехват проигран: цель отпускают, и она идёт своим путём;
          "normal" — никто не мешает.
    """
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "test_intercept_race.db")
    await db.init_db()

    for vk in (VICTIM, RAIDER):
        await db.create_player(vk, "Игрок{}".format(vk), "polyane")
    await db.set_coords(VICTIM, 10, 10)
    await db.set_coords(RAIDER, 20, 20)
    await db.set_army(VICTIM, {"melee": 100})
    raider_cavalry = 20 if mode == "lost" else 3000
    await db.set_army(RAIDER, {"cavalry": raider_cavalry})

    now = int(time.time())
    # Рать жертвы возвращается из-под самого города: перехватчик ждёт её у ворот.
    # Срок с запасом — тест не должен клянчить удачу по секундам.
    await db.schedule_return(VICTIM, 12, 12, {"melee": 100}, now + 45, loot={"gold": 500})
    created = await db.start_march(RAIDER, 10, 10, {"cavalry": raider_cavalry}, now - 1,
                                  kind="intercept", target_kind="march", target_id=0)
    mid = created["id"] if isinstance(created, dict) else int(created)
    target_id = 0
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as d:
        d.row_factory = aiosqlite.Row
        cur = await d.execute("SELECT id FROM marches WHERE vk_id = ? AND kind = 'return'",
                              (VICTIM,))
        target_id = (await cur.fetchone())["id"]
        await d.execute("UPDATE marches SET target_id = ? WHERE id = ?", (target_id, mid))
        await d.commit()
        cur = await d.execute("SELECT ready_at FROM marches WHERE id = ?", (target_id,))
        target_ready = (await cur.fetchone())["ready_at"]

    before_army = await db.get_army(VICTIM)
    before = await db.get_player(VICTIM)
    sent = []
    seen = {"returns": [], "claimed": None, "swept": [], "errors": []}

    async def quiet_notify(vk_id, text, **kw):
        sent.append((int(vk_id), text))

    async def spy_return(vk_id, x, y, army, ready_at, loot=None, kind=None):
        seen["returns"].append((int(vk_id), dict(army or {})))
        return await real_return(vk_id, x, y, army, ready_at, loot=loot, kind=kind)

    async def spy_delete(mid_):
        ok = await real_delete(mid_)
        if int(mid_) == int(target_id):
            seen["claimed"] = ok
        return ok

    sw.notify = quiet_notify
    messaging.notify = quiet_notify
    real_return = db.schedule_return
    real_delete = db.delete_march_by_id
    real_get = db.get_march_by_id
    real_art = db.get_artefacts
    real_time = time.time
    db.schedule_return = spy_return
    db.delete_march_by_id = spy_delete

    # Строку перехвата забирает задачник (как и в живом бою), цель ещё в пути.
    rows = await db.finish_marches_due(now)
    intercept_row = [m for m in rows if m["kind"] == "intercept"]
    assert intercept_row, ("перехват не забран", rows)
    assert not [m for m in rows if m["vk_id"] == VICTIM], "цель созрела слишком рано"

    clock = {"now": real_time(), "fired": False}

    async def get_then_arrive(mid_):
        """Задачник успевает разрешить цель между чтением и заявкой."""
        row = await real_get(mid_)
        if mode == "early" and int(mid_) == int(target_id) and row:
            db.get_march_by_id = real_get          # одноразово
            time.time = lambda: clock["now"] + 60  # время ушло: цель прибыла
            for r in await db.finish_marches_due(int(time.time())):
                await sw._process_march(r)
        return row

    async def art_then_world(vk_id):
        """Что мир делает, пока перехват считает бой (заявка уже взята)."""
        if not clock["fired"] and int(vk_id) == RAIDER:
            clock["fired"] = True
            if mode == "hold":
                later = int(clock["now"]) + 300
                for r in await db.finish_marches_due(later):
                    if int(r.get("vk_id") or 0) == VICTIM:
                        seen["swept"].append(r.get("kind"))
                    try:
                        await sw._process_march(r)
                    except Exception as exc:  # noqa: BLE001 — фиксируем, не падаем
                        seen["errors"].append(repr(exc))
            elif mode == "gone":
                await real_delete(target_id)   # строку забрал кто-то другой
        return await real_art(vk_id)

    db.get_march_by_id = get_then_arrive
    db.get_artefacts = art_then_world
    try:
        await intercept_mod.resolve_intercept(intercept_row[0])
    finally:
        time.time = real_time
        db.get_march_by_id = real_get
        db.get_artefacts = real_art
        db.delete_march_by_id = real_delete
        db.schedule_return = real_return

    async with aiosqlite.connect(db.DB_PATH) as d:
        d.row_factory = aiosqlite.Row
        cur = await d.execute("SELECT ready_at FROM marches WHERE id = ?", (target_id,))
        row_after = await cur.fetchone()

    return {
        "mode": mode,
        "target_ready": target_ready,
        "target_alive": row_after is not None,
        "target_ready_after": row_after["ready_at"] if row_after else None,
        "before_army": before_army,
        "after_army": await db.get_army(VICTIM),
        "gold": (await db.get_player(VICTIM))["gold"] - before["gold"],
        "raider_army": await db.get_army(RAIDER),
        "claimed": seen["claimed"],
        "returns": seen["returns"],
        "swept": seen["swept"],
        "errors": seen["errors"],
        "victim_returns": [a for v, a in seen["returns"] if v == VICTIM],
        "raider_returns": [a for v, a in seen["returns"] if v == RAIDER],
        "victim_sent": [t for v, t in sent if v == VICTIM],
        "raider_sent": [t for v, t in sent if v == RAIDER],
    }


async def main():
    # 1. Цель ушла до боя: перехват её не трогает, заявки не берёт вовсе.
    r = await _scenario("early")
    assert r["claimed"] is None, ("бой всё-таки шёл", r)
    assert r["after_army"]["melee"] == 200, (
        "войско вернулось дважды: 100 дома + 100 доставкой + остатки боя", r)
    assert r["gold"] == 500, ("добыча пришла не один раз", r)
    assert len(r["raider_returns"]) == 1, ("конница вернулась не один раз", r)
    assert sum(r["raider_returns"][0].values()) == 3000, (
        "бой прошёл с призраком: конница вернулась поредевшей", r)
    assert any("ушла из-под удара" in t for t in r["raider_sent"]), (
        "перехватчику не сказали, что цель ушла", r["raider_sent"])
    assert not [t for t in r["victim_sent"] if "Рать разбита" in t or "Набег" in t], (
        "жертве пришла весть о бое, которого не было", r["victim_sent"])
    print("1. цель ушла до боя: ни боя, ни добычи, ни остатков вторым рейсом: OK")

    # 2. Цель созревает, пока идёт бой: заявка держит её — задачник не забрал.
    r = await _scenario("hold")
    assert r["swept"] == [], ("задачник разрешил цель из-под боя", r["swept"])
    assert not r["errors"], r["errors"]
    assert r["claimed"] is True, ("заявка на цель не удержала строку", r)
    assert r["gold"] == 0, ("разбитая рать уехала домой вместе с добычей", r)
    assert len(r["victim_returns"]) == 1, ("остатки цели уехали не один раз", r)
    assert any("Рать разбита" in t for t in r["victim_sent"]), (
        "жертва не узнала о разгроме", r["victim_sent"])
    assert any("Перехват удался" in t for t in r["raider_sent"]), (
        "перехватчику не пришла весть о победе", r["raider_sent"])
    print("2. цель созревает во время боя: заявка её держит, исход один: OK")

    # 3. Строку забрал кто-то другой: ни добычи, ни остатков вторым рейсом.
    r = await _scenario("gone")
    assert r["claimed"] is False, ("строка всё ещё была в базе", r)
    assert r["victim_returns"] == [], ("остатки уехали вторым рейсом", r["victim_returns"])
    assert not [t for t in r["victim_sent"]
                if "Рать разбита" in t or "Набег" in t], (
        "жертве пришла весть о бое, которого не было", r["victim_sent"])
    assert any("ушла из-под удара" in t for t in r["raider_sent"]), (
        "перехватчику не сказали, что добычи не будет", r["raider_sent"])
    print("3. строку забрал другой: добычи нет, остатки домой не поехали: OK")

    # 3+ . Проигранный перехват цель отпускает: она идёт своим путём, а не ждёт
    #      заявку весь её срок.
    r = await _scenario("lost")
    assert r["claimed"] is None, ("проигранный бой всё же забрал строку", r)
    assert r["target_alive"], ("цель пропала из базы", r)
    assert r["target_ready_after"] == r["target_ready"], (
        "цель осталась отложенной заявкой вместо своего срока", r)
    assert not r["victim_returns"], ("цель уехала домой вместо своего похода", r)
    assert any("Набег отбит" in t for t in r["victim_sent"]), (
        "жертва не узнала, что отбилась", r["victim_sent"])
    assert any("Цель отбилась" in t for t in r["raider_sent"]), (
        "перехватчику не сказали, что набег не удался", r["raider_sent"])
    print("4. проигранный перехват: цель отпущена на свой срок, вести обеим сторонам: OK")

    # 4. Обычный перехват: цель ещё в пути — всё работает как раньше.
    r = await _scenario("normal")
    assert r["claimed"] is True, ("заявка на цель не прошла", r)
    assert r["after_army"]["melee"] == 100, ("рать цели пришла домой вопреки перехвату", r)
    assert r["gold"] == 0, ("добыча марша не переходит перехватчику", r)
    assert len(r["victim_returns"]) == 1, ("остатки рати не уехали домой", r)
    assert sum(r["victim_returns"][0].values()) > 0, ("остатки пусты", r)
    assert any("Рать разбита" in t for t in r["victim_sent"]), (
        "жертва не узнала о разгроме", r["victim_sent"])
    assert any("Перехват удался" in t for t in r["raider_sent"]), (
        "перехватчику не пришла весть о победе", r["raider_sent"])
    print("5. обычный перехват: цель разбита, остатки едут домой, вести на месте: OK")

    print("\nПерехват и заявка на цель: одно разрешение на двоих.")


if __name__ == "__main__":
    asyncio.run(main())
