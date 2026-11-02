# -*- coding: utf-8 -*-
"""Пути возврата войска домой: никаких потерь при краше и повторном разрешении.

Проверяет, что:
  * поход достаётся ровно одному разрешителю (атомарный DELETE…RETURNING);
  * сбой разрешения похода возвращает рать домой, а не теряет её;
  * рать из старой таблицы осад возвращается домой ровно один раз, а сама
    таблица сносится (осады из игры убраны);
  * истёкшее владение возвращает гарнизон в той же транзакции;
  * захват владения удаляет строки старого гарнизона (иначе «Вернуть
    гарнизон» вернул бы те же воины второй раз);
  * сбой доставки каравана возвращает груз и войско отправителю.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import aiosqlite

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db


async def _mk_player(vk, name="Князь", x=40, y=40):
    await db.create_player(vk, name, "polyane")
    await db.set_coords(vk, x, y)


async def _start_army(vk, melee=0, carrier=0):
    async with __import__("aiosqlite").connect(db.DB_PATH) as d:
        await d.execute("DELETE FROM armies WHERE vk_id=?", (vk,))
        await d.commit()
    if melee:
        await db.add_army(vk, "melee", melee)
    if carrier:
        await db.add_army(vk, "carrier", carrier)


async def _check_marches_claimed_atomically():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_marches.db")
    await db.init_db()
    vk = 555101
    await _mk_player(vk)
    now = int(time.time())
    await db.start_march(vk, 10, 10, {"melee": 5}, now - 1, kind="attack")
    await db.start_march(vk, 20, 20, {"melee": 7}, now - 1, kind="attack")

    a, b = await asyncio.gather(db.finish_marches_due(now), db.finish_marches_due(now))
    all_rows = a + b
    assert len(all_rows) == 2, (a, b)  # каждый поход ровно один раз
    armies = [tuple(sorted(r["army"].items())) for r in all_rows]
    assert sorted(armies) == sorted([(("melee", 5),), (("melee", 7),)]), armies
    assert await db.get_marches(vk) == []
    print("1. походы забираются атомарно, без двойного разрешения: OK")


async def _check_march_crash_returns_army():
    import game.sweepers as sw
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_march_crash.db")
    await db.init_db()
    vk = 555102
    await _mk_player(vk)
    await _start_army(vk, melee=10)
    await db.start_march(vk, 10, 10, {"melee": 4}, int(time.time()) - 1, kind="attack")

    orig = sw.resolve_march
    async def boom(march):
        raise RuntimeError("имитация краха разрешения")
    sw.resolve_march = boom
    try:
        marches = await db.finish_marches_due(int(time.time()))
        assert len(marches) == 1, marches
        await sw._process_march(marches[0])
    finally:
        sw.resolve_march = orig

    army = await db.get_army(vk)
    assert army.get("melee", 0) >= 10, army  # рать дома целиком
    print("2. сбой разрешения похода возвращает рать домой: OK")


async def _check_old_siege_rows_come_home():
    """Осад в игре нет: рать из старой таблицы возвращается базу один раз.

    Проверяем миграцию: у живого игрока войско лежало только в строке осады,
    и снос таблицы без возврата стёр бы ему армию.
    """
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_siege_gone.db")
    await db.init_db()
    atk, tgt = 555103, 555104
    await _mk_player(atk, "Осаждающий")
    await _mk_player(tgt, "Осаждённый", x=50, y=50)
    await db.add_army(atk, "melee", -30)  # рать ушла из города в поход
    async with aiosqlite.connect(db.DB_PATH) as conn:
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS sieges (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "attacker_vk_id INTEGER NOT NULL, target_vk_id INTEGER NOT NULL, x INTEGER NOT NULL, "
            "y INTEGER NOT NULL, army_json TEXT NOT NULL, started_at INTEGER NOT NULL, "
            "ends_at INTEGER NOT NULL, supplies INTEGER NOT NULL DEFAULT 100, "
            "status TEXT NOT NULL DEFAULT 'active')")
        await conn.execute(
            "INSERT INTO sieges (attacker_vk_id, target_vk_id, x, y, army_json, "
            "started_at, ends_at, supplies) VALUES (?, ?, 50, 50, ?, 0, 0, 100)",
            (atk, tgt, json.dumps({"melee": 30})))
        await conn.commit()
    await db.init_db()  # второй проход и есть миграция
    army = await db.get_army(atk)
    assert army.get("melee", 0) == 30, army  # рать дома, и ровно один раз
    await db.init_db()
    assert (await db.get_army(atk)).get("melee", 0) == 30, "повторный проход удвоил рать"
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sieges'")
        assert not await cur.fetchone(), "таблица осад должна быть снесена"
    print("3. старая рать из осады вернулась домой один раз, таблица снесена: OK")


async def _check_estate_expiry_returns_garrison_in_txn():
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_expiry.db")
    await db.init_db()
    vk = 555105
    await _mk_player(vk)
    await _start_army(vk, melee=10)
    eid = await db.create_wild_estate(70, 70, "pastbische", 1, int(time.time()) - 1)
    await db.claim_estate(eid, vk)
    await db.add_garrison(vk, 70, 70, {"melee": 12})

    expired = await db.expire_estates(int(time.time()))
    assert len(expired) == 1 and sum(expired[0]["army"].values()) == 12, expired
    army = await db.get_army(vk)
    assert army.get("melee", 0) == 10 + 12, army  # гарнизон вернулся
    assert await db.get_garrisons_at(70, 70) == []
    assert await db.get_estate_at(70, 70) is None
    print("4. истёкшее владение возвращает гарнизон в той же транзакции: OK")


async def _check_capture_deletes_old_garrison_rows():
    from game.resolve import handle_estate_capture_arrival
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_capture.db")
    await db.init_db()
    owner, cap = 555106, 555107
    await _mk_player(owner, "Хозяин")
    await _mk_player(cap, "Захватчик", x=50, y=50)
    await _start_army(owner, melee=5)
    await _start_army(cap, melee=60)

    eid = await db.create_wild_estate(70, 70, "pastbische", 1, int(time.time()) + 86400)
    await db.claim_estate(eid, owner)
    await db.add_garrison(owner, 70, 70, {"melee": 6})

    # Захватчик высылает поход и тот прибывает.
    await db.add_army(cap, "melee", -40)
    march = {
        "vk_id": cap, "x": 70, "y": 70,
        "army": {"melee": 40},
    }
    await handle_estate_capture_arrival(march)

    estate = await db.get_estate_at(70, 70)
    assert estate and int(estate["vk_id"]) == cap, "владение должно отойти захватчику"
    gs = await db.get_garrisons_at(70, 70)
    assert all(int(g["owner_vk_id"]) == cap for g in gs), gs  # старых строк нет
    # Хозяин получил выживший гарнизон домой и НЕ сможет вернуть его дважды.
    owner_army = await db.get_army(owner)
    assert owner_army.get("melee", 0) >= 5 + 6, owner_army
    total_back = await db.return_garrisons_home(owner)
    assert total_back == 0, total_back  # дублировать нечего
    print("5. захват удаляет строки старого гарнизона — двойного возврата нет: OK")


async def _check_transfer_crash_returns_goods_and_army():
    import game.sweepers as sw
    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_transfer.db")
    await db.init_db()
    vk = 555108
    await _mk_player(vk)
    await _start_army(vk, melee=5, carrier=10)
    now = int(time.time())
    # Обоз с охраной уходит из города при покупке — как в реальном потоке.
    await db.add_army(vk, "carrier", -4)
    await db.add_army(vk, "melee", -5)
    await db.schedule_market_transport(vk, 50, 50, {"wood": 100}, {"carrier": 4, "melee": 5}, now - 1)
    # Симуляция сбоя доставки: apply_loot падает.
    orig = db.apply_loot
    async def boom(vk_id, res):
        raise RuntimeError("имитация краха доставки")
    db.apply_loot = boom
    try:
        items = await db.finish_transfers_due(now)
        assert len(items) == 1, items
        await sw._deliver_transfer(items[0])
    finally:
        db.apply_loot = orig
    army = await db.get_army(vk)
    assert army.get("melee", 0) == 5 and army.get("carrier", 0) == 10, army  # обоз дома
    print("6. сбой доставки каравана возвращает груз и войско: OK")


async def _check_arch_attack_crash_returns_army():
    """Кнопка штурма орды: сбой записи похода возвращает рать домой."""
    from game.archkurgan import ArchkurganState
    from screens.map import try_archkurgan_attack

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_arch_crash.db")
    await db.init_db()
    vk = 555109
    await _mk_player(vk)
    await _start_army(vk, melee=12)

    class Msg:
        def __init__(self):
            self.answers = []

        async def answer(self, text, **kwargs):
            self.answers.append(text)

    now = time.time()
    state = ArchkurganState(
        spawn_time=now - 10 * 86400,
        grace_end=now - 3 * 86400,
        arch_power=5000,
        remaining_army={"arch_inf": 100},
        escalation=1.2,
    )
    await db.set_arch_kurgan_state(state.__dict__)

    orig = db.start_march

    async def boom(*a, **kw):
        raise RuntimeError("имитация сбоя записи похода")

    db.start_march = boom
    try:
        msg = Msg()
        await try_archkurgan_attack(msg, dict(await db.get_player(vk)), full=True)
    finally:
        db.start_march = orig
    assert any("войско осталось дома" in t for t in msg.answers), msg.answers
    army = await db.get_army(vk)
    assert army.get("melee", 0) == 12, army
    print("7. сбой штурма Архикургана возвращает рать домой: OK")


async def _check_rally_march_crash_returns_army():
    """Ратный сбор: сбой записи марша возвращает рать домой, а не теряет её."""
    from screens import rally as rally_screen

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_rally_crash.db")
    await db.init_db()
    vk = 555110
    await _mk_player(vk)
    await _start_army(vk, melee=9)
    player = dict(await db.get_player(vk))
    orig = db.start_march

    async def boom(*a, **kw):
        raise RuntimeError("имитация сбоя записи марша")

    db.start_march = boom
    try:
        marker = await rally_screen._start_rally_march(
            player, {"id": 777}, 60, 60, {"melee": 9})
    finally:
        db.start_march = orig
    assert marker is rally_screen.MARCH_FAILED, marker
    assert (await db.get_army(vk)).get("melee", 0) == 9, await db.get_army(vk)
    print("8. сбой записи марша на сбор возвращает рать домой: OK")


async def _check_campaign_strike_crash_returns_share():
    """Общий поход: доля, чей марш не записался, возвращается домой."""
    from game import campaign as camp

    db.DB_PATH = os.path.join(tempfile.mkdtemp(), "t_campaign_crash.db")
    await db.init_db()
    va, vb = 555111, 555112
    await _mk_player(va, "Первый")
    await _mk_player(vb, "Второй", x=41, y=41)
    await _start_army(va)
    await _start_army(vb)
    clan_id = await db.create_clan(va, "Волки")
    assert await db.create_keep(clan_id, "Застава", 45, 45, int(time.time()))
    campaign = {"clan_id": clan_id, "initiator": va, "x": 60, "y": 60,
                "contributions": [{"vk": va, "army": {"melee": 3}},
                                  {"vk": vb, "army": {"melee": 4}}]}

    orig_start, orig_notify = db.start_march, camp.notify_clan_members

    async def boom(vk_id, *a, **kw):
        if int(vk_id) == va:
            raise RuntimeError("имитация сбоя записи марша")
        return await orig_start(vk_id, *a, **kw)

    async def quiet(*a, **kw):
        return None

    db.start_march = boom
    camp.notify_clan_members = quiet
    try:
        await camp.strike(campaign)
    finally:
        db.start_march, camp.notify_clan_members = orig_start, orig_notify
    assert (await db.get_army(va)).get("melee", 0) == 3, await db.get_army(va)
    marches = await db.get_marches(vb)
    assert len(marches) == 1 and marches[0]["kind"] == camp.OUT_KIND, marches
    print("9. сбой выхода общего похода возвращает долю домой: OK")


async def _run_all():
    await _check_marches_claimed_atomically()
    await _check_march_crash_returns_army()
    await _check_old_siege_rows_come_home()
    await _check_estate_expiry_returns_garrison_in_txn()
    await _check_capture_deletes_old_garrison_rows()
    await _check_transfer_crash_returns_goods_and_army()
    await _check_arch_attack_crash_returns_army()
    await _check_rally_march_crash_returns_army()
    await _check_campaign_strike_crash_returns_share()
    print("\nВСЕ ПУТИ ВОЗВРАТА ВОЙСКА: OK")


def test_all_return_paths():
    """Одна точка входа для pytest: все сценарии возврата войска."""
    asyncio.run(_run_all())


if __name__ == "__main__":
    asyncio.run(_run_all())